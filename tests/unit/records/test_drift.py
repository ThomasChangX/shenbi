from __future__ import annotations

import pytest

from shenbi.gates.shared import PROJECT
from shenbi.records.drift import detect_cross_section_drift, parse_markdown_table
from shenbi.records.parser import parse_records

FIXTURE = PROJECT / "tests" / "fixtures" / "truth-pending_hooks.md"


def test_parse_markdown_table_three_rows() -> None:
    rows = parse_markdown_table(FIXTURE.read_text(encoding="utf-8"))
    assert set(rows) == {"hook-ch1-001", "hook-ch1-002", "hook-ch1-003"}
    assert rows["hook-ch1-001"]["state"] == "PLANTED"
    assert rows["hook-ch1-001"]["type"] == "GENUINE"


def test_no_drift_on_consistent_fixture() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    recs = parse_records(text)
    md = parse_markdown_table(text)
    assert detect_cross_section_drift(recs, md) == []


def test_drift_detected_when_table_value_mismatches_yaml() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    recs = parse_records(text)
    md = parse_markdown_table(text)
    md["hook-ch1-001"]["state"] = "RESOLVED"  # YAML 仍是 PLANTED
    issues = detect_cross_section_drift(recs, md)
    assert any("hook-ch1-001" in i and "state" in i for i in issues)


def test_drift_detected_when_table_id_missing_in_yaml() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    recs = parse_records(text)
    md = parse_markdown_table(text)
    md["hook-ghost"] = {"id": "hook-ghost", "state": "PLANTED"}
    issues = detect_cross_section_drift(recs, md)
    assert any("hook-ghost" in i for i in issues)


def test_no_drift_when_no_active_table() -> None:
    """Init fixture 无活跃表 → drift=[]（md_rows={}）。"""
    init = (PROJECT / "tests" / "fixtures" / "pending-hooks-init.md").read_text(encoding="utf-8")
    assert detect_cross_section_drift(parse_records(init), parse_markdown_table(init)) == []


def test_no_false_drift_on_float_formatting() -> None:
    """Pin the float-format case: YAML 0.8 vs markdown '0.80' must NOT drift."""
    recs = [{"id": "h", "subtlety": 0.8}]  # YAML parses to float 0.8
    md = {"h": {"id": "h", "subtlety": "0.80"}}  # markdown table text "0.80"
    assert detect_cross_section_drift(recs, md) == []


class TestSpec16:
    def test_duplicate_id_first_wins(self):
        """F658: a repeated table id keeps the FIRST row, not a silent overwrite."""
        from shenbi.records.drift import parse_markdown_table

        md = "## 活跃伏笔\n\n| id | title |\n|---|---|\n| F1 | first |\n| F1 | second |\n"
        table = parse_markdown_table(md)
        assert table["F1"]["title"] == "first"


class TestSpec32F649:
    """Short/overflow rows in parse_markdown_table must be handled and disclosed.

    Old behavior: a row with fewer cells than the header kept a *partial* row
    (missing keys silently absent), and overflow cells were silently dropped —
    neither was disclosed. F649: short rows are padded with empty cells (so
    downstream ``_values_equal`` sees an explicit "" and reports real drift),
    and overflow cells are dropped but counted in ``stats["discarded_cells"]``.
    """

    def test_short_row_padded_with_empty_cells(self):
        from shenbi.records.drift import parse_markdown_table

        md = (
            "## 活跃伏笔\n\n"
            "| Hook ID | 类型 | 状态 |\n"
            "|---|---|---|\n"
            "| h1 | GENUINE |\n"  # 状态 cell missing
        )
        table = parse_markdown_table(md)
        assert table["h1"] == {"id": "h1", "type": "GENUINE", "state": ""}

    def test_short_row_empty_cell_surfaces_as_drift(self):
        """The padded "" must not silently equal a real YAML value."""
        from shenbi.records.drift import detect_cross_section_drift, parse_markdown_table

        md = "## 活跃伏笔\n\n| Hook ID | 类型 | 状态 |\n|---|---|---|\n| h1 | GENUINE |\n"
        rows = parse_markdown_table(md)
        recs = [{"id": "h1", "type": "GENUINE", "state": "PLANTED"}]
        issues = detect_cross_section_drift(recs, rows)
        assert any("state" in i for i in issues)

    def test_overflow_cells_dropped_and_counted(self):
        from shenbi.records.drift import parse_markdown_table

        md = (
            "## 活跃伏笔\n\n"
            "| Hook ID | 类型 | 状态 |\n"
            "|---|---|---|\n"
            "| h1 | GENUINE | PLANTED | EXTRA1 | EXTRA2 |\n"
        )
        stats: dict[str, int] = {}
        table = parse_markdown_table(md, stats=stats)
        assert table["h1"] == {"id": "h1", "type": "GENUINE", "state": "PLANTED"}
        assert stats["discarded_cells"] == 2

    def test_well_formed_row_no_discards(self):
        from shenbi.records.drift import parse_markdown_table

        text = FIXTURE.read_text(encoding="utf-8")
        stats: dict[str, int] = {}
        parse_markdown_table(text, stats=stats)
        assert stats["discarded_cells"] == 0


