"""Tests for post-dispatch confidence calibration (spec #33 T1b-2)."""

from __future__ import annotations

from pathlib import Path

from shenbi.pipeline.confidence_calibration import (
    calibrate_and_patch_trend,
    compute_anchor_hit_rate,
    parse_reported_confidence,
    record_anchor_outcome,
)
from shenbi.pipeline.revision_router import MAX_AUTO_REVISIONS, revision_cap_exceeded
from shenbi.pipeline.state import PipelineState


def _anchor_text(project_dir: Path) -> str:
    """The anchors table's text (``""`` when nothing ever wrote it)."""
    path = project_dir / "truth" / "resonance_anchors.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_parse_reported_confidence(tmp_path: Path) -> None:
    report = tmp_path / "audits" / "chapter-5-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(
        "---\nresonance_score: 72\n---\n\n# 报告\n\ncalibration: reported=high\n",
        encoding="utf-8",
    )
    assert parse_reported_confidence(report) == "high"


def test_parse_reported_confidence_missing(tmp_path: Path) -> None:
    report = tmp_path / "audits" / "chapter-5-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text("# 报告，无校准行\n", encoding="utf-8")
    assert parse_reported_confidence(report) is None


def test_hit_rate_from_accumulated_rows(tmp_path: Path) -> None:
    # correct/total = 1/4 high-confidence anchors correct → 0.25 < 0.8.
    for n, high, correct in [(1, 2, 1), (2, 1, 0), (3, 1, 0)]:
        record_anchor_outcome(tmp_path, n, high, correct)
    hr = compute_anchor_hit_rate(tmp_path)
    assert hr is not None
    assert hr.high_confidence == 0.25


def test_hit_rate_cold_start_fail_open(tmp_path: Path) -> None:
    record_anchor_outcome(tmp_path, 1, 2, 1)  # denominator 2 < 3
    assert compute_anchor_hit_rate(tmp_path) is None


def test_record_anchor_outcome_updates_same_key_row(tmp_path: Path) -> None:
    """A chapter's later outcome replaces its earlier row (keyed upsert)."""
    record_anchor_outcome(tmp_path, 1, 0, 0)
    record_anchor_outcome(tmp_path, 1, 4, 3)
    text = _anchor_text(tmp_path)
    assert "| 1 | 4 | 3 |" in text and "| 1 | 0 | 0 |" not in text
    assert sum(ln.startswith("| 1 |") for ln in text.splitlines()) == 1


def test_calibrate_and_patch_trend_downgrades(tmp_path: Path) -> None:
    truth = tmp_path / "truth" / "resonance_trend.md"
    truth.parent.mkdir(parents=True)
    truth.write_text(
        "| chapter | role | d1 | d2 | d3 | d4 | overall | confidence | human |\n"
        "|---|---|---|---|---|---|---|---|---|\n"
        "| 5 | 高潮 | 70 | 65 | 80 | 75 | 72 | high |  |\n",
        encoding="utf-8",
    )
    for n, high, correct in [(1, 2, 0), (2, 1, 0), (3, 1, 0)]:
        record_anchor_outcome(tmp_path, n, high, correct)  # hit rate 0.0
    calibrate_and_patch_trend(tmp_path, 5, "high")
    line = next(
        ln for ln in truth.read_text(encoding="utf-8").splitlines() if ln.startswith("| 5 ")
    )
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    assert cells[7] == "mid"


def test_calibrate_insufficient_history_no_downgrade(tmp_path: Path) -> None:
    truth = tmp_path / "truth" / "resonance_trend.md"
    truth.parent.mkdir(parents=True)
    truth.write_text("| 3 | - | - | - | - | - | 61 | high |  |\n", encoding="utf-8")
    record_anchor_outcome(tmp_path, 1, 1, 0)  # denominator 1 < 3 → fail-open
    calibrate_and_patch_trend(tmp_path, 3, "high")
    assert "| 3 | - | - | - | - | - | 61 | high |  |" in truth.read_text(encoding="utf-8")


