"""Volume-map domain shared symbols (Cluster 1 cyclic-import refactor leaf module).

Leaf module: depends only on stdlib (re/pathlib/json/dataclasses) plus safe_write
and the base logger, imports
no pipeline cycle member (triggers/context_assemble/plan_skeleton/dispatch_helper).
The original 4-node cycle (triggers -> dispatch_helper -> plan_skeleton ->
context_assemble -> triggers) had its back-edge (context_assemble -> triggers)
broken by sinking the shared volume-map symbols here.

Migrated from: triggers.py (read_volume_boundaries/VOLUME_MAP_PATH/_END_RE/
_RANGE_RE) + context_assemble.py (_BRIDGE_ACTIVATION_WINDOW/
_resolve_volume_at_runtime). Behavior unchanged (spec §3.2).

Spec #93 T5 extends this leaf with the resonance_trend.md column contract
(TREND_COLUMNS) — still stdlib-only, no cycle member.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "TREND_COLUMNS",
    "TREND_CONFIDENCE_IDX",
    "TREND_OVERALL_IDX",
    "VOLUME_MAP_PATH",
    "VOL_NUMERAL",
    "VOL_SPAN_HEADING_RE",
    "_BRIDGE_ACTIVATION_WINDOW",
    "_END_RE",
    "_RANGE_RE",
    "BridgeRow",
    "VolumeSpan",
    "_read_cn_volume_boundaries",
    "_resolve_volume_at_runtime",
    "bridges_for_chapter",
    "load_volume_context",
    "parse_volume_spans",
    "read_bridges",
    "read_chapter_node",
    "read_total_chapters",
    "read_volume_boundaries",
    "update_total_chapters",
]

#: Bridge activation window: chapters before activation to start surfacing bridges.
_BRIDGE_ACTIVATION_WINDOW = 3

#: Path to the volume map (relative to project_dir).
VOLUME_MAP_PATH = "outline/volume_map.md"

# "Chapter N-M" / "Chapters N-M" / "N-M" patterns in volume sections.
_END_RE = re.compile(
    r"(?:chapter\s*)?(?:end|chapter_end|end_chapter)\s*[:\uff1a]\s*(\d+)",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(
    r"(?:chapters?|ch)\s*(\d+)\s*[-\u2013\u2014~\u301c]\s*(\d+)",
    re.IGNORECASE,
)

# Chinese volume format (production): volume header `## 第N卷：{卷名}` with the
# volume-level range line `**章节范围**: 第A章 - 第M章（共K章）`. KR-level lines
# are list-dash-prefixed (`- **章节范围**`) and excluded by the line-start anchor;
# the `| 段 | 章节范围 |` tension-table column never matches the bolded pattern.
#: Volume numeral charset — THE single source (spec #85 T7): 千/百 included,
#: arabic digits included. All volume-face regexes derive from this class.
VOL_NUMERAL = "0-9一二三四五六七八九十百千"

#: Machine-readable paren span heading, colon-optional (spec #85 §2.2 三形态):
#: ``## 第一卷：名（第 1-23 章）`` / ``## 第一卷 名（第 1-23 章）`` / arabic forms.
VOL_SPAN_HEADING_RE = re.compile(
    rf"^##\s*(第[{VOL_NUMERAL}]+卷)[^\n（(]*[（(]第\s*(\d+)\s*[-\u2013\u2014~\u301c\uff5e]\s*第?\s*(\d+)\s*章[）)]",  # audit-T7 C2: \uff5e 同形异码超集（FF5E=IME 常态，301C=迁入形）
    re.MULTILINE,
)


@dataclass(frozen=True)
class VolumeSpan:
    token: str  # 第N卷 heading token, as written
    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1


def parse_volume_spans(text: str) -> list[VolumeSpan]:
    """Ordered volume spans from ``(第 a-b 章)`` headings ([] when none)."""
    return [
        VolumeSpan(m.group(1), int(m.group(2)), int(m.group(3)))
        for m in VOL_SPAN_HEADING_RE.finditer(text)
    ]


_CN_VOL_HEAD_RE = re.compile(
    rf"^##\s*第[{VOL_NUMERAL}]+卷\s*[：:]",
    re.MULTILINE,
)
_CN_VOL_RANGE_LINE_RE = re.compile(
    r"^\*\*章节范围\*\*.*?第\s*(\d+)\s*章\s*[-\u2013\u2014~\u301c]\s*第\s*(\d+)\s*章",
    re.MULTILINE,
)

# C 批: the machine-readable heading span (``## 第一卷：名（第 1-23 章）``) —
# the 卷界锚规则's canonical shape; accepted as a boundary source when a
# volume section carries no 章节范围 line.
#: Colon-required span face for the range-line-priority path (the span is
#: only consulted when the volume section carries no 章节范围 line). Charset
#: derives from VOL_NUMERAL; adding 千 = registered loosening (char-T7).
_CN_VOL_HEAD_SPAN_RE = re.compile(
    rf"^##\s*第[{VOL_NUMERAL}]+卷\s*[：:][^\n（(]*[（(]第\s*(\d+)\s*[-\u2013\u2014~\u301c]\s*第?\s*(\d+)\s*章[）)]",
    re.MULTILINE,
)


def _read_cn_volume_boundaries(text: str) -> set[int]:
    """Volume-scoped Chinese parse: per ``## 第N卷:`` section, the heading's
    machine-readable paren span (C 批 canonical) or the first line-start
    ``**章节范围**`` range line counts (its end chapter M).

    Volume header requires the colon; sections are cut at the next ``##``-level
    header so trailing summary sections cannot donate a stray range line to
    the last volume.
    """
    boundaries: set[int] = set()
    for m in _CN_VOL_HEAD_RE.finditer(text):
        section = text[m.end() :]
        nxt = re.search(r"^##\s", section, re.MULTILINE)
        if nxt:
            section = section[: nxt.start()]
        rm = _CN_VOL_RANGE_LINE_RE.search(section)
        if rm:
            boundaries.add(int(rm.group(2)))
            continue
        line_end = text.find("\n", m.start())
        heading_line = text[m.start() :] if line_end == -1 else text[m.start() : line_end]
        hm = _CN_VOL_HEAD_SPAN_RE.match(heading_line)
        if hm:
            boundaries.add(int(hm.group(2)))
    return boundaries


def read_volume_boundaries(project_dir: Path | str) -> set[int]:
    """Parse ``outline/volume_map.md`` and return last-chapter numbers per volume.

    Supports two markdown formats:

    1. Section with ``Chapter End: N`` (or ``End: N``).
    2. ``Chapters N-M`` range notation.
    3. Chinese volume-scoped fallback (``## 第N卷:`` + volume-level
       ``**章节范围**: 第N章 - 第M章``) when the English formats yield nothing.

    Returns an empty set if the file does not exist or cannot be parsed.
    """
    if not project_dir:
        raise ValueError("read_volume_boundaries: project_dir is required")
    project_dir = Path(project_dir)
    vm_file = project_dir / VOLUME_MAP_PATH
    if not vm_file.exists():
        return set()

    text = vm_file.read_text(encoding="utf-8")
    boundaries: set[int] = set()

    # Try "Chapter End: N" patterns first.
    for m in _END_RE.finditer(text):
        boundaries.add(int(m.group(1)))

    # Fall back to "Chapters N-M" ranges.
    if not boundaries:
        for m in _RANGE_RE.finditer(text):
            boundaries.add(int(m.group(2)))

    # Chinese volume-scoped fallback (production format, spec #6 R1).
    if not boundaries:
        boundaries = _read_cn_volume_boundaries(text)

    return boundaries


def read_total_chapters(project_dir: Path) -> int:
    """Read novel.json.total_chapters (0 when absent/malformed/not yet set)."""
    novel_path = project_dir / "novel.json"
    if not novel_path.exists():
        return 0
    try:
        data = json.loads(novel_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError):
        return 0
    total = data.get("total_chapters", 0)
    return int(total) if isinstance(total, (int, float)) else 0


def update_total_chapters(project_dir: Path) -> int:
    """Recompute novel.json.total_chapters := max(read_volume_boundaries()).

    Single write-point semantics for the genesis step-6 hook, mid-book heal,
    and volume-boundary resume (spec #6 R2). Returns the new total, or 0 when
    no boundaries parse or novel.json is absent/malformed.
    """
    boundaries = read_volume_boundaries(project_dir)
    if not boundaries:
        return 0
    new_total = max(boundaries)
    novel_path = project_dir / "novel.json"
    if not novel_path.exists():
        return 0
    try:
        data = json.loads(novel_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, ValueError):
        return 0
    if data.get("total_chapters") != new_total:
        data["total_chapters"] = new_total
        from shenbi.logging import get_logger
        from shenbi.safe_write import safe_write

        get_logger(__name__).info("total_chapters_updated", total_chapters=new_total)
        safe_write(novel_path, json.dumps(data, ensure_ascii=False, indent=2))
    return new_total


def reconcile_chapter_counts(project_dir: Path) -> list[str]:
    """Cross-check the chapter-count derivations before the chapter loop.

    Fixcheck P1 (2026-09-29): ceil(200000/2000)=100 (genre-config math)
    silently coexisted with novel.json / volume_map / book_spine /
    rhythm_principles all saying 50. G0.3 emits its expected-chapters as
    PASS metadata only and nothing in the pipeline invokes it; steps 7/13
    write their own frontmatter counts after novel.json is fixed at step
    6, with no comparison point anywhere. novel.json is the read authority
    for book closure, so disagreement there is the fatal class (a stale
    low value fires premature book closure).

    Sources compared against novel.json.total_chapters: the frontmatter
    ``total_chapters`` of outline/volume_map.md, outline/rhythm_principles.md,
    truth/book_spine.md, and the G0.3 arithmetic
    ceil(target_word_count / genre-config chapter_word.default). Missing
    files are tolerated (call contexts before genesis completion).
    """
    try:
        data = json.loads((project_dir / "novel.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    total = data.get("total_chapters")
    if not isinstance(total, int) or total <= 0:
        return []
    issues: list[str] = []

    for rel in ("outline/volume_map.md", "outline/rhythm_principles.md", "truth/book_spine.md"):
        try:
            m = re.search(
                r"^total_chapters:\s*(\d+)\s*$",
                (project_dir / rel).read_text(encoding="utf-8"),
                re.MULTILINE,
            )
        except OSError:
            continue
        if m and int(m.group(1)) != total:
            issues.append(f"{rel}: total_chapters={m.group(1)} != novel.json={total}")
        elif not m:
            # Probe2: a shipped-but-headerless file silently removed the
            # party from the reconciliation (the gate degraded to three-way
            # with no signal). Surface the blind spot itself.
            issues.append(
                f"{rel}: frontmatter total_chapters line missing — this party "
                "is unverifiable (reconciliation blind spot)"
            )

    target = data.get("target_word_count")
    if isinstance(target, int) and target > 0:
        try:
            gc = json.loads((project_dir / "genre-config.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            gc = {}
        default = gc.get("chapter_word", {}).get("default") if isinstance(gc, dict) else None
        if isinstance(default, int) and default > 0:
            expected = -(-target // default)
            if expected != total:
                issues.append(
                    f"genre-config 章数数学: ceil({target}/{default})={expected}"
                    f" != novel.json={total} (chapter_word.default 与规划章数互斥，"
                    "G2/G4 字数地板将读同一 default)"
                )
    return issues


def _resolve_volume_at_runtime(project_dir: Path, chapter: int) -> tuple[str, int, int] | None:
    """Resolve (volume_name, ch_start, ch_end) for a chapter at runtime.

    Parses volume_map.md via read_volume_boundaries() which
    returns a set of last-chapter numbers per volume. We build the
    (start, end) ranges from that set. The volume name is the real
    ``## 第N卷:`` header when present (spec #6 R6), falling back to
    ``Volume {i}``.
    """
    boundary_chapters = read_volume_boundaries(project_dir)
    if not boundary_chapters:
        return None

    vm_text = (project_dir / VOLUME_MAP_PATH).read_text(encoding="utf-8")
    boundaries_sorted = sorted(boundary_chapters)
    prev_end = 0
    for i, end in enumerate(boundaries_sorted, 1):
        ch_start = prev_end + 1
        if ch_start <= chapter <= end:
            name = _volume_display_name(vm_text, i) or f"Volume {i}"
            return (name, ch_start, end)
        prev_end = end
    return None


# ---------------------------------------------------------------------------
# Chapter-node / bridge / volume-name extraction (spec #6 R6).
# ---------------------------------------------------------------------------

_CN_NODE_ROW_RE_TMPL = r"^[ \t]*\|\s*第\s*{ch}\s*章\s*\|([^|]+)\|([^|]+)\|"
# The English head is kept for section splitting only: legacy 4-column
# `| V1-B1 | content | Ch N |` rows do NOT match _BRIDGE_ROW_RE (6-column,
# numeric first cell) — English row support is deferred to specs #16/#25.
_BRIDGE_HEADS = ("### 跨卷桥接", "## Cross-Volume Bridges")
_BRIDGE_ROW_RE = re.compile(
    r"^[ \t]*\|\s*\d+\s*\|([^|]+)\|([^|]+)\|([^|]+)\|([^|]+)\|([^|]*)\|",
    re.MULTILINE,  # sections start with "\n\n| # |..." — ^ must anchor per line
)
_THIS_BOOK_VOL_RE = re.compile(r"^第\d+卷$")
# Compact ranges `第26-28章` (no second 第) and full form `第A章 - 第B章` both
# occur in production — the second 第 must be optional.
_ACT_RANGE_RE = re.compile(r"第\s*(\d+)\s*(?:[-\u2013\u2014~\u301c]\s*(?:第\s*)?(\d+)\s*)?章")


def read_chapter_node(volume_map_text: str, chapter: int) -> dict[str, str] | None:
    """Extract {role, content} from the ``| 第N章 | role | content |`` node row.

    Rows are indented (nested under ``- **章节节点**:``) — leading whitespace
    tolerated. The bare ``| N |`` alternative is deliberately NOT offered: it
    matches bridge-table ``| 1 |`` rows (the R6 garbage bug). Legacy English
    maps are deferred to the dead-code/legacy batch (specs #16/#25).
    """
    m = re.search(_CN_NODE_ROW_RE_TMPL.format(ch=chapter), volume_map_text, re.MULTILINE)
    if m:
        return {"role": m.group(1).strip(), "content": m.group(2).strip()}
    return None


@dataclass(frozen=True)
class BridgeRow:
    content: str
    kind: str
    target_volume: str
    activation: int | None
    status: str


def read_bridges(volume_map_text: str) -> list[BridgeRow]:
    """Aggregate bridge rows across ALL bridge sections (5 in production — one
    per volume; the old split()[1] consumers only ever saw volume 1).

    Rows whose 带入卷 is not ``第N卷`` (sequel markers like ``《…》续作``) are
    skipped; non-numeric activation values skip with a WARN.
    """
    from shenbi.logging import get_logger

    rows: list[BridgeRow] = []
    for head in _BRIDGE_HEADS:
        for section in volume_map_text.split(head)[1:]:
            for m in _BRIDGE_ROW_RE.finditer(section):
                content, kind, target, act_raw, status = (g.strip() for g in m.groups())
                if not _THIS_BOOK_VOL_RE.match(target):
                    continue  # sequel / non-volume row (spec #6 R6)
                am = _ACT_RANGE_RE.search(act_raw)
                if not am:
                    get_logger(__name__).warning(
                        "bridge_activation_non_numeric", target=target, raw=act_raw
                    )
                    continue
                ends = [int(am.group(1))] + ([int(am.group(2))] if am.group(2) else [])
                rows.append(BridgeRow(content, kind, target, min(ends), status))
    return rows


def bridges_for_chapter(
    bridges: list[BridgeRow], chapter: int, window: int = _BRIDGE_ACTIVATION_WINDOW
) -> list[str]:
    return [
        f"{b.target_volume} 桥接: {b.content} (activates Ch {b.activation})"
        for b in bridges
        if b.activation is not None and chapter >= b.activation - window
    ]


def _volume_display_name(text: str, index: int) -> str | None:
    heads = list(_CN_VOL_HEAD_RE.finditer(text))
    if 0 < index <= len(heads):
        line_end = text.find("\n", heads[index - 1].start())
        raw = text[heads[index - 1].start() : line_end].lstrip("#").strip()
        # The `（第A-B章）` suffix is a production coincidence, not the volume
        # name — strip it.
        return re.sub(r"[（(][^）)]*[）)]\s*$", "", raw).strip()
    return None


def load_volume_context(project_dir: Path, chapter: int) -> str:
    """Extract current volume context from volume_map.md for the given chapter (spec #65 §4: dispatcher extractor face).

    Returns a markdown string containing:
    - Current volume Objective
    - The volume's tension-curve table (卷内张力曲线, volume-level pacing context)
    - The CURRENT chapter's enclosing KR block (final-review I1: the
      chapter-planning priority chain names 卷纲 Key Result as a source)
    - Current chapter's node role and content description
    - Pending cross-volume bridges approaching activation
    """
    vm_path = project_dir / "outline" / "volume_map.md"
    if not vm_path.exists():
        return ""

    volume_map_text = vm_path.read_text(encoding="utf-8")

    # Determine current volume at runtime (NEVER hard-code boundaries)
    resolved = _resolve_volume_at_runtime(project_dir, chapter)
    if resolved is None:
        return ""
    current_volume = resolved[0]

    parts: list[str] = []
    parts.append("## Current Volume Context (from volume_map.md)\n")

    # Extract volume heading line (includes volume number and title)
    vol_heading_pattern = re.compile(
        rf"## ({re.escape(current_volume)}[^\n]*)\n",
    )
    vol_heading_match = vol_heading_pattern.search(volume_map_text)
    if vol_heading_match:
        parts.append(f"**Volume:** {vol_heading_match.group(1).strip()}\n")

    # Extract volume objective
    vol_pattern = re.compile(
        rf"## {re.escape(current_volume)}.*?\n(?:\*\*Objective[：:]\*\*|\*\*Objective\*\*\s*[：:])\s*(.+?)(?=\n##|\n###|\Z)",
        re.DOTALL,
    )  # bilingual: English `**Objective:**` and Chinese `**Objective**:` (spec #6 R6)
    vol_match = vol_pattern.search(volume_map_text)
    if vol_match:
        parts.append(f"**Volume Objective:** {vol_match.group(1).strip()}\n")

    # Current volume's section text (scopes KR/tension extraction to THIS
    # volume so other volumes' blocks never leak in).
    vol_section_match = re.search(
        rf"## {re.escape(current_volume)}.*?(?=\n## |\Z)", volume_map_text, re.DOTALL
    )
    vol_section = vol_section_match.group(0) if vol_section_match else ""

    # spec #71: volume-header quote/motif/gag line (金句、母题物象与梗位).
    # Explicit extraction: the Objective regex's wide capture already carries
    # header rows when an Objective line exists (incidental carrier, deduped
    # below), but volumes without an Objective would lose the line without
    # this branch. Old volume maps without the line are unaffected.
    if vol_section:
        qm_match = re.search(
            r"^\*\*金句、母题物象与梗位\*\*\s*[:：]\s*(.+)$",
            vol_section,
            re.MULTILINE,
        )
        if qm_match and not any("金句、母题物象与梗位" in p for p in parts):
            parts.append(f"**金句、母题物象与梗位:** {qm_match.group(1).strip()}\n")

    # Volume tension-curve table: volume-level pacing context for planning.
    if vol_section:
        tension_match = re.search(r"### 卷内张力曲线\n.*?(?=\n### |\Z)", vol_section, re.DOTALL)
        if tension_match:
            parts.append(tension_match.group(0).strip() + "\n")

    # Current chapter's enclosing KR block (章节范围 spans the chapter).
    # Full form 第26章 - 第30章 first (final-review r2-A: the first 章
    # defeats _ACT_RANGE_RE's optional group, which only serves the compact
    # bridge form 第26-28章), then the compact/single-chapter fallback.
    kr_full_range_re = re.compile(r"第\s*(\d+)\s*章\s*[-\u2013\u2014~\u301c]\s*第\s*(\d+)\s*章")
    for kr_match in re.finditer(
        r"(#### KR\d+[^\n]*\n)(.*?)(?=\n#### KR|\n### |\Z)", vol_section, re.DOTALL
    ):
        full = kr_full_range_re.search(kr_match.group(2))
        compact = _ACT_RANGE_RE.search(kr_match.group(2))
        if full:
            lo, hi = int(full.group(1)), int(full.group(2))
        elif compact:
            lo = int(compact.group(1))
            hi = int(compact.group(2)) if compact.group(2) else lo
        else:
            continue
        if lo <= chapter <= hi:
            parts.append("**Current KR:**")
            parts.append(kr_match.group(1).strip())
            parts.append(kr_match.group(2).strip())
            parts.append("")
            break

    # Extract chapter node info (shared extractor, spec #6 R6 — Chinese rows,
    # aggregated bridges; bare | N | rows no longer match bridge-table garbage)
    node = read_chapter_node(volume_map_text, chapter)
    if node:
        parts.append(f"**Chapter Role:** {node['role']}")
        parts.append(f"**Expected Content:** {node['content']}\n")

    # Extract pending cross-volume bridges (ALL sections, sequel rows excluded)
    pending_bridges = bridges_for_chapter(read_bridges(volume_map_text), chapter)
    if pending_bridges:
        parts.append("**Pending Cross-Volume Bridges:**")
        parts.extend(f"- {s}" for s in pending_bridges)
        parts.append("")

    return "\n".join(parts)


def reconcile_first_appearances(project_dir: Path) -> list[str]:
    """Cross-check ``first_appearance_chapter`` across character cards and
    the relationships index.

    Probe2 (2026-10-01): seven characters' first appearances disagreed
    across card frontmatter / relationships index / volume_map anchors and
    only manual alignment fixed them before the chapter loop. The
    cards↔index pair is mechanically checkable (slug-keyed rows, numeric
    values); volume_map anchors stay prose-level and remain human-review
    territory. Cards are the per-character authority; index rows must agree.
    Missing values are skipped (pre-relationship-map projects).
    """
    # Lazy imports keep this module a leaf at import time (truth_index is not
    # a pipeline cycle member, and the logger is only needed on a bad file).
    from shenbi.logging import get_logger
    from shenbi.pipeline.truth_index import is_character_card, read_character_card

    rel_path = project_dir / "characters" / "relationships.md"
    if not rel_path.exists():
        return []
    cards: dict[str, int] = {}
    top = project_dir / "characters"
    for card_path in [*top.glob("*.md"), *top.glob("major/*.md"), *top.glob("minor/*.md")]:
        if not is_character_card(card_path):
            continue
        card = read_character_card(project_dir, card_path)
        if card is None:
            continue
        m = re.search(
            r"^first_appearance_chapter:\s*(\d+)\s*$",
            card.text,
            re.MULTILINE,
        )
        if m:
            cards[card_path.stem] = int(m.group(1))
    try:
        relations_text = rel_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        get_logger(__name__).warning(
            "relationships_index_read_error",
            path=str(rel_path.relative_to(project_dir)),
            error=str(exc),
        )
        return []
    issues: list[str] = []
    for line in relations_text.splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) < 5 or cells[1] not in cards:
            continue
        m = re.fullmatch(r"第\s*(\d+)\s*章", cells[-1])
        if m and int(m.group(1)) != cards[cells[1]]:
            issues.append(
                f"{cells[1]}: 角色卡 first_appearance_chapter={cards[cells[1]]} "
                f"!= relationships 索引 第{m.group(1)}章（以角色卡为准对齐）"
            )
    return issues


#: resonance_trend.md column contract (spec #93 T5) — single source for the
#: 9-column layout. Prose authority: skills/shenbi-review-resonance/SKILL.md
#: table header. Consumers: chapter_loop.build_resonance_trend_row (writer),
#: orchestration/escalation_bridge.parse_resonance_scores (overall reader),
#: pipeline/confidence_calibration (confidence patcher).
TREND_COLUMNS: tuple[str, ...] = (
    "chapter",
    "chapter_role",
    "情感落地",
    "场景临场感",
    "文笔质感",
    "读者回报",
    "overall",
    "confidence",
    "human_overridden",
)
#: cell index of the overall score — what parse_resonance_scores reads.
TREND_OVERALL_IDX: int = TREND_COLUMNS.index("overall")
#: cell index of confidence — what confidence_calibration patches.
TREND_CONFIDENCE_IDX: int = TREND_COLUMNS.index("confidence")
