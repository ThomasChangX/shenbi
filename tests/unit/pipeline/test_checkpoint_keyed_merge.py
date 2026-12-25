"""Byte parity of the checkpoint keyed merge with the per-row reference form.

``_merge_staged_rows_keyed`` used to call ``has_markdown_row`` once per live
row, each call scanning the whole merged table. It now judges each live row
against a key set collected up front. The output must stay byte-identical to
the per-row form, including the corner cases where that form's behaviour is
accidental: a staged snapshot with no (or one) table line, rows without a key
column or with empty keys, a key column that is redefined by the first rows
appended, CRLF and trailing-whitespace rows. :func:`_reference` is the old
algorithm verbatim; every case asserts ``merge == reference``.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from shenbi.pipeline import checkpoint, truth_io
from shenbi.truth_format import split_frontmatter

_merge: Callable[[str, str, str], str] = checkpoint._merge_staged_rows_keyed

_FM = "---\ntype: truth\n---\n\n"


def _reference(staged_text: str, live_text: str, key_field: str) -> str:
    """The per-row form: for every live table row, scan the merged table; upsert when absent."""
    staged_fm, _ = split_frontmatter(staged_text.lstrip())
    live_fm, _ = split_frontmatter(live_text.lstrip())
    if not staged_fm and live_fm:
        staged_text = live_fm.rstrip("\n") + "\n\n" + staged_text.lstrip("\n")
    merged = staged_text
    for line in live_text.split("\n"):
        cells = truth_io.split_table_cells(line)
        if cells is None or truth_io.is_separator_row(cells):
            continue
        if not truth_io.has_markdown_row(merged, line, key_field):
            merged = truth_io.upsert_markdown_row(merged, line, key_field)
    return merged


_HEADER = "| 章节 | 一句话事件 |\n|---|---|---|\n"

_CASES = [
    pytest.param(
        _HEADER + "| 1 | 定稿甲 |\n| 2 | 定稿乙 |\n| 3 | 定稿丙 |\n",
        _HEADER + "| 1 | 旧甲 |\n| 2 | 旧乙 |\n| 3 | 旧丙 |\n| 4 | 仅live |\n",
        "章节",
        id="staged_wins_live_only_appended",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 9 | 第一条 |\n| 9 | 第二条 |\n|  9  | 第三条 |\n| 1 | 旧 |\n",
        "章节",
        id="duplicate_missing_key",
    ),
    pytest.param(
        "| 角色A | 角色B | 关系 |\n|---|---|---|\n| 阿烬 | 沉砚 | 对峙 |\n",
        "| 角色A | 角色B | 关系 |\n|---|---|---|\n| 阿烬 | 沉砚 | 敌对 |\n| 无键行 |\n| 甲 | 乙 |\n",
        "角色A,角色B",
        id="composite_key_and_rows_missing_the_key_column",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "|  | 空键一 |\n|  | 空键二 |\n|   |   |   |\n",
        "章节",
        id="empty_key_cells_append_without_dedup",
    ),
    pytest.param(
        "| 1 | 甲 |\n", _FM + "| 1 | 旧 |\n| 2 | 新 |\n", "章节", id="frontmatter_only_in_live"
    ),
    pytest.param(
        _FM + "| 1 | 甲 |\n", "| 1 | 旧 |\n| 2 | 新 |\n", "章节", id="frontmatter_only_in_staged"
    ),
    pytest.param(
        _FM + "| 1 | 甲 |\n", _FM + "| 1 | 甲 |\n| 2 | 新 |\n", "章节", id="frontmatter_in_both"
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n", _HEADER + "| 1 | 甲 |\n| 1 | 甲 |\n", "章节", id="identical_rows"
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        "| 章节 | 一句话事件 |\n|---|---|\n| 1 | 旧 |\n",
        "章节",
        id="live_reemits_header_and_separator",
    ),
    pytest.param(
        "# 矩阵\n\n正文一段。\n",
        _HEADER + "| 1 | 甲 |\n| 2 | 乙 |\n| 3 | 丙 |\n",
        "章节",
        id="staged_without_any_table_line",
    ),
    pytest.param(
        "| 章节 | 事件 |\n",
        "| x | 事件 |\n| 事件 | y |\n| a | b |\n",
        "事件",
        id="single_table_line_whose_key_column_moves_to_first",
    ),
    pytest.param(
        "| 角色 | 台词 |\n|---|---|\n| 阿烬 | 一句 |\n\n" + _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 1 | 旧 |\n| 2 | 新 |\n",
        "章节",
        id="second_table_is_the_keyed_one",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n| 2 | 乙 | 多一格 |\n",
        _HEADER + "| 3 | 丙 | 多一格 |\n| 2 | 旧 |\n",
        "章节",
        id="ragged_rows",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 1 | 旧稿 |\r\n| 5 | 新行 |\r\n",
        "章节",
        id="crlf_live_rows",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        _HEADER + "| 1 |   旧稿   |\n| 6 |   新行   |\n",
        "章节",
        id="trailing_whitespace_cells",
    ),
    pytest.param(
        _HEADER + "| 1 | 甲 |\n",
        "# 标题\n正文\n- 列表项\n" + _HEADER + "| 7 | 新 |\n## 第8章状态增量\n- 项\n",
        "章节",
        id="live_non_table_lines_are_not_merged",
    ),
    pytest.param(_HEADER, _HEADER + "| 1 | 甲 |\n| 1 | 乙 |\n", "章节", id="header_only_staged"),
    pytest.param("", "| 1 | 甲 |\n| 1 | 乙 |\n| 章节 | x |\n", "章节", id="empty_staged"),
]


@pytest.mark.parametrize(("staged", "live", "key"), _CASES)
def test_merge_matches_the_per_row_form(staged: str, live: str, key: str) -> None:
    assert _merge(staged, live, key) == _reference(staged, live, key)


_LINES = [
    "| 章节 | 事件 |",
    "| 事件 | 章节 |",
    "| 角色A | 角色B | 关系 |",
    "|---|---|---|",
    "| --- | --- |",
    "| --- | --- | --- |",
    "| 章节 | 事件 |",  # repeated header line
    "| 第1章 | 甲 |",
    "| 第1章 | 乙 |",
    "| 第 1 章 | 丙 |",
    "| 第2章 |",
    "| 第2章 | 丁 | 戊 |",
    "|  | 空 |",
    "|   |   |   |",
    "| 角色A | 角色B |",
    "| 阿烬 | 沉砚 | 对峙 |",
    "| 阿烬 | 沉砚 | 敌对 |",
    "| 阿烬 | 沉砚 |",
    "",
    "# 标题",
    "## 第3章状态增量",
    "正文一行",
    "- bullet: x",
    "---",
    "type: truth",
]
_texts = st.lists(st.sampled_from(_LINES), min_size=0, max_size=14).map("\n".join)
_keys = st.sampled_from(["章节", "事件", "角色A,角色B", "关系"])


@given(staged=_texts, live=_texts, key=_keys)
@settings(max_examples=400)
@pytest.mark.property
def test_merge_matches_the_per_row_form_on_random_tables(staged: str, live: str, key: str) -> None:
    assert _merge(staged, live, key) == _reference(staged, live, key)
