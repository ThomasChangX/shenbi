"""Unit tests for G6: T3 pipeline check."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from shenbi.gates.g6 import gate_G6


def _result_dict(result: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(result))


class TestG6PipelineCheck:
    def test_emits_valid_json_for_valid_args(self, tmp_path: Path) -> None:
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        result_str = gate_G6("long-form", str(round_dir), str(tmp_path))
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_handles_none_arguments(self) -> None:
        result_str = gate_G6(None, None, None)
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_handles_unknown_pipeline(self, tmp_path: Path) -> None:
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        result_str = gate_G6("nonexistent-pipeline", str(round_dir), None)
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_handles_missing_round_dir(self, tmp_path: Path) -> None:
        result_str = gate_G6("long-form", str(tmp_path / "nope"), None)
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_g67_does_not_nameerror_when_chapters_dir_missing_but_hooks_present(
        self, tmp_path: Path
    ) -> None:
        """Regression: G6.7 referenced `nums` (defined only inside the
        `if ch_dir.exists()` block) and `density` (defined only inside
        `if chapters`). When chapters/ is absent but truth/pending_hooks.md
        exists with max_distance metadata, the gate used to raise NameError.
        After fix: `nums` initializes at outer scope, `density` is Optional.
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        truth_dir = project_dir / "truth"
        truth_dir.mkdir(parents=True)
        (truth_dir / "pending_hooks.md").write_text(
            _table_hooks_md([("P0-1", "RELEVANT", 1, 5)]),
            encoding="utf-8",
        )
        result_str = gate_G6("long-form", str(round_dir), str(project_dir))
        parsed = json.loads(result_str)
        # Strong assertions: gate must complete structured output.
        assert parsed["status"] in {"PASS", "FAIL"}, "gate must complete, not raise"
        assert parsed["gate"] == "G6"
        assert isinstance(parsed["checks"], list)

    def test_g67_density_is_none_when_no_chapters(self, tmp_path: Path) -> None:
        """Regression: density reported as None when chapters/ is absent
        but unresolved hooks exist (so the unresolved-branch runs and
        reads density). Before fix: density was unbound → NameError.
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        truth_dir = project_dir / "truth"
        truth_dir.mkdir(parents=True)
        (truth_dir / "pending_hooks.md").write_text(
            _table_hooks_md([("P0-1", "RELEVANT", 1, 14)]),
            encoding="utf-8",
        )
        result_str = gate_G6("long-form", str(round_dir), str(project_dir))
        parsed = json.loads(result_str)
        assert parsed["status"] in {"PASS", "FAIL"}, "gate must complete, not raise"
        assert parsed["gate"] == "G6"
        checks = parsed["checks"]
        # The G6.7 hook-density check MUST run when truth/pending_hooks.md
        # exists — that's the branch where density was previously unbound.
        g67 = next((c for c in checks if c.get("id") == "G6.7"), None)
        assert g67 is not None, "G6.7 must execute when pending_hooks.md exists"
        assert "density" in g67, "G6.7 must include density field even when chapters absent"
        assert g67["density"] is None, "density must be None when chapters/ is absent"


def _table_hooks_md(rows: list[tuple[str, str, int, int]]) -> str:
    """Build a production-format pending_hooks.md (SDD #21 R2): rows of
    (hook_id, state, plant_chapter, max_distance) rendered as the lifecycle
    + distance tables truth_readers parses.
    """
    lines = [
        "---",
        "last_chapter: 1",
        "---",
        "",
        "### 本章操作",
        "",
        "| Hook ID | 操作 | 前状态 | 后状态 | 文本位置 |",
        "|---------|------|--------|--------|---------|",
    ]
    for hid, state, _, _ in rows:
        lines.append(f"| {hid} | (无操作) | {state} | {state} | ch1 |")
    lines += [
        "",
        "### 距离上限逼近",
        "",
        "| Hook ID | 种植章 | 本章 | elapsed | max_distance | 距上限 | 状态 |",
        "|---------|--------|------|---------|--------------|--------|------|",
    ]
    for hid, _, plant, maxd in rows:
        lines.append(
            f"| {hid} | {plant} | 1 | {1 - plant} | {maxd} | {maxd - (1 - plant)} | SAFE |"
        )
    return "\n".join(lines) + "\n"


def _production_hooks_md(rows: list[tuple[str, str, int, int]]) -> str:
    """Build a production pending_hooks.md (票 13 详情权威面): rows of
    (hook_id, state, plant_chapter, max_distance) rendered as the ``## 总览``
    mirror + ``## 详情`` sections — the format G6.7 reads since ticket 13.
    """
    lines = [
        "## 总览",
        "",
        "| Hook ID（钩子名） | 当前生命周期 | 种植章 | 兑现章（卷） | 类型 | 微妙度 |"
        " max_distance(14) | 升级曲线 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for hid, state, plant, maxd in rows:
        lines.append(
            f"| {hid}（测试钩） | {state} | {plant} |  | MYSTERY | 0.5 | {maxd} | STAIRCASE |"
        )
    lines += ["", "## 详情", ""]
    for hid, state, plant, maxd in rows:
        lines += [
            f"### {hid}（测试钩）",
            "",
            "- type: MYSTERY",
            f"- lifecycle_state: {state}",
            f"- plant_chapter: {plant}",
            f"- max_distance: {maxd}",
            "",
        ]
    return "\n".join(lines) + "\n"


def _make_chapter(parent: Path, num: int, body: str) -> Path:
    ch = parent / "chapters" / f"chapter-{num:03d}.md"
    ch.parent.mkdir(parents=True, exist_ok=True)
    ch.write_text(body, encoding="utf-8")
    return ch


class TestG6ErrorPaths:
    """Gate-level error paths for G6 (PR-52 Step 6).

    G6 reads tests/tiers/deps.json for t3-pipelines min_chapter_ratio and
    derives expected chapter counts from project_dir/novel.json and
    genre-config.json. Default min_ratio is 0.5. With default
    target_word_count=100000 and chapter_word floor 3000, expected ~= 34 and
    min_chapters ~= 17, so any small chapter set triggers G6.1.
    """

    def test_g6_no_chapters_dir_fails(self, tmp_path: Path) -> None:
        """A project_dir with no chapters/ directory -> G6.1:no_chapters_dir."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert result["status"] == "FAIL"
        assert "G6.1:no_chapters_dir" in result["must_fix"]

    def test_g6_below_min_chapter_count_fails(self, tmp_path: Path) -> None:
        """Fewer chapters than min_chapters -> G6.1:count<min reason."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)  # only 1 chapter
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        # G6.1 below-min reason format: "G6.1:{len}<{min}(ceil({expected}*{ratio}))".
        # "(ceil(" is unique to this reason (not present in no_chapters_dir).
        assert any(mf.startswith("G6.1:") and "(ceil(" in mf for mf in result["must_fix"])

    def test_g6_numbering_gap_warns(self, tmp_path: Path) -> None:
        """Chapters 1 and 3 (missing 2) -> G6.2:chapter_gaps."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        _make_chapter(project_dir, 3, "正文内容。" * 400)
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert "G6.2:chapter_gaps" in result["must_fix"]

    def test_g6_g4_failure_on_short_chapter(self, tmp_path: Path) -> None:
        """A chapter under the 3000-char floor fails G4 -> G6.3:{ch.name}."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "短内容。")  # well below floor
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any(mf.startswith("G6.3:") for mf in result["must_fix"])

    def test_g6_high_hook_density_warns(self, tmp_path: Path) -> None:
        """Many hooks across few chapters -> G6.7:high_hook_density (>3/chapter)."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        truth = project_dir / "truth"
        truth.mkdir()
        # 6 hooks / 1 chapter = 6.0 > 3
        rows = [(f"P0-{i}", "RESOLVED", 1, 14) for i in range(1, 7)]
        (truth / "pending_hooks.md").write_text(_table_hooks_md(rows), encoding="utf-8")
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any("G6.7:high_hook_density" in mf for mf in result["must_fix"])

    def test_g6_low_hook_density_warns(self, tmp_path: Path) -> None:
        """One hook across many chapters -> G6.7:low_hook_density (<0.3/chapter)."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        for i in range(1, 9):  # 8 chapters
            _make_chapter(project_dir, i, "正文内容。" * 400)
        truth = project_dir / "truth"
        truth.mkdir()
        (truth / "pending_hooks.md").write_text(
            _table_hooks_md([("P0-1", "RESOLVED", 1, 14)]), encoding="utf-8"
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any("G6.7:low_hook_density" in mf for mf in result["must_fix"])

    def test_g6_hook_max_distance_exceeded_warns(self, tmp_path: Path) -> None:
        """A hook planted early with a long-since-passed max_distance -> G6.7:max_distance_exceeded."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        _make_chapter(project_dir, 10, "正文内容。" * 400)
        truth = project_dir / "truth"
        truth.mkdir()
        (truth / "pending_hooks.md").write_text(
            _table_hooks_md([("P0-1", "RELEVANT", 1, 3)]),  # ch10 - ch1 = 9 > 3
            encoding="utf-8",
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any("G6.7:max_distance_exceeded" in mf for mf in result["must_fix"])

    def test_g67_resolved_hook_not_distance_checked(self, tmp_path: Path) -> None:
        """Review F2 (ticket 13 fix round): a fulfilled (RESOLVED) hook is not
        distance-checked.

        The production format feeds every hook's plant_chapter/max_distance
        into G6.7; a RESOLVED hook's payoff chapter is necessarily far from
        its plant chapter, so the old check flagged the whole table. The
        skill contract applies the distance verdict to unfulfilled hooks
        only (resolved hooks are not recalled).
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        _make_chapter(project_dir, 10, "正文内容。" * 400)
        truth = project_dir / "truth"
        truth.mkdir()
        (truth / "pending_hooks.md").write_text(
            _production_hooks_md([("MH01", "RESOLVED", 1, 3)]),  # ch10 - ch1 = 9 > 3
            encoding="utf-8",
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert not any("G6.7:max_distance_exceeded" in mf for mf in result["must_fix"])

    def test_g67_unfulfilled_hook_still_distance_checked(self, tmp_path: Path) -> None:
        """The same geometry with a PARTIAL (half-fulfilled) hook still reports
        exceeded — the exemption covers fulfilled hooks only.
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        _make_chapter(project_dir, 10, "正文内容。" * 400)
        truth = project_dir / "truth"
        truth.mkdir()
        (truth / "pending_hooks.md").write_text(
            _production_hooks_md([("MH01", "PARTIAL", 1, 3)]),  # ch10 - ch1 = 9 > 3
            encoding="utf-8",
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any("G6.7:max_distance_exceeded" in mf for mf in result["must_fix"])

    def test_g6_unresolved_hooks_reported_in_check(self, tmp_path: Path) -> None:
        """Unresolved hooks surface in the G6.7 check dict (status becomes WARN when the sub-check has must_fix entries)."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        truth = project_dir / "truth"
        truth.mkdir()
        (truth / "pending_hooks.md").write_text(
            _table_hooks_md([("P0-1", "RELEVANT", 1, 14)]), encoding="utf-8"
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        g67 = next(c for c in result["checks"] if c.get("id") == "G6.7")
        assert g67["unresolved"] >= 1

    def test_g6_volume_mismatch_fails(self, tmp_path: Path) -> None:
        """A volume_map defining a range with no matching chapters -> G6.11:no_chapters."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。" * 400)
        outline = project_dir / "outline"
        outline.mkdir()
        (outline / "volume_map.md").write_text(
            "# Volume Map\n\n第一卷 chapters 100-110\n第二卷 chapters 200-210\n",
            encoding="utf-8",
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any(mf.startswith("G6.11:no_chapters") for mf in result["must_fix"])

    def test_g6_ghost_character_detected(self, tmp_path: Path) -> None:
        """A dead character in character_matrix.md who still appears in a chapter -> G6.6."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。老王走了过来。\n")
        truth = project_dir / "truth"
        truth.mkdir()
        (truth / "character_matrix.md").write_text(
            "| 角色 | 状态 |\n| 老王 | 死亡 |\n", encoding="utf-8"
        )
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any(mf.startswith("G6.6:老王") for mf in result["must_fix"])

    def test_g6_sensitive_words_detected(self, tmp_path: Path) -> None:
        """A chapter containing a sensitive-word token -> G6.12:{word}:{ch.name}."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        _make_chapter(project_dir, 1, "正文内容。 台独 。\n")
        result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
        assert any(mf.startswith("G6.12:台独") for mf in result["must_fix"])

    def test_g6_empty_chapters_yield_skip_for_continuity_and_pacing(self) -> None:
        """Empty chapters list -> check_continuity and check_pacing both SKIP.
        Exercised at the extracted-check level (G6.4/G6.5 delegates).
        """
        from shenbi.gates.g6_checks import check_continuity, check_pacing

        cc, cmf = check_continuity([])
        pc, pmf = check_pacing([])
        assert any(c["s"] == "SKIP" and c["id"] == "G6.4" for c in cc)
        assert any(c["s"] == "SKIP" and c["id"] == "G6.5" for c in pc)


def test_g611_passes_with_volume_map_and_no_chapters(tmp_path: Path) -> None:
    """volume_map.md with volume ranges but no chapters/ -> G6.11 PASS with note."""
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    outline = project_dir / "outline"
    outline.mkdir(parents=True)
    (outline / "volume_map.md").write_text("## 第一卷\nchapters 1-10\n", encoding="utf-8")
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    g611 = next((c for c in result["checks"] if c.get("id") == "G6.11"), None)
    assert g611 is not None
    assert g611["note"] == "no chapters/ to verify"


def test_g6_volume_map_no_ranges_skips(tmp_path: Path) -> None:
    """volume_map.md without chapter ranges -> G6.11 SKIP."""
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    outline = project_dir / "outline"
    outline.mkdir(parents=True)
    (outline / "volume_map.md").write_text("## 第一卷\nContent without ranges.\n", encoding="utf-8")
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    g611 = next((c for c in result["checks"] if c.get("id") == "G6.11"), None)
    assert g611 is not None
    assert g611["s"] == "SKIP"


def test_g6_g61_passes_with_sufficient_chapters(tmp_path: Path) -> None:
    """Enough chapters to meet G6.1 min requirement -> G6.1 PASS."""
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    (project_dir / "novel.json").write_text('{"target_word_count": 5000}', encoding="utf-8")
    (project_dir / "genre-config.json").write_text(
        '{"chapter_word": {"default": 5000}}', encoding="utf-8"
    )
    (project_dir / "chapters").mkdir()
    (project_dir / "chapters" / "chapter-001.md").write_text(
        "# 第1章\n\n正文内容。\n", encoding="utf-8"
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    g61 = next((c for c in result["checks"] if c.get("id") == "G6.1"), None)
    assert g61 is not None
    assert g61["s"] == "PASS"


def test_g6_g66_passes_when_no_ghosts(tmp_path: Path) -> None:
    """character_matrix with no dead characters -> G6.6 PASS."""
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()

    (project_dir / "novel.json").write_text('{"target_word_count": 5000}', encoding="utf-8")
    (project_dir / "genre-config.json").write_text(
        '{"chapter_word": {"default": 5000}}', encoding="utf-8"
    )
    (project_dir / "chapters").mkdir()
    (project_dir / "chapters" / "chapter-002.md").write_text(
        "# 第2章\n\n正文内容。\n", encoding="utf-8"
    )
    (project_dir / "chapters" / "chapter-003.md").write_text(
        "# 第3章\n\n正文内容。\n", encoding="utf-8"
    )
    truth = project_dir / "truth"
    truth.mkdir()
    (truth / "character_matrix.md").write_text(
        "| 角色 | 状态 |\n| 主角 | 存活 |\n", encoding="utf-8"
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    g66 = next((c for c in result["checks"] if c.get("id") == "G6.6"), None)
    assert g66 is not None
    assert g66["s"] == "PASS"


def test_g6_volume_boundary_passes_with_chapters(tmp_path: Path) -> None:
    """volume_map.md with ranges and chapters -> G6.11 PASS."""
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "novel.json").write_text('{"target_word_count": 5000}', encoding="utf-8")
    (project_dir / "genre-config.json").write_text(
        '{"chapter_word": {"default": 5000}}', encoding="utf-8"
    )
    ch_dir = project_dir / "chapters"
    ch_dir.mkdir()
    (ch_dir / "chapter-001.md").write_text("正文内容。\n", encoding="utf-8")
    (ch_dir / "chapter-002.md").write_text("正文内容。\n", encoding="utf-8")
    outline = project_dir / "outline"
    outline.mkdir()
    (outline / "volume_map.md").write_text("## 第一卷\nchapters 1-2\n", encoding="utf-8")
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    g611 = next((c for c in result["checks"] if c.get("id") == "G6.11"), None)
    assert g611 is not None
    assert g611["s"] == "PASS"


# ---------------------------------------------------------------------------
# G6.8 / G6.9 / G6.11 branch coverage (PR-56 coverage fill)
# ---------------------------------------------------------------------------


def test_g68_ghost_voice_detected(tmp_path: Path) -> None:
    """A character without a voice_profile who appears in a chapter -> G6.8:ghost_voice.

    Covers the G6.8 ghost-detection branch: name >=2 chars, no voice_profile,
    name substring present in a sampled chapter.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _make_chapter(project_dir, 1, "老王走了过来。正文内容。" * 100)
    char_dir = project_dir / "characters"
    char_dir.mkdir()
    (char_dir / "wang.md").write_text(
        "---\nname: 老王\n---\n\n# 老王\n\n一个配角。\n", encoding="utf-8"
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert any("G6.8:ghost_voice:老王" in mf for mf in result["must_fix"])


def test_g68_catchphrase_not_found_warns(tmp_path: Path) -> None:
    """A catchphrase listed in the card frontmatter and absent from every chapter -> G6.8 WARN."""
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _make_chapter(project_dir, 1, "主角说了一些普通的话。正文内容。" * 100)
    char_dir = project_dir / "characters"
    char_dir.mkdir()
    (char_dir / "hero.md").write_text(
        "---\nname: 主角\nvoice_profile:\n  catchphrases:\n    - 专属口头禅\n---\n",
        encoding="utf-8",
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert _g68_catchphrase_warns(result) == ["主角:catchphrases_not_found_in_chapters"]


def test_g68_voice_profile_pass_when_catchphrase_present(tmp_path: Path) -> None:
    """A net catchphrase present in a chapter -> no G6.8 WARN.

    The card lists the phrase with a trailing note; the note is not part of it.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _make_chapter(project_dir, 1, "主角大喊：必胜口号。正文内容。" * 100)
    char_dir = project_dir / "characters"
    char_dir.mkdir()
    (char_dir / "hero.md").write_text(
        '---\nname: 主角\nvoice_profile:\n  catchphrases:\n    - "必胜口号。（初期）"\n---\n',
        encoding="utf-8",
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert _g68_catchphrase_warns(result) == []
    g68 = [c for c in result["checks"] if c.get("id") == "G6.8"]
    assert any(c.get("s") == "PASS" for c in g68)


_BLANK_NAME_LINES = [
    pytest.param("name:", id="empty"),
    pytest.param("name: null", id="null"),
    pytest.param("name: ~", id="tilde"),
    pytest.param('name: ""', id="empty-quotes"),
    pytest.param('name: "   "', id="blank"),
]


def _voice_project(tmp_path: Path, chapter_body: str, cards: dict[str, str]) -> Path:
    """A project with chapter 1 holding *chapter_body* and the given cards
    under characters/.
    """
    project_dir = tmp_path / "project"
    _make_chapter(project_dir, 1, chapter_body)
    char_dir = project_dir / "characters"
    char_dir.mkdir()
    for filename, text in cards.items():
        (char_dir / filename).write_text(text, encoding="utf-8")
    return project_dir


def _g68_voice(result: dict[str, Any]) -> dict[str, Any]:
    """The G6.8 counters and every G6.8 entry of must_fix."""
    row = next(c for c in result["checks"] if c.get("id") == "G6.8" and "chars_total" in c)
    return {
        "chars_total": row["chars_total"],
        "chars_with_voice": row["chars_with_voice"],
        "ghosts": [mf for mf in result["must_fix"] if mf.startswith("G6.8:")],
    }


def _g68_catchphrase_warns(result: dict[str, Any]) -> list[str]:
    """The reason of every G6.8 catchphrase WARN row."""
    return [
        c["r"]
        for c in result["checks"]
        if c.get("id") == "G6.8"
        and c.get("s") == "WARN"
        and "catchphrases_not_found" in c.get("r", "")
    ]


def _g68_of(tmp_path: Path, chapter_body: str, card: str) -> dict[str, Any]:
    """The gate result for a one-chapter project whose only card is *card*."""
    project_dir = _voice_project(tmp_path, chapter_body, {"hero.md": card})
    return _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))


@pytest.mark.parametrize(
    ("filename", "stem"), [("wu_ming.md", "wu_ming"), ("protagonist.md", "protagonist")]
)
@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_g68_blank_name_addresses_the_character_by_the_file_stem(
    tmp_path: Path, filename: str, stem: str, name_line: str
) -> None:
    """A card whose ``name`` is blank is counted once and addressed by its
    file stem: the ghost-voice entry names the stem, not ``null`` or ``role:``.
    """
    project_dir = _voice_project(
        tmp_path, f"{stem}走了过来。正文内容。" * 100, {filename: f"---\n{name_line}\n---\n"}
    )

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {
        "chars_total": 1,
        "chars_with_voice": 0,
        "ghosts": [f"G6.8:ghost_voice:{stem}:in_chapter-001.md:no_voice_profile"],
    }


def test_g68_counts_each_blank_name_card_once(tmp_path: Path) -> None:
    """Three cards whose name is null are three characters. Keyed by the YAML
    word ``null`` they overwrote each other and counted as one.
    """
    project_dir = _voice_project(
        tmp_path,
        "正文内容。" * 100,
        {f"{stem}.md": "---\nname: null\nrole: major\n---\n" for stem in ("jia", "yi", "bing")},
    )

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {"chars_total": 3, "chars_with_voice": 0, "ghosts": []}


def test_g68_does_not_count_files_that_declare_no_name(tmp_path: Path) -> None:
    """characters/ also holds files that are not character cards, such as a
    relationship map. A file whose frontmatter has no ``name`` key is left out
    of the count; the card next to it is counted.
    """
    project_dir = _voice_project(
        tmp_path,
        "老王走了过来。正文内容。" * 100,
        {
            "wang.md": "---\nname: 老王\n---\n",
            "relationships.md": "# 关系图谱\n",
            "registry.md": "---\ntype: registry\n---\n",
        },
    )

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {
        "chars_total": 1,
        "chars_with_voice": 0,
        "ghosts": ["G6.8:ghost_voice:老王:in_chapter-001.md:no_voice_profile"],
    }


def test_g68_relationship_map_is_not_counted_as_a_character(tmp_path: Path) -> None:
    """characters/relationships.md is the relationship map, not a card, even
    when its frontmatter declares a name: it is left out of both counters and
    out of the catchphrase check. The card next to it is counted.
    """
    project_dir = _voice_project(
        tmp_path,
        "老王走了过来。正文内容。" * 100,
        {
            "wang.md": "---\nname: 老王\n---\n",
            "relationships.md": (
                "---\nname: relationships\nvoice_profile:\n  catchphrases:\n    - 关系暗号\n---\n"
            ),
        },
    )

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {
        "chars_total": 1,
        "chars_with_voice": 0,
        "ghosts": ["G6.8:ghost_voice:老王:in_chapter-001.md:no_voice_profile"],
    }
    assert _g68_catchphrase_warns(result) == []


def test_g68_relationship_map_is_not_read(tmp_path: Path) -> None:
    """The relationship map is skipped before it is read: a damaged one raises
    no card warning, and the gate still concludes.
    """
    project_dir = _voice_project(
        tmp_path, "正文内容。" * 100, {"wang.md": "---\nname: 老王\n---\n"}
    )
    (project_dir / "characters" / "relationships.md").write_bytes("关系图谱".encode("gbk"))

    with capture_logs() as logs:
        result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {"chars_total": 1, "chars_with_voice": 0, "ghosts": []}
    assert not [entry for entry in logs if "relationships.md" in str(entry.get("path", ""))]


_CATCHPHRASE_LIST_STYLES = [
    pytest.param(
        "---\nname: 主角\nvoice_profile:\n  catchphrases:\n    - 这笔我先记下\n---\n",
        id="unquoted-block-list",
    ),
    pytest.param(
        "---\nname: 主角\nvoice_profile:\n  catchphrases: [这笔我先记下]\n---\n",
        id="flow-list",
    ),
    pytest.param(
        '---\nname: 主角\nvoice_profile:\n  catchphrases:\n    - "这笔我先记下"\n---\n\n'
        '他说："今天天气不错。"\n',
        id="quoted-list",
    ),
    pytest.param(
        "---\nname: 主角\nvoice_profile:\n  catchphrases:\n    - 这笔我先记下。（初期）\n---\n",
        id="annotated-entry",
    ),
]


@pytest.mark.parametrize("card", _CATCHPHRASE_LIST_STYLES)
def test_g68_catchphrase_check_reads_the_net_frontmatter_phrase(tmp_path: Path, card: str) -> None:
    """Every list syntax yields the net phrase 这笔我先记下, and nothing else.

    Absent from the chapters, it raises one WARN naming the character; present,
    it raises none. The quoted-list card ends its frontmatter with voice_profile
    and quotes a line in its body. The "absent" chapter repeats that quoted line,
    which must not satisfy the check.
    """
    absent = _g68_of(tmp_path / "absent", '他说："今天天气不错。"正文内容。' * 100, card)
    assert _g68_catchphrase_warns(absent) == ["主角:catchphrases_not_found_in_chapters"]
    assert not any("catchphrases_not_found" in mf for mf in absent["must_fix"])

    present = _g68_of(tmp_path / "present", "主角说：这笔我先记下。正文内容。" * 100, card)
    assert _g68_catchphrase_warns(present) == []
    assert any(c.get("s") == "PASS" for c in present["checks"] if c.get("id") == "G6.8")


def test_g68_findings_capped_uses_the_net_name(tmp_path: Path) -> None:
    """A card whose ``name`` ends with a parenthetical note is listed in
    findings_capped under its net name.
    """
    card = (
        "---\nname: 灯（未出场·末世女主）\nvoice_profile:\n  catchphrases:\n"
        "    - 拿着。\n    - 走吧。\n    - 不贵。\n    - 我先去，你跟不跟？\n---\n"
    )
    project_dir = _voice_project(tmp_path, "灯说：拿着。正文内容。" * 100, {"deng.md": card})

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    row = next(c for c in result["checks"] if c.get("id") == "G6.8" and "chars_total" in c)
    assert row["findings_capped"] == "灯:3/4"
    assert "未出场" not in str(result)


def test_g68_ghost_voice_uses_the_net_name(tmp_path: Path) -> None:
    """A parenthetical card with no voice_profile is a ghost under its net
    name when the prose uses that name.
    """
    project_dir = _voice_project(
        tmp_path,
        "老王走了过来。正文内容。" * 100,
        {"wang.md": "---\nname: 老王（配角）\n---\n一个配角。\n"},
    )

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {
        "chars_total": 1,
        "chars_with_voice": 0,
        "ghosts": ["G6.8:ghost_voice:老王:in_chapter-001.md:no_voice_profile"],
    }


def test_g68_only_parenthetical_name_keeps_the_original_name(tmp_path: Path) -> None:
    """Dropping the note would leave nothing, so the G6.8 list keeps the
    original name.
    """
    project_dir = _voice_project(
        tmp_path,
        "（未出场）走了过来。正文内容。" * 100,
        {"note.md": "---\nname: （未出场）\n---\n"},
    )

    result = _result_dict(gate_G6("long-form", str(tmp_path / "round"), str(project_dir)))

    assert _g68_voice(result) == {
        "chars_total": 1,
        "chars_with_voice": 0,
        "ghosts": ["G6.8:ghost_voice:（未出场）:in_chapter-001.md:no_voice_profile"],
    }


@pytest.mark.parametrize(
    "voice_profile",
    [
        pytest.param(
            'voice_profile:\n  speech_patterns:\n    - "沉默寡言"\n',
            id="no-catchphrases-key",
        ),
        pytest.param(
            'voice_profile:\n  speech_patterns:\n    - "沉默寡言"\n  catchphrases: []\n',
            id="empty-catchphrases",
        ),
    ],
)
def test_g68_no_catchphrase_warn_when_the_card_lists_none(
    tmp_path: Path, voice_profile: str
) -> None:
    """A voice_profile that lists no catchphrases raises no catchphrase WARN.

    The quoted speech pattern is not a catchphrase. The character still counts
    as having a voice.
    """
    card = f"---\nname: 主角\n{voice_profile}---\n"

    result = _g68_of(tmp_path, "正文内容。" * 100, card)

    assert _g68_catchphrase_warns(result) == []
    assert _g68_voice(result) == {"chars_total": 1, "chars_with_voice": 1, "ghosts": []}


def test_g69_world_rule_limit_exceeded(tmp_path: Path) -> None:
    """A chapter violating an upper-bound numerical rule -> G6.9:limit_exceeded.

    Covers the G6.9 constraint-extraction and chapter-scan violation branch.
    rules.md declares 队伍人数 不超过3人; a chapter states 队伍人数 reached 5人.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _make_chapter(project_dir, 1, "队伍人数达到了5人。正文内容。" * 100)
    world = project_dir / "world"
    world.mkdir()
    (world / "rules.md").write_text("# 世界规则\n\n队伍人数：不超过3人。\n", encoding="utf-8")
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert any("G6.9:limit_exceeded" in mf for mf in result["must_fix"])


def test_g69_world_rule_pass_with_constraints_extracted(tmp_path: Path) -> None:
    """rules.md with a constraint no chapter violates -> G6.9 PASS with count.

    Covers the no-violation path and the G6.9 PASS append.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    _make_chapter(project_dir, 1, "队伍人数3人。正文内容。" * 100)
    world = project_dir / "world"
    world.mkdir()
    (world / "rules.md").write_text("# 世界规则\n\n队伍人数：不超过10人。\n", encoding="utf-8")
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    g69 = next((c for c in result["checks"] if c.get("id") == "G6.9"), None)
    assert g69 is not None
    assert g69["s"] == "PASS"
    assert g69["constraints_extracted"] >= 1


def test_g611_missing_ending_hook_on_non_final_volume(tmp_path: Path) -> None:
    """A non-final volume whose last chapter lacks a hook marker -> G6.11:no_ending_hook.

    Covers the nested _ch_num helper and ending-hook check in the G6.11
    volume loop, which only run for non-final volumes.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "novel.json").write_text('{"target_word_count": 5000}', encoding="utf-8")
    (project_dir / "genre-config.json").write_text(
        '{"chapter_word": {"default": 5000}}', encoding="utf-8"
    )
    ch_dir = project_dir / "chapters"
    ch_dir.mkdir()
    # chapter-002 is vol 1's last chapter and contains no hook marker.
    (ch_dir / "chapter-001.md").write_text("正文内容平淡结束。\n", encoding="utf-8")
    (ch_dir / "chapter-002.md").write_text("正文内容平淡结束。\n", encoding="utf-8")
    (ch_dir / "chapter-003.md").write_text("正文内容。\n", encoding="utf-8")
    outline = project_dir / "outline"
    outline.mkdir()
    (outline / "volume_map.md").write_text(
        "## 第一卷\nchapters 1-2\n## 第二卷\nchapters 3-3\n", encoding="utf-8"
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert any("G6.11:no_ending_hook" in mf for mf in result["must_fix"])


def test_g612_detects_sensitive_word_embedded_in_cjk(tmp_path: Path) -> None:
    r"""Sensitive word embedded mid-sentence (no spaces) -> G6.12 finds it.

    Old \w-anchored regex missed this because \w matches CJK in Python's
    Unicode mode. cjk.find_terms uses exact substring match.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    _make_chapter(project_dir, 1, "正文反对台独行径是底线内容\n")
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert any(mf.startswith("G6.12:台独") for mf in result["must_fix"])


def test_g612_dedupes_repeated_sensitive_word_per_chapter(tmp_path: Path) -> None:
    r"""A sensitive word repeated many times in one chapter yields a single
    G6.12 entry for that (term, chapter), not one per occurrence.

    Regression for the find_terms wiring: find_terms returns one TermHit per
    occurrence, so naively extending sw_found blew up the must_fix output.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    _make_chapter(project_dir, 1, ("正文反对台独行径" * 5) + "\n")
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    dupe_hits = [mf for mf in result["must_fix"] if mf.startswith("G6.12:台独")]
    assert len(dupe_hits) == 1


def test_g6_returns_fail_not_crash_when_deps_json_malformed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Malformed deps.json -> G6 returns FAIL JSON, never raises."""

    def boom(_p: object) -> dict[str, object]:
        raise json.JSONDecodeError("bad", "doc", 0)

    monkeypatch.setattr("shenbi.gates.g6.jload", boom)
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    result = _result_dict(gate_G6("long-form", str(round_dir), str(tmp_path)))
    assert result["status"] == "FAIL"


# ---------------------------------------------------------------------------
# D16: G6.10 dead-path canary (spec §5.3)
# ---------------------------------------------------------------------------


def test_g610_not_skipped_when_style_profile_exists(tmp_path: Path) -> None:
    r"""D16 canary: when style/style_profile.md exists, G6.10 runs (not SKIP).

    Regression for the dead path: g6.py used to read ``config/style_profile.md``
    (which the producer never writes) so G6.10 *always* SKIPped. The producer
    (shenbi-style-learning) writes ``style/style_profile.md``. After the fix
    G6.10 must actually execute (PASS/WARN/must_fix) when the file is present
    alongside chapters, instead of dead-SKIPping.
    """
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "novel.json").write_text('{"target_word_count": 5000}', encoding="utf-8")
    (project_dir / "genre-config.json").write_text(
        '{"chapter_word": {"default": 5000}}', encoding="utf-8"
    )
    # A chapter long enough to clear the G4 floor (≥3000 CJK chars).
    _make_chapter(project_dir, 1, "正文内容。" * 400)
    # The canonical style profile with recognizable statistical ranges.
    style_dir = project_dir / "style"
    style_dir.mkdir()
    (style_dir / "style_profile.md").write_text(
        "# 风格画像\n\n## 统计区间\n\n句长: 15-25\n段长: 80-120\n对白占比: 20-40%\n",
        encoding="utf-8",
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    # F713: no conditional-wrapped sentinel — the D16 canary must fail when
    # G6.10 leaves no evidence of execution. Evidence is EITHER a check entry
    # (SKIP/PASS — SKIP still fails below) OR must_fix entries (outliers found:
    # the outlier branch emits mf entries without a check dict).
    g610 = next((c for c in result["checks"] if c.get("id") == "G6.10"), None)
    g610_mf = any(str(x).startswith("G6.10:") for x in result.get("must_fix", []))
    assert g610 is not None or g610_mf, (
        "G6.10 left no execution evidence (neither check entry nor must_fix) — dead path returned"
    )
    # This fixture's blatant outliers take the must_fix-only branch
    # (check_style_consistency emits no check dict on outliers) — pinned.
    # The SKIP-must-not-happen guard for the check-entry branch lives in
    # g610's non-outlier siblings; no unreachable disjunct here.
    assert g610 is None, "outlier fixture should produce must_fix entries only"
    # This fixture's chapter is 4-char sentences / 1600-char paragraphs /
    # 0% dialogue vs the profile's 15-25 / 80-120 / 20-40 — G6.10 must have
    # flagged them (proof the check really reads the profile).
    assert g610_mf, "G6.10 ran but missed blatant outliers in this fixture"


def test_g6_null_target_word_count_falls_back_instead_of_crashing(tmp_path: Path) -> None:
    """Explicit null target_word_count must fall back to the default, not TypeError."""
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    (project_dir / "novel.json").write_text('{"target_word_count": null}', encoding="utf-8")
    (project_dir / "genre-config.json").write_text(
        '{"chapter_word": {"default": 5000}}', encoding="utf-8"
    )
    (project_dir / "chapters").mkdir()
    (project_dir / "chapters" / "chapter-001.md").write_text(
        "# 第1章\n\n正文内容。\n", encoding="utf-8"
    )
    result = _result_dict(gate_G6("long-form", str(round_dir), str(project_dir)))
    assert result["status"] in ("PASS", "FAIL", "WARN")
