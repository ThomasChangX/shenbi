"""Tests for the single table-aware pending_hooks parser (SDD #21 R2).

The fixture is a byte-identical copy of the REAL production file
(``tests/fixtures/truth-pending_hooks-ch56.md``, G0.11 mirror-guarded).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from shenbi.pipeline.truth_readers import read_pending_hooks

FIXTURE_PROJECT = Path("tests/fixtures")


def _real_hooks() -> list[dict[str, Any]]:
    # The fixture file lives at tests/fixtures root; read_pending_hooks
    # expects <project>/truth/pending_hooks.md — synthesize the layout.
    import shutil
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        proj = Path(tmp)
        (proj / "truth").mkdir()
        shutil.copyfile(
            FIXTURE_PROJECT / "truth-pending_hooks-ch56.md", proj / "truth" / "pending_hooks.md"
        )
        return read_pending_hooks(proj)


def test_real_file_yields_all_seven_hooks_with_state() -> None:
    """Spec R2 acceptance: the real ch56 file parses to ≥7 records, each with
    a non-None state derived from the lifecycle table's post-state column.
    """
    hooks = _real_hooks()
    assert len(hooks) >= 7
    by_id = {h["id"]: h for h in hooks}
    for hid in ("P0-4", "P0-9", "P0-14", "P0-15", "P0-19", "P0-20", "P0-22"):
        assert hid in by_id, f"missing {hid}"
        assert by_id[hid]["state"], f"{hid} state is None"
    # Lifecycle table post-state wins: P0-4 is TRIGGERED (the presentation
    # column's RELEVANT→TRIGGERED(待track确认) is cross-check only).
    assert by_id["P0-4"]["state"] == "TRIGGERED"
    assert by_id["P0-9"]["state"] == "RELEVANT"


def test_transition_string_normalizes_to_post_state() -> None:
    """RELEVANT→TRIGGERED(待track确认) → TRIGGERED (arrow tail, no annotation)."""
    from shenbi.pipeline.truth_readers import _norm_state

    assert _norm_state("RELEVANT→TRIGGERED(待track确认)") == "TRIGGERED"
    assert _norm_state("RELEVANT -> RESOLVED") == "RESOLVED"
    assert _norm_state("RELEVANT") == "RELEVANT"
    assert _norm_state("??") is None


def test_last_reinforced_upper_bound_and_interval_table() -> None:
    """P0-9 last_reinforced=54 from the interval table (推定), P0-4 = 56."""
    by_id = {h["id"]: h for h in _real_hooks()}
    assert by_id["P0-9"]["last_reinforced"] == 54
    assert by_id["P0-4"]["last_reinforced"] == 56
    # every derived last_reinforced is capped by frontmatter last_chapter=56
    for h in by_id.values():
        if h["last_reinforced"] is not None:
            assert h["last_reinforced"] <= 56


def test_distance_table_supplies_plant_chapter_and_max_distance() -> None:
    """max_distance comes from the 距离上限逼近 table (header-embedded default)."""
    by_id = {h["id"]: h for h in _real_hooks()}
    for hid in ("P0-4", "P0-9", "P0-14"):
        assert by_id[hid]["plant_chapter"] == 44
        assert by_id[hid]["max_distance"] == 14


def test_missing_table_row_yields_none_not_default(tmp_path: Path) -> None:
    """A hook absent from the distance table gets None plant/max_distance —
    never a fabricated default (the table only lists near-cap hooks).
    """
    proj = tmp_path
    (proj / "truth").mkdir()
    (proj / "truth" / "pending_hooks.md").write_text(
        "---\nlast_chapter: 3\n---\n\n"
        "### 本章操作\n\n"
        "| Hook ID | 操作 | 前状态 | 后状态 | 文本位置 |\n"
        "|---------|------|--------|--------|---------|\n"
        "| P0-1 | REINFORCE | RELEVANT | RELEVANT | ch3 |\n",
        encoding="utf-8",
    )
    hooks = read_pending_hooks(proj)
    assert len(hooks) == 1
    h = hooks[0]
    assert h["state"] == "RELEVANT"
    assert h["last_reinforced"] == 3  # REINFORCE row in the latest chapter
    assert h["plant_chapter"] is None
    assert h["max_distance"] is None


def test_missing_file_returns_empty(tmp_path: Path) -> None:
    assert read_pending_hooks(tmp_path) == []


@pytest.mark.parametrize(
    ("consumer", "expected"),
    [
        # G6.7 consumes via the same parser: unresolved = state != RESOLVED.
        ("g67", {"P0-4", "P0-9", "P0-14", "P0-15", "P0-19", "P0-20", "P0-22"}),
    ],
)
def test_g67_consumes_same_records(consumer: str, expected: set[str]) -> None:
    """All consumers (G6.7 / truth_index / chapter_loop) go through
    read_pending_hooks — verified here via one consumer path.
    """
    if consumer == "g67":
        hooks = _real_hooks()
        unresolved = {h["id"] for h in hooks if h["state"] and h["state"] != "RESOLVED"}
        assert unresolved == expected


# --- spec #85 T3: M3 red test (CP family visible to the single parser) ---


def test_m3_cp_visible_to_pending_hooks_reader(tmp_path: Path) -> None:
    """M3: the pending_hooks single parser was blind to CP-family ids
    (legacy alternation keyed ``CP-001`` as ``P-001``). Full tokens must
    come through under their own family.
    """
    from shenbi.pipeline.truth_readers import read_pending_hooks

    p = tmp_path / "proj"
    (p / "truth").mkdir(parents=True)
    (p / "truth" / "pending_hooks.md").write_text(
        "---\nlast_chapter: 5\n---\n"
        "# 总览\n\n| Hook ID | 当前生命周期 | 是否出现 | 文本依据 |\n"
        "|---------|------------|---------|---------|\n"
        "| CP-001（新植钩） | PLANTED | 是 | 段落 |\n"
        "| MH01（旧钩） | RELEVANT | 是 | 段落 |\n",
        encoding="utf-8",
    )
    hooks = read_pending_hooks(p)
    ids = {h["id"] for h in hooks}
    assert "CP-001" in ids
    assert "MH01" in ids
    assert not any(str(i).startswith("P-") for i in ids)


# --- 票 shenbi-core-optimization/13：生产 ## 详情 权威面 → ## 总览 → 旧四表 ---


def _project_with(prod_rel: str, tmp_path: Path) -> Any:
    """把真实生产夹具放进 <proj>/truth/pending_hooks.md 布局。"""
    import shutil

    proj = tmp_path / "proj"
    (proj / "truth").mkdir(parents=True)
    shutil.copyfile(Path("tests/fixtures") / prod_rel, proj / "truth" / "pending_hooks.md")
    return proj


def test_production_detail_format_full_fields(tmp_path: Path) -> None:
    """chapter-118 生产格式: 19 条 hook, state/plant/max/last_reinforced 全非 None
    (含 CP-005/CP-007 = PARTIAL; 第 N 章 → int).
    """
    proj = _project_with("snapshots/chapter-118/truth/pending_hooks.md", tmp_path)
    hooks = read_pending_hooks(proj)
    assert len(hooks) == 19
    by_id = {h["id"]: h for h in hooks}
    assert by_id["CP5"]["state"] == "PARTIAL"
    assert by_id["CP7"]["state"] == "PARTIAL"
    assert by_id["MH1"]["state"] == "RESOLVED"
    for h in hooks:
        for key in ("state", "plant_chapter", "max_distance", "last_reinforced"):
            assert h[key] is not None, f"{h['id']}.{key} is None"
        assert isinstance(h["last_reinforced"], int)
        assert isinstance(h["plant_chapter"], int)
        assert isinstance(h["max_distance"], int)
    assert by_id["MH1"]["last_reinforced"] == 118
    assert by_id["CP5"]["content"] == "码头那顿换来的饭：第一笔码头上的人情"


def test_overview_only_fallback_when_no_details(tmp_path: Path) -> None:
    """无 ## 详情 时回退 ## 总览 派生镜像 (创世 probe13 形态也能读出状态)。"""
    proj = tmp_path / "proj"
    (proj / "truth").mkdir(parents=True)
    (proj / "truth" / "pending_hooks.md").write_text(
        "# 伏笔池\n\n"
        "## 总览\n"
        "| Hook ID（钩子名） | 当前生命周期 | 种植章 | 兑现章（卷） | 类型 |"
        " 微妙度 | max_distance(14) | 升级曲线 |\n"
        "|------|------|------|------|------|------|------|------|\n"
        "| MH01（总览回退钩） | PLANTED | 3 | 20 | RULE | 0.5 | 12 | STAIRCASE |\n",
        encoding="utf-8",
    )
    hooks = read_pending_hooks(proj)
    assert len(hooks) == 1
    h = hooks[0]
    assert h["id"] == "MH1"
    assert h["state"] == "PLANTED"
    assert h["plant_chapter"] == 3
    assert h["max_distance"] == 12
    assert h["last_reinforced"] is None  # 8 列镜像无 last_reinforced 列
    assert h["content"] == "总览回退钩"  # 首列括号段（钩子名）随镜像保留


def test_legacy_four_tables_still_route(tmp_path: Path) -> None:
    """无 ## 详情 且无 ## 总览 的旧四表生产文件 (ch56) 保持既有路由。"""
    proj = _project_with("truth-pending_hooks-ch56.md", tmp_path)
    hooks = read_pending_hooks(proj)
    by_id = {h["id"]: h for h in hooks}
    assert by_id["P0-4"]["state"] == "TRIGGERED"
    assert by_id["P0-4"]["last_reinforced"] == 56
