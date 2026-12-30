"""Shared review context cache — generates a JSON checklist once per chapter.

Injects the checklist into all review skill prompts so each review doesn't
independently compute the same context (genre config, fatigue words, voice
constraints, hook deliverables, etc.). Reduces review input from ~330K chars
    (11 x 30K) to ~4K chars (1 x generation + 11 x cache read).

Cache invalidation: compares mtime of source files (genre-config.json, chapter
file, truth/ files) against cache mtime. Graceful degradation: if any source
is missing, omit that section (don't crash).

Spec: docs/superpowers/specs/archive/2026-07-07-pipeline-performance-redesign.md Phase 2.3
"""

from __future__ import annotations

# spec #87 T4: precise review-skill roster (26 names = 24 shenbi-review-*
# prefix + escalation/foundation-review, which today's substring match
# already reaches via dispatch_escalation — keeping them preserves the
# injection; a bare-substring scan predicate is FORBIDDEN, "preview"
# contains "review").
REVIEW_SKILLS: frozenset[str] = frozenset(
    {
        "shenbi-escalation-review",
        "shenbi-foundation-review",
        "shenbi-review-anti-ai",
        "shenbi-review-arc-payoff",
        "shenbi-review-character",
        "shenbi-review-continuity",
        "shenbi-review-dialogue",
        "shenbi-review-era",
        "shenbi-review-fanfic",
        "shenbi-review-foreshadowing",
        "shenbi-review-group-character",
        "shenbi-review-group-craft",
        "shenbi-review-group-factual",
        "shenbi-review-group-plan",
        "shenbi-review-highpoint",
        "shenbi-review-long-span",
        "shenbi-review-memo-compliance",
        "shenbi-review-motivation",
        "shenbi-review-pacing",
        "shenbi-review-pov",
        "shenbi-review-reader-pull",
        "shenbi-review-resonance",
        "shenbi-review-sensitivity",
        "shenbi-review-spinoff",
        "shenbi-review-texture",
        "shenbi-review-world-rules",
    }
)


def is_review_skill(skill: str) -> bool:
    """Precise membership test (spec #87 T4) — replaces ``"review" in skill.lower()``."""
    return skill in REVIEW_SKILLS


import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from shenbi.logging import get_logger
from shenbi.pipeline.truth_index import (
    CharacterCard,
    is_character_card,
    read_character_card,
)
from shenbi.safe_write import safe_write
from shenbi.truth_format import split_frontmatter  # spec #85 T6

log = get_logger(__name__)

# Ending diversity classification patterns (§2.1; spec #67: localized here —
# sole surviving consumer after the curated-layer removal).
ENDING_PATTERNS: dict[str, str] = {
    "cliffhanger": r"(突然|猛然|就在此时|一声|眼前一|[？?]$)",
    "hook": r"(但|然而|却|不过|还[有存]|等待|尚未|不知)",
    "resolution": r"(终于|最后|就这样|[。！]$)",
    "reflection": r"(回想|想起|原来|或许|也许|大概)",
    "transition": r"(第二天|次日|翌日|接下来|之后|随后)",
}


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ReviewChecklist:
    """Shared review context for a single chapter.

    All fields are serializable to JSON so the checklist can be cached to
    ``context/review-checklist-{chapter}.json`` and injected into prompts.
    """

    chapter: int
    transition_budget: int = 0
    transition_count: int = 0
    word_count: int = 0
    ai_marker_hits: dict[str, int] = field(default_factory=dict)
    paragraph_cv: float | None = None
    #: Cache format/behaviour version. v3 (spec #127): cache stores the chapter
    #: word_count and recomputes transition_budget on load. v4 (ticket 05):
    #: count_transition_words switched to the explicit multi-character
    #: dictionary — counting-caliber changes (word_count_md_text /
    #: strip_narrative_body chain / count_transition_words /
    #: segment_paragraphs) require a version bump.
    version: int = 4
    ai_blacklist: list[str] = field(default_factory=list)
    fatigue_warnings: dict[str, Any] = field(default_factory=dict)
    voice_constraints: dict[str, Any] = field(default_factory=dict)
    pov_mode: str = ""
    hook_deliverables: list[dict[str, Any]] = field(default_factory=list)
    ending_constraints: list[str] = field(default_factory=list)
    world_rules_brief: str = ""
    sensitivity_flags: list[str] = field(default_factory=list)


