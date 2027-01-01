from __future__ import annotations

import pytest

from shenbi.gates.shared import PROJECT
from shenbi.records.parser import (
    extract_yaml_block,
    parse_records,
    serialize_records,
)

FIXTURE = PROJECT / "tests" / "fixtures" / "truth-pending_hooks.md"
INIT_FIXTURE = PROJECT / "tests" / "fixtures" / "pending-hooks-init.md"
CHAPTER118_FIXTURE = (
    PROJECT / "tests" / "fixtures" / "snapshots" / "chapter-118" / "truth" / "pending_hooks.md"
)


def test_extract_stops_before_next_header() -> None:
    """关键：只截 ## hooks 到下一个 ## 标题；含入后续 markdown 表会令 YAML 崩溃。"""
    body = extract_yaml_block(FIXTURE.read_text(encoding="utf-8"))
    assert "伏笔统计" not in body  # 未越界进入下一段
    assert body != ""


def test_parse_real_fixture_three_records() -> None:
    recs = parse_records(FIXTURE.read_text(encoding="utf-8"))
    assert len(recs) == 3
    assert [r["id"] for r in recs] == ["hook-ch1-001", "hook-ch1-002", "hook-ch1-003"]
    assert recs[0]["state"] == "PLANTED"  # 非 status


def test_parse_empty_init_fixture() -> None:
    assert parse_records(INIT_FIXTURE.read_text(encoding="utf-8")) == []


def test_union_record_keys_are_sixteen() -> None:
    """Fixture ## hooks 16 键（spec New-A/B；亲手核对）。"""
    recs = parse_records(FIXTURE.read_text(encoding="utf-8"))
    keys: set[str] = set()
    for r in recs:
        keys |= set(r.keys())
    assert keys == {
        "id",
        "state",
        "operation",
        "type",
        "dimension",
        "content",
        "subtlety",
        "plant_chapter",
        "cultivation_interval",
        "last_reinforced",
        "max_distance",
        "escalation_curve",
        "depends_on",
        "core_hook",
        "promoted",
        "notes",
    }


def test_semantic_round_trip_on_fixture() -> None:
    """判据 12：parse(serialize(parse(x))) == parse(x)。"""
    text = FIXTURE.read_text(encoding="utf-8")
    once = parse_records(text)
    twice = parse_records("## hooks\n" + serialize_records(once))
    assert once == twice


def test_serialize_preserves_depends_on_list() -> None:
    recs = parse_records(FIXTURE.read_text(encoding="utf-8"))
    out = parse_records("## hooks\n" + serialize_records(recs))
    assert out[0]["depends_on"] == []  # list 不丢


@pytest.mark.c13_regression
def test_non_dict_rows_disclosed() -> None:
    """F623: non-dict elements are WARNed, not silently dropped."""
    from structlog.testing import capture_logs

    from shenbi.records.parser import parse_records

    text = """## hooks
- id: A
  hook: x
- just_a_string
- id: B
  hook: y
"""
    with capture_logs() as logs:
        rows = parse_records(text)
    assert [r["id"] for r in rows] == ["A", "B"]
    assert any(
        e.get("event") == "record_row_not_dict_discarded"
        for e in logs
        if e.get("log_level") == "warning"
    )


# --- 票 shenbi-core-optimization/13：生产 ## 详情 格式为记录权威面 ---


class TestDetailSectionAuthority:
    """生产 truth/pending_hooks.md（## 总览 派生镜像 + ## 详情 记录权威面）。

    真实夹具 chapter-118（19 条 hook；CP-005/CP-007 lifecycle_state=PARTIAL），
    前置：## hooks YAML 缺席时 ## 详情 为权威面。
    """

    def test_chapter118_yields_nineteen_records(self) -> None:
        recs = parse_records(CHAPTER118_FIXTURE.read_text(encoding="utf-8"))
        assert len(recs) == 19
        # canon id：MH-001 ≡ MH01（truth_format.canon_hook_id 单一来源）。
        by_id = {r["id"]: r for r in recs}
        assert {"MH1", "CP5", "CP7"} <= set(by_id)

    def test_lifecycle_state_normalizes_to_state_key(self) -> None:
        by_id = {r["id"]: r for r in parse_records(CHAPTER118_FIXTURE.read_text(encoding="utf-8"))}
        assert by_id["MH1"]["state"] == "RESOLVED"
        assert by_id["CP5"]["state"] == "PARTIAL"
        assert by_id["CP7"]["state"] == "PARTIAL"
        assert "lifecycle_state" not in by_id["MH1"]  # 记录键归一，不留原字段名

    def test_numeric_fields_converted(self) -> None:
        by_id = {r["id"]: r for r in parse_records(CHAPTER118_FIXTURE.read_text(encoding="utf-8"))}
        assert by_id["MH1"]["plant_chapter"] == 4
        assert by_id["MH1"]["max_distance"] == 10
        assert isinstance(by_id["MH1"]["max_distance"], int)
        assert by_id["MH1"]["cultivation_interval"] == 8
        # - last_reinforced: 第 118 章 → int 118
        assert by_id["MH1"]["last_reinforced"] == 118
        assert by_id["CP5"]["subtlety"] == 0.6
        assert isinstance(by_id["CP5"]["subtlety"], float)

    def test_resolve_chapter_keeps_volume_suffix(self) -> None:
        """resolve_chapter 保留原串（104（五卷））；归一化等价在 drift 侧做。"""
        by_id = {r["id"]: r for r in parse_records(CHAPTER118_FIXTURE.read_text(encoding="utf-8"))}
        assert by_id["CP9"]["resolve_chapter"] == "104（五卷）"

    def test_content_from_heading_paren(self) -> None:
        by_id = {r["id"]: r for r in parse_records(CHAPTER118_FIXTURE.read_text(encoding="utf-8"))}
        assert by_id["MH1"]["content"] == "灵印与「后来者」"

    def test_yaml_block_keeps_priority_over_details(self) -> None:
        """## hooks 与 ## 详情 并存时 YAML 优先（既有行为不变）。"""
        text = (
            "## hooks\n\n- id: hook-a\n  state: PLANTED\n\n"
            "## 详情\n\n### MH01（旧格式钩）\n\n- lifecycle_state: TRIGGERED\n"
        )
        recs = parse_records(text)
        assert [r["id"] for r in recs] == ["hook-a"]

    def test_genesis_overview_without_details_yields_empty(self) -> None:
        """probe13 创世文件：仅 ## 总览 + ## 已埋未收（非 ## 详情）→ []。"""
        probe13 = PROJECT / "tests" / "fixtures" / "pending-hooks-probe13.md"
        assert parse_records(probe13.read_text(encoding="utf-8")) == []

    def test_has_hook_detail_authority_routing(self) -> None:
        from shenbi.records.parser import has_hook_detail_authority

        text = CHAPTER118_FIXTURE.read_text(encoding="utf-8")
        assert has_hook_detail_authority(text) is True
        probe13 = PROJECT / "tests" / "fixtures" / "pending-hooks-probe13.md"
        assert has_hook_detail_authority(probe13.read_text(encoding="utf-8")) is False
        assert has_hook_detail_authority("## 详情\n\n### 名无关小节\n") is False
