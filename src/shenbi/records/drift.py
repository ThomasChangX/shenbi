"""cross-section drift 检测（判据 12）。pending_hooks.md 的派生表必须与权威记录
一致，不一致即 drift（权威在冲突时胜出 → 报告 drift → ship 失败 → 人工修）。

两种派生面（票 shenbi-core-optimization/13）：

* 旧格式 ``## 活跃伏笔`` markdown 表是 ``## hooks`` YAML 记录的派生视图；
* 生产格式 ``## 总览`` 8 列表是 ``## 详情`` 小节的派生镜像（写侧
  truth_io.sync_pool_overview_rows 同一派生方向：表头去括号归一、首列抽
  规范 ID）。文件仅含 ``## 总览`` 而无权威节（``## 详情`` / ``## hooks``）
  时跳过跨节核对——创世文件（如 pending-hooks-probe13.md）没有权威记录，
  逐行比对只会产出「不在 YAML」假漂移。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import structlog

from shenbi.records.parser import chapter_int, has_record_authority
from shenbi.truth_format import HOOK_ID_RE, canon_hook_id

log = structlog.get_logger(__name__)

# markdown 表头列 → YAML 记录键（亲手核对 fixture L14 表头顺序）
_MD_HEADER_TO_KEY: dict[str, str] = {
    "Hook ID": "id",
    "类型": "type",
    "维度": "dimension",
    "微妙度": "subtlety",
    "升级曲线": "escalation_curve",
    "种植章": "plant_chapter",
    "操作": "operation",
    "状态": "state",
}

_ACTIVE_HEADER_RE = re.compile(r"^## 活跃伏笔\s*$", re.MULTILINE)

# 生产格式：## 总览 8 列派生镜像（表头键与写侧 truth_io._pool_col_key 同一
# 归一：去全/半角括号截断、小写）。当前生命周期列是 lifecycle_state 详情
# 字段的镜像，归一为记录键 state；兑现章列归一为 resolve_chapter。
_OVERVIEW_HEADER_RE = re.compile(r"^##\s*总览\s*$", re.MULTILINE)
_OVERVIEW_HEADER_TO_KEY: dict[str, str] = {
    "hook id": "id",
    "当前生命周期": "state",
    "种植章": "plant_chapter",
    "兑现章": "resolve_chapter",
    "类型": "type",
    "微妙度": "subtlety",
    "max_distance": "max_distance",
    "升级曲线": "escalation_curve",
}

# Public alias: records/writer.py derives the canonical table column set from
# this map (R5/F637) — private-name access across modules is a lint error.
MD_HEADER_TO_KEY: dict[str, str] = _MD_HEADER_TO_KEY


def _norm_header_cell(cell: str) -> str:
    """表头单元格归一：首个全/半角括号截断 + 去空白 + 小写。"""
    h = cell.strip()
    for cut in ("（", "("):
        idx = h.find(cut)
        if idx != -1:
            h = h[:idx]
    return h.strip().lower()


def _canon_row_id(cell: str) -> str | None:
    """首列抽规范 ID：HOOK_ID_RE 命中 → canon_hook_id；未命中 → None（跳行）。"""
    m = HOOK_ID_RE.search(cell)
    return canon_hook_id(m.group(0)) if m else None


def _parse_table_lines(
    lines: list[str],
    header_to_key: dict[str, str],
    stats: dict[str, int] | None,
    id_from_cell: Callable[[str], str | None] | None,
    norm_header: Callable[[str], str] | None = None,
    content_from_id_cell: bool = False,
) -> dict[str, dict[str, str]]:
    """表格行解析（两格式共用）：首个 ``|`` 行为表头，分隔行跳过，
    短行补空 cell、溢出行丢弃计数（F649），重复 id 首行胜（F658/F607）。
    ``id_from_cell`` 非空时首列经它抽记录 ID，抽不出跳过该行；
    ``content_from_id_cell`` 为真时（总览镜像）首列括号段（钩子名）入
    ``content`` 键——写侧整行由小节标题派生，名字是镜像的一部分。
    ``norm_header`` 非空时表头单元格经它归一后再查映射（总览镜像的
    去括号归一）；旧 ``## 活跃伏笔`` 路径按原表头查（既有行为不变）。
    """
    header: list[str] | None = None
    out: dict[str, dict[str, str]] = {}
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if not s.startswith("|"):
            break  # 表结束
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(set(c) <= set("-: ") for c in cells):  # 分隔行 |---|---|
            continue
        assert header is not None
        if len(cells) < len(header):
            # 短行：补齐空 cell，保证行的键集合与 header 一致（可比较）。
            cells += [""] * (len(header) - len(cells))
        elif len(cells) > len(header):
            # 溢出行：丢弃溢出 cell 并披露计数（不再静默丢弃）。
            overflow = len(cells) - len(header)
            cells = cells[: len(header)]
            if stats is not None:
                stats["discarded_cells"] += overflow
            log.warning("markdown_table_overflow_cells_discarded", count=overflow, row=s)
        row: dict[str, str] = {}
        for i, val in enumerate(cells):
            if i < len(header):
                lookup = norm_header(header[i]) if norm_header else header[i]
                key = header_to_key.get(lookup, lookup)
                row[key] = val
        rid = row.get("id")
        if id_from_cell is not None and rid:
            if content_from_id_cell:
                paren = re.search(r"[（(]([^）)]*)[）)]", rid)
                if paren:
                    row["content"] = paren.group(1).strip()
            canon = id_from_cell(rid)
            if canon is None:
                continue  # 首列不是 hook id：不是镜像行，跳过
            row["id"] = canon
            rid = canon
        if rid and rid in out:
            # duplicate id: first row wins (F658); F607 (spec #39 T9) discloses.
            log.warning("duplicate_id_first_wins", id=rid)
        if rid and rid not in out:
            out[rid] = row
    return out


def parse_overview_mirror(
    text: str, stats: dict[str, int] | None = None
) -> dict[str, dict[str, str]]:
    """解析 ``## 总览`` 8 列派生镜像 → {canon_id: {key: str_value}}。

    无总览表头 / 无可识别镜像行 → ``{}``。不做权威节闸（读侧回退用）；
    跨节核对用 :func:`parse_markdown_table`（带闸）。容忍无分隔线表。
    """
    m_ov = _OVERVIEW_HEADER_RE.search(text)
    if m_ov is None:
        return {}
    return _parse_table_lines(
        text[m_ov.end() :].splitlines(),
        _OVERVIEW_HEADER_TO_KEY,
        stats,
        id_from_cell=_canon_row_id,
        norm_header=_norm_header_cell,
        content_from_id_cell=True,
    )


def parse_markdown_table(
    text: str, stats: dict[str, int] | None = None
) -> dict[str, dict[str, str]]:
    """解析派生表 → {id: {key: str_value}}。无表/空表/无权威节 → {}。

    ``## 活跃伏笔``（旧格式，YAML 权威的派生视图）优先；无该表时回退
    ``## 总览`` 8 列派生镜像——仅当文件携带权威节（``## 详情`` hook 小节或
    ``## hooks`` YAML）才解析，否则返回 {}（创世文件跳过跨节核对）。
    容忍无分隔线表（首个 ``|`` 行即表头，如 pending-hooks-probe13.md 形态）。

    F649 (spec #32) 畸形行披露：
    - 短行（cell 少于 header）：缺失的 cell 补空串 —— 下游 ``_values_equal``
      会看到显式 "" 并报出真实 drift（旧行为静默保留部分行，缺键不比较）。
    - 溢出行（cell 多于 header）：溢出 cell 丢弃并计入
      ``stats["discarded_cells"]``（可选 out-param；旧行为静默丢弃）。
    """
    if stats is not None:
        stats["discarded_cells"] = 0
    m = _ACTIVE_HEADER_RE.search(text)
    if m is not None:
        return _parse_table_lines(
            text[m.end() + 1 :].splitlines(), _MD_HEADER_TO_KEY, stats, id_from_cell=None
        )
    if _OVERVIEW_HEADER_RE.search(text) and has_record_authority(text):
        rows = parse_overview_mirror(text, stats)
        if rows:
            return rows
    return {}


def _values_equal(yaml_val: Any, md_val: str) -> bool:
    """Numeric-aware comparison.

    YAML parses 0.80 -> float 0.8; markdown keeps literal "0.80".
    str(0.8)="0.8" != "0.80" -> false drift on real fixture.
    Try float() both sides first; fall back to str() comparison.
    """
    if str(yaml_val) == md_val:
        return True
    try:
        return float(yaml_val) == float(md_val)
    except (TypeError, ValueError):
        return False


def _resolve_chapter_equal(yaml_val: Any, md_val: str) -> bool | None:
    """兑现章前导章整数等价：``107`` ≡ ``107（五卷）``。

    两侧都能抽出整数 → 按整数比（消除卷后缀假漂移）；任一侧抽不出 →
    ``None``（交回通用比较）。
    """
    a, b = chapter_int(yaml_val), chapter_int(md_val)
    if a is None or b is None:
        return None
    return a == b


def detect_cross_section_drift(
    yaml_records: list[dict[str, Any]], md_rows: dict[str, dict[str, str]]
) -> list[str]:
    """Return drift descriptions (empty=consistent). 权威记录胜出。

    Numeric-aware comparison via _values_equal: YAML parses 0.80 -> 0.8 (float);
    markdown keeps literal "0.80". Compare floats when both parse.
    resolve_chapter 先经前导章整数归一（``107`` ≡ ``107（五卷）``）。
    """
    by_id: dict[str, dict[str, Any]] = {str(r.get("id")): r for r in yaml_records}
    issues: list[str] = []
    for rid, row in md_rows.items():
        if rid not in by_id:
            issues.append(f"drift: markdown table id={rid} not in YAML")
            continue
        rec = by_id[rid]
        for key, md_val in row.items():
            if key == "id":
                continue
            yaml_val = rec.get(key)
            if key == "resolve_chapter":
                equal = _resolve_chapter_equal(yaml_val, md_val)
                if equal is not None:
                    if not equal:
                        issues.append(
                            f"drift: id={rid} key={key} md={md_val!r} != YAML={yaml_val!r}"
                        )
                    continue
            if not _values_equal(yaml_val, md_val):
                issues.append(f"drift: id={rid} key={key} md={md_val!r} != YAML={yaml_val!r}")
    # F606 (spec #39 T9): reverse direction — YAML-only ids were never
    # reported (single-direction scan blind spot).
    for rid in by_id:
        if rid not in md_rows:
            issues.append(f"drift: YAML id={rid} not in markdown table")
    return issues
