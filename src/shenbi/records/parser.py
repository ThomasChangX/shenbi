"""pending_hooks.md record parser（判据 12）。

三种格式路由（票 shenbi-core-optimization/13）：

1. ``## hooks`` YAML block（旧格式，权威不变）——既有行为，golden baseline
   钉住（test_golden_parse）；
2. ``## 详情``（生产格式：``### <ID>`` 小节为记录权威面，``## 总览`` 8 列表
   是其派生镜像，派生方向与 truth_io.sync_pool_overview_rows 写侧一致）——
   YAML 缺席时以详情小节为权威；
3. 两者皆无 → ``[]``（如 probe13 创世文件：仅 ``## 总览`` + ``## 已埋未收``，
   已埋未收不是权威节）。

详情小节字段归一（与 contracts/ownership.py 的记录键对齐）：
``lifecycle_state`` → ``state``；数值字段统一转换（``plant_chapter``/
``max_distance``/``cultivation_interval``/``last_reinforced`` 取前导章节整数
转 ``int``，``subtlety`` 转 ``float``；不可解析保留原串，不造默认值）。
伏笔标题/ID 正则全部取自 ``shenbi.truth_format`` 单一来源。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import yaml

import structlog

from shenbi.truth_format import HOOK_HEADING_RE, canon_hook_id

log = structlog.get_logger(__name__)

_HOOKS_HEADER_RE = re.compile(r"^## hooks\s*$", re.MULTILINE)
_NEXT_HEADER_RE = re.compile(r"^## ", re.MULTILINE)

#: ``## 详情`` 权威节标题（精确匹配；``## 线索详情`` 等不命中）。
_DETAIL_HEADER_RE = re.compile(r"^##\s*详情\s*$", re.MULTILINE)

#: ``### <ID>`` 小节标题——与写侧 truth_io 同一来源派生（MULTILINE 块扫描）。
_HOOK_HEADING_BLOCK_RE = re.compile(HOOK_HEADING_RE.pattern, re.MULTILINE)

#: 冒号列表项（写侧 truth_io 同形：``- 名称: 值``；名称不含冒号、不以空白开头）。
_COLON_BULLET_RE = re.compile(r"^-\s*([^:：\s][^:：]*)\s*[:：]")

#: lifecycle_state 详情字段名 → ownership.py 记录键。
_STATE_FIELD = "lifecycle_state"
_STATE_KEY = "state"

#: 前导章节整数转换的字段（票面点名四个；resolve_chapter 保留原串——
#: ``104（五卷）`` 与 ``104`` 的等价归一在 drift 侧做）。
_INT_FIELDS = frozenset(
    {"plant_chapter", "max_distance", "cultivation_interval", "last_reinforced"}
)
_FLOAT_FIELDS = frozenset({"subtlety"})


def chapter_int(raw: Any) -> int | None:
    """取值的第一个整数（``107（五卷）``→107、``第 118 章``→118、``ch54``→54）。

    无整数 → ``None``（不造默认值）。
    """
    m = re.search(r"\d+", str(raw))
    return int(m.group()) if m else None


def extract_yaml_block(text: str) -> str:
    """截取 ## hooks 标题到下一个 ## 标题（或文末）之间的 YAML 正文。

    必须停在下一个 ## 标题，否则后续 markdown 表的 | ... | 被 YAML 当块标量。无段返回 ""。
    """
    m = _HOOKS_HEADER_RE.search(text)
    if m is None:
        return ""
    start = m.end() + 1  # 跳过该行换行
    rest = text[start:]
    nxt = _NEXT_HEADER_RE.search(rest)
    body = rest[: nxt.start()] if nxt else rest
    return body.strip()


def _heading_level(line: str) -> int:
    stripped = line.lstrip()
    return len(stripped) - len(stripped.lstrip("#")) if stripped.startswith("#") else 0


def iter_detail_sections(text: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """逐个产出 ``## 详情`` 下的 hook 小节 ``(canon_id, fields)``。

    小节界：同级或更高级标题为止（truth_io._named_section_fields 同一界法）；
    字段取小节内首个冒号列表项（setdefault，先到先得）。无 ``## 详情`` 或
    其下无 hook 小节 → 空迭代。
    """
    m_det = _DETAIL_HEADER_RE.search(text)
    if m_det is None:
        return
    rest = text[m_det.end() :]
    nxt_l2 = re.search(r"^##(?!#)\s*\S", rest, re.MULTILINE)
    block = rest[: nxt_l2.start()] if nxt_l2 else rest

    headings = list(_HOOK_HEADING_BLOCK_RE.finditer(block))
    if not headings:
        return
    lines = block.split("\n")

    def _line_idx(char_offset: int) -> int:
        return block.count("\n", 0, char_offset)

    for hm in headings:
        hid = canon_hook_id(hm.group(2))
        line_idx = _line_idx(hm.start())
        level = len(hm.group(1))
        # content：标题行里首个括号段（钩子名，如 ``### MH01（灵印与「后来者」）``）。
        heading_line = lines[line_idx]
        paren = re.search(r"[（(]([^）)]*)[）)]", heading_line)
        content = paren.group(1).strip() if paren else None

        # 小节止于同级或更高级标题。
        end_line = len(lines)
        for j in range(line_idx + 1, len(lines)):
            lvl = _heading_level(lines[j])
            if lvl and lvl <= level:
                end_line = j
                break

        fields: dict[str, Any] = {}
        for line in lines[line_idx + 1 : end_line]:
            fm = _COLON_BULLET_RE.match(line.strip())
            if fm:
                name = fm.group(1).strip().strip("*").strip()
                value = line.strip()[fm.end() :].strip()
                fields.setdefault(name, value)
        yield hid, {"content": content, **fields}


def _convert_detail_value(key: str, raw: str) -> Any:
    """详情字段值统一转换：state 键归一 + 数值字段转 int/float，不可解析保留原串。"""
    if key == _STATE_FIELD:
        return raw.strip().upper()
    if key in _INT_FIELDS:
        n = chapter_int(raw)
        return n if n is not None else raw
    if key in _FLOAT_FIELDS:
        try:
            return float(raw)
        except ValueError:
            return raw
    return raw


def _parse_detail_records(text: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for hid, fields in iter_detail_sections(text):
        rec: dict[str, Any] = {"id": hid}
        if fields.get("content"):
            rec["content"] = fields["content"]
        for key, raw in fields.items():
            if key == "content":
                continue
            rec[_STATE_KEY if key == _STATE_FIELD else key] = _convert_detail_value(key, raw)
        out.append(rec)
    return out


def has_hook_detail_authority(text: str) -> bool:
    """文件是否携带 ``## 详情`` 权威节（其下至少一个 hook 小节）。

    ``## hooks`` YAML 的存在不由本函数判定（YAML 优先级在 parse_records 路由）。
    """
    return next(iter_detail_sections(text), None) is not None


def has_record_authority(text: str) -> bool:
    """文件是否携带任一记录权威面（``## hooks`` YAML 或 ``## 详情`` hook 小节）。

    跨节漂移核对的闸：两权威面皆无（如创世文件仅 ``## 总览``）时不做核对。
    """
    return _HOOKS_HEADER_RE.search(text) is not None or has_hook_detail_authority(text)


def _parse_body(body: str) -> list[dict[str, Any]]:
    if not body:
        return []
    try:
        data = yaml.safe_load(body)
    except yaml.YAMLError as e:
        # F517 (spec #38): malformed truth YAML becomes a catchable ValueError
        # instead of a bare YAMLError traceback through the audit chain.
        raise ValueError(f"## hooks block YAML invalid: {e}") from e
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError(f"## hooks block 必须解析为列表；实际 {type(data).__name__}")
    out_rows: list[dict[str, Any]] = []
    for i, r in enumerate(data):
        if isinstance(r, dict):
            out_rows.append(r)
        else:
            # F623 (spec #39 T9): discarded rows are disclosed, not silent.
            log.warning("record_row_not_dict_discarded", index=i, row_type=type(r).__name__)
    return out_rows


def parse_records(text: str) -> list[dict[str, Any]]:
    """解析 markdown 全文 → 记录列表（按出现顺序）。

    路由：``## hooks`` YAML 优先（旧格式不变）；否则 ``## 详情`` 小节为记录
    权威面（生产格式）；两者皆无 → ``[]``。
    """
    if _HOOKS_HEADER_RE.search(text):
        return _parse_body(extract_yaml_block(text))
    return _parse_detail_records(text)


def serialize_records(records: list[dict[str, Any]]) -> str:
    """序列化记录为规范 YAML（排序键、unicode）。语义 round-trip 的写侧。"""
    return yaml.safe_dump(
        records, sort_keys=True, allow_unicode=True, default_flow_style=False
    ).strip()