#: Keys of the cached JSON (``context/review-checklist-<N>.json``), in file
#: order. ``transition_budget`` is left out on purpose: it is recomputed from
#: ``word_count`` on every load (spec #127).
_CACHE_KEYS: tuple[str, ...] = (
    "chapter",
    "version",
    "word_count",
    "transition_count",
    "ai_marker_hits",
    "paragraph_cv",
    "ai_blacklist",
    "fatigue_warnings",
    "voice_constraints",
    "pov_mode",
    "hook_deliverables",
    "ending_constraints",
    "world_rules_brief",
    "sensitivity_flags",
)

#: Keys of the JSON block injected into review prompts, in block order. It
#: carries ``transition_budget`` but not the ``word_count`` it is derived from.
_PROMPT_KEYS: tuple[str, ...] = (
    "chapter",
    "version",
    "transition_budget",
    "transition_count",
    "ai_marker_hits",
    "ai_blacklist",
    "paragraph_cv",
    "fatigue_warnings",
    "voice_constraints",
    "pov_mode",
    "hook_deliverables",
    "ending_constraints",
    "world_rules_brief",
    "sensitivity_flags",
)


def _checklist_fields(checklist: ReviewChecklist, keys: tuple[str, ...]) -> dict[str, Any]:
    """Serialize *checklist* through :func:`dataclasses.asdict`, keeping *keys* in order.

    The one serialization behind both the cache file and the prompt block.
    Each key tuple carries its output's key set and key order.
    """
    data = asdict(checklist)
    return {key: data[key] for key in keys}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_review_checklist(
    project_dir: Path | str,
    chapter: int,
    chapter_content: str | None = None,
) -> ReviewChecklist:
    """Generate (or load cached) a review checklist for the given chapter.

    Uses mtime-based cache invalidation: compares the newest mtime of source
    files (genre-config.json, chapter file, truth/ files) against the cache
    file's mtime. If the cache is stale or missing, regenerates the checklist.

    Args:
        project_dir: Project root directory.
        chapter: Chapter number (1-indexed).
        chapter_content: Optional pre-read chapter bytes (C28 R1 shared audit
            context) — skips the file reads on the cold path.

    Returns:
        A ``ReviewChecklist`` for the chapter.
    """
    project_dir = Path(project_dir)
    cache_dir = project_dir / "context"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"review-checklist-{chapter}.json"

    # Check if cache is fresh.
    if cache_path.exists():
        try:
            source_mtime = _get_max_source_mtime(project_dir, chapter)
            cache_mtime = cache_path.stat().st_mtime
            if source_mtime <= cache_mtime:
                # Cache is fresh — load and return. Format-version gate
                # (spec #33 T3): old caches without the precompute fields
                # must regenerate, not load dataclass-default zeros.
                data = json.loads(cache_path.read_text(encoding="utf-8"))
                if data.get("version") == ReviewChecklist(chapter=chapter).version:
                    if "word_count" in data:
                        from shenbi.gates.g4.chapter_drafting import (
                            transition_review_budget,
                        )

                        data["transition_budget"] = transition_review_budget(data["word_count"])
                        return ReviewChecklist(**data)
                    log.info(
                        "review_checklist_cache_word_count_missing",
                        chapter=chapter,
                    )
                else:
                    log.info(
                        "review_checklist_cache_version_stale",
                        chapter=chapter,
                        cached_version=data.get("version"),
                    )
            else:
                log.info(
                    "review_checklist_cache_stale",
                    chapter=chapter,
                    source_mtime=source_mtime,
                    cache_mtime=cache_mtime,
                )
        except Exception as exc:
            log.warning("review_checklist_cache_read_error", chapter=chapter, error=str(exc))

    # Generate fresh checklist.
    log.info("review_checklist_generating", chapter=chapter)
    checklist = _build_checklist(project_dir, chapter, chapter_content=chapter_content)

    # Cache to disk.
    data = _checklist_fields(checklist, _CACHE_KEYS)
    safe_write(cache_path, json.dumps(data, ensure_ascii=False, indent=2))
    log.info("review_checklist_cached", chapter=chapter, path=str(cache_path))
    return checklist


