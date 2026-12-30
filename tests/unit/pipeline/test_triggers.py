"""Tests for the complete trigger system (spec sections 6.4-6.6).

Wave 3 Task 6. The trigger system determines which periodic/conditional
skills fire after each chapter completes:

- Arc-cycle (ch%12): memory-distill L2, score-arc, style-learning
- Stratum-cycle (ch%36): memory-distill L4 (first), score-stratum (second) [I14]
- Volume boundary: foreshadowing-resolve, volume-consolidation L3, score-volume,
  review-arc-payoff, memory-distill L5, style-learning, drift-guidance,
  volume expansion (section 6.5)
- Book closure (last chapter): transition to Phase 3
- Genre-config update (section 6.6): drift >= 3 warnings

Write-order constraint [I14]: when ch%36 and volume_boundary both fire,
memory-distill L4 writes data fields first, then score-stratum writes
diagnostic fields. Enforced by the ordered step list.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from shenbi.pipeline._shared import read_volume_boundaries
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.state import (
    CheckpointType,
    PipelineState,
)
from shenbi.pipeline.triggers import (
    DRIFT_THRESHOLD,
    STRATUM_INTERVAL,
    STYLE_INTERVAL,
    TRIGGER_STEPS,
    TriggerResult,
    TriggerStep,
    check_genre_config_drift,
    check_triggers,
    get_trigger_steps,
    is_volume_boundary,
    run_triggered_skills,
    volume_snapshot_pending,
)

# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------


def _make_volume_map(project_dir: Path, boundaries: list[int]) -> Path:
    """Create a volume_map.md with given boundary chapter numbers.

    boundaries is a list of last-chapter numbers per volume, e.g.
    [24, 48, 67] means volume 1 ends at ch 24, volume 2 at ch 48,
    volume 3 at ch 67.
    """
    outline = project_dir / "outline"
    outline.mkdir(parents=True, exist_ok=True)
    vm = outline / "volume_map.md"
    lines = ["# Volume Map", ""]
    start = 1
    for i, end in enumerate(boundaries, 1):
        lines.append(f"## Volume {i}")
        lines.append(f"- Chapter Start: {start}")
        lines.append(f"- Chapter End: {end}")
        lines.append("")
        start = end + 1
    vm.write_text("\n".join(lines), encoding="utf-8")
    return vm


def _make_audit_drift(project_dir: Path, warning: str, count: int) -> Path:
    """Create audit_drift.md with repeated warnings."""
    truth = project_dir / "truth"
    truth.mkdir(parents=True, exist_ok=True)
    drift = truth / "audit_drift.md"
    lines = ["# Audit Drift", ""]
    for ch in range(1, count + 1):
        lines.append(f"## Chapter {ch}")
        # Real writer format (compute_drift._append_audit, F375 spec #27):
        # ``- [{kind}] {dim}: {detail}``
        lines.append(f"- [below_mean_2sigma] {warning} (ch{ch})")
        lines.append("")
    drift.write_text("\n".join(lines), encoding="utf-8")
    return drift


# ---------------------------------------------------------------------------
# TriggerResult defaults
# ---------------------------------------------------------------------------


class TestTriggerResultDefaults:
    def test_all_false_by_default(self):
        r = TriggerResult()
        assert not r.l2_distill
        assert not r.l4_distill
        assert not r.volume_boundary
        assert not r.style_learning
        assert not r.book_closure
        assert not r.score_arc
        assert not r.score_stratum
        assert not r.score_volume
        assert not r.genre_config_update

    def test_any_returns_true_if_any_flag_set(self):
        assert not TriggerResult().any_triggered()
        assert TriggerResult(l2_distill=True).any_triggered()
        assert TriggerResult(book_closure=True).any_triggered()


# ---------------------------------------------------------------------------
# check_triggers: deterministic flag detection (spec section 6.4)
# ---------------------------------------------------------------------------


class TestCheckTriggersArc:
    """ch%12 triggers: l2_distill, score_arc, style_learning."""

    def test_ch12_l2(self):
        r = check_triggers(PipelineState.default("/x"), chapter=12, total_chapters=67)
        assert r.l2_distill
        assert r.style_learning

    def test_ch12_score_arc(self):
        r = check_triggers(PipelineState.default("/x"), chapter=12, total_chapters=67)
        assert r.score_arc

    def test_ch12_not_l4(self):
        r = check_triggers(PipelineState.default("/x"), chapter=12, total_chapters=67)
        assert not r.l4_distill

    def test_ch24_also_l2(self):
        r = check_triggers(PipelineState.default("/x"), chapter=24, total_chapters=67)
        assert r.l2_distill
        assert r.score_arc

    def test_ch11_no_arc_triggers(self):
        r = check_triggers(PipelineState.default("/x"), chapter=11, total_chapters=67)
        assert not r.l2_distill
        assert not r.score_arc
        assert not r.style_learning


class TestCheckTriggersStratum:
    """ch%36 triggers: l4_distill, score_stratum (also fires arc triggers)."""

    def test_ch36_l4(self):
        r = check_triggers(PipelineState.default("/x"), chapter=36, total_chapters=67)
        assert r.l4_distill

    def test_ch36_score_stratum(self):
        r = check_triggers(PipelineState.default("/x"), chapter=36, total_chapters=67)
        assert r.score_stratum

    def test_ch36_also_arc(self):
        # 36 % 12 == 0, so arc triggers also fire
        r = check_triggers(PipelineState.default("/x"), chapter=36, total_chapters=67)
        assert r.l2_distill
        assert r.score_arc

    def test_ch12_not_stratum(self):
        r = check_triggers(PipelineState.default("/x"), chapter=12, total_chapters=67)
        assert not r.score_stratum


class TestCheckTriggersClosure:
    """book_closure fires at the last chapter."""

    def test_last_chapter_closure(self):
        r = check_triggers(PipelineState.default("/x"), chapter=67, total_chapters=67)
        assert r.book_closure

    def test_not_last_chapter(self):
        r = check_triggers(PipelineState.default("/x"), chapter=66, total_chapters=67)
        assert not r.book_closure

    def test_past_last_chapter(self):
        r = check_triggers(PipelineState.default("/x"), chapter=68, total_chapters=67)
        assert r.book_closure


class TestCheckTriggersVolumeBoundary:
    """volume_boundary detection from outline/volume_map.md."""

    def test_volume_boundary_detected(self, tmp_path):
        _make_volume_map(tmp_path, [24, 48, 67])
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=24, total_chapters=67)
        assert r.volume_boundary
        assert r.score_volume
        assert r.style_learning

    def test_not_volume_boundary(self, tmp_path):
        _make_volume_map(tmp_path, [24, 48, 67])
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=23, total_chapters=67)
        assert not r.volume_boundary

    def test_second_volume_boundary(self, tmp_path):
        _make_volume_map(tmp_path, [24, 48, 67])
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=48, total_chapters=67)
        assert r.volume_boundary

    def test_no_volume_map_no_boundary(self, tmp_path):
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=24, total_chapters=67)
        assert not r.volume_boundary


# ---------------------------------------------------------------------------
# Volume boundary parser
# ---------------------------------------------------------------------------


class TestReadVolumeBoundaries:
    def test_parse_markdown_sections(self, tmp_path):
        _make_volume_map(tmp_path, [24, 48, 67])
        boundaries = read_volume_boundaries(tmp_path)
        assert 24 in boundaries
        assert 48 in boundaries
        assert 67 in boundaries

    def test_missing_file_returns_empty(self, tmp_path):
        boundaries = read_volume_boundaries(tmp_path)
        assert len(boundaries) == 0

    def test_is_volume_boundary_direct(self, tmp_path):
        _make_volume_map(tmp_path, [24, 48, 67])
        assert is_volume_boundary(24, tmp_path)
        assert not is_volume_boundary(23, tmp_path)


# ---------------------------------------------------------------------------
# Genre-config drift detection (spec section 6.6)
# ---------------------------------------------------------------------------


class TestGenreConfigDrift:
    def test_drift_at_threshold(self, tmp_path):
        _make_audit_drift(tmp_path, "fatigue_word: XYZ", DRIFT_THRESHOLD)
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=37, total_chapters=67)
        assert r.genre_config_update

    def test_drift_below_threshold(self, tmp_path):
        _make_audit_drift(tmp_path, "fatigue_word: XYZ", DRIFT_THRESHOLD - 1)
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=37, total_chapters=67)
        assert not r.genre_config_update

    def test_drift_disabled_by_config(self, tmp_path):
        _make_audit_drift(tmp_path, "fatigue_word: XYZ", DRIFT_THRESHOLD)
        state = PipelineState.default(str(tmp_path))
        state.config.genre_config_update_on_drift = False
        r = check_triggers(state, chapter=37, total_chapters=67)
        assert not r.genre_config_update

    def test_drift_different_warnings_dont_count(self, tmp_path):
        truth = tmp_path / "truth"
        truth.mkdir(parents=True, exist_ok=True)
        drift = truth / "audit_drift.md"
        lines = ["# Audit Drift", ""]
        for ch, w in enumerate(["A", "B", "C"], 1):
            lines.append(f"## Chapter {ch}")
            lines.append(f"- warning: {w}")
            lines.append("")
        drift.write_text("\n".join(lines), encoding="utf-8")
        state = PipelineState.default(str(tmp_path))
        r = check_triggers(state, chapter=4, total_chapters=67)
        assert not r.genre_config_update

    def test_check_genre_config_drift_direct(self, tmp_path):
        _make_audit_drift(tmp_path, "fatigue_word: XYZ", DRIFT_THRESHOLD)
        assert check_genre_config_drift(tmp_path)

    def test_no_drift_file(self, tmp_path):
        assert not check_genre_config_drift(tmp_path)


# ---------------------------------------------------------------------------
# Trigger step table + execution order (spec section 6.4, [I14])
# ---------------------------------------------------------------------------


class TestTriggerSteps:
    def test_arc_steps_present(self):
        steps = get_trigger_steps(
            TriggerResult(l2_distill=True, score_arc=True, style_learning=True)
        )
        skills = [s.skill for s in steps]
        assert "shenbi-memory-distill" in skills
        assert "shenbi-score-arc" in skills
        assert "shenbi-style-learning" in skills

    def test_volume_steps_present(self):
        r = TriggerResult(volume_boundary=True, score_volume=True, style_learning=True)
        steps = get_trigger_steps(r)
        skills = [s.skill for s in steps]
        assert "shenbi-foreshadowing-resolve" in skills
        assert "shenbi-volume-consolidation" in skills
        assert "shenbi-score-volume" in skills
        assert "shenbi-review-arc-payoff" in skills
        assert "shenbi-drift-guidance" in skills

    def test_style_learning_position_in_volume_block(self):
        """Spec section 6.4: score-volume -> memory-distill L5 ->
        style-learning -> drift-guidance. Style-learning must sit inside the
        volume block (not before it) and fire exactly once.
        """
        r = TriggerResult(volume_boundary=True, score_volume=True, style_learning=True)
        steps = get_trigger_steps(r)
        skills = [s.skill for s in steps]
        # Exactly one style-learning run, at the volume-block position.
        assert skills.count("shenbi-style-learning") == 1
        score_vol_idx = next(i for i, s in enumerate(steps) if s.skill == "shenbi-score-volume")
        l5_idx = next(
            i for i, s in enumerate(steps) if s.skill == "shenbi-memory-distill" and "L5" in s.mode
        )
        style_idx = next(i for i, s in enumerate(steps) if s.skill == "shenbi-style-learning")
        drift_idx = next(i for i, s in enumerate(steps) if s.skill == "shenbi-drift-guidance")
        assert score_vol_idx < l5_idx < style_idx < drift_idx

    def test_arc_style_learning_suppressed_at_volume_boundary(self):
        """At a volume boundary the periodic (arc) style-learning entry is
        suppressed in favor of the volume-block entry, so it never runs twice.
        """
        r = TriggerResult(
            volume_boundary=True,
            score_volume=True,
            style_learning=True,
            l2_distill=True,
            score_arc=True,
        )
        steps = get_trigger_steps(r)
        assert [s.skill for s in steps].count("shenbi-style-learning") == 1

    def test_volume_expansion_skills_present(self):
        r = TriggerResult(volume_boundary=True)
        steps = get_trigger_steps(r)
        skills = [s.skill for s in steps]
        assert "shenbi-character-design" in skills
        assert "shenbi-faction-builder" in skills
        assert "shenbi-location-builder" in skills
        assert "shenbi-relationship-map" in skills
        assert "shenbi-plot-thread-weaver" in skills

    def test_empty_result_no_steps(self):
        assert get_trigger_steps(TriggerResult()) == []

    def test_genre_config_step_present(self):
        r = TriggerResult(genre_config_update=True)
        steps = get_trigger_steps(r)
        skills = [s.skill for s in steps]
        assert "shenbi-genre-config" in skills


class TestWriteOrderI14:
    """[I14]: memory-distill L4 before score-stratum when both fire."""

    def test_l4_before_stratum(self):
        r = TriggerResult(
            l2_distill=True,
            l4_distill=True,
            score_arc=True,
            score_stratum=True,
            style_learning=True,
        )
        steps = get_trigger_steps(r)
        l4_idx = next(
            i for i, s in enumerate(steps) if s.skill == "shenbi-memory-distill" and "L4" in s.mode
        )
        stratum_idx = next(i for i, s in enumerate(steps) if s.skill == "shenbi-score-stratum")
        assert l4_idx < stratum_idx

    def test_l2_before_arc(self):
        r = TriggerResult(l2_distill=True, score_arc=True, style_learning=True)
        steps = get_trigger_steps(r)
        l2_idx = next(
            i for i, s in enumerate(steps) if s.skill == "shenbi-memory-distill" and "L2" in s.mode
        )
        arc_idx = next(i for i, s in enumerate(steps) if s.skill == "shenbi-score-arc")
        assert l2_idx < arc_idx


class TestTriggerStepDataclass:
    def test_defaults(self):
        s = TriggerStep("shenbi-test")
        assert s.skill == "shenbi-test"
        assert s.mode == ""
        assert s.output_path == ""
        assert s.requires_g3 is False


# ---------------------------------------------------------------------------
# run_triggered_skills: execution with mock dispatch + gates
# ---------------------------------------------------------------------------


class TestRunTriggeredSkills:
    @pytest.fixture(autouse=True)
    def _progress_for_g3(self, tmp_path):
        """F408: G3 is fail-closed without progress.json; the real flow records
        skill completions before G3 runs, so tests pre-create it.
        """
        (tmp_path / "progress.json").write_text(
            json.dumps(
                {
                    "current_scorer_agent": "fixture-scorer",
                    "agent_trace": {"shenbi-score-arc": "fixture-generator"},
                }
            ),
            encoding="utf-8",
        )

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_executes_all_arc_steps(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(l2_distill=True, score_arc=True, style_learning=True)
        run_triggered_skills(state, tmp_path, 12, result)
        assert mock_disp.call_count == 3

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_g3_for_scoring_skills(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        # F408: G3 is fail-closed without progress.json — real flow records
        # completions before G3 runs, so the fixture pre-creates it.
        (tmp_path / "progress.json").write_text(
            json.dumps(
                {
                    "current_scorer_agent": "fixture-scorer",
                    "agent_trace": {"shenbi-score-arc": "fixture-generator"},
                }
            ),
            encoding="utf-8",
        )
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(score_arc=True, l2_distill=True, style_learning=True)
        run_triggered_skills(state, tmp_path, 12, result)
        assert mock_disp.call_count == 3
        assert mock_g4.call_count == 3

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_volume_boundary_checkpoint(self, mock_g4, mock_disp, tmp_path):
        """Volume boundary raises a checkpoint but does NOT dispatch the
        snapshot -- that is deferred to the caller post-review (Important #2).
        """
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(volume_boundary=True, score_volume=True, style_learning=True)
        raised = run_triggered_skills(state, tmp_path, 24, result)
        assert raised is True
        assert state.pending_checkpoint.type == CheckpointType.VOLUME_BOUNDARY
        # snapshot-manage must NOT have been dispatched before the review.
        dispatched = [c.args[0] for c in mock_disp.call_args_list]
        assert "shenbi-snapshot-manage" not in dispatched
        assert volume_snapshot_pending(state)

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_volume_snapshot_pending_clears_after_review(self, mock_g4, mock_disp, tmp_path):
        """volume_snapshot_pending flips to False once the checkpoint clears."""
        from shenbi.pipeline.machine import clear_checkpoint
        from shenbi.pipeline.state import ReviewDecision

        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(volume_boundary=True, score_volume=True, style_learning=True)
        run_triggered_skills(state, tmp_path, 24, result)
        assert volume_snapshot_pending(state)
        clear_checkpoint(state, ReviewDecision.APPROVE)
        assert not volume_snapshot_pending(state)

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_no_checkpoint_for_non_volume(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(l2_distill=True, score_arc=True, style_learning=True)
        raised = run_triggered_skills(state, tmp_path, 12, result)
        assert raised is True  # I1: True = all skills succeeded (no checkpoint)
        assert state.pending_checkpoint.type == CheckpointType.NONE

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_dispatch_failure_returns_false(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(False, 1, "", "error")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(l2_distill=True)
        raised = run_triggered_skills(state, tmp_path, 12, result)
        assert raised is False

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_g4_failure_returns_false(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "FAIL"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(l2_distill=True)
        raised = run_triggered_skills(state, tmp_path, 12, result)
        assert raised is False

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_no_triggers_no_dispatch(self, mock_g4, mock_disp, tmp_path):
        state = PipelineState.default(str(tmp_path))
        run_triggered_skills(state, tmp_path, 5, TriggerResult())
        assert mock_disp.call_count == 0


# ---------------------------------------------------------------------------
# Total chapters recompute (R2, 2026-08-15): unified to _shared.update_total_chapters
# := max(read_volume_boundaries()) — supersedes the sum(章节数) semantics.
# ---------------------------------------------------------------------------


class TestTotalChaptersRecompute:
    """Tests the delegated _update_total_chapters (max-boundaries semantics)."""

    def test_update_total_chapters_updates_novel_json(self, tmp_path):
        """_update_total_chapters writes max(boundaries) to novel.json."""
        import json

        from shenbi.pipeline.state import PipelineState
        from shenbi.pipeline.triggers import _update_total_chapters

        vmap = tmp_path / "outline"
        vmap.mkdir(parents=True)
        (vmap / "volume_map.md").write_text("## V1\nChapter End: 18\n")

        novel = {"total_chapters": 5, "title": "Test"}
        (tmp_path / "novel.json").write_text(json.dumps(novel))

        state = PipelineState.default(str(tmp_path))
        _update_total_chapters(state)

        updated = json.loads((tmp_path / "novel.json").read_text())
        assert updated["total_chapters"] == 18
        assert updated["title"] == "Test"  # preserved

    def test_update_total_chapters_no_boundaries_no_write(self, tmp_path):
        """No parseable boundaries -> no write, no crash."""
        import json

        from shenbi.pipeline.state import PipelineState
        from shenbi.pipeline.triggers import _update_total_chapters

        (tmp_path / "outline").mkdir(parents=True)
        (tmp_path / "novel.json").write_text(json.dumps({"total_chapters": 5}))
        state = PipelineState.default(str(tmp_path))
        _update_total_chapters(state)
        updated = json.loads((tmp_path / "novel.json").read_text())
        assert updated["total_chapters"] == 5  # unchanged


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


class TestConstants:
    def test_style_interval(self):
        assert STYLE_INTERVAL == 12

    def test_stratum_interval(self):
        assert STRATUM_INTERVAL == 36

    def test_drift_threshold(self):
        assert DRIFT_THRESHOLD == 3

    def test_trigger_steps_table_not_empty(self):
        assert len(TRIGGER_STEPS) > 0


class TestGenreConfigGovernanceWiring:
    FIXTURE = Path(__file__).parents[2] / "fixtures" / "genre-config-example.json"

    def _seed_old(self, tmp_path):
        cfg = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        cfg["audit_dimensions"]["texture"] = True
        (tmp_path / "genre-config.json").write_text(json.dumps(cfg), encoding="utf-8")
        return cfg

    @patch("shenbi.pipeline.triggers.run_gate_g4")
    @patch("shenbi.pipeline.triggers.dispatch_skill")
    def test_rejected_update_rolls_back(self, mock_disp, mock_g4, tmp_path):
        cfg = self._seed_old(tmp_path)
        bad = copy.deepcopy(cfg)
        bad["audit_dimensions"]["texture"] = False
        # sidecar 存在但 rationale < 50 字（真实 skill 输出形态）
        sidecar = {
            "$schema": "shenbi-decisions-v1",
            "skill": "shenbi-genre-config",
            "selections": [
                {
                    "target": "audit_dimensions.texture",
                    "selected": ["disabled"],
                    "basis": "manual_override",
                    "rationale": "太短了",
                }
            ],
            "produced_at": "2026-08-29T00:00:00",
        }

        def fake_dispatch(skill, project_dir, prompt, **kwargs):
            (Path(project_dir) / "genre-config.json").write_text(json.dumps(bad), encoding="utf-8")
            (Path(project_dir) / "genre-config-decisions.json").write_text(
                json.dumps(sidecar), encoding="utf-8"
            )
            return DispatchResult(True, 0, "ok", "")

        mock_disp.side_effect = fake_dispatch
        mock_g4.return_value = {"status": "PASS", "checks": []}
        result = TriggerResult(genre_config_update=True)
        state = PipelineState.default(str(tmp_path))
        ok = run_triggered_skills(state, tmp_path, chapter=6, result=result)
        assert ok is False
        assert state.last_trigger_failure is not None
        assert state.last_trigger_failure["stage"] == "governance"
        now = json.loads((tmp_path / "genre-config.json").read_text(encoding="utf-8"))
        assert now["audit_dimensions"]["texture"] is True
        assert not (tmp_path / "config-change-log.jsonl").exists()
        assert not (tmp_path / "genre-config-decisions.json").exists()

    @patch("shenbi.pipeline.triggers.run_gate_g4")
    @patch("shenbi.pipeline.triggers.dispatch_skill")
    def test_sidecar_missing_rolls_back(self, mock_disp, mock_g4, tmp_path):
        cfg = self._seed_old(tmp_path)
        bad = copy.deepcopy(cfg)
        bad["audit_dimensions"]["texture"] = False

        def fake_dispatch(skill, project_dir, prompt, **kwargs):
            (Path(project_dir) / "genre-config.json").write_text(json.dumps(bad), encoding="utf-8")
            return DispatchResult(True, 0, "ok", "")

        mock_disp.side_effect = fake_dispatch
        mock_g4.return_value = {"status": "PASS", "checks": []}
        result = TriggerResult(genre_config_update=True)
        state = PipelineState.default(str(tmp_path))
        ok = run_triggered_skills(state, tmp_path, chapter=6, result=result)
        assert ok is False
        now = json.loads((tmp_path / "genre-config.json").read_text(encoding="utf-8"))
        assert now["audit_dimensions"]["texture"] is True
        assert not (tmp_path / "config-change-log.jsonl").exists()

    @patch("shenbi.pipeline.triggers.run_gate_g4")
    @patch("shenbi.pipeline.triggers.dispatch_skill")
    def test_valid_update_appends_trail(self, mock_disp, mock_g4, tmp_path):
        cfg = self._seed_old(tmp_path)
        good = copy.deepcopy(cfg)
        good["audit_dimensions"]["texture"] = False
        sidecar = {
            "$schema": "shenbi-decisions-v1",
            "skill": "shenbi-genre-config",
            "selections": [
                {
                    "target": "audit_dimensions.texture",
                    "selected": ["disabled"],
                    "basis": "manual_override",
                    "rationale": "替代检测机制说明：停用 texture 自动审计后改为每卷手动感官密度复查，复查按既定 checklist 逐项执行并在 audits 目录留痕，复查结果进入卷级复盘",
                }
            ],
            "produced_at": "2026-08-29T00:00:00",
        }

        def fake_dispatch(skill, project_dir, prompt, **kwargs):
            (Path(project_dir) / "genre-config.json").write_text(json.dumps(good), encoding="utf-8")
            (Path(project_dir) / "genre-config-decisions.json").write_text(
                json.dumps(sidecar), encoding="utf-8"
            )
            return DispatchResult(True, 0, "ok", "")

        mock_disp.side_effect = fake_dispatch
        mock_g4.return_value = {"status": "PASS", "checks": []}
        result = TriggerResult(genre_config_update=True)
        state = PipelineState.default(str(tmp_path))
        ok = run_triggered_skills(state, tmp_path, chapter=6, result=result)
        assert ok is True
        trail = (tmp_path / "config-change-log.jsonl").read_text(encoding="utf-8")
        assert "audit_dimensions.texture" in trail


class TestMalformedSnapshotRollback:
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    @patch("shenbi.pipeline.triggers.dispatch_skill")
    def test_malformed_old_snapshot_rolls_back(self, mock_disp, mock_g4, tmp_path):
        """audit-T5 I: unparseable pre-dispatch snapshot must not escape as a crash."""
        (tmp_path / "genre-config.json").write_text("not json at all", encoding="utf-8")

        def fake_dispatch(skill, project_dir, prompt, **kwargs):
            (Path(project_dir) / "genre-config.json").write_text(
                json.dumps({"audit_dimensions": {}}), encoding="utf-8"
            )
            return DispatchResult(True, 0, "ok", "")

        mock_disp.side_effect = fake_dispatch
        mock_g4.return_value = {"status": "PASS", "checks": []}
        state = PipelineState.default(str(tmp_path))
        ok = run_triggered_skills(
            state, tmp_path, chapter=6, result=TriggerResult(genre_config_update=True)
        )
        assert ok is False
        assert state.last_trigger_failure is not None
        assert state.last_trigger_failure["stage"] == "governance"
        # snapshot restored byte-for-byte
        assert (tmp_path / "genre-config.json").read_text(encoding="utf-8") == "not json at all"

    @patch("shenbi.pipeline.triggers.run_gate_g4")
    @patch("shenbi.pipeline.triggers.dispatch_skill")
    def test_no_preexisting_config_unlinks_written_config(self, mock_disp, mock_g4, tmp_path):
        """Snapshot is None branch: rejected update leaves nothing on disk."""
        bad = {"audit_dimensions": {"texture": False}}

        def fake_dispatch(skill, project_dir, prompt, **kwargs):
            (Path(project_dir) / "genre-config.json").write_text(json.dumps(bad), encoding="utf-8")
            return DispatchResult(True, 0, "ok", "")

        mock_disp.side_effect = fake_dispatch
        mock_g4.return_value = {"status": "PASS", "checks": []}
        state = PipelineState.default(str(tmp_path))
        ok = run_triggered_skills(
            state, tmp_path, chapter=6, result=TriggerResult(genre_config_update=True)
        )
        assert ok is False
        assert not (tmp_path / "genre-config.json").exists()


def test_trigger_steps_have_no_deprecated():
    """Spec #59 T2: TRIGGER_STEPS routes zero DEPRECATED skills."""
    from pathlib import Path

    from shenbi.pipeline.triggers import TRIGGER_STEPS
    from shenbi.skill_utils.deprecated import deprecated_skill_names

    dead = deprecated_skill_names(Path(__file__).resolve().parents[3] / "skills")
    routed = [s.skill for s in TRIGGER_STEPS if s.skill in dead]
    assert not routed


class TestTriggerFanoutResumeMemory:
    """Phase3 (adjudication 191 observation): run_triggered_skills had no
    step-progress memory — a mid-fanout failure re-dispatched every
    already-passed step on resume (L2 waste), and reviewer feedback never
    entered the re-dispatch prompt (dead route).
    """

    @pytest.fixture(autouse=True)
    def _progress_for_g3(self, tmp_path):
        (tmp_path / "progress.json").write_text(
            json.dumps(
                {
                    "current_scorer_agent": "fixture-scorer",
                    "agent_trace": {"shenbi-score-arc": "fixture-generator"},
                }
            ),
            encoding="utf-8",
        )

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_completed_steps_skipped_on_resume(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(l2_distill=True, score_arc=True, style_learning=True)
        steps = get_trigger_steps(result)
        # chapter 12 first pass: step 1 passed, step 2 failed
        state.trigger_steps_done = [f"12:{steps[0].skill}"]
        mock_disp.side_effect = [
            DispatchResult(False, 1, "", "boom"),
        ]
        run_triggered_skills(state, tmp_path, 12, result)
        # resume: step 1 skipped, step 2 re-dispatched
        mock_disp.side_effect = None
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        run_triggered_skills(state, tmp_path, 12, result)
        dispatched = [c.args[0] for c in mock_disp.call_args_list]
        assert dispatched.count(steps[0].skill) == 0  # skipped, not re-run
        assert steps[1].skill in dispatched
        assert steps[2].skill in dispatched

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_done_list_cleared_when_fanout_completes(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.trigger_steps_done = ["12:stale-entry", "11:old-chapter"]
        result = TriggerResult(l2_distill=True)
        run_triggered_skills(state, tmp_path, 12, result)
        assert state.trigger_steps_done == ["11:old-chapter"]

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_queued_feedback_overrides_done_memory(self, mock_g4, mock_disp, tmp_path):
        """Reviewer feedback on a passed step means redo it — a done entry
        must not swallow a feedback-carrying re-dispatch.
        """
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = TriggerResult(l2_distill=True)
        steps = get_trigger_steps(result)
        state.trigger_steps_done = [f"12:{steps[0].skill}"]
        state.chapter_loop.retry_feedback[f"ch12-{steps[0].skill}"] = "人工：重做此步"
        run_triggered_skills(state, tmp_path, 12, result)
        dispatched = [c.args[0] for c in mock_disp.call_args_list]
        assert steps[0].skill in dispatched

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_reviewer_feedback_enters_redispatch_prompt(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.retry_feedback["ch12-shenbi-memory-distill"] = "L2 蒸馏补：断链修复指引"
        result = TriggerResult(l2_distill=True)
        run_triggered_skills(state, tmp_path, 12, result)
        prompt = mock_disp.call_args_list[0].args[2]
        assert "断链修复指引" in prompt


def _distill_prompts_by_mode(mock_disp) -> dict[str, list[str]]:
    """memory-distill dispatch prompts of one fan-out, keyed by their ``Mode:`` hint."""
    by_mode: dict[str, list[str]] = {}
    for call in mock_disp.call_args_list:
        if call.args[0] != "shenbi-memory-distill":
            continue
        mode = re.search(r"Mode: (\S+)\.", call.args[2])
        assert mode is not None, "a memory-distill trigger prompt always carries its Mode hint"
        by_mode.setdefault(mode.group(1), []).append(call.args[2])
    return by_mode


class TestTriggerModeKeys:
    """A skill's modes are separate trigger steps: each one is dispatched in
    the same fan-out, and each one reads only the feedback left for it.
    """

    @pytest.fixture(autouse=True)
    def _progress_for_g3(self, tmp_path):
        (tmp_path / "progress.json").write_text(
            json.dumps(
                {
                    "current_scorer_agent": "fixture-scorer",
                    "agent_trace": {"shenbi-score-arc": "fixture-generator"},
                }
            ),
            encoding="utf-8",
        )

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_ch36_dispatches_l2_and_l4_distill(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = check_triggers(state, 36, total_chapters=73)
        assert result.l2_distill and result.l4_distill

        assert run_triggered_skills(state, tmp_path, 36, result) is True

        assert sorted(_distill_prompts_by_mode(mock_disp)) == ["L2", "L4"]

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_volume_boundary_on_multiple_of_12_dispatches_l2_and_l5(
        self, mock_g4, mock_disp, tmp_path
    ):
        _make_volume_map(tmp_path, [24, 48, 73])
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        result = check_triggers(state, 24, total_chapters=73)
        assert result.l2_distill and result.volume_boundary

        assert run_triggered_skills(state, tmp_path, 24, result) is True

        assert sorted(_distill_prompts_by_mode(mock_disp)) == ["L2", "L5"]

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_feedback_left_for_one_mode_reaches_only_that_mode(self, mock_g4, mock_disp, tmp_path):
        feedback = "L4 专属：第四层蒸馏补上中期弧线的收束"
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.set_retry_feedback("ch36-shenbi-memory-distill:L4", feedback)

        run_triggered_skills(state, tmp_path, 36, TriggerResult(l2_distill=True, l4_distill=True))

        prompts = _distill_prompts_by_mode(mock_disp)
        assert len(prompts.get("L4", [])) == 1, "L4 was not dispatched"
        assert len(prompts.get("L2", [])) == 1, "L2 was not dispatched"
        assert feedback not in prompts["L2"][0]
        assert feedback in prompts["L4"][0]
        assert state.chapter_loop.retry_feedback == {}

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_legacy_mode_less_feedback_reaches_the_first_distill_step(
        self, mock_g4, mock_disp, tmp_path
    ):
        """A key written before modes had their own slot still reaches the one
        distill step an older fan-out could have failed, and is consumed.
        """
        feedback = "升级前留下的人审反馈：重跑蒸馏"
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.set_retry_feedback("ch36-shenbi-memory-distill", feedback)

        run_triggered_skills(state, tmp_path, 36, TriggerResult(l2_distill=True, l4_distill=True))

        prompts = _distill_prompts_by_mode(mock_disp)
        assert len(prompts.get("L2", [])) == 1, "L2 was not dispatched"
        assert len(prompts.get("L4", [])) == 1, "L4 was not dispatched"
        assert feedback in prompts["L2"][0]
        assert feedback not in prompts["L4"][0]
        assert state.chapter_loop.retry_feedback == {}


class TestTriggerModeKeysLegacyDoneKey:
    """A done entry written before modes had their own slot records that the
    first distill step of the fan-out passed; the later modes still run.
    """

    @pytest.fixture(autouse=True)
    def _progress_for_g3(self, tmp_path):
        (tmp_path / "progress.json").write_text(
            json.dumps(
                {
                    "current_scorer_agent": "fixture-scorer",
                    "agent_trace": {"shenbi-score-arc": "fixture-generator"},
                }
            ),
            encoding="utf-8",
        )

    @patch("shenbi.pipeline.triggers.dispatch_skill")
    @patch("shenbi.pipeline.triggers.run_gate_g4")
    def test_legacy_done_entry_skips_only_the_first_distill_step(
        self, mock_g4, mock_disp, tmp_path
    ):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.trigger_steps_done = ["36:shenbi-memory-distill"]

        run_triggered_skills(state, tmp_path, 36, TriggerResult(l2_distill=True, l4_distill=True))

        assert sorted(_distill_prompts_by_mode(mock_disp)) == ["L4"]