def test_calibrate_writes_placeholder_when_row_missing(tmp_path: Path) -> None:
    truth = tmp_path / "truth" / "resonance_trend.md"
    truth.parent.mkdir(parents=True)
    truth.write_text("", encoding="utf-8")
    for n, high, correct in [(1, 2, 0), (2, 1, 0), (3, 1, 0)]:
        record_anchor_outcome(tmp_path, n, high, correct)
    calibrate_and_patch_trend(tmp_path, 4, "high", overall=58)
    text = truth.read_text(encoding="utf-8")
    assert "| 4 |" in text and " mid |" in text


def test_revision_cap():
    assert MAX_AUTO_REVISIONS == 2
    assert not revision_cap_exceeded(0)
    assert not revision_cap_exceeded(2)
    assert revision_cap_exceeded(3)


def test_parse_high_anchor_count(tmp_path: Path) -> None:
    from shenbi.pipeline.chapter_loop import _parse_high_anchor_count

    report = tmp_path / "r.md"
    report.write_text(
        "calibration: reported=high\nanchors: high=4 | 情感落地=L45 | 场景临场感=L12\n",
        encoding="utf-8",
    )
    assert _parse_high_anchor_count(report) == 4
    assert _parse_high_anchor_count(tmp_path / "missing.md") == 0


def test_anchor_row_out_of_range_skipped(tmp_path: Path) -> None:
    from shenbi.pipeline.truth_io import write_truth_file

    write_truth_file(
        tmp_path,
        "resonance_anchors.md",
        "| 1 | 2 | 5 |",
        mode="insert_markdown_row",
        key_field="chapter",
    )
    write_truth_file(
        tmp_path,
        "resonance_anchors.md",
        "| 2 | -1 | 0 |",
        mode="insert_markdown_row",
        key_field="chapter",
    )
    assert compute_anchor_hit_rate(tmp_path) is None  # no valid rows → cold start


def test_anchor_outcome_block_level_cross_signal(tmp_path: Path) -> None:
    """Correct count = anchors whose line falls in a revision-changed region."""
    from shenbi.pipeline.confidence_calibration import (
        record_anchor_outcome_from_report,
    )

    (tmp_path / "chapters").mkdir()
    body = [f"第{i}行" for i in range(1, 21)]
    (tmp_path / "chapters" / "chapter-5-pre-rev.md").write_text(
        "\n".join(body) + "\n", encoding="utf-8"
    )
    # Revision rewrote line 2 only.
    revised = list(body)
    revised[1] = "第二行改写"
    (tmp_path / "chapters" / "chapter-5.md").write_text("\n".join(revised) + "\n", encoding="utf-8")
    report = tmp_path / "r.md"
    report.write_text(
        "calibration: reported=high\nanchors: high=2 | 情感落地=2 | 读者回报=18\n",
        encoding="utf-8",
    )
    record_anchor_outcome_from_report(tmp_path, 5, report, high_anchors=2)
    # Anchor at line 2 sits in the changed region (correct); line 18 is
    # outside the ±5 relocation window (line 2's window ends at 7).
    text = (tmp_path / "truth" / "resonance_anchors.md").read_text(encoding="utf-8")
    assert "| 5 | 2 | 1 |" in text


def test_anchor_outcome_unverifiable_without_backup(tmp_path: Path) -> None:
    from shenbi.pipeline.confidence_calibration import (
        record_anchor_outcome_from_report,
    )

    (tmp_path / "chapters").mkdir(exist_ok=True)
    report = tmp_path / "r.md"
    report.write_text("anchors: high=3 | 情感落地=10\n", encoding="utf-8")
    record_anchor_outcome_from_report(tmp_path, 5, report, high_anchors=3)
    assert "| 5 |" not in _anchor_text(tmp_path)  # 不可核：不写行


def test_anchor_parse_shortfall_denominator_is_parsed_lines(tmp_path: Path) -> None:
    from shenbi.pipeline.confidence_calibration import record_anchor_outcome_from_report

    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-5-pre-rev.md").write_text("a\n", encoding="utf-8")
    (tmp_path / "chapters" / "chapter-5.md").write_text("b\n", encoding="utf-8")
    report = tmp_path / "r.md"
    report.write_text("anchors: high=3 | 情感落地=1\n", encoding="utf-8")  # 1/4 dims
    record_anchor_outcome_from_report(tmp_path, 5, report, high_anchors=3)
    text = (tmp_path / "truth" / "resonance_anchors.md").read_text(encoding="utf-8")
    assert "| 5 | 1 | 1 |" in text  # denominator = parsed lines, not declared high=