def generate_bundle_checklist(
    project_dir: Path | str,
    chapters: list[int],
    *,
    chapter_contents: dict[int, str | None] | None = None,
) -> list[ReviewChecklist]:
    """Generate the per-chapter checklists for a whole audit bundle (spec #109 T2).

    Each chapter reuses the single-chapter mtime-cached path, so a bundle
    costs at most two cold builds and the ch45-form "数据未注入" starvation
    (missing precompute for a section) stops being possible on either side.
    ``chapter_contents`` carries pre-read chapter bytes per chapter (C28 R1
    shared raw-bytes table).
    """
    contents = chapter_contents or {}
    return [
        generate_review_checklist(project_dir, n, chapter_content=contents.get(n)) for n in chapters
    ]


def inject_checklist_into_prompt(
    prompt: str, checklists: ReviewChecklist | list[ReviewChecklist]
) -> str:
    """Inject JSON checklist block(s) into a review skill prompt.

    The checklist is inserted as a ``审查参考数据`` block after the task
    description but before the input files section. If the prompt doesn't have
    an ``## Input Files`` marker, the checklist is appended at the end.
    A list injects one block per chapter in list order (spec #109 T2).

    Args:
        prompt: The original review skill user prompt.
        checklists: One ``ReviewChecklist`` or a list (bundle form).

    Returns:
        The prompt with the checklist JSON block(s) injected.
    """
    items = [checklists] if isinstance(checklists, ReviewChecklist) else list(checklists)

    def _block(checklist: ReviewChecklist) -> str:
        checklist_json = json.dumps(_checklist_fields(checklist, _PROMPT_KEYS), ensure_ascii=False)
        return f"\n## 审查参考数据\n```json\n{checklist_json}\n```\n"

    checklist_block = "".join(_block(c) for c in items)

    # Insert before "## Input Files" if that marker exists.
    input_pos = prompt.find("## Input Files")
    if input_pos >= 0:
        return prompt[:input_pos] + checklist_block + "\n" + prompt[input_pos:]

    # Fallback: append at end.
    return prompt + checklist_block


# ---------------------------------------------------------------------------
# Checklist builder
# ---------------------------------------------------------------------------


def _build_checklist(
    project_dir: Path, chapter: int, chapter_content: str | None = None
) -> ReviewChecklist:
    """Build a fresh ``ReviewChecklist`` from project source files.

    Each extractor handles missing files gracefully — no crashes.
    ``chapter_content`` (C28 R1) lets callers hand in the chapter bytes from
    the shared audit context so the cold path does not re-read the file.
    """
    genre_config = _load_genre_config(project_dir)
    precompute = _deterministic_precompute(
        project_dir, chapter, genre_config, chapter_content=chapter_content
    )

    return ReviewChecklist(
        chapter=chapter,
        transition_budget=precompute["transition_budget"],
        transition_count=precompute["transition_count"],
        word_count=precompute["word_count"],
        ai_marker_hits=precompute["ai_marker_hits"],
        paragraph_cv=precompute["paragraph_cv"],
        ai_blacklist=_extract_ai_blacklist(genre_config),
        fatigue_warnings=_extract_fatigue_warnings(genre_config),
        voice_constraints=_extract_voice_constraints(
            project_dir, chapter, chapter_content=chapter_content
        ),
        pov_mode=genre_config.get("povMode", ""),
        hook_deliverables=_extract_hook_deliverables(project_dir, chapter),
        ending_constraints=_get_recent_ending_types(project_dir, chapter),
        world_rules_brief=_summarize_world_rules(project_dir),
        sensitivity_flags=genre_config.get("sensitivityFlags", []),
    )


# ---------------------------------------------------------------------------
# Source mtime computation (cache invalidation)
# ---------------------------------------------------------------------------


