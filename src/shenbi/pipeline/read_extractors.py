"""Plan A read-slicing extractors (adjudication 096 / 191-PENDING 方案A).

The cumulative truth tables (pending_hooks, chapter_summaries, the five
chapter-keyed state tables) grow without bound — ~1.7KB per chapter each.
Whole-file reads fed them into every dispatch prompt (linear-to-quadratic
input growth; ch58 lifecycle hit the 58982 completion ceiling restating a
pool it saw as a 32K head-clipped 残篇). These extractors slice reads to
what the dispatched skill actually needs for ONE chapter:

- ``hooks_audit_scoped`` (pending_hooks): the 总览 table FULL (every hook's
  lifecycle row is compact and authoritative) + ONLY the ``### <id>`` detail
  sections this chapter's grounding files name (the plan's hook 账 table
  union the chapter's foreshadowing audit). Fallback contract: return ``""`` on
  anything unexpected and the dispatch loop serves full text + WARN — never
  a silent drop (spec #65 §4.3 discipline).
- ``hooks_inventory_scoped`` (pending_hooks): the volume-boundary resolve
  variant — grounding comes from the file itself (总览 rows whose 当前生命周
  期 is TRIGGERED or PARTIAL), not from chapter plan/audit naming. Same head
  shape (frontmatter + 总览 full + ``## 详情``) so the inventory keeps the
  whole lifecycle table while only candidate detail sections ride along.
- ``hooks_overview`` (pending_hooks): frontmatter + 总览 table only, details
  omitted with a sentinel — for consumers that need the lifecycle table and
  nothing else (planning / composing / boundary consolidation / distill /
  payoff).
- ``recent_increments`` (chapter-keyed cumulative tables/ledgers): preamble
  (frontmatter/title/table header) + the last N chapter units, disclosed by
  an omission sentinel.
- :func:`chapter_scoped_head_tail`: the budget-truncation backstop for
  chapter-keyed files — keep the head block and tail units, cut the middle
  (the old head-only clip orphaned table rows mid-file).

Extractor outputs ALWAYS carry an explicit omission sentinel (F361
cap-proof discipline: the disclosure is part of the served text).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

#: Hook ids as they appear in plan/audit grounding text (``MH02`` /
#: ``CP-001`` / legacy ``MH-002``) — normalized through canon_hook_id.
from shenbi.contracts.read_extractor_names import READ_EXTRACTOR_NAMES  # spec #87 T2
from shenbi.truth_format import HOOK_ID_RE as _GROUNDING_ID_RE  # spec #85 T5 (C-layer)
from shenbi.truth_format import THREAD_ID_RE, hook_family_source, split_table_cells

#: Detail-section heading inside pending_hooks' ``## 详情`` (``### MH01（名）``).
_DETAIL_HEADING_RE = re.compile(
    rf"^###\s+({hook_family_source(('MH', 'CP', 'H', 'P'))})", re.MULTILINE
)

#: A chapter-keyed section unit: ``### 第 47 章`` / ``## 第N章状态增量``.
_SECTION_UNIT_RE = re.compile(r"^#{2,4}\s*第\s*(\d+)\s*章", re.MULTILINE)

#: A chapter-keyed table row: ``| 第 47 章 | … ``.
_ROW_UNIT_RE = re.compile(r"^\|\s*第\s*(\d+)\s*章\s*\|", re.MULTILINE)

_GROUP_HEADING_RE = re.compile(r"^##\s+\S", re.MULTILINE)

#: Omitted-range sentinel cap: beyond this many units the sentinel names the
#: span, not every unit (the sentinel itself must stay cheap).
_MAX_SENTINEL_UNITS = 40

#: spec #95 T3 (r1.6 ②): 详情节字符预算——点名∪active 合并体超此值按优先级截断
#: （unnamed-active 先让位），被截段逐段披露。ch41 实测 14 活钩详情 42.2k chars
#: 曾顶着 32k per-file 帽拦腰截尾（R5 盲写面）；预算=1/3 容量给详情面，总览全保。
DETAILS_CHAR_BUDGET = 14_000

#: 总览表「当前生命周期」列的收束态（详情不再保留——已收束钩生命周期总览行已足）。
_HOOK_CLOSED_LIFECYCLE = frozenset({"RESOLVED", "已收束", "SUPERSEDED", "ABANDONED"})


def _staging_first(project_dir: Path, rel: str) -> Path:
    """F-3 parity: same-chapter writer products exist only under staging/
    until commit — grounding lookups check the staged twin first.
    """
    staged = project_dir / "staging" / rel
    if staged.is_file():
        return staged
    return project_dir / rel


def _grounding_hook_ids(project_dir: Path, chapter: int) -> set[str]:
    from shenbi.pipeline.truth_io import canon_hook_id

    ids: set[str] = set()
    for rel in (f"plans/chapter-{chapter}-plan.md", f"audits/chapter-{chapter}-foreshadowing.md"):
        path = _staging_first(project_dir, rel)
        if not path.is_file():
            continue
        for m in _GROUNDING_ID_RE.finditer(path.read_text(encoding="utf-8")):
            ids.add(canon_hook_id(m.group(0)))  # spec #85 T5: integral chain
    return ids


def has_chapter_units(content: str) -> bool:
    """True when *content* carries any chapter-keyed unit (row or section)."""
    return bool(_ROW_UNIT_RE.search(content) or _SECTION_UNIT_RE.search(content))


def _active_hook_ids(head: str) -> set[str]:
    """Live hook ids from the 总览 table (lifecycle column not closed).

    spec #95 T3: 未点名活钩的详情此前不可见——模型对看不见的行只能重造
    （R5 盲写面）；active 纳入让活钩详情常驻窗口。
    """
    from shenbi.pipeline.truth_io import canon_hook_id

    active: set[str] = set()
    for line in head.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = split_table_cells(line) or []
        if len(cells) < 2 or "Hook ID" in cells[0]:
            continue  # 表头/短行
        lifecycle = cells[1].strip()
        if lifecycle in _HOOK_CLOSED_LIFECYCLE:
            continue
        hid = _GROUNDING_ID_RE.search(cells[0])
        if hid:
            active.add(canon_hook_id(hid.group(0)))
    return active


def extract_hooks_audit_scoped(project_dir: Path, chapter: int | None, content: str) -> str:
    """Slice pending_hooks to 总览 full + named∪active details under budget.

    spec #95 T3 (r1.6 ②): keep = plan/audit 点名（优先级一）∪ 活钩
    （总览生命周期非收束——优先级二，修未点名活钩盲写面）；合并详情体超
    ``DETAILS_CHAR_BUDGET`` 时 unnamed-active 先让位、再截点名段（按文件序），
    被截段逐段披露（ch41 点名全部 14 活钩零裁剪→42.2k 顶帽的失效模式）。

    Returns ``""`` when the slice cannot be made responsibly (chapter=None
    genesis dispatch, no grounding ids, or an unexpected file shape) — the
    dispatch loop then serves the full file with a WARN (extractor failure
    must degrade loudly, never silently).
    """
    if chapter is None:
        return ""
    named = _grounding_hook_ids(project_dir, chapter)
    if not named:
        return ""
    m = re.search(r"^##\s*详情\s*$", content, re.MULTILINE)
    if m is None:
        return ""
    from shenbi.pipeline.truth_io import canon_hook_id

    head = content[: m.end()]
    body = content[m.end() :]
    active = _active_hook_ids(head)

    starts = [hm for hm in _DETAIL_HEADING_RE.finditer(body)]
    if not starts:
        return ""

    sections: list[tuple[str, str, int]] = []  # (hook_id, text, priority 1=named 2=active)
    for i, hm in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(body)
        hook_id = canon_hook_id(hm.group(1))
        if hook_id in named:
            sections.append((hook_id, body[hm.start() : end], 1))
        elif hook_id in active:
            sections.append((hook_id, body[hm.start() : end], 2))
    if not any(pri == 1 for _, _, pri in sections):
        return ""

    # 预算装配：named 先、active 次；超额按（优先级升序,文件序）截断
    budget = DETAILS_CHAR_BUDGET
    kept: list[str] = []
    kept_ids: list[str] = []
    dropped: list[tuple[str, int]] = []
    used = 0
    order = sorted(range(len(sections)), key=lambda k: (sections[k][2], k))
    dropped_set: set[int] = set()
    for k in order:
        hid, text, _pri = sections[k]
        if used + len(text) <= budget:
            kept.append(text)
            kept_ids.append(hid)
            used += len(text)
        else:
            dropped_set.add(k)
            dropped.append((hid, len(text)))
    if not kept:
        return ""
    # 恢复文件序输出
    kept_in_order = [sections[k][1] for k in range(len(sections)) if k not in dropped_set]

    lines = [
        f"> [extractor:hooks_audit_scoped] 详情已按 点名∪active 预算窗裁剪："
        f"点名 {sum(1 for h, _, p in sections if p == 1 and h in kept_ids)}＋active "
        f"{sum(1 for h, _, p in sections if p == 2 and h in kept_ids)} 段保留"
        f"（{used} chars），已省略 {len(dropped)} 段——总览表载全部钩生命周期，全量见本体。"
    ]
    for hid, size in dropped[:_MAX_SENTINEL_UNITS]:
        lines.append(f"> 已省略：{hid} 详情 {size} chars")
    if len(dropped) > _MAX_SENTINEL_UNITS:
        lines.append(f"> ……等共 {len(dropped)} 段")
    sentinel = "\n".join(lines) + "\n"
    return head + "\n" + sentinel + "".join(kept_in_order).rstrip() + "\n"


def _boundary_candidate_ids(content: str) -> set[str]:
    """Hook ids whose 总览 lifecycle cell reads TRIGGERED **or PARTIAL** (the
    volume-boundary resolve candidates — PARTIAL hooks carry an open payoff
    disposition: phase3 ch94, CP-005/CP-007 could only be adjudicated via a
    driver modify because the extractor never surfaced them). Empty on any
    missing/misordered section shape — the caller treats that as fallback.
    """
    m_ov = re.search(r"^##\s*总览\s*$", content, re.MULTILINE)
    m_det = re.search(r"^##\s*详情\s*$", content, re.MULTILINE)
    if m_ov is None or m_det is None or m_ov.start() >= m_det.start():
        return set()
    from shenbi.pipeline.truth_io import canon_hook_id

    ids: set[str] = set()
    for line in content[m_ov.end() : m_det.start()].splitlines():
        cells = split_table_cells(line)  # spec #85 T5: guarded single source
        if cells is None or len(cells) < 2:
            continue
        idm = _GROUNDING_ID_RE.search(cells[0])
        if idm is not None and cells[1] in ("TRIGGERED", "PARTIAL"):
            ids.add(canon_hook_id(idm.group(0)))
    return ids


def extract_hooks_overview(content: str) -> str:
    """Slice pending_hooks to frontmatter + 总览 table + a disclosed omission.

    For consumers that only need the lifecycle table — chapter planning,
    context composing, and the boundary chain (arc-payoff / memory-distill /
    volume-consolidation read states and resolve/carried tallies, all of
    which live in overview columns). The detail evidence history is the
    pool's bulk (MH01 alone carries thousands of chars of 证据 at ch118) and
    is not these consumers' concern. Returns ``""`` on an unexpected shape —
    the dispatch loop then serves the full file with a WARN (extractor
    failure must degrade loudly, never silently).

    A compact tombstone index rides along: archived hooks (GO② pool_archive)
    have no overview row and no live section — without the index, planning
    could not see that the id ever existed and might re-plant a semantic
    duplicate (session31 self-review defect).
    """
    m_ov = re.search(r"^##\s*总览\s*$", content, re.MULTILINE)
    m_det = re.search(r"^##\s*详情\s*$", content, re.MULTILINE)
    if m_ov is None or m_det is None or m_ov.start() >= m_det.start():
        return ""
    n_sections = len(_DETAIL_HEADING_RE.findall(content[m_det.end() :]))
    sentinel = (
        f"> [extractor:hooks_overview] 详情 {n_sections} 段已整体省略——"
        f"总览表每行即该钩生命周期的权威摘要（当前生命周期/种植章/兑现章），"
        f"证据史与字段明细见 truth/pending_hooks.md 本体。\n"
    )
    body = content[m_det.end() :]
    tombstones: list[str] = []
    starts = [hm for hm in _DETAIL_HEADING_RE.finditer(body)]
    for i, hm in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(body)
        section = body[hm.start() : end]
        if "archived_to" in section:
            state = re.search(r"- lifecycle_state:\s*(\S+)", section)
            rc = re.search(r"- resolve_chapter:\s*(\d+)", section)
            tombstones.append(
                f"- {hm.group(1)}: {state.group(1) if state else 'RESOLVED'}"
                f"@{rc.group(1) if rc else '?'} → truth/pending_hooks_archive.md"
            )
    index = ""
    if tombstones:
        index = (
            "\n### 已归档钩索引（extractor 附——这些 id 已终态归档，"
            "不得重复种植同语义钩）\n\n" + "\n".join(tombstones) + "\n"
        )
    return content[: m_det.end()] + "\n" + sentinel + index


def extract_hooks_inventory_scoped(content: str) -> str:
    """Slice pending_hooks for the volume-boundary resolve inventory.

    Same output shape as :func:`extract_hooks_audit_scoped` (frontmatter +
    总览 full + ``## 详情`` + kept sections + omission sentinel) but the
    grounding set is intrinsic: the hooks the 总览 itself marks TRIGGERED or
    PARTIAL — the resolve candidates. Returns ``""`` when there are no
    candidates or the shape is unexpected — the dispatch loop then serves
    the full file with a WARN (extractor failure must degrade loudly, never
    silently).
    """
    from shenbi.pipeline.truth_io import canon_hook_id

    m = re.search(r"^##\s*详情\s*$", content, re.MULTILINE)
    if m is None:
        return ""
    triggered = _boundary_candidate_ids(content)
    if not triggered:
        return ""

    head = content[: m.end()]
    body = content[m.end() :]

    starts = [hm for hm in _DETAIL_HEADING_RE.finditer(body)]
    if not starts:
        return ""

    kept: list[str] = []
    omitted: list[str] = []
    plant_by_id: dict[str, str] = {}
    lr_by_id: dict[str, str] = {}
    section_ids: list[tuple[str, str]] = []
    for i, hm in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(body)
        section = body[hm.start() : end]
        sec_id = canon_hook_id(hm.group(1))
        section_ids.append((hm.group(1), sec_id))
        pm = re.search(r"- plant_chapter:\s*(\d+)", section)
        if pm is not None:
            plant_by_id[sec_id] = pm.group(1)
        lrm = re.search(r"- last_reinforced:\s*第?\s*(\d+)\s*章", section)
        lr_by_id[sec_id] = lrm.group(1) if lrm is not None else "未强化"
        if sec_id in triggered:
            kept.append(section)
        else:
            omitted.append(hm.group(1))
    if not kept:
        return ""
    # T0 follow-up (adjudication 233 watch 1): plant chapters from the
    # overview's 种植章 column for hooks whose detail omits the field.
    m_ov = re.search(r"^##\s*总览\s*$", content, re.MULTILINE)
    if m_ov is not None and m_ov.start() < m.start():
        for line in content[m_ov.end() : m.start()].splitlines():
            cells = split_table_cells(line)  # spec #85 T5: guarded single source
            if cells is None or len(cells) < 3:
                continue
            idm = _GROUNDING_ID_RE.search(cells[0])
            if idm is not None:
                plant_by_id.setdefault(canon_hook_id(idm.group(0)), cells[2])
    anchor_lines = [
        f"- {display}: plant {plant_by_id.get(sec_id, '?')} | last_reinforced {lr_by_id.get(sec_id, '未强化')}"
        for display, sec_id in section_ids
    ]
    digest = (
        "\n### 生命周期锚点（extractor 附；CP 口径：time_since_plant = 边界章 − last_reinforced）\n\n"
        + "\n".join(anchor_lines)
        + "\n\n"
    )

    omitted_list = "、".join(omitted[:_MAX_SENTINEL_UNITS])
    if len(omitted) > _MAX_SENTINEL_UNITS:
        omitted_list += f" 等 {len(omitted)} 段"
    sentinel = (
        f"> [extractor:hooks_inventory_scoped] 详情已按 TRIGGERED/PARTIAL 清点裁剪："
        f"保留 {len(kept)} 段，省略 {len(omitted)} 段（{omitted_list}）——"
        f"未清点钩子的完整生命周期见上方总览表。\n"
    )
    return head + "\n" + sentinel + digest + "".join(kept).rstrip() + "\n"


def _slice_table_units(content: str, keep: int) -> str | None:
    """Last-*keep* chapter rows + preamble. None when not chapter-keyed."""
    rows = list(_ROW_UNIT_RE.finditer(content))
    if len(rows) <= keep:
        return None
    first_kept = rows[-keep]
    # Head block = everything before the FIRST unit (frontmatter/title/
    # table header) — NOT before the first kept unit, or the omitted rows
    # would ride along in the preamble.
    preamble = content[: rows[0].start()].rstrip("\n")
    chapters = [int(r.group(1)) for r in rows]
    omitted = [c for c in chapters[:-keep]]
    span = f"第{min(omitted)}–{max(omitted)}章" if omitted else ""
    sentinel = (
        f"> [extractor:recent_increments] 已裁剪：保留最近 {keep} 章"
        f"（第{chapters[-keep]}–{chapters[-1]}章），省略 {len(omitted)} 章（{span}）"
        f"——全史见 truth 文件本体。\n"
    )
    return preamble + "\n\n" + sentinel + content[first_kept.start() :]


def _slice_section_units(content: str, keep: int) -> str | None:
    """Last-*keep* ``第N章`` sections, each re-attached to its nearest ``##``
    group heading when that heading was cut. None when not section-keyed.
    """
    units = list(_SECTION_UNIT_RE.finditer(content))
    if len(units) <= keep:
        return None
    first_kept = units[-keep]
    # Head block stops at the FIRST unit — omitted sections must not ride
    # along in the preamble (only non-unit scaffolding belongs to it).
    preamble = content[: units[0].start()].rstrip("\n")

    kept_body = content[first_kept.start() :]
    group = None
    gm = None
    for gm_ in _GROUP_HEADING_RE.finditer(content[: first_kept.start()]):
        gm = gm_
    if gm is not None:
        line_end = content.find("\n", gm.start())
        group = content[gm.start() : line_end if line_end != -1 else gm.end()].rstrip()
    # Re-attach the kept block's nearest group heading unless the preamble
    # already carries it (the group of the FIRST kept unit was the last one
    # seen before the cut point).
    if group and group not in preamble:
        kept_body = group + "\n\n" + kept_body

    chapters = [int(u.group(1)) for u in units]
    omitted = chapters[:-keep]
    span = f"第{min(omitted)}–{max(omitted)}章" if omitted else ""
    sentinel = (
        f"> [extractor:recent_increments] 已裁剪：保留最近 {keep} 章分节"
        f"（第{chapters[-keep]}–{chapters[-1]}章），省略 {len(omitted)} 章（{span}）"
        f"——全史见 truth 文件本体。\n"
    )
    return preamble + "\n\n" + sentinel + kept_body


def extract_recent_increments(content: str, *, keep: int = 3) -> str:
    """Slice a chapter-keyed cumulative file to head + last *keep* units.

    Accepts both shapes in the wild: ``| 第 N 章 |`` table rows
    (chapter_summaries / the five state tables) and ``### 第 N 章``
    sections (audit_drift). Returns ``""`` on an unexpected shape (full-text
    fallback at the caller).
    """
    sliced = _slice_table_units(content, keep)
    if sliced is None:
        sliced = _slice_section_units(content, keep)
    if sliced is None:
        return ""
    return sliced


def extract_book_strata_current(content: str) -> str:
    """Return the last ``# 第N大弧合成`` block of the per-arc strata ledger.

    book_strata.md appends one H1 arc block per 大弧; consumers need the
    CURRENT arc, but H2 field reads are first-wins (F264) so they would
    forever serve arc 1 even when the declared fields match. ``""`` when no
    H1 block exists (full-text fallback at the caller, §4.3 discipline).
    """
    h1_matches = list(re.finditer(r"^#\s+\S", content, re.MULTILINE))
    if not h1_matches:
        return ""
    first, last = h1_matches[0], h1_matches[-1]
    sentinel = (
        "> [extractor:book_strata_current] 已裁剪：仅保留当前（末）大弧块，"
        "更早弧块见 truth/book_strata.md 本体。\n"
    )
    head = content[: first.start()].rstrip("\n")
    return f"{head}\n\n{sentinel}\n{content[last.start() :].rstrip()}\n"


#: Thread-ledger detail-section heading inside ``## 线索详情``
#: (``### A1: 灵印·私修引灵与《灵律》残句``).
def _thread_detail_heading_re() -> re.Pattern[str]:
    """Thread-ledger detail heading (``### A1: 名``), single-group — the
    id rides group(1) exactly like the local regex it replaced. Charset
    from truth_io's single source (import-cycle-safe lazy resolution).
    """
    return re.compile(rf"^#{{2,6}}\s+({THREAD_ID_RE.pattern})", re.MULTILINE)


#: A 章节线索推进表 interval row: ``| 1-8（一卷 KR1） | A1 | … |``. The
#: ``第1-8章（一卷 KR1）`` family (creation-write verbatim, vol1 genesis
#: escalation #001) is equally sanctioned — both capture groups stay the
#: bare start/end numbers for the window arithmetic.
_THREAD_INTERVAL_ROW_RE = re.compile(r"^\|\s*第?(\d+)\s*-\s*(\d+)\s*章?\s*[（(]")


def extract_threads_overview(content: str, chapter: int | None = None) -> str:
    """Slice outline/thread_map.md to what one chapter's consumers need.

    B 批 (千万字读面): the thread ledger grows without bound — every volume
    adds interval rows and every weave grows the 交叉点/高潮窗口 history.
    The slice serves:

    - frontmatter + preamble + the FULL 线索总览表 (every live thread's
      compact authoritative row — archival keeps it bounded);
    - ACTIVE detail sections only (``- **状态**:`` ≠ RESOLVED, no
      ``archived_to`` tombstone) with a disclosed omission sentinel;
    - a tombstone index of archived threads (same anti-re-plant contract
      as the pool's 已归档钩索引);
    - the 章节线索推进表 windowed to the current chapter's interval ± 1
      (chapter=None keeps it whole — the genesis weaver);
    - NOT the 约束检查表/空白检测/跨卷衔接/线索编织汇总 validator snapshots.

    Returns ``""`` on an unexpected shape, or when *chapter* lies outside
    every planned interval (re-budget seam — the consumer needs the whole
    file) — the dispatch loop then serves full text + WARN (extractor
    failure must degrade loudly, never silently).
    """
    m_ov = re.search(r"^##\s*线索总览表\s*$", content, re.MULTILINE)
    m_det = re.search(r"^##\s*线索详情\s*$", content, re.MULTILINE)
    if m_ov is None or m_det is None or m_ov.start() >= m_det.start():
        return ""
    m_plan = re.search(r"^##\s*章节线索推进表\s*$", content, re.MULTILINE)

    head = content[: m_det.end()]
    details_end = (
        m_plan.start() if (m_plan is not None and m_plan.start() > m_det.end()) else len(content)
    )
    body = content[m_det.end() : details_end]

    starts = [hm for hm in _thread_detail_heading_re().finditer(body)]
    kept: list[str] = []
    omitted: list[str] = []
    tombstones: list[str] = []
    for i, hm in enumerate(starts):
        end = starts[i + 1].start() if i + 1 < len(starts) else len(body)
        section = body[hm.start() : end]
        if "archived_to" in section:
            sm = re.search(r"-\s+\*{0,2}状态\*{0,2}\s*[:：]\s*(\S+)", section)
            tombstones.append(
                f"- {hm.group(1)}: {sm.group(1) if sm else 'RESOLVED'} → outline/thread_map_archive.md"
            )
            continue
        sm = re.search(r"-\s+\*{0,2}状态\*{0,2}\s*[:：]\s*(\S+)", section)
        if sm is not None and sm.group(1) == "RESOLVED":
            omitted.append(hm.group(1))
        else:
            kept.append(section)

    n_total = len(starts)
    sentinel = (
        f"> [extractor:threads_overview] 线索详情 {n_total} 段：活跃 {len(kept)} 段、"
        f"终态省略 {len(omitted)} 段、已归档 {len(tombstones)} 段（索引见下）——"
        f"各线当前状态见上方线索总览表，完整交叉点与高潮窗口史见 outline/thread_map.md 本体。\n"
    )
    index = ""
    if tombstones:
        index = (
            "\n### 已归档线索索引（extractor 附——这些 ID 已终态归档，"
            "不得重复开辟同语义线）\n\n" + "\n".join(tombstones) + "\n"
        )
    out = head + "\n" + sentinel + index + "".join(kept).rstrip() + "\n"

    if m_plan is not None:
        plan_line_end = content.find("\n", m_plan.start())
        rest = content[plan_line_end + 1 :]
        m_trail = re.search(r"^##\s+\S", rest, re.MULTILINE)
        plan_body = rest[: m_trail.start()] if m_trail is not None else rest
        trailing_head = rest[m_trail.start() :] if m_trail is not None else ""
        plan_windowed = _window_interval_rows(plan_body, chapter)
        if plan_windowed is None:
            return ""
        out += "\n" + content[m_plan.start() : plan_line_end] + "\n" + plan_windowed
        if trailing_head:
            out += (
                "\n> [extractor:threads_overview] 约束检查表/空白检测/跨卷衔接/"
                "线索编织汇总 为编织器校验快照，已省略——见 outline/thread_map.md 本体。\n"
            )
    return out


def _window_interval_rows(plan_body: str, chapter: int | None) -> str | None:
    """Keep the interval row containing *chapter* ± 1 neighbor; None = degrade.

    Non-interval lines (the table header/separator, the blockquote note)
    always ride along. ``chapter=None`` keeps every interval row (genesis).
    A chapter inside NO interval is a re-budget seam — None makes the
    caller fall back to the whole file (loud, never a silent mis-slice).
    """
    lines = plan_body.split("\n")
    interval_idx = [i for i, l in enumerate(lines) if _THREAD_INTERVAL_ROW_RE.match(l.strip())]
    keep: set[int] = set()
    if chapter is None:
        return plan_body  # genesis weaver — every planned interval rides along
    anchor: int | None = None
    for pos, i in enumerate(interval_idx):
        m = _THREAD_INTERVAL_ROW_RE.match(lines[i].strip())
        if m is not None and int(m.group(1)) <= chapter <= int(m.group(2)):
            anchor = pos
            break
    if anchor is None:
        return None
    for pos in (anchor - 1, anchor, anchor + 1):
        if 0 <= pos < len(interval_idx):
            keep.add(interval_idx[pos])
    out_lines: list[str] = []
    omitted = len(interval_idx) - len(keep)
    for i, line in enumerate(lines):
        if i in interval_idx and i not in keep:
            if omitted and out_lines and out_lines[-1] != "":
                out_lines.append(
                    f"> …已按当前章窗口裁剪：保留 {len(keep)}/{len(interval_idx)} 个区间行，"
                    f"省略 {omitted} 行——完整推进表见 outline/thread_map.md 本体。"
                )
                omitted = 0  # one sentinel, placed at the first cut
            continue
        out_lines.append(line)
    return "\n".join(out_lines)


def chapter_scoped_head_tail(text: str, budget: int) -> str | None:
    """Budget-truncation backstop for chapter-keyed files: keep the head
    block plus as many TAIL units as *budget* allows (at least one), cut the
    middle, disclose with a ``[TRUNCATED …]`` sentinel.

    Returns ``None`` when *text* carries no chapter units — the caller then
    applies the plain head clip (unchanged behavior for non-chapter files).
    """
    if len(text) <= budget:
        return None
    row_matches = list(_ROW_UNIT_RE.finditer(text))
    section_matches = list(_SECTION_UNIT_RE.finditer(text))
    matches = row_matches if len(row_matches) >= len(section_matches) else section_matches
    if not matches:
        return None

    preamble = text[: matches[0].start()].rstrip("\n")
    sentinel_overhead = 120
    room = budget - len(preamble) - sentinel_overhead
    if room <= 0:
        return None
    # Greedy tail packing: newest unit first, stop before overflowing.
    kept_from = len(matches) - 1
    used = 0
    while kept_from > 0:
        unit_len = matches[kept_from].start() - matches[kept_from - 1].start()
        if used + unit_len > room:
            break
        used += unit_len
        kept_from -= 1
    kept = text[matches[kept_from].start() :]
    if len(preamble) + len(kept) >= len(text):
        return None
    total = len(matches)
    kept_n = total - kept_from
    sentinel = (
        f"\n\n[TRUNCATED head+tail {len(preamble) + len(kept)}/{len(text)} chars: "
        f"kept head block + last {kept_n}/{total} chapter units, middle cut]\n"
    )
    return preamble + sentinel + kept


#: 千万字读面挂账 (session31 B/C/A2 post): the reference ledgers stop being
#: fed whole into per-chapter / per-volume prompts once they outgrow the
#: context budget. Same slicing discipline as the Plan A family.
_PAIR_SECTION_RE = re.compile(r"^##\s+关系对：.+$", re.MULTILINE)
_REVIEW_SECTION_RE = re.compile(r"^##\s+第\s*(\d+)\s*章扩容复核", re.MULTILINE)
#: A trajectory bullet: ``- 第4章: …`` / ``- 第114-117章: …`` (single line).
_TRAJECTORY_BULLET_RE = re.compile(r"^-\s*第[\d\s\-–、,，至]+章[：:]")


def _bound_pair_trajectory(section: str, keep: int) -> tuple[str, int]:
    """Keep the last *keep* chapter bullets of a 关系对's 演化轨迹 (line-atomic)."""
    lines = section.splitlines(keepends=True)
    bullets = [i for i, line in enumerate(lines) if _TRAJECTORY_BULLET_RE.match(line)]
    if len(bullets) <= keep:
        return section, 0
    drop = set(bullets[: len(bullets) - keep])
    out = "".join(line for i, line in enumerate(lines) if i not in drop)
    return out, len(drop)


def extract_relationships_overview(content: str, *, keep: int = 3) -> str:
    """Slice characters/relationships.md to what chapter planning needs.

    The ledger grows two ways at 千万字 scale: every pair's 演化轨迹 gains a
    bullet per weave, and every volume boundary appends an 扩容复核 snapshot.
    The slice keeps:

    - frontmatter/preamble and the FULL 关系矩阵 (derived compact graph);
    - every ``## 关系对`` section with its bounded fields whole
      (类型/利益根基/信息边界/起始状态/预期终态) and 演化轨迹 cut to the
      last *keep* chapter bullets;
    - ONLY the latest ``## 第N章扩容复核`` (the current cast inventory);
    - the 关系图谱更新汇总 minus its 编年一致性检查 validator snapshot.

    Returns ``""`` on an unexpected shape — the dispatch loop then serves
    full text + WARN (extractor failure must degrade loudly, never silently).
    """
    if not _PAIR_SECTION_RE.search(content) and "## 关系矩阵" not in content:
        return ""
    review_starts = list(_REVIEW_SECTION_RE.finditer(content))
    latest_review_start = (
        max(review_starts, key=lambda m: int(m.group(1))).start() if review_starts else -1
    )

    sections = list(re.finditer(r"^##\s+\S", content, re.MULTILINE))
    out_parts: list[str] = [content[: sections[0].start()] if sections else content]
    disclosed: list[str] = []
    cut_bullets = 0
    dropped_reviews: list[str] = []

    for i, sm in enumerate(sections):
        end = sections[i + 1].start() if i + 1 < len(sections) else len(content)
        section = content[sm.start() : end]
        rm = _REVIEW_SECTION_RE.match(section)
        if rm is not None:
            if sm.start() != latest_review_start:
                dropped_reviews.append(f"第{rm.group(1)}章扩容复核")
                continue
        if _PAIR_SECTION_RE.match(section):
            bounded, dropped = _bound_pair_trajectory(section, keep)
            cut_bullets += dropped
            section = bounded
        elif section.startswith("## 关系图谱更新汇总"):
            cm = re.search(r"^###\s+编年一致性检查\s*$", section, re.MULTILINE)
            if cm is not None:
                nxt = re.search(r"^#{1,3}\s+\S|^##\s+\S", section[cm.end() :], re.MULTILINE)
                section = section[: cm.start()] + (section[cm.end() + nxt.start() :] if nxt else "")
                disclosed.append("编年一致性检查快照")
        out_parts.append(section)

    if cut_bullets:
        disclosed.insert(0, f"各关系对「演化轨迹」保留最近 {keep} 条")
    if dropped_reviews:
        listed = "、".join(dropped_reviews[:_MAX_SENTINEL_UNITS])
        if len(dropped_reviews) > _MAX_SENTINEL_UNITS:
            listed += f" 等 {len(dropped_reviews)} 份"
        disclosed.append(f"旧扩容复核（{listed}）")
    sentinel = (
        "> [extractor:relationships_overview] 已裁剪："
        + "；".join(disclosed)
        + "——完整关系史见 characters/relationships.md 本体。\n"
    )
    return out_parts[0].rstrip("\n") + "\n\n" + sentinel + "".join(out_parts[1:]).lstrip("\n")


_LOCATION_SECTION_RE = re.compile(r"^##\s+地点：.+$", re.MULTILINE)
_LOCATION_PROSE_SUBS = ("### 空间布局", "### 感官锚点", "### 时间光色")


def _bound_event_rows(section: str, keep: int) -> tuple[str, int]:
    """Keep the last *keep* data rows of a location's 功能事件 table (header
    and separator always ride along; non-table lines after the heading —
    e.g. the ``&gt;`` free-form notes in live files — are untouched).
    """
    lines = section.splitlines(keepends=True)
    try:
        h = next(i for i, line in enumerate(lines) if line.strip() == "### 功能事件")
    except StopIteration:
        return section, 0
    table_start = None
    for i in range(h + 1, len(lines)):
        if lines[i].lstrip().startswith("|"):
            table_start = i
            break
        if lines[i].strip():
            return section, 0  # prose before any table — not our shape
    if table_start is None:
        return section, 0
    table_end = table_start
    for i in range(table_start + 1, len(lines)):
        if lines[i].lstrip().startswith("|"):
            table_end = i
        else:
            break
    data_start = table_start + 2  # header + separator
    n_rows = table_end - data_start + 1
    if n_rows <= keep:
        return section, 0
    drop = set(range(data_start, table_end + 1 - keep))
    out = "".join(line for i, line in enumerate(lines) if i not in drop)
    return out, n_rows - keep


def extract_locations_overview(content: str, *, keep: int = 5) -> str:
    """Slice world/locations.md to what location-builder needs.

    The ledger grows per location (功能事件 gains a row per chapter that
    uses the place) and per volume (new locations). The slice keeps every
    location visible — identity header (类型/功能定位/最近地标/距离/行程时间,
    the cross-location consistency fields), the 地理位置 subsection, free-form
    notes, and the 功能事件 table's last *keep* rows; the prose texture
    subsections (空间布局/感官锚点/时间光色) are omitted with disclosure.

    Returns ``""`` on an unexpected shape — the dispatch loop then serves
    full text + WARN (extractor failure must degrade loudly, never silently).
    """
    if not _LOCATION_SECTION_RE.search(content):
        return ""
    sections = list(re.finditer(r"^##\s+\S", content, re.MULTILINE))
    out_parts: list[str] = [content[: sections[0].start()]]
    cut_rows = 0

    for i, sm in enumerate(sections):
        end = sections[i + 1].start() if i + 1 < len(sections) else len(content)
        section = content[sm.start() : end]
        if not _LOCATION_SECTION_RE.match(section):
            out_parts.append(section)
            continue
        bounded, dropped = _bound_event_rows(section, keep)
        cut_rows += dropped
        section = bounded
        for sub in _LOCATION_PROSE_SUBS:
            sm2 = re.search(rf"^{re.escape(sub)}\s*$", section, re.MULTILINE)
            if sm2 is None:
                continue
            nxt = re.search(r"^###\s+\S", section[sm2.end() :], re.MULTILINE)
            section = section[: sm2.start()] + (section[sm2.end() + nxt.start() :] if nxt else "")
        out_parts.append(section)

    sentinel = (
        f"> [extractor:locations_overview] 已裁剪：每地点保留识别字段+地理位置"
        f"+功能事件最近 {keep} 行，省略 空间布局/感官锚点/时间光色 散文"
        + (f"及更早功能事件行 {cut_rows} 行" if cut_rows else "")
        + "——全文见 world/locations.md 本体。\n"
    )
    return out_parts[0].rstrip("\n") + "\n\n" + sentinel + "".join(out_parts[1:]).lstrip("\n")


def extract_volume_opening_protocol(content: str) -> str:
    """Project genre-config.json onto the hot-protocol read face (spec #95 T2/R3).

    Serves the top-level scalars planning/drafting consume (chapter_word /
    fatigue_words / pacing / chapter_types) plus the ``market_params.
    volume_opening_protocol`` subkey — the top-level field filter cannot
    reach subkeys (contracts/fields.py top-key limit), so the protocol rides
    an extractor. Returns ``""`` on unparseable JSON (loud full-text + WARN
    degrade contract, same as the other extractors).

    The hot protocol was previously monitoring-side only (regen-vol2 driver
    prompt); resident injection here makes planning see 热开篇/倒计时 tier
    signals every round instead of only in transient retry feedback.
    """
    import json

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return ""
    if not isinstance(data, dict):
        return ""
    proto = (data.get("market_params") or {}).get("volume_opening_protocol")
    lines: list[str] = ["> [extractor:volume_opening_protocol] genre-config 投影："]
    for key in ("chapter_word", "fatigue_words", "pacing", "chapter_types"):
        if key in data:
            lines.append(f"{key}: {json.dumps(data[key], ensure_ascii=False)}")
    if isinstance(proto, dict) and proto:
        lines.append(
            "market_params.volume_opening_protocol（卷期开卷热协议——本卷前几章须照此执行）:"
        )
        for k, v in proto.items():
            if k == "shadow":
                continue  # gate-runtime flag, not prompt content
            lines.append(f"- {k}: {v}")
    else:
        lines.append(
            "market_params.volume_opening_protocol: 未声明（本卷无卷期热协议约束——按卷纲节点字面执行）"
        )
    return "\n".join(lines) + "\n"


def _chapter_cast_cell(project_dir: Path, chapter: int) -> str | None:
    """Cast cell for a chapter from chapter_summaries (出场角色 column).

    staging-first (mirror the dispatch read rule: settle reads the staged
    world it writes into), live fallback; None when the chapter row or the
    cast column is absent — the caller degrades loudly.
    """
    import re as _re

    def _n(label: str) -> int | None:
        m = _re.search(r"第\s*(\d+)\s*章", label)
        return int(m.group(1)) if m else None

    cast_idx = 3  # | 章节 | 事件 | 出场角色 | ... 框架模板缺省（truth_io 钉死）
    for base in (project_dir / "staging" / "truth", project_dir / "truth"):
        f = base / "chapter_summaries.md"
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            if "出场角色" in line and line.lstrip().startswith("|"):
                # audit-T7 M1: 列索引从表头行推导（防未来表头加列静默读错列）
                cols = [c.strip() for c in line.split("|")]
                if "出场角色" in cols:
                    cast_idx = cols.index("出场角色") - 1  # split 首元素为空串
                continue
            m = _re.match(r"^\|\s*(第\s*\d+\s*章)\s*\|", line)
            if not m or _n(m.group(1)) != chapter:
                continue
            cells = [c for c in line.split("|")]
            if len(cells) > cast_idx + 1:
                return cells[cast_idx + 1].strip() or None
    return None


def extract_matrix_scoped(project_dir: Path, chapter: int | None, content: str) -> str:
    """Slice character_matrix to this chapter's cast rows + settle-pair blocks.

    spec #95 T3 (R5①): character_matrix had no dedicated extractor — the
    generic head+tail window mid-cut 59,329→34,045 chars (last 14/36 chapter
    units, middle blindly dropped). This extractor keeps:

    - preamble + pairs-table header (键结构样例)
    - pairs rows whose 角色A/角色B appears in this chapter's 出场角色 cell
      (matrix names may ride an alias parenthetical inside the cast cell)
    - ``第N章状态增量`` / ``第{N+1}章状态增量`` blocks (settle writes both)

    Returns ``""`` when the slice cannot be made responsibly (chapter=None,
    no cast row) — the dispatch loop then serves full text + WARN.
    """
    import re as _re

    from shenbi.truth_format import split_table_cells

    if chapter is None:
        return ""
    # 时序事实：首次结算 N 时 summaries 最新行只到 N-1（N 行是本次的写目标）；
    # re-settle 场景 staged 已有 N 行——N 先试、N-1 兜底（最近章阵容连续性代理）。
    cast = _chapter_cast_cell(project_dir, chapter) or _chapter_cast_cell(project_dir, chapter - 1)
    if not cast:
        return ""

    lines = content.splitlines()
    out: list[str] = []
    kept_rows = 0
    dropped_rows = 0
    in_pair_table = False
    header_emitted = False

    # 第一遍：确定 pairs 表头位置（键结构样例锚）
    header_idx = -1
    for i, line in enumerate(lines):
        if line.lstrip().startswith("|") and "角色A" in line and "角色B" in line:
            header_idx = i
            break

    # spec #99 ④：标题语法单源化（前缀形=anchored False，现行行为等价——
    # 消 gate/提取器双字面量漂移）
    from shenbi.pipeline.truth_io import increment_heading_re

    chapter_block_res = [increment_heading_re(n, anchored=False) for n in (chapter, chapter + 1)]
    keep_block = False

    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if any(rx.match(line) for rx in chapter_block_res):
            keep_block = True
            out.append(line)
            continue
        if line.startswith("## "):  # 其它 H2 块边界
            keep_block = False
        if keep_block:
            out.append(line)
            continue
        if header_idx >= 0 and i == header_idx:
            in_pair_table = True
            out.append(line)  # 表头（键结构样例）
            header_emitted = True
            continue
        if in_pair_table and not stripped.startswith("|"):
            in_pair_table = False  # audit-T7 M2: 空行/散文行结束表格——次表不按 pairs 过滤
        if in_pair_table and stripped.startswith("|"):
            if _re.match(r"^\|[-\s|:]+\|?$", stripped):  # 分隔行
                out.append(line)
                continue
            cells = split_table_cells(line) or []
            if len(cells) >= 2 and (cells[0] in cast or cells[1] in cast):
                out.append(line)
                kept_rows += 1
            else:
                dropped_rows += 1
            continue
        if not header_emitted and i < max(header_idx, 0):
            out.append(line)  # frontmatter/标题/preamble

    if kept_rows == 0:
        return ""  # 本章 cast 无任何矩阵行——降级全文，宁多勿盲
    sentinel = (
        f"> [extractor:matrix_scoped] 已按本章出场角色裁剪：保留 {kept_rows} 行"
        f"（省略 {dropped_rows} 行）+ 本章/束伴章状态增量块——全史见 truth/character_matrix.md 本体。\n"
    )
    return "\n".join(out).rstrip("\n") + "\n\n" + sentinel


# ---------------------------------------------------------------------------
# spec #87 T2: registry — single dispatch for read extractors
# ---------------------------------------------------------------------------

#: ``chapter is None`` behavior, per extractor (the four observed WARN
#: semantics of the former 11-arm elif chain):
#:   guard_warn — falls to the unrouted-guard WARN (volume_chapter)
#:   silent     — full-pool/full-text view preserved, no WARN (hooks_audit_scoped)
#:   loud       — failed-WARN with chapter=None, impl never called (matrix_scoped)
#:   irrelevant — chapter plays no role in extraction
ChapterNonePolicy = Literal["guard_warn", "silent", "loud", "irrelevant"]


@dataclass(frozen=True)
class ExtractSpec:
    """Per-extractor routing policy for the collapsed dispatch arm."""

    impl: Callable[[Path, int | None, str], str]
    chapter_none: ChapterNonePolicy = "irrelevant"
    #: None = warn on empty result; a predicate gates the WARN (recent_increments:
    #: under-keep with no chapter units is a no-op by design).
    empty_warn_predicate: Callable[[str], bool] | None = None


def _content_only(fn: Callable[[str], str]) -> Callable[[Path, int | None, str], str]:
    def wrap(project_dir: Path, chapter: int | None, content: str) -> str:
        return fn(content)

    return wrap


def _chapterly(fn: Callable[[str, int | None], str]) -> Callable[[Path, int | None, str], str]:
    def wrap(project_dir: Path, chapter: int | None, content: str) -> str:
        return fn(content, chapter)

    return wrap


def _volume_chapter(project_dir: Path, chapter: int | None, content: str) -> str:
    # chapter=None never reaches impl (chapter_none="guard_warn" intercepts),
    # so the int-typed _shared call needs no cast.
    assert chapter is not None  # invariant guard, see comment above
    # function-local import keeps this leaf-adjacent module's import surface
    # minimal; no cycle exists either way (_shared is stdlib-only)
    from shenbi.pipeline._shared import load_volume_context

    return load_volume_context(project_dir, chapter)


REGISTRY: dict[str, ExtractSpec] = {
    "volume_chapter": ExtractSpec(_volume_chapter, chapter_none="guard_warn"),
    "hooks_audit_scoped": ExtractSpec(extract_hooks_audit_scoped, chapter_none="silent"),
    "hooks_inventory_scoped": ExtractSpec(_content_only(extract_hooks_inventory_scoped)),
    "hooks_overview": ExtractSpec(_content_only(extract_hooks_overview)),
    "threads_overview": ExtractSpec(_chapterly(extract_threads_overview)),
    "relationships_overview": ExtractSpec(_content_only(extract_relationships_overview)),
    "locations_overview": ExtractSpec(_content_only(extract_locations_overview)),
    "book_strata_current": ExtractSpec(_content_only(extract_book_strata_current)),
    "matrix_scoped": ExtractSpec(extract_matrix_scoped, chapter_none="loud"),
    "volume_opening_protocol": ExtractSpec(_content_only(extract_volume_opening_protocol)),
    "recent_increments": ExtractSpec(
        _content_only(extract_recent_increments), empty_warn_predicate=has_chapter_units
    ),
}
assert set(REGISTRY) == READ_EXTRACTOR_NAMES, "roster drift: update leaf + registry together"