def test_anchor_zero_dim_lines_unverifiable(tmp_path: Path) -> None:
    from shenbi.pipeline.confidence_calibration import record_anchor_outcome_from_report

    (tmp_path / "chapters").mkdir()
    report = tmp_path / "r.md"
    report.write_text("anchors: high=2\n", encoding="utf-8")  # no dim lines
    record_anchor_outcome_from_report(tmp_path, 5, report, high_anchors=2)
    assert "| 5 |" not in _anchor_text(tmp_path)  # 不可核：不写行


def test_no_report_unverifiable(tmp_path: Path) -> None:
    from shenbi.pipeline.confidence_calibration import record_anchor_outcome_from_report

    record_anchor_outcome_from_report(tmp_path, 9, tmp_path / "missing.md", high_anchors=2)
    assert "| 9 |" not in _anchor_text(tmp_path)  # 不可核：不写行


def test_unverifiable_pass_keeps_recorded_outcome(tmp_path: Path) -> None:
    """A later unverifiable pass must not clobber a real outcome."""
    from shenbi.pipeline.confidence_calibration import record_anchor_outcome_from_report

    (tmp_path / "chapters").mkdir()
    record_anchor_outcome(tmp_path, 5, 4, 3)
    report = tmp_path / "r.md"
    report.write_text("anchors: high=3 | 情感落地=10\n", encoding="utf-8")
    record_anchor_outcome_from_report(tmp_path, 5, report, high_anchors=3)  # no backup
    assert "| 5 | 4 | 3 |" in _anchor_text(tmp_path)


def test_hit_rate_engages_after_post_revision_reevaluation(tmp_path: Path, monkeypatch) -> None:
    """Three chapters through the real resonance parse. The first parse runs
    before the ``-pre-rev.md`` backup exists (unverifiable, no row); the
    post-revision re-parse records the real outcome, so the accumulated rows
    yield a hit rate instead of a cold start.
    """
    from shenbi.pipeline import chapter_loop as cl

    monkeypatch.setattr(cl, "collect_audit_issues", lambda pd, ch: ([], False))
    chapters = tmp_path / "chapters"
    audits = tmp_path / "audits"
    chapters.mkdir()
    audits.mkdir()
    state = PipelineState.default(project_dir=str(tmp_path))
    body = [f"第{i}行" for i in range(1, 21)]
    for n in (1, 2, 3):
        (chapters / f"chapter-{n}.md").write_text("\n".join(body) + "\n", encoding="utf-8")
        (audits / f"chapter-{n}-resonance.md").write_text(
            "# 共鸣评估\n\n```verdict\n"
            f"**章节**: 第 {n} 章 | **判定**: 通过 (82/100)\n共振: 82/100\n```\n"
            "calibration: reported=high\n"
            "anchors: high=4 | 情感落地=2 | 场景临场感=5 | 文笔质感=9 | 读者回报=18\n",
            encoding="utf-8",
        )
        cl._parse_and_persist_resonance(state, tmp_path, n, source="serial_step")  # 首轮
        assert not (chapters / f"chapter-{n}-pre-rev.md").exists()  # 首轮尚无备份
        cl.route_revision_after_resonance(state, tmp_path, n)  # 路由时才建备份
        revised = list(body)
        revised[1] = "第二行改写"  # 修订只动第 2 行：锚 2、5 命中，9、18 未中
        (chapters / f"chapter-{n}.md").write_text("\n".join(revised) + "\n", encoding="utf-8")
        cl._parse_and_persist_resonance(state, tmp_path, n, source="serial_step")  # 修订后重评

    rows = [
        ln
        for ln in _anchor_text(tmp_path).splitlines()
        if ln.startswith("| ") and ln.split("|")[1].strip().isdigit()
    ]
    assert rows == ["| 1 | 4 | 2 |", "| 2 | 4 | 2 |", "| 3 | 4 | 2 |"]
    hr = compute_anchor_hit_rate(tmp_path)
    assert hr is not None and hr.high_confidence == 0.5