def _get_max_source_mtime(project_dir: Path, chapter: int) -> float:
    """Return the newest mtime among all source files that affect the checklist.

    Returns 0.0 if no source files exist (will always regenerate).
    """
    mtimes: list[float] = []

    # genre-config.json
    gc_path = project_dir / "genre-config.json"
    if gc_path.exists():
        mtimes.append(gc_path.stat().st_mtime)

    # Chapter file
    ch_path = project_dir / "chapters" / f"chapter-{chapter}.md"
    if ch_path.exists():
        mtimes.append(ch_path.stat().st_mtime)

    # truth/ directory files
    truth_dir = project_dir / "truth"
    if truth_dir.is_dir():
        for f in truth_dir.iterdir():
            if f.is_file():
                try:
                    mtimes.append(f.stat().st_mtime)
                except OSError:
                    # File may have been deleted between is_file() and stat();
                    # skip it gracefully.
                    pass

    return max(mtimes) if mtimes else 0.0


# ---------------------------------------------------------------------------
# Genre config loader
# ---------------------------------------------------------------------------


def _deterministic_precompute(
    project_dir: Path,
    chapter: int,
    genre_config: dict[str, Any],
    chapter_content: str | None = None,
) -> dict[str, Any]:
    """Spec #33 T3: deterministic anti-ai checks, precomputed pre-dispatch.

    Merged into this checklist block (no second injected block). Denominator
    is ``word_count_md`` (same as G4, gates/shared) — NOT the legacy
    all-characters estimate.

    Counting-caliber changes (word_count_md_text / strip_narrative_body call
    chain / count_transition_words / segment_paragraphs) require bumping
    ``ReviewChecklist.version`` (spec #127).
    """
    from shenbi.gates.g4.chapter_drafting import transition_review_budget
    from shenbi.gates.shared import (
        count_transition_words,
        strip_narrative_body,
        word_count_md_text,
    )
    from shenbi.skill_utils.style_learning.compute_stats import segment_paragraphs

    ch_path = project_dir / "chapters" / f"chapter-{chapter}.md"
    if chapter_content is not None:
        content = chapter_content
        wc = word_count_md_text(content) if content else 0
    else:
        try:
            content = ch_path.read_text(encoding="utf-8") if ch_path.exists() else ""
            wc = word_count_md_text(content) if content else 0
        except OSError as exc:
            log.warning("review_precompute_read_failed", chapter=chapter, error=str(exc))
            content, wc = "", 0
    # Chapter-body 口径 for every prose-derived counter (fixcheck ch2: the
    # drafting spec mandates PRE_WRITE_CHECK lists the banned words
    # themselves — counting markers/transitions on raw content made every
    # spec-compliant chapter self-report 4 BLOCKING hits that existed only
    # in the META block). word_count_md_text already strips internally;
    # wc stays on its own helper for the G4-aligned denominator.
    body = strip_narrative_body(content) if content else ""
    # spec #127: 预算=评审侧首个失败计数，与门侧首个失败计数同源
    # （transition_review_budget / transition_first_fail_count 同模块；整千
    # wc 处预算小 1=#119 保守向）。max(wc,1) 护栏在单源函数内——wc=0
    # 退化态不产「零转折也 ERROR」假阳。
    transition_budget = transition_review_budget(wc)
    transition_count = count_transition_words(body) if body else 0
    blacklist = _extract_ai_blacklist(genre_config)
    # Per-word counts: the per-chapter rule is ≤1 occurrence per word, so a
    # single aggregate total cannot drive the judgment (spec #33 T3 audit C3).
    ai_marker_hits = (
        {word: body.count(word) for word in blacklist if body.count(word)} if body else {}
    )
    paragraphs = segment_paragraphs(body) if body else []
    lengths = [para["chars"] for para in paragraphs if para.get("chars")]
    if len(lengths) >= 2:
        mean = sum(lengths) / len(lengths)
        var = sum((x - mean) ** 2 for x in lengths) / len(lengths)
        paragraph_cv = round((var**0.5) / mean, 4) if mean else None
    else:
        paragraph_cv = None
    return {
        "transition_budget": transition_budget,
        "transition_count": transition_count,
        "word_count": wc,
        "ai_marker_hits": ai_marker_hits,
        "paragraph_cv": paragraph_cv,
    }


def _load_genre_config(project_dir: Path) -> dict[str, Any]:
    """Load genre-config.json, or return empty dict if missing."""
    gc_path = project_dir / "genre-config.json"
    if not gc_path.exists():
        log.info("genre_config_missing", path=str(gc_path))
        return {}
    try:
        result: Any = json.loads(gc_path.read_text(encoding="utf-8"))
        return result  # type: ignore[no-any-return]
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("genre_config_parse_error", path=str(gc_path), error=str(exc))
        return {}


