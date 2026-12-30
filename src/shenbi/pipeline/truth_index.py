"""Route A: deterministic truth entity index (spec section 7.1).

Scans a novel project's truth files and extracts named entities into a
queryable index. This replaces the broken approach of matching arbitrary CJK
substrings with a regex: instead, entities are matched by their known
canonical names harvested from structured truth files.

Sources:
    - characters/*.md     -> frontmatter ``name`` key (fallback for a missing,
      null or blank name: file stem), with a trailing parenthetical note
      dropped (see :func:`read_character_card`).
      characters/relationships.md is the relationship map, not a card
      (:func:`is_character_card`). A card that cannot be read, is not UTF-8,
      or has frontmatter that is not valid YAML is skipped with a warning
    - truth/pending_hooks.md -> ``hooks`` list in frontmatter
    - world/rules.md      -> ``## <id>: <text>`` headings
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from shenbi.logging import get_logger
from shenbi.text import find_terms

log = get_logger(__name__)

# Hook ids embedded in prose -- grammar defined by the single source
# ``shenbi.truth_format.HOOK_ID_RE`` (spec #85; full family table there).
from shenbi.truth_format import HOOK_ID_RE as _HOOK_ID_RE  # spec #85 T2 (M1/M2)
from shenbi.truth_format import split_frontmatter  # spec #85 T6

# Rule headings — Chinese ordinals: ``## 规则一：能量守恒`` (production).
_RULE_HEADING_RE = re.compile(
    r"^##\s+规则\s*[：:.]?\s*([一二三四五六七八九十百\d]+)[:：]?\s*(.+)$",
    re.MULTILINE,
)
# Rule headings — legacy numeric IDs: ``## R1: ...`` / ``## 2. ...``.
_RULE_NUMERIC_RE = re.compile(r"^##\s+(R?\d+)[:.]?\s*(.+)$", re.MULTILINE)


def _parse_rules(rules_text: str) -> list[tuple[str, str]]:
    """Parse worldbuilding rule headings. Supports both formats:

    * Chinese ordinals: ``## 规则一: 能量守恒`` (production)
    * Numeric IDs:      ``## 1:`` / ``## R1:`` (legacy + tests)

    Returns a list of ``(rule_id, content)`` tuples. A line matching both
    patterns is yielded once (Chinese-ordinal takes precedence).
    """
    rules: list[tuple[str, str]] = []
    seen_spans: set[tuple[int, int]] = set()
    for rx in (_RULE_HEADING_RE, _RULE_NUMERIC_RE):
        for m in rx.finditer(rules_text):
            if (m.start(), m.end()) in seen_spans:
                continue
            seen_spans.add((m.start(), m.end()))
            rules.append((m.group(1), m.group(2).strip()))
    return rules


@dataclass
class IndexEntry:
    """A single indexed entity.

    Attributes:
        category: One of "character", "hook", "rule".
        entity_id: Canonical name/id used as the lookup key.
        file: Source file path relative to the project dir.
        ref: Human-readable reference into the source (may include an anchor).
        extra: Category-specific payload (hook state, rule text, ...).
    """

    category: str
    entity_id: str
    file: str
    ref: str
    extra: dict[str, object] = field(default_factory=dict)


def _entry_to_dict(entry: IndexEntry) -> dict[str, object]:
    """Flatten an entry to a JSON-serializable dict."""
    return {
        "category": entry.category,
        "entity_id": entry.entity_id,
        "file": entry.file,
        "ref": entry.ref,
        "extra": entry.extra,
    }


@dataclass
class TruthIndex:
    """Queryable index of truth-file entities for Route A retrieval."""

    characters: dict[str, IndexEntry] = field(default_factory=dict)
    hooks: dict[str, IndexEntry] = field(default_factory=dict)
    rules: dict[str, IndexEntry] = field(default_factory=dict)

    @property
    def all_known_names(self) -> set[str]:
        """Union of every entity id across all categories."""
        return set(self.characters) | set(self.hooks) | set(self.rules)

    def to_json(self) -> str:
        """Serialize the index to a JSON string for persistence by the orchestrator."""
        return json.dumps(
            {
                "characters": {k: _entry_to_dict(v) for k, v in self.characters.items()},
                "hooks": {k: _entry_to_dict(v) for k, v in self.hooks.items()},
                "rules": {k: _entry_to_dict(v) for k, v in self.rules.items()},
            },
            ensure_ascii=False,
            indent=2,
        )


def _parse_frontmatter(text: str) -> dict[str, Any]:
    """Parse a YAML frontmatter block delimited by leading ``---`` lines.

    Returns an empty dict when the text has no frontmatter or it is not a
    mapping. ``Any`` values are intentional: YAML yields heterogeneous data
    whose exact shapes are validated per-category by the callers.
    Boundary split single-sourced via truth_format.split_frontmatter
    (spec #85 T6); yaml parsing stays here (core consumer).
    """
    fm_text, _body = split_frontmatter(text)
    if not fm_text:
        return {}
    fm_core = "\n".join(fm_text.split("\n")[1:-2])  # fence lines + trailing "" dropped
    data = yaml.safe_load(fm_core)
    return data if isinstance(data, dict) else {}


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Split a markdown file into (frontmatter_dict, body_text).

    Returns ``({}, text)`` when there is no frontmatter. Mirrors
    :func:`_parse_frontmatter` but also returns the body for body-source
    extraction (spec §3.2b).
    """
    fm_text, body = split_frontmatter(text)  # spec #85 T6: single source
    if not fm_text:
        return {}, text
    fm_core = "\n".join(fm_text.split("\n")[1:-2])  # fence lines + trailing "" dropped
    data = yaml.safe_load(fm_core)
    fm = data if isinstance(data, dict) else {}
    return fm, body


def is_character_card(path: Path) -> bool:
    """Whether *path* is a character card.

    A character card is a ``.md`` file whose stem is not ``relationships``:
    characters/ also holds the relationship map, which can carry a ``name``
    of its own. Every enumeration of character cards filters through this
    predicate, so no reader takes the map for a character. The check looks at
    the path only.
    """
    return path.suffix == ".md" and path.stem != "relationships"


_TRAILING_NOTE_RE = re.compile(r"(?:\s*(?:（[^（）]*）|\([^()]*\)))+\s*$")


def _net_character_name(name: str) -> str:
    """Drop trailing parenthetical notes from a character name.

    A name ending with a parenthetical note addresses the text before the
    note; when the note is the whole name, the original text is kept.
    """
    base = _TRAILING_NOTE_RE.sub("", name)
    return base if base.strip() else name


class CharacterCard(NamedTuple):
    """A character card as its readers need it.

    Attributes:
        name: The name the character is addressed by: the frontmatter
            ``name``, or the file stem when that is missing, null or blank.
            A trailing parenthetical note is dropped; a name that is only a
            note keeps its original text.
        file: The card's path relative to the project directory.
        frontmatter: The card's parsed frontmatter.
        text: The card's whole text, as read from disk. A reader that scans
            the card body takes the text from here instead of reading the
            file again.
    """

    name: str
    file: str
    frontmatter: dict[str, Any]
    text: str


def read_character_card(project_dir: Path, card_path: Path) -> CharacterCard | None:
    """Read the character card at *card_path*.

    Returns ``None`` when the card cannot be read (``OSError``), is not UTF-8,
    or its frontmatter is not valid YAML. Each case logs one warning that
    names the card by its path relative to *project_dir*. Every reader of
    character cards goes through here, so they agree on the name a character
    is addressed by and on which cards are skipped. The addressable name
    drops a trailing parenthetical note; when that would leave nothing, the
    original name is kept.
    """
    try:
        text = card_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        log.warning(
            "character_card_read_error",
            path=str(card_path.relative_to(project_dir)),
            error=str(exc),
        )
        return None
    try:
        frontmatter = _parse_frontmatter(text)
    except yaml.YAMLError as exc:
        log.warning(
            "character_card_frontmatter_parse_error",
            path=str(card_path.relative_to(project_dir)),
            error=str(exc),
        )
        return None
    name = frontmatter.get("name")
    if name is None or (isinstance(name, str) and not name.strip()):
        name = card_path.stem
    return CharacterCard(
        name=_net_character_name(str(name)),
        file=str(card_path.relative_to(project_dir)),
        frontmatter=frontmatter,
        text=text,
    )


def _index_characters(project_dir: Path, idx: TruthIndex) -> None:
    """Index every character card under characters/ (recursive)."""
    chars_dir = project_dir / "characters"
    if not chars_dir.exists():
        return
    for card_path in chars_dir.rglob("*.md"):
        if not is_character_card(card_path):
            continue
        card = read_character_card(project_dir, card_path)
        if card is None:
            continue
        idx.characters[card.name] = IndexEntry(
            category="character",
            entity_id=card.name,
            file=card.file,
            ref=f"characters/{card_path.name}",
        )


def _index_hooks(project_dir: Path, idx: TruthIndex) -> None:
    r"""Index hook records from truth/pending_hooks.md (dual-source).

    Source 1 — the single table-aware parser
    :func:`shenbi.pipeline.truth_readers.read_pending_hooks` (SDD #21 R2):
    reads the production Chinese markdown tables (lifecycle post-state,
    interval, distance). Authoritative for state/last_reinforced/
    plant_chapter/max_distance; fields the tables cannot supply are ``None``.

    Source 2 — YAML frontmatter ``hooks`` list (written by
    the genesis foreshadowing-lifecycle skill): SUPPLEMENTS only — adds hooks the
    tables did not mention and fills ``None`` fields; never overrides a
    table-derived value (audit r1 I2a arbitration rule).
    """
    hooks_file = project_dir / "truth" / "pending_hooks.md"
    if not hooks_file.exists():
        return
    text = hooks_file.read_text(encoding="utf-8")
    fm, body = _split_frontmatter(text)

    from shenbi.pipeline.truth_readers import read_pending_hooks

    for rec in read_pending_hooks(project_dir):
        hook_id = str(rec["id"])
        idx.hooks[hook_id] = IndexEntry(
            category="hook",
            entity_id=hook_id,
            file="truth/pending_hooks.md",
            ref=f"truth/pending_hooks.md#{hook_id}",
            extra={
                "state": rec.get("state"),
                "last_reinforced": rec.get("last_reinforced"),
                "max_distance": rec.get("max_distance"),
                "plant_chapter": rec.get("plant_chapter"),
                "content_keywords": rec.get("content", ""),
                "source": "tables",
            },
        )

    # Source 2: frontmatter `hooks` list — supplement-only.
    raw_hooks = fm.get("hooks")
    if isinstance(raw_hooks, list):
        for hook in raw_hooks:
            if not isinstance(hook, dict):
                continue
            hook_id = str(hook.get("id", ""))
            if not hook_id:
                continue
            fm_fields = {
                "state": hook.get("state"),
                "last_reinforced": hook.get("last_reinforced"),
                "max_distance": hook.get("max_distance"),
                "content_keywords": hook.get("content", ""),
            }
            existing = idx.hooks.get(hook_id)
            if existing is None:
                idx.hooks[hook_id] = IndexEntry(
                    category="hook",
                    entity_id=hook_id,
                    file="truth/pending_hooks.md",
                    ref=f"truth/pending_hooks.md#{hook_id}",
                    extra={
                        **{k: v for k, v in fm_fields.items() if v is not None},
                        "source": "frontmatter",
                    },
                )
                continue
            # Fill only fields the tables could not supply.
            for k, v in fm_fields.items():
                if v is not None and not existing.extra.get(k):
                    existing.extra[k] = v

    # Source 3: body hook-ID mentions — ID presence only (no fields), for
    # hooks mentioned in prose that neither the tables nor the frontmatter
    # list recorded. Feeds the plan-text hook-hit lookup; not a second
    # field parser (structured fields come only from truth_readers).
    for hid_match in _HOOK_ID_RE.finditer(body):
        hook_id = hid_match.group(0)
        if hook_id in idx.hooks:
            continue
        idx.hooks[hook_id] = IndexEntry(
            category="hook",
            entity_id=hook_id,
            file="truth/pending_hooks.md",
            ref=f"truth/pending_hooks.md#{hook_id}",
            extra={"source": "body"},
        )


def _index_rules(project_dir: Path, idx: TruthIndex) -> None:
    """Index world rules declared as ``## <id>: <text>`` headings.

    Supports Chinese ordinals (``## 规则一:``) and numeric IDs (``## R1:``).
    """
    rules_file = project_dir / "world" / "rules.md"
    if not rules_file.exists():
        return
    text = rules_file.read_text(encoding="utf-8")
    for rule_id, content in _parse_rules(text):
        idx.rules[rule_id] = IndexEntry(
            category="rule",
            entity_id=rule_id,
            file="world/rules.md",
            ref=f"world/rules.md#{rule_id}",
            extra={"content": content},
        )


def build_index(project_dir: Path | str) -> TruthIndex:
    """Scan truth files under ``project_dir`` and build the entity index.

    Missing source directories are treated as empty rather than errors, so an
    early-stage project with only a characters/ dir still yields a valid index.

    After building, emits ``truth_index_empty_*`` warnings when a source file
    has content but its index bucket is empty — the silent-success-failure
    signal (spec §3.3).
    """
    project_dir = Path(project_dir)
    idx = TruthIndex()
    _index_characters(project_dir, idx)
    _index_hooks(project_dir, idx)
    _index_rules(project_dir, idx)

    # Silent-success-failure detection (spec §3.3).
    _warn_if_empty(project_dir / "truth" / "pending_hooks.md", idx.hooks, "hooks")
    _warn_if_empty(project_dir / "world" / "rules.md", idx.rules, "rules")

    log.info(
        "truth_index_built",
        characters=len(idx.characters),
        hooks=len(idx.hooks),
        rules=len(idx.rules),
    )
    return idx


def _warn_if_empty(source_file: Path, bucket: dict[str, Any], kind: str) -> None:
    """Log a warning if *source_file* has >100 bytes but *bucket* is empty."""
    if bucket:
        return
    if not source_file.exists():
        return
    try:
        size = source_file.stat().st_size
    except OSError:
        return
    if size > 100:
        log.warning(
            f"truth_index_empty_{kind}",
            file=str(source_file),
            size=size,
            msg=f"{source_file.name} exists with content but index extracted "
            f"zero {kind} — parser format mismatch likely",
        )


def _index_signature(project_dir: Path) -> tuple[tuple[str, int, int], ...]:
    """``(relative path, mtime_ns, size)`` of every file :func:`build_index` reads.

    The inputs are the character cards, ``truth/pending_hooks.md`` and
    ``world/rules.md``; an input that is absent (build_index reads it as
    empty) is left out, so a file appearing or vanishing changes the key.
    """
    chars_dir = project_dir / "characters"
    cards = (
        [card for card in sorted(chars_dir.rglob("*.md")) if is_character_card(card)]
        if chars_dir.is_dir()
        else []
    )
    inputs = [
        *cards,
        project_dir / "truth" / "pending_hooks.md",
        project_dir / "world" / "rules.md",
    ]
    signature: list[tuple[str, int, int]] = []
    for path in inputs:
        try:
            stat = path.stat()
        except OSError:
            continue
        signature.append((path.relative_to(project_dir).as_posix(), stat.st_mtime_ns, stat.st_size))
    return tuple(signature)


_INDEX_CACHE_LOCK = threading.Lock()
#: Single-cell holder dict (avoids ``global``): the last project's
#: ``((project_dir, input signature), TruthIndex)``.
_INDEX_CACHE: dict[str, tuple[tuple[str, tuple[tuple[str, int, int], ...]], TruthIndex]] = {}


def build_index_cached(project_dir: Path | str) -> TruthIndex:
    """:func:`build_index`, rebuilt only when an input file changed.

    The index is keyed on the ``(path, mtime_ns, size)`` of every input
    :func:`build_index` reads, so within one process an unchanged project
    reuses the index instead of re-reading and re-parsing its cards. One
    project is remembered. The returned ``TruthIndex`` is the shared
    instance; its callers only read it.
    """
    root = Path(project_dir)
    key = (str(root), _index_signature(root))
    with _INDEX_CACHE_LOCK:
        cached = _INDEX_CACHE.get("entry")
    if cached is not None and cached[0] == key:
        return cached[1]
    index = build_index(root)
    with _INDEX_CACHE_LOCK:
        _INDEX_CACHE["entry"] = (key, index)
    return index


def query_index(
    index: TruthIndex,
    *,
    characters: list[str] | None = None,
    hooks: list[str] | None = None,
    rules: list[str] | None = None,
) -> list[IndexEntry]:
    """Return entries for the requested ids that exist in the index.

    Unknown ids are silently dropped (empty list if none match). This is the
    P1 direct-involvement path of Route A (weight 1.0): callers pass the ids a
    chapter plan references and receive the backing truth entries.
    """
    results: list[IndexEntry] = []
    for name in characters or []:
        if name in index.characters:
            results.append(index.characters[name])
    for hook_id in hooks or []:
        if hook_id in index.hooks:
            results.append(index.hooks[hook_id])
    for rule_id in rules or []:
        if rule_id in index.rules:
            results.append(index.rules[rule_id])
    return results


def extract_entities_from_plan(index: TruthIndex, plan_text: str) -> dict[str, list[str]]:
    """Match known index names against a chapter plan's text.

    This is the replacement for the broken regex approach: rather than
    matching arbitrary CJK substrings, we check which canonical entity names
    from the index actually appear in the plan. Character and rule names use
    the repo's canonical substring matcher (``shenbi.text.find_terms``); hook
    ids are extracted from prose by pattern (e.g. "H01") then filtered to known
    hooks. Returns matched ids grouped by category.
    """
    char_hits = {hit.term for hit in find_terms(plan_text, index.characters)}
    rule_hits = {hit.term for hit in find_terms(plan_text, index.rules)}
    hook_hits = {hid for hid in _HOOK_ID_RE.findall(plan_text) if hid in index.hooks}
    return {
        "characters": list(char_hits),
        "hooks": list(hook_hits),
        "rules": list(rule_hits),
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``pipeline-truth-index``.

    Commands:
        rebuild --project-dir <dir>   Rebuild index, write truth-index.json
        query --project-dir <dir>     Build index, emit entity summary as JSON
    """
    import argparse

    from shenbi.cli_utils import emit_json
    from shenbi.logging import configure_logging
    from shenbi.safe_write import safe_write
    from shenbi.status import CommandStatus

    configure_logging()
    parser = argparse.ArgumentParser(prog="pipeline-truth-index")
    parser.add_argument("command", choices=["rebuild", "query"])
    parser.add_argument("--project-dir", required=True)
    args = parser.parse_args(argv)

    idx = build_index(args.project_dir)

    if args.command == "rebuild":
        out = Path(args.project_dir) / "truth-index.json"
        safe_write(out, idx.to_json())

    emit_json(
        {
            "status": CommandStatus.OK,
            "command": args.command,
            "characters": len(idx.characters),
            "hooks": len(idx.hooks),
            "rules": len(idx.rules),
        }
    )
    return 0