@pytest.mark.c13_regression
def test_yaml_only_id_reported() -> None:
    """F606: reverse direction — a YAML-only id must be reported."""
    from shenbi.records.drift import detect_cross_section_drift

    yaml_records = [{"id": "H-1", "hook": "x"}, {"id": "H-2", "hook": "y"}]
    md_rows = {"H-1": {"id": "H-1", "hook": "x"}}
    issues = detect_cross_section_drift(yaml_records, md_rows)
    assert any("YAML id=H-2" in i for i in issues)


@pytest.mark.c13_regression
def test_duplicate_id_warns() -> None:
    """F607: duplicate markdown id is disclosed (first-wins kept, F658)."""
    from structlog.testing import capture_logs

    from shenbi.records.drift import parse_markdown_table

    md = """## 活跃伏笔

| id | hook |
|---|---|
| H-1 | x |
| H-1 | y |
"""
    with capture_logs() as logs:
        rows = parse_markdown_table(md)
    assert rows["H-1"]["hook"] == "x"  # first wins
    assert any(
        e.get("event") == "duplicate_id_first_wins" and e.get("id") == "H-1"
        for e in logs
        if e.get("log_level") == "warning"
    )


# --- 票 shenbi-core-optimization/13：## 总览 8 列派生镜像交叉核对 ---


class TestOverviewMirror:
    """## 总览 8 列表是 ## 详情 的派生镜像（truth_io.sync_pool_overview_rows
    同一派生方向）：镜像必须与权威记录一致，不一致即 drift。
    """

    @property
    def chapter118_text(self) -> str:
        fixture = (
            PROJECT
            / "tests"
            / "fixtures"
            / "snapshots"
            / "chapter-118"
            / "truth"
            / "pending_hooks.md"
        )
        return fixture.read_text(encoding="utf-8")

    def test_chapter118_mirror_parses_nineteen_rows(self) -> None:
        rows = parse_markdown_table(self.chapter118_text)
        assert len(rows) == 19
        assert {"MH1", "MH4", "CP5", "CP7"} <= set(rows)
        assert rows["CP5"]["state"] == "PARTIAL"

    def test_chapter118_no_false_drift(self) -> None:
        """真实夹具零漂移：含 107 vs 107（五卷） 前导章归一等价（5 处假漂移根因）。"""
        text = self.chapter118_text
        recs = parse_records(text)
        md = parse_markdown_table(text)
        assert detect_cross_section_drift(recs, md) == []

    def test_overview_state_mismatch_detected(self) -> None:
        """改动一条 ## 总览 状态与 ## 详情 不一致 → 检出漂移。"""
        text = self.chapter118_text.replace(
            "| MH04（渠老那几首能唱的调子） | TRIGGERED |",
            "| MH04（渠老那几首能唱的调子） | RESOLVED |",
        )
        assert text != self.chapter118_text  # 替换必须真的命中
        recs = parse_records(text)
        md = parse_markdown_table(text)
        issues = detect_cross_section_drift(recs, md)
        assert any("MH4" in i and "state" in i for i in issues)

    def test_resolve_chapter_volume_suffix_mismatch_detected(self) -> None:
        """兑现章数值真不一致（107（五卷） vs 999）→ 漂移。"""
        text = self.chapter118_text.replace(
            "| MH04（渠老那几首能唱的调子） | TRIGGERED | 6 | 107（五卷） |",
            "| MH04（渠老那几首能唱的调子） | TRIGGERED | 6 | 999（五卷） |",
        )
        assert text != self.chapter118_text
        issues = detect_cross_section_drift(parse_records(text), parse_markdown_table(text))
        assert any("MH4" in i and "resolve_chapter" in i for i in issues)

    def test_genesis_overview_only_skips_cross_section_drift(self) -> None:
        """仅含 ## 总览、无权威节 (## 详情 / ## hooks) → 跳过跨节核对,
        probe13 创世文件在 write_audit 曾产生 16 条假漂移.
        """
        probe13 = (PROJECT / "tests" / "fixtures" / "pending-hooks-probe13.md").read_text(
            encoding="utf-8"
        )
        md = parse_markdown_table(probe13)
        assert md == {}
        assert detect_cross_section_drift(parse_records(probe13), md) == []

    def test_overview_table_without_separator_row_tolerated(self) -> None:
        """无分隔线表（pending-hooks-probe13 形态）在带权威节时照常解析。"""
        text = (
            "---\nlast_chapter: 5\n---\n\n# 伏笔池\n\n"
            "## 总览\n"
            "| Hook ID（钩子名） | 当前生命周期 | 种植章 | 兑现章（卷） | 类型 |"
            " 微妙度 | max_distance(14) | 升级曲线 |\n"
            "| MH01（测试钩） | PLANTED | 3 | 20 | RULE | 0.5 | 12 | STAIRCASE |\n\n"
            "## 详情\n\n### MH01（测试钩）\n\n"
            "- lifecycle_state: PLANTED\n- plant_chapter: 3\n- resolve_chapter: 20\n"
            "- type: RULE\n- subtlety: 0.5\n- max_distance: 12\n"
            "- escalation_curve: STAIRCASE\n"
        )
        rows = parse_markdown_table(text)
        assert set(rows) == {"MH1"}
        assert rows["MH1"]["state"] == "PLANTED"
        assert detect_cross_section_drift(parse_records(text), rows) == []

    def test_non_pool_markdown_untouched(self) -> None:
        """普通 md（无 ## 总览 / ## 活跃伏笔）→ {}，不误读其他表格。"""
        assert parse_markdown_table("# 章\n\n## 段落\n\n| a | b |\n|---|---|\n| 1 | 2 |\n") == {}