# ---------------------------------------------------------------------------
# Helper extractors
# ---------------------------------------------------------------------------


def _extract_ai_blacklist(genre_config: dict[str, Any]) -> list[str]:
    """Extract flattened AI fatigue word blacklist from genre config.

    Collects all words from ``fatigue_words.forbidden`` and ``fatigue_words.caution``.
    Returns empty list when genre config is missing or has no fatigue words.
    """
    fw = genre_config.get("fatigue_words", {})
    if not isinstance(fw, dict):
        return []
    blacklist: list[str] = []
    blacklist.extend(fw.get("forbidden", []))
    blacklist.extend(fw.get("caution", []))
    return list(dict.fromkeys(blacklist))  # deduplicate, preserve order


def _extract_fatigue_warnings(genre_config: dict[str, Any]) -> dict[str, Any]:
    """Extract the full fatigue words structure from genre config.

    Returns the complete ``fatigue_words`` dict (with forbidden, caution, replacements)
    so reviewers can use the replacement suggestions. Returns empty dict
    when missing.
    """
    fw = genre_config.get("fatigue_words", {})
    return fw if isinstance(fw, dict) else {}


def _voice_profile_text(card: CharacterCard) -> str | None:
    """Render a card's ``voice_profile`` as the text of one voice constraint.

    The shape is the one ``shenbi-character-design`` prescribes: a mapping
    with ``speech_patterns``, ``catchphrases`` and ``avoid_patterns``. Each
    item that is present and not empty becomes one line, in that order: the
    item name, a colon, a space, and the item's entries joined by a full-width
    semicolon. A ``voice_profile`` that is one string is used as it is.

    Returns ``None`` when the card has no ``voice_profile``, and when the
    ``voice_profile`` is blank as a whole: an empty or blank string, or a
    mapping whose items are all missing or blank. A ``voice_profile`` that is
    neither a mapping nor a string is skipped with a warning that names the
    card, and ``None`` is returned.
    """
    frontmatter = card.frontmatter
    if "voice_profile" not in frontmatter:
        return None
    profile = frontmatter["voice_profile"]
    if isinstance(profile, str):
        return profile if profile.strip() else None
    if not isinstance(profile, dict):
        log.warning(
            "voice_profile_shape_error",
            path=card.file,
            profile_type=type(profile).__name__,
        )
        return None
    lines: list[str] = []
    for item in ("speech_patterns", "catchphrases", "avoid_patterns"):
        entries = profile.get(item)
        if isinstance(entries, str):
            entries = [entries]
        if not isinstance(entries, list):
            continue
        kept = [entry for entry in entries if isinstance(entry, str) and entry.strip()]
        if kept:
            lines.append(f"{item}: {'；'.join(kept)}")
    return "\n".join(lines) or None


def _extract_voice_constraints(
    project_dir: Path, chapter: int, chapter_content: str | None = None
) -> dict[str, str]:
    """Collect the voice profile of every character that appears in the chapter.

    Deterministic name-matching -- simpler and more reliable than embedding
    search. Cards are read through
    :func:`shenbi.pipeline.truth_index.read_character_card`, so a character is
    addressed by the same name as in the character index and a card that
    cannot be read or has unparseable frontmatter is skipped with a warning.
    The relationship map (``characters/relationships.md``) is not a card. A
    card without a usable ``voice_profile`` contributes nothing.
    """
    chapter_path = project_dir / "chapters" / f"chapter-{chapter}.md"
    if chapter_content is None:
        if not chapter_path.exists():
            return {}
        chapter_text = chapter_path.read_text(encoding="utf-8")
    else:
        chapter_text = chapter_content
    characters_dir = project_dir / "characters"
    if not characters_dir.exists():
        return {}

    voice_map: dict[str, str] = {}
    for card_path in characters_dir.glob("**/*.md"):
        if not is_character_card(card_path):
            continue
        card = read_character_card(project_dir, card_path)
        if card is None or card.name not in chapter_text:
            continue
        text = _voice_profile_text(card)
        if text is not None:
            voice_map[card.name] = text

    return voice_map


def _extract_hook_deliverables(
    project_dir: Path,
    chapter: int,
) -> list[dict[str, Any]]:
    """Extract active hook deliverables from ``truth/pending_hooks.md``.

    Returns hooks that are in PLANTED state and may need advancement this
    chapter. Gracefully returns empty list when no hooks file exists.
    """
    hooks_file = project_dir / "truth" / "pending_hooks.md"
    if not hooks_file.exists():
        return []

    try:
        text = hooks_file.read_text(encoding="utf-8")
    except OSError:
        return []

    hooks: list[dict[str, Any]] = []
    fm_text, _body = split_frontmatter(text)  # spec #85 T6: single source
    if fm_text:
        fm_core = "\n".join(fm_text.split("\n")[1:-2])  # fence lines + trailing "" dropped
        try:
            fm: Any = yaml.safe_load(fm_core) or {}
            raw_hooks: Any = fm.get("hooks", [])
            if isinstance(raw_hooks, list):
                hooks = raw_hooks
        except Exception:
            log.warning("hook_deliverables_yaml_parse_error", path=str(hooks_file))
            return []

    # Filter to active hooks that need attention.
    active: list[dict[str, Any]] = []
    for h in hooks:
        state = h.get("state", "")
        last_reinforced = h.get("last_reinforced", h.get("plant_chapter", 0))
        silence = chapter - last_reinforced if last_reinforced else 999

        # Include PLANTED hooks that are approaching silence threshold, or
        # hooks that are explicitly marked for advancement.
        if state in ("PLANTED", "ACTIVE", "PENDING"):
            max_dist = h.get("max_distance", 20)
            urgency = "normal"
            if max_dist > 0 and silence > max_dist * 0.7:
                urgency = "URGENT"
            elif silence > 3:
                urgency = "attention"

            active.append(
                {
                    "id": h.get("id", "?"),
                    "content": h.get("content", h.get("description", "")),
                    "state": state,
                    "silence": silence,
                    "urgency": urgency,
                }
            )

    return active


def _get_recent_ending_types(project_dir: Path, chapter: int) -> list[str]:
    """Get ending types from the last 10 chapters' final paragraphs.

    Classifies endings using regex patterns (ENDING_PATTERNS, defined above).
    Returns list of ending type strings (e.g., ['cliffhanger', 'hook',
    'resolution']). Gracefully handles missing chapters.

    Spec #105 T4c: the window is 10 chapters (group-craft SKILL:166 promises
    “近 10 章收尾型历史” for the 连续>=3 章同型收尾 rule; a 3-chapter window
    could never support it — the doc lied to the model).
    """
    # Ending classification patterns (ENDING_PATTERNS, defined above).

    if chapter < 11:
        return []  # Not enough chapters for diversity check (need 10 prior chapters).

    ending_types: list[str] = []
    for offset in range(10, 0, -1):
        ch = chapter - offset
        ch_path = project_dir / "chapters" / f"chapter-{ch}.md"
        if not ch_path.exists():
            ending_types.append("missing")
            continue

        try:
            text = ch_path.read_text(encoding="utf-8")
        except OSError:
            ending_types.append("missing")
            continue

        # Get last non-empty paragraph.
        paragraphs = [
            p.strip()
            for p in text.split("\n\n")
            if p.strip() and not p.strip().startswith("<!--") and not p.strip().startswith("## ")
        ]
        last_p = paragraphs[-1] if paragraphs else ""

        etype = "other"
        for name, pattern in ENDING_PATTERNS.items():
            if re.search(pattern, last_p):
                etype = name
                break
        ending_types.append(etype)

    return ending_types


def _summarize_world_rules(project_dir: Path) -> str:
    """Return condensed world rules for review context."""
    rules_path = project_dir / "world" / "rules.md"
    if not rules_path.exists():
        return ""

    try:
        text = rules_path.read_text(encoding="utf-8")
    except OSError:
        return ""

    # Keep rules brief — reviews need constraints, not full lore
    return text[:2000] if len(text) > 2000 else text


__all__ = [
    "ENDING_PATTERNS",
    "ReviewChecklist",
    "generate_bundle_checklist",
    "generate_review_checklist",
    "inject_checklist_into_prompt",
]
