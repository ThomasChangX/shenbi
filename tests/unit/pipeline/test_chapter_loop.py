"""Tests for the chapter loop orchestrator (Wave 3 Task 3).

The chapter loop runs 20 steps per chapter (spec section 6.1's 13-step loop
expanded with individual audit-circle skills). Steps 2 (chapter-planning)
and 7 (state-settling) write to staging/ and are gated by human-review
checkpoints. Step 4 (pipeline-context-assemble) materializes the
three-route context package before chapter-drafting consumes it.

dispatch/gate failures retry per spec section 11 up to max_revision_retries,
then escalate.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import patch

import pytest

from shenbi.gates.gate_manifest import get_gate_result
from shenbi.pipeline.audit_layer import audit_report_paths
from shenbi.pipeline.chapter_loop import (
    _FIRST_AUDIT_IDX,
    _LAST_AUDIT_IDX,
    CHAPTER_STEPS,
    run_chapter_step,
)
from shenbi.pipeline.crash_recovery import reset_emergency_state
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.revision_router import RevisionDecision, RevisionRoute
from shenbi.pipeline.state import (
    ChapterState,
    CheckpointType,
    PipelinePhase,
    PipelineState,
)
from shenbi.status import gate_passed
from tests.unit.pipeline.conftest import write_chapter_drafts


@pytest.fixture(autouse=True)
def _audit_reads_precheck_stub(monkeypatch):
    """Spec #105 T3 orthogonal guard stub (audit-T5 C1).

    This file tests state-machine/wave mechanics; its minimal tmp project
    omits contract-required reads. Read-readiness has dedicated coverage in
    tests/unit/pipeline/test_audit_readiness.py (zero-dispatch red tests plus
    the production false-positive sweep).
    """
    monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", lambda *a, **kw: [])


@pytest.fixture(autouse=True)
def _reset_crash_state():
    """Prevent cross-test contamination of module-level emergency globals under xdist."""
    reset_emergency_state()


@pytest.fixture(autouse=True)
def _neutral_output_guard(monkeypatch):
    """Dispatch is stubbed throughout this module, so declared outputs never
    materialize — neutralize the F1112 output guard (dedicated tests live in
    tests/pipeline/test_step_output_downgrade.py).
    """
    monkeypatch.setattr("shenbi.pipeline.chapter_loop._step_output_exists", lambda *a, **k: True)


# ---------------------------------------------------------------------------
# Step table structure (brief verbatim + structural invariants)
# ---------------------------------------------------------------------------
class TestChapterSteps:
    def test_foreshadowing_lifecycle_after_planning(self):
        cp = next(i for i, s in enumerate(CHAPTER_STEPS) if "chapter-planning" in s.skill)
        fl = next(i for i, s in enumerate(CHAPTER_STEPS) if "foreshadowing-lifecycle" in s.skill)
        assert cp < fl

    def test_state_settling_after_lifecycle(self):
        ss = next(i for i, s in enumerate(CHAPTER_STEPS) if "state-settling" in s.skill)
        fl = next(i for i, s in enumerate(CHAPTER_STEPS) if "foreshadowing-lifecycle" in s.skill)
        assert fl < ss

    def test_context_assembly_before_drafting(self):
        ca = next(i for i, s in enumerate(CHAPTER_STEPS) if "context-prepare" in s.skill)
        cd = next(i for i, s in enumerate(CHAPTER_STEPS) if "chapter-drafting" in s.skill)
        assert ca < cd

    def test_audit_skills_present(self):
        audit_skills = [s.skill for s in CHAPTER_STEPS if "review-" in s.skill]
        assert len(audit_skills) >= 6  # 6 domain-grouped audits (MERGE-2)

    def test_step_count(self):
        assert len(CHAPTER_STEPS) == 16  # spec #72: +pipeline-scene-split

    def test_step_nums_are_sequential(self):
        assert [s.step_num for s in CHAPTER_STEPS] == list(range(1, 17))  # spec #72: 16 steps

    def test_chapter_planning_has_staging(self):
        cp = next(s for s in CHAPTER_STEPS if "chapter-planning" in s.skill)
        assert cp.uses_staging is True

    def test_chapter_planning_checkpoint(self):
        cp = next(s for s in CHAPTER_STEPS if "chapter-planning" in s.skill)
        assert cp.checkpoint == CheckpointType.CHAPTER_MEMO

    def test_state_settling_has_staging(self):
        ss = next(s for s in CHAPTER_STEPS if "state-settling" in s.skill)
        assert ss.uses_staging is True

    def test_state_settling_checkpoint(self):
        ss = next(s for s in CHAPTER_STEPS if "state-settling" in s.skill)
        # State-settling checkpoint is raised at runtime after parallel
        # post-draft dispatch (not stored in the step definition itself).
        assert ss.checkpoint is None

    def test_context_assemble_calls_assembly(self):
        ca = next(s for s in CHAPTER_STEPS if "context-prepare" in s.skill)
        assert ca.calls_context_assembly is True

    def test_audit_steps_marked(self):
        audit_steps = [s for s in CHAPTER_STEPS if s.is_audit]
        assert len(audit_steps) == 6

    def test_review_resonance_present(self):
        rr = [s for s in CHAPTER_STEPS if "review-resonance" in s.skill]
        assert len(rr) == 1


# ---------------------------------------------------------------------------
# run_chapter_step: happy path + gate failures
# ---------------------------------------------------------------------------
class TestRunChapterStep:
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_runs_step_and_advances(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.step_index == 1

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_records_step_done(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        run_chapter_step(state, tmp_path)
        cs = state.chapter_loop.chapter_states["1"]
        assert "pipeline-volume-align" in cs.steps_done

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_g4_pass_is_str_enum(self, mock_g4, mock_disp, tmp_path):
        from shenbi.status import GateStatus

        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": GateStatus.PASS}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.step_index == 1

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_g4_fail_does_not_advance(self, mock_g4, mock_disp, tmp_path):
        """Step 2 (chapter-planning, index 1) is dispatched; G4 fail blocks advance."""
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "FAIL"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1  # chapter-planning (step 2)
        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.step_index == 1

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    def test_dispatch_fail_does_not_advance(self, mock_disp, tmp_path):
        """Step 2 (chapter-planning, index 1) is dispatched; dispatch fail blocks advance."""
        mock_disp.return_value = DispatchResult(False, 1, "", "error")
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1  # chapter-planning (step 2)
        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.step_index == 1

    @patch("shenbi.pipeline.chapter_loop.run_gate_g3")
    @patch("shenbi.pipeline.chapter_loop.requires_independent", return_value=True)
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    def test_g3_checked_for_independent_skill(self, mock_disp, mock_g4, mock_ri, mock_g3, tmp_path):
        """G3 independence check runs for skills where requires_independent returns True.
        Uses chapter-drafting (step 4, index 3) which dispatches and hits the G3 path.
        """
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        mock_g3.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 3  # chapter-drafting (step 4)
        run_chapter_step(state, tmp_path)
        mock_g3.assert_called_once()
        assert state.chapter_loop.step_index == 4


# ---------------------------------------------------------------------------
# Staging integration: G4 validates staging copy, checkpoint raised
# ---------------------------------------------------------------------------
class TestStagingIntegration:
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_staging_g4_validates_staging_path(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1  # chapter-planning
        run_chapter_step(state, tmp_path)
        files = mock_g4.call_args[0][1]
        assert any("staging/" in f for f in files)

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_staging_prompt_includes_staging_dir(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1
        run_chapter_step(state, tmp_path)
        prompt = mock_disp.call_args[0][2]
        assert "staging/" in prompt

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_chapter_planning_sets_checkpoint(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1
        result = run_chapter_step(state, tmp_path)
        assert result is True
        assert state.pending_checkpoint.type == CheckpointType.CHAPTER_MEMO
        assert state.chapter_loop.step_index == 2


# ---------------------------------------------------------------------------
# Context assembly integration
# ---------------------------------------------------------------------------
class TestContextAssembly:
    @patch("shenbi.pipeline.context_assemble.write_context_file")
    @patch("shenbi.pipeline.context_assemble.assemble_context")
    def test_context_assembly_called(self, mock_assemble, mock_write, tmp_path):
        """Step 3 (context-prepare) is the sole assembly entry — C30 R3 moved
        the trigger off step 2 (the plan does not exist there yet).
        """
        from unittest.mock import patch as _patch

        plans = tmp_path / "plans"
        plans.mkdir(parents=True, exist_ok=True)
        (plans / "chapter-1-plan.md").write_text("# plan\n", encoding="utf-8")
        with (
            _patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            _patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value={"status": "PASS"}),
        ):
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.chapter_loop.step_index = 2  # context-prepare (step 3)
            run_chapter_step(state, tmp_path)
            mock_assemble.assert_called_once_with(tmp_path, "plans/chapter-1-plan.md")
            mock_write.assert_called_once()
            assert state.chapter_loop.step_index == 3

    @patch(
        "shenbi.pipeline.context_assemble.assemble_context",
        side_effect=FileNotFoundError("no plan"),
    )
    def test_context_assembly_failure_does_not_crash(self, mock_assemble, tmp_path):
        """Missing plan file is tolerated -- step still advances.
        Step 2 (chapter-planning) dispatches, so we also mock dispatch/G4.
        """
        from unittest.mock import patch as _patch

        with (
            _patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            _patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value={"status": "PASS"}),
        ):
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.chapter_loop.step_index = 1  # chapter-planning (step 2)
            run_chapter_step(state, tmp_path)
            assert state.chapter_loop.step_index == 2


# ---------------------------------------------------------------------------
# Chapter completion
# ---------------------------------------------------------------------------
class TestChapterCompletion:
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_last_step_completes_chapter(self, mock_g4, mock_disp, tmp_path):
        """Last step (chapter-revision, index 14) completes the chapter."""
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 15  # spec #72: last step (chapter-revision)
        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.current_chapter == 2
        assert state.chapter_loop.step_index == 0

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_completion_sets_per_chapter_checkpoint_when_enabled(
        self, mock_g4, mock_disp, tmp_path
    ):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 15  # spec #72: last step (chapter-revision)
        state.chapter_loop.per_chapter_review_enabled = True
        result = run_chapter_step(state, tmp_path)
        assert result is True
        assert state.pending_checkpoint.type == CheckpointType.PER_CHAPTER

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_completion_no_checkpoint_when_disabled(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 15  # spec #72: last step (chapter-revision)
        state.chapter_loop.per_chapter_review_enabled = False
        result = run_chapter_step(state, tmp_path)
        assert result is False
        assert state.pending_checkpoint.type == CheckpointType.NONE


# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Retry + escalation (spec section 11)
# ---------------------------------------------------------------------------
class TestRetryEscalation:
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.revision_router.dispatch_skill")
    def test_dispatch_fail_retries_then_escalates(self, mock_esc_disp, mock_disp, tmp_path):
        """Step 2 (chapter-planning, index 1) dispatch fail retries then escalates."""
        mock_disp.return_value = DispatchResult(False, 1, "", "error")
        mock_esc_disp.return_value = DispatchResult(True, 0, "{}", "")
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1  # chapter-planning (step 2)
        state.config.max_revision_retries = 3

        result1 = run_chapter_step(state, tmp_path)
        assert result1 is False
        assert state.chapter_loop.step_index == 1

        result2 = run_chapter_step(state, tmp_path)
        assert result2 is False
        assert state.chapter_loop.step_index == 1

        result3 = run_chapter_step(state, tmp_path)
        assert result3 is True
        assert state.pending_checkpoint.type == CheckpointType.ESCALATION

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.revision_router.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_g4_fail_retries_then_escalates(self, mock_g4, mock_esc_disp, mock_disp, tmp_path):
        """Step 2 (chapter-planning, index 1) G4 fail retries then escalates."""
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_esc_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "FAIL"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1  # chapter-planning (step 2)
        state.config.max_revision_retries = 2

        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.step_index == 1

        result = run_chapter_step(state, tmp_path)
        assert result is True
        assert state.pending_checkpoint.type == CheckpointType.ESCALATION

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_retry_count_reset_on_success(self, mock_g4, mock_disp, tmp_path):
        """Retry count for a dispatched step is reset after successful run."""
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 1  # chapter-planning (step 2)
        state.chapter_loop.retry_counts["ch1-shenbi-chapter-planning"] = 2
        run_chapter_step(state, tmp_path)
        assert "ch1-shenbi-chapter-planning" not in state.chapter_loop.retry_counts


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------
class TestEdgeCases:
    def test_all_steps_consumed_returns_true(self, tmp_path):
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = len(CHAPTER_STEPS)
        result = run_chapter_step(state, tmp_path)
        assert result is True

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_pipeline_step_skips_dispatch(self, mock_g4, mock_disp, tmp_path):
        """pipeline-volume-align is pipeline-internal -- no dispatch."""
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 0  # pipeline-volume-align (step 1)
        run_chapter_step(state, tmp_path)
        mock_disp.assert_not_called()
        mock_g4.assert_not_called()


# ---------------------------------------------------------------------------
# G3 failure path + audit circle + conditional resolve integration
# ---------------------------------------------------------------------------
class TestGateFailurePaths:
    @patch("shenbi.pipeline.chapter_loop.run_gate_g3")
    @patch("shenbi.pipeline.chapter_loop.requires_independent", return_value=True)
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    def test_g3_fail_does_not_advance(self, mock_disp, mock_g4, mock_ri, mock_g3, tmp_path):
        """G3 failure triggers retry (step_index unchanged)."""
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        mock_g3.return_value = {"status": "FAIL"}
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        ridx = next(i for i, s_ in enumerate(CHAPTER_STEPS) if "review-resonance" in s_.skill)
        state.chapter_loop.step_index = ridx  # review-resonance
        run_chapter_step(state, tmp_path)
        assert state.chapter_loop.step_index == ridx


@pytest.mark.last
class TestAuditCircleIntegration:
    def test_last_audit_step_advances_past_audits(self, tmp_path):
        """At _FIRST_AUDIT_IDX (index 8), all audits are parallel-dispatched
        and step_index jumps past _LAST_AUDIT_IDX (index 13) to 14.
        """
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = _FIRST_AUDIT_IDX  # index 8 (first audit)

        with (
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            # Serial WRITE_SHARED members dispatch through the same seam as
            # the concurrent wave (inside dispatch_with_retry, C32 R4 follow-up).
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel",
                side_effect=lambda tasks, on_task_complete=None, state=None: [
                    DispatchResult(True, 0, "{}", "") for _ in tasks
                ],
            ),
            patch(
                "shenbi.pipeline.parallel_dispatch.consolidate_review_results",
                return_value="# Chapter 1 — Consolidated\n\nNo issues found.",
            ),
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value={"status": "PASS"}),
        ):
            run_chapter_step(state, tmp_path)
        # spec #72: advances past all audits to _LAST_AUDIT_IDX + 1 = 15
        assert state.chapter_loop.step_index == 15


class TestConditionalResolveIntegration:
    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    def test_lifecycle_step_dispatches_via_parallel(self, mock_disp, tmp_path):
        """foreshadowing-lifecycle (index 6) triggers parallel post-draft
        dispatch which runs both lifecycle and settling together.
        """
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 7  # spec #72: foreshadowing-lifecycle (step 8)
        # Mock run_post_draft_pair to return success for both
        with (
            patch(
                "shenbi.pipeline.chapter_loop.run_post_draft_pair",
                return_value=(DispatchResult(True, 0, "{}", ""), DispatchResult(True, 0, "{}", "")),
            ),
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value={"status": "PASS"}),
        ):
            run_chapter_step(state, tmp_path)
        # spec #72: advances past lifecycle (7) and settling (8) to index 9
        assert state.chapter_loop.step_index == 9


# ---------------------------------------------------------------------------
# Revision routing integration (W3T5, spec section 6.3)
# ---------------------------------------------------------------------------
class TestRevisionRoutingIntegration:
    """After all reviews complete (parallel dispatch at _FIRST_AUDIT_IDX),
    the router determines whether step 15 (chapter-revision) runs or is skipped.
    """

    def _setup_parallel_audit_mocks(self, tmp_path, **kwargs):
        """Set up common mocks for parallel audit dispatch tests.
        Returns the started patches as a dict so tests can assert on them.
        """
        patches = {}
        patches["disp"] = patch(
            "shenbi.pipeline.chapter_loop.dispatch_skill",
            return_value=DispatchResult(True, 0, "{}", ""),
        )
        # Serial WRITE_SHARED members (review-resonance) dispatch through the
        # parallel_dispatch seam inside dispatch_with_retry (C32 R4 follow-up).
        patches["serial_disp"] = patch(
            "shenbi.pipeline.parallel_dispatch.dispatch_skill",
            return_value=DispatchResult(True, 0, "{}", ""),
        )
        patches["par_disp"] = patch(
            "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel",
            side_effect=lambda tasks, on_task_complete=None, state=None: [
                DispatchResult(True, 0, "{}", "") for _ in tasks
            ],
        )
        patches["par_cons"] = patch(
            "shenbi.pipeline.parallel_dispatch.consolidate_review_results",
            return_value="# Chapter 1 — Consolidated Review Results\n\nNo BLOCKING or CRITICAL issues found.\n",
        )
        patches["g4"] = patch(
            "shenbi.pipeline.chapter_loop.run_gate_g4",
            return_value={"status": "PASS"},
        )
        patches["collect"] = patch(
            "shenbi.pipeline.chapter_loop.collect_audit_issues",
            return_value=(kwargs.get("issues", []), kwargs.get("blocking", False)),
        )
        patches["route"] = patch(
            "shenbi.pipeline.chapter_loop.route_chapter_revision",
            return_value=kwargs.get("route", RevisionRoute.NO_REVISION),
        )

        # Return the PATCH objects (not p.start()'s MagicMocks): calling
        # .stop() on a MagicMock silently no-ops (auto-created stub), so the
        # patches leaked across tests — first exposed by
        # TestConsolidateAttribution receiving this class's patched
        # consolidate_review_results. Callers needing the mock use
        # patches["disp"].mock? No — keep a started-mock sidecar.
        patches["_mocks"] = {key: p.start() for key, p in patches.items()}
        return patches  # real patch objects (stoppable); started mocks under "_mocks"

    def test_clean_audits_skip_revision(self, tmp_path):
        """No blocking issues -> step 15 (chapter-revision) is skipped."""
        mocks = self._setup_parallel_audit_mocks(tmp_path, route=RevisionRoute.NO_REVISION)
        try:
            write_chapter_drafts(tmp_path, (1,))
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.chapter_loop.step_index = _FIRST_AUDIT_IDX  # index 8

            # Run through parallel audit dispatch (advances past all audits)
            run_chapter_step(state, tmp_path)
            # Now at step 15 (chapter-revision, index 14)

            # Step 15 (chapter-revision) is skipped due to NO_REVISION route.
            run_chapter_step(state, tmp_path)
            cs = state.chapter_loop.chapter_states["1"]
            assert cs.audit_results.get("revision_route") == RevisionRoute.NO_REVISION.value
            # chapter-revision recorded as done but not dispatched.
            assert "shenbi-chapter-revision" in cs.steps_done
        finally:
            for p in mocks.values():
                if hasattr(p, "stop"):  # dict sidecar (started mocks) has none
                    p.stop()

    def test_blocking_audits_route_revision(self, tmp_path):
        """Blocking audit issues -> step 15 (chapter-revision) dispatches."""
        issues = [{"severity": "BLOCKING", "file": "audits/chapter-1-factual.md"}]
        mocks = self._setup_parallel_audit_mocks(
            tmp_path, issues=issues, blocking=True, route=RevisionRoute.REGENERATE
        )
        try:
            write_chapter_drafts(tmp_path, (1,))
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.chapter_loop.step_index = _FIRST_AUDIT_IDX

            run_chapter_step(state, tmp_path)

            # Step 15 needs any_audit_has_findings=True to not be gated.
            with patch(
                "shenbi.pipeline.chapter_loop.any_audit_has_findings",
                return_value=True,
            ):
                run_chapter_step(state, tmp_path)

            cs = state.chapter_loop.chapter_states["1"]
            assert cs.audit_results.get("revision_route") == RevisionRoute.REGENERATE.value
            # Verify dispatch was called for revision
            called_skills = [c[0][0] for c in mocks["_mocks"]["disp"].call_args_list]
            assert "shenbi-chapter-revision" in called_skills
        finally:
            for p in mocks.values():
                if hasattr(p, "stop"):  # dict sidecar (started mocks) has none
                    p.stop()

    def test_revision_route_stored_in_chapter_state(self, tmp_path):
        """The revision route is persisted on the chapter's audit_results."""
        issues = [{"severity": "CRITICAL", "file": "audits/chapter-1-pacing.md"}]
        mocks = self._setup_parallel_audit_mocks(
            tmp_path, issues=issues, route=RevisionRoute.SPOT_FIX
        )
        try:
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.chapter_loop.step_index = _FIRST_AUDIT_IDX

            run_chapter_step(state, tmp_path)
            cs = state.chapter_loop.chapter_states["1"]
            assert cs.audit_results.get("revision_route") == RevisionRoute.SPOT_FIX.value
        finally:
            for p in mocks.values():
                if hasattr(p, "stop"):  # dict sidecar (started mocks) has none
                    p.stop()

    @patch(
        "shenbi.pipeline.revision_router.decide_revision",
        return_value=RevisionDecision.PASS,
    )
    def test_check_resonance_wired_after_review(self, mock_dd, tmp_path):
        """Spec #106: decide_revision is wired into revision routing with the
        effective floor (was: check_resonance vs static config floor).
        """
        mocks = self._setup_parallel_audit_mocks(tmp_path)
        try:
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.chapter_loop.step_index = _FIRST_AUDIT_IDX

            run_chapter_step(state, tmp_path)
            mock_dd.assert_called_once()
            kwargs = mock_dd.call_args.kwargs
            # no trend rows -> cold start -> floor falls back to the config value
            assert kwargs["resonance_floor"] == float(state.config.resonance_global_floor)
        finally:
            for p in mocks.values():
                if hasattr(p, "stop"):  # dict sidecar (started mocks) has none
                    p.stop()

    def test_clean_audits_complete_chapter_without_revision(self, tmp_path):
        """Clean audits skip revision but still complete the chapter.
        (Pre-revision-snapshot step removed per spec #26 path 3.)
        """
        mocks = self._setup_parallel_audit_mocks(tmp_path, route=RevisionRoute.NO_REVISION)
        try:
            write_chapter_drafts(tmp_path, (1,))
            state = PipelineState.default(str(tmp_path))
            state.chapter_loop.current_chapter = 1
            state.config.max_revision_retries = 3

            # Parallel audit dispatch (clean: NO_REVISION)
            state.chapter_loop.step_index = _FIRST_AUDIT_IDX
            run_chapter_step(state, tmp_path)
            cs = state.chapter_loop.chapter_states["1"]
            assert cs.audit_results.get("revision_route") == RevisionRoute.NO_REVISION.value

            # Step 15 (chapter-revision): skipped with NO_REVISION.
            run_chapter_step(state, tmp_path)
            assert state.chapter_loop.current_chapter == 2
            assert state.chapter_loop.step_index == 0

            called_skills = [c[0][0] for c in mocks["_mocks"]["disp"].call_args_list]
            assert "shenbi-chapter-revision" not in called_skills
        finally:
            for p in mocks.values():
                if hasattr(p, "stop"):  # dict sidecar (started mocks) has none
                    p.stop()


# ---------------------------------------------------------------------------
# Audit-wave close: boundary circle, drift WARN rows, cold-run breaker
# ---------------------------------------------------------------------------
_CORE_AUDIT_SKILLS = tuple(s.skill for s in CHAPTER_STEPS if s.is_audit)
_WAVE_OK = DispatchResult(True, 0, "{}", "")
_G4_PASS: dict[str, object] = {"status": "PASS", "checks": [], "must_fix": []}
_CLEAN_REPORT = (
    "# 审计报告\n\n## 判定\n\n通过。逐项核对如下：设定一致、人物动机成立、"
    "对白自然、节奏在带内、与章备忘相符，未发现需要修订的问题。\n"
)
_RESONANCE_REPORT = """# 第1章 共鸣评审

## 评分明细

| 维度 | 得分 | 满分 | 置信度 | 证据 | 裁判理由 |
|------|------|------|--------|------|----------|
| 情感落地 | 22 | 25 | 高 | chapters/chapter-1.md L12 | 代入充分 |

## 校准门判定

```verdict
判定: 通过
共振: 88/100
```
"""


class _WaveRun(NamedTuple):
    """What one audit-wave drive handed to the world outside the chapter loop."""

    reached: bool
    wave_skills: list[str]
    serial_skills: list[str]
    boundary_skills: list[str]
    g4: list[tuple[str, list[str], dict[str, object]]]


def _wave_state(tmp_path: Path, chapter: int) -> PipelineState:
    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = chapter
    state.chapter_loop.step_index = _FIRST_AUDIT_IDX
    return state


def _drive_audit_wave(
    state: PipelineState,
    tmp_path: Path,
    *,
    wave_results: Any = None,
    boundary_dispatch: Any = None,
    wave_g4: Any = None,
    boundary_g4: Any = None,
) -> _WaveRun:
    """Drive the audit wave with every boundary that leaves the process stubbed.

    *wave_results* maps the concurrent wave's tasks to DispatchResults
    (default: every task succeeds); the serial WRITE_SHARED member
    (review-resonance) succeeds through its own seam. The boundary circle
    dispatches through *boundary_dispatch* (default: succeeds, writes
    nothing). G3 and the retry backoff never run. *wave_g4* / *boundary_g4*
    pick the G4 verdict: PASS by default, ``"real"`` for the real gate
    subprocess, or a callable ``(skill, files, project_dir, chapter=, phase=)``.
    """
    from contextlib import ExitStack

    from shenbi.pipeline import audit_layer
    from shenbi.pipeline import chapter_loop as cl

    wave_skills: list[str] = []
    g4: list[tuple[str, list[str], dict[str, object]]] = []

    def _results(tasks):
        wave_skills.extend(t.skill for t in tasks)
        return wave_results(tasks) if wave_results else [_WAVE_OK for _ in tasks]

    def _g4(module, spec):
        if spec == "real":
            return patch.object(module, "run_gate_g4", wraps=module.run_gate_g4)
        if callable(spec):
            return patch.object(module, "run_gate_g4", side_effect=spec)
        return patch.object(module, "run_gate_g4", return_value=dict(_G4_PASS))

    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel",
                side_effect=lambda tasks, on_task_complete=None, state=None: _results(tasks),
            )
        )
        serial = stack.enter_context(
            patch("shenbi.pipeline.parallel_dispatch.dispatch_skill", return_value=_WAVE_OK)
        )
        boundary = stack.enter_context(
            patch.object(
                audit_layer,
                "dispatch_skill",
                side_effect=boundary_dispatch or (lambda *a, **kw: _WAVE_OK),
            )
        )
        wave_g4_mock = stack.enter_context(_g4(cl, wave_g4))
        stack.enter_context(_g4(audit_layer, boundary_g4))
        stack.enter_context(patch.object(cl, "run_gate_g3", return_value={"status": "PASS"}))
        stack.enter_context(patch("shenbi.pipeline.chapter_loop.time.sleep"))
        stack.enter_context(patch.object(cl, "dispatch_escalation"))
        stack.enter_context(patch("shenbi.pipeline.revision_router.dispatch_escalation"))
        reached = run_chapter_step(state, tmp_path)

    g4.extend(
        (str(c.args[0]), list(c.args[1]), dict(c.kwargs)) for c in wave_g4_mock.call_args_list
    )
    return _WaveRun(
        reached=reached,
        wave_skills=wave_skills,
        serial_skills=[str(c.kwargs["skill"]) for c in serial.call_args_list],
        boundary_skills=[str(c.args[0]) for c in boundary.call_args_list],
        g4=g4,
    )


def test_wave_dispatches_every_fixed_audit_after_ten_clean_chapters(tmp_path):
    """Ten clean chapters behind it, chapter 11 still dispatches all six."""
    state = _wave_state(tmp_path, 11)
    for chapter in range(1, 11):
        cs = ChapterState()
        for skill in _CORE_AUDIT_SKILLS:
            cs.audit_results[skill.removeprefix("shenbi-review-")] = {
                "passed": True,
                "hard_failures": 0,
            }
        state.chapter_loop.chapter_states[str(chapter)] = cs
    run = _drive_audit_wave(state, tmp_path)
    assert sorted([*run.wave_skills, *run.serial_skills]) == sorted(_CORE_AUDIT_SKILLS)
    assert state.chapter_loop.chapter_states["11"].audit_results.get("cascade_skipped") is None


@pytest.mark.parametrize(
    ("chapter", "milestone_skills"),
    [
        (5, []),
        (6, ["shenbi-chapter-pattern"]),
        (12, ["shenbi-chapter-pattern"]),
        (24, ["shenbi-review-long-span", "shenbi-chapter-pattern"]),
    ],
)
def test_wave_close_dispatches_boundary_circle_on_milestones(tmp_path, chapter, milestone_skills):
    state = _wave_state(tmp_path, chapter)
    run = _drive_audit_wave(state, tmp_path)
    assert sorted(run.boundary_skills) == sorted(milestone_skills)


def test_boundary_reports_pass_the_real_gate_and_land_in_the_gate_manifest(tmp_path):
    """Both boundary products go through the real G4 on the files the skills'
    contracts declare (chapter-pattern writes no audits/ report).
    """

    def _boundary(skill, project_dir, prompt, **_kw):
        pd = Path(project_dir)
        if skill == "shenbi-chapter-pattern":
            (pd / "outline").mkdir(exist_ok=True)
            (pd / "outline" / "chapter_patterns.md").write_text(
                "# 章节模式分析\n\n" + "近十章模式分布健康，无连续超限。" * 4, encoding="utf-8"
            )
            (pd / "context").mkdir(exist_ok=True)
            (pd / "context" / "chapter-pattern-input-24.json").write_text(
                '[{"num": 24, "pattern": "决战"}]', encoding="utf-8"
            )
        else:
            (pd / "audits").mkdir(exist_ok=True)
            (pd / "audits" / "chapter-24-long-span.md").write_text(
                "# 长程审查\n\n" + "跨章未见重复 n-gram，段长漂移在带内。" * 4, encoding="utf-8"
            )
        return _WAVE_OK

    state = _wave_state(tmp_path, 24)
    _drive_audit_wave(state, tmp_path, boundary_dispatch=_boundary, boundary_g4="real")
    for skill in ("shenbi-chapter-pattern", "shenbi-review-long-span"):
        recorded = get_gate_result(tmp_path, "chapter_loop", 24, skill, "G4")
        assert recorded is not None, f"{skill} report never reached G4"
        assert gate_passed(recorded), recorded


def test_boundary_blocking_report_enters_the_revision_route(tmp_path):
    def _boundary(skill, project_dir, prompt, **_kw):
        if skill == "shenbi-review-long-span":
            (Path(project_dir) / "audits").mkdir(exist_ok=True)
            (Path(project_dir) / "audits" / "chapter-24-long-span.md").write_text(
                "# 长程审查\n\n- [BLOCKING] [第3段] 与第2章重复 n-gram「灯下影」：改写此段。\n",
                encoding="utf-8",
            )
        return _WAVE_OK

    state = _wave_state(tmp_path, 24)
    _drive_audit_wave(state, tmp_path, boundary_dispatch=_boundary)
    cs = state.chapter_loop.chapter_states["24"]
    assert cs.audit_results["blocking_found"] is True
    assert "audits/chapter-24-long-span.md" in cs.audit_results["audit_reports"]
    assert cs.audit_results["revision_route"] != RevisionRoute.NO_REVISION.value


def test_wave_close_writes_drift_warn_rows_to_audit_drift(tmp_path, monkeypatch):
    given = {
        ("shenbi.text.style_fingerprint", "fingerprints"): [
            "[style-warn:问号密度] ch7 问答体退行：连续超限（ch6,7）"
        ],
        ("shenbi.text.recall_weight", "recall_warnings"): ["[recall] ch7 沈某 超窗9章（窗8）"],
        ("shenbi.text.recall_weight", "emotion_band_warnings"): [
            "[emotion-band] ch7 冷章（平；连续1）"
        ],
    }
    for (module, name), rows in given.items():
        monkeypatch.setattr(f"{module}.{name}", lambda project_dir, chapter, _r=rows: list(_r))
    monkeypatch.setattr(
        "shenbi.text.recall_weight.escalation_action", lambda project_dir, chapter: None
    )

    state = _wave_state(tmp_path, 7)
    _drive_audit_wave(state, tmp_path)

    drift = tmp_path / "truth" / "audit_drift.md"
    assert drift.is_file(), "the wave close wrote no drift rows"
    text = drift.read_text(encoding="utf-8")
    for rows in given.values():
        for row in rows:
            assert f"- {row}\n" in text, row


def _write_cold_plans(tmp_path: Path, chapters) -> None:
    (tmp_path / "plans").mkdir(exist_ok=True)
    for n in chapters:
        (tmp_path / "plans" / f"chapter-{n}-plan.md").write_text(
            f"# 第{n}章计划\n\nemotion_tone: 悲\n", encoding="utf-8"
        )


@pytest.mark.parametrize(
    ("cold_chapters", "escalates"),
    [(range(3, 8), True), (range(4, 8), False)],
    ids=["five-adjacent-cold", "four-adjacent-cold"],
)
def test_wave_close_escalates_on_five_adjacent_cold_chapters(tmp_path, cold_chapters, escalates):
    _write_cold_plans(tmp_path, cold_chapters)
    state = _wave_state(tmp_path, 7)
    run = _drive_audit_wave(state, tmp_path)
    if escalates:
        assert state.pending_checkpoint.type is CheckpointType.ESCALATION
        assert state.pending_checkpoint.chapter == 7
        assert run.reached is True
    else:
        assert state.pending_checkpoint.type is CheckpointType.NONE
    # Either way the cursor is past the audits: the loop stops on the
    # checkpoint, and approving it resumes at revision instead of re-running
    # the wave (and the breaker) on the same cold plans.
    assert state.chapter_loop.step_index == _LAST_AUDIT_IDX + 1


def test_cold_run_breaker_keeps_an_earlier_escalation(tmp_path):
    """A hard-gate escalation raised during the same close is not overwritten."""
    _write_cold_plans(tmp_path, range(3, 8))
    (tmp_path / "audits").mkdir()
    (tmp_path / "audits" / "chapter-7-resonance.md").write_text(
        "# 共鸣评审\n\n```verdict\n判定: 待人机复核\n```\n", encoding="utf-8"
    )
    state = _wave_state(tmp_path, 7)
    _drive_audit_wave(state, tmp_path)
    assert state.pending_checkpoint.type is CheckpointType.ESCALATION
    assert "resonance_pending" in (state.pending_checkpoint.context or "")


def test_serial_last_audit_step_no_longer_runs_the_audit_close(tmp_path):
    """The serial audit close and its call site at the last audit step are gone."""
    from shenbi.pipeline import chapter_loop as cl

    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 6  # a chapter-pattern milestone
    state.chapter_loop.step_index = _LAST_AUDIT_IDX
    with (
        patch.object(cl, "dispatch_skill", return_value=_WAVE_OK),
        patch.object(cl, "run_gate_g4", return_value=dict(_G4_PASS)),
        patch.object(cl, "run_gate_g3", return_value={"status": "PASS"}),
        patch("shenbi.pipeline.audit_layer.dispatch_skill", return_value=_WAVE_OK) as boundary,
    ):
        reached = run_chapter_step(state, tmp_path)
    boundary.assert_not_called()
    assert state.chapter_loop.step_index == _LAST_AUDIT_IDX + 1
    assert reached is False
    assert not hasattr(cl, "_run_audit_close_for_chapter")


# ---------------------------------------------------------------------------
# Audit-wave gates: G4 on every core + genre report. A failed dispatch, an
# invalid product and a core report that fails its gate keep the cursor.
# ---------------------------------------------------------------------------


def test_wave_gates_every_core_and_genre_report_and_records_the_verdict(tmp_path):
    (tmp_path / "genre-config.json").write_text(
        '{"audit_dimensions": {"era": true}}', encoding="utf-8"
    )
    state = _wave_state(tmp_path, 1)
    run = _drive_audit_wave(state, tmp_path)
    assert sorted(skill for skill, _files, _kw in run.g4) == sorted(
        [*_CORE_AUDIT_SKILLS, "shenbi-review-era"]
    )
    for skill, files, kwargs in run.g4:
        # the leader's own reports: a singleton wave has no follower to write
        assert files == [p for p in audit_report_paths(1, skill) if "chapter-1-" in p], skill
        assert kwargs == {"chapter": 1, "phase": "chapter_loop"}, skill


def test_wave_g4_verdicts_land_in_the_gate_manifest(tmp_path):
    """Real gate run over the six core audits' reports on disk."""
    (tmp_path / "audits").mkdir()
    for skill in _CORE_AUDIT_SKILLS:
        text = _RESONANCE_REPORT if skill == "shenbi-review-resonance" else _CLEAN_REPORT
        for leader in (p for p in audit_report_paths(1, skill) if "chapter-1-" in p):
            (tmp_path / leader).write_text(text, encoding="utf-8")

    state = _wave_state(tmp_path, 1)
    run = _drive_audit_wave(state, tmp_path, wave_g4="real")
    assert state.chapter_loop.step_index == _LAST_AUDIT_IDX + 1
    assert run.reached is False
    for skill in _CORE_AUDIT_SKILLS:
        recorded = get_gate_result(tmp_path, "chapter_loop", 1, skill, "G4")
        assert recorded is not None, f"{skill} report never reached G4"
        assert gate_passed(recorded), (skill, recorded)


@pytest.mark.parametrize(
    ("verdict", "level"),
    [("WARN", "warning"), ("PASS", None)],
    ids=["warn", "pass"],
)
def test_core_report_g4_verdict_is_recorded_and_the_cursor_advances(tmp_path, verdict, level):
    """A core report's PASS or WARN G4 verdict lands in the gate manifest and
    the log, and the wave moves on to the revision step.
    """
    from structlog.testing import capture_logs

    failing = "shenbi-review-group-craft"
    state = _wave_state(tmp_path, 1)

    def _warn(skill, files, pd, chapter=None, phase=None):
        return (
            {"status": "WARN", "checks": [], "must_fix": []} if skill == failing else dict(_G4_PASS)
        )

    wave_g4: dict[str, Any] = {"WARN": _warn, "PASS": None}
    with capture_logs() as logs:
        run = _drive_audit_wave(state, tmp_path, wave_g4=wave_g4[verdict])

    assert state.chapter_loop.step_index == _LAST_AUDIT_IDX + 1
    assert run.reached is False
    entries = [
        e for e in logs if e["event"] == "parallel_wave_g4_failed" and e.get("skill") == failing
    ]
    assert [e["log_level"] for e in entries] == ([level] if level else [])


def test_core_report_g4_fail_holds_the_cursor_and_escalates_after_the_redispatch(tmp_path):
    """A core report that fails its gate is re-dispatched once, not disclosed and forgotten.

    The real gate over the six core audits' reports on disk, one dimension
    report too short for the generic check. Too short is under the generic
    gate's floor, so the first entry sends that audit back to dispatch over the
    completion filter; the dispatch leaves the same short report on disk, and
    the FAIL holds the cursor: the audit owes one re-dispatch, and the attempt
    is charged to its durable retry budget. The re-dispatch leaves the short
    report again: the second FAIL escalates, and the gate manifest holds both
    verdicts.
    """
    from structlog.testing import capture_logs

    failing = "shenbi-review-group-craft"
    state = _wave_state(tmp_path, 1)
    (tmp_path / "audits").mkdir()
    for skill in _CORE_AUDIT_SKILLS:
        text = _RESONANCE_REPORT if skill == "shenbi-review-resonance" else _CLEAN_REPORT
        for leader in (p for p in audit_report_paths(1, skill) if "chapter-1-" in p):
            (tmp_path / leader).write_text(text, encoding="utf-8")
    short = next(p for p in audit_report_paths(1, failing) if "chapter-1-" in p)
    (tmp_path / short).write_text("略。\n", encoding="utf-8")

    with capture_logs() as logs:
        run = _drive_audit_wave(state, tmp_path, wave_g4="real")

    assert run.wave_skills == [failing]
    assert state.chapter_loop.step_index == _FIRST_AUDIT_IDX
    assert run.reached is False
    assert state.pending_checkpoint.type is CheckpointType.NONE
    key = "ch1-shenbi-review-group-craft"
    assert state.chapter_loop.retry_budget_consumed == {key: 1}
    entries = [
        e for e in logs if e["event"] == "parallel_wave_g4_failed" and e.get("skill") == failing
    ]
    assert [e["log_level"] for e in entries] == ["error"]
    recorded = get_gate_result(tmp_path, "chapter_loop", 1, failing, "G4")
    assert recorded is not None, "the failing skill's report never reached G4"
    assert gate_passed(recorded) is False
    assert any("too_short" in str(item) for item in recorded.get("must_fix", [])), recorded

    again = _drive_audit_wave(state, tmp_path, wave_g4="real")

    assert again.wave_skills == [failing]
    assert again.reached is True
    assert state.pending_checkpoint.type is CheckpointType.ESCALATION
    assert failing in (state.pending_checkpoint.context or "")
    manifest = json.loads((tmp_path / "pipeline-manifest.json").read_text(encoding="utf-8"))
    verdicts = manifest["gates"]["chapter_loop"]["1"][failing]["G4"]
    assert [verdict["result"]["status"] for verdict in verdicts] == ["FAIL", "FAIL"]


def test_failed_core_audit_keeps_the_cursor_on_the_wave_and_retries(tmp_path):
    state = _wave_state(tmp_path, 1)
    run = _drive_audit_wave(
        state,
        tmp_path,
        wave_results=lambda tasks: [DispatchResult(False, -1, "", "api down") for _ in tasks],
    )
    assert run.reached is False
    assert state.chapter_loop.step_index == _FIRST_AUDIT_IDX
    assert state.pending_checkpoint.type is CheckpointType.NONE
    assert state.chapter_loop.retry_counts == {"ch1-shenbi-review-group-factual": 1}
    # the per-n close (consolidation, routing) never ran
    assert not (tmp_path / "audits" / "chapter-1-review-summary.md").exists()
    cs = state.chapter_loop.chapter_states["1"]
    assert "shenbi-review-group-factual" not in cs.steps_done
    assert cs.audit_results["group-factual"]["passed"] is False


def test_failed_core_audit_escalates_through_the_serial_failure_path(tmp_path):
    state = _wave_state(tmp_path, 1)
    state.config.max_revision_retries = 1
    run = _drive_audit_wave(
        state,
        tmp_path,
        wave_results=lambda tasks: [DispatchResult(False, -1, "", "api down") for _ in tasks],
    )
    assert run.reached is True
    assert state.pending_checkpoint.type is CheckpointType.ESCALATION
    assert "shenbi-review-group-factual" in (state.pending_checkpoint.context or "")
    assert state.chapter_loop.step_index == _FIRST_AUDIT_IDX


def test_invalid_core_report_keeps_the_cursor_on_the_wave(tmp_path):
    audits = tmp_path / "audits"
    audits.mkdir()
    starved = audits / "chapter-1-motivation.md"
    starved.write_text("**判定**: 待补（正文未提供）\n", encoding="utf-8")
    (audits / ".integrity-findings-1.jsonl").write_text(
        '{"file": "audits/chapter-1-motivation.md", '
        '"finding": "G4.av.starve_verdict:chapter-1-motivation.md — L1:判定行饿死形态「待补」"}\n',
        encoding="utf-8",
    )
    state = _wave_state(tmp_path, 1)
    run = _drive_audit_wave(state, tmp_path)
    assert run.reached is False
    assert state.chapter_loop.step_index == _FIRST_AUDIT_IDX
    cs = state.chapter_loop.chapter_states["1"]
    assert "shenbi-review-group-character" not in cs.steps_done
    assert "shenbi-review-group-factual" in cs.steps_done


def test_retry_is_charged_to_the_failing_audit_step(tmp_path):
    failing = "shenbi-review-group-craft"
    state = _wave_state(tmp_path, 1)
    _drive_audit_wave(
        state,
        tmp_path,
        wave_results=lambda tasks: [
            DispatchResult(t.skill != failing, 0, "", "api down" if t.skill == failing else "")
            for t in tasks
        ],
    )
    assert state.chapter_loop.retry_counts == {"ch1-shenbi-review-group-craft": 1}
    cs = state.chapter_loop.chapter_states["1"]
    assert "shenbi-review-group-factual" in cs.steps_done
    assert failing not in cs.steps_done


def test_successful_wave_clears_the_retry_count_of_every_audit_step(tmp_path):
    state = _wave_state(tmp_path, 1)
    for skill in _CORE_AUDIT_SKILLS:
        state.increment_retry(1, skill)
    _drive_audit_wave(state, tmp_path)
    assert state.chapter_loop.retry_counts == {}


def test_genre_audit_failure_does_not_keep_the_cursor(tmp_path):
    (tmp_path / "genre-config.json").write_text(
        '{"audit_dimensions": {"era": true}}', encoding="utf-8"
    )
    era = "shenbi-review-era"
    state = _wave_state(tmp_path, 1)
    run = _drive_audit_wave(
        state,
        tmp_path,
        wave_results=lambda tasks: [
            DispatchResult(t.skill != era, 0 if t.skill == era else -1, "", "era down")
            for t in tasks
        ],
        wave_g4=lambda skill, files, pd, chapter=None, phase=None: (
            {"status": "FAIL", "must_fix": ["G4.gen.not_found:audits/chapter-1-era.md"]}
            if skill == era
            else dict(_G4_PASS)
        ),
    )
    assert state.chapter_loop.step_index == _LAST_AUDIT_IDX + 1
    assert run.reached is False


# ---------------------------------------------------------------------------
# A7: State-settling G4 validation — resolve_g4_files
# ---------------------------------------------------------------------------
class TestResolveG4Files:
    """Tests resolve_g4_files for multi-file steps like state-settling."""

    def test_state_settling_returns_staging_truth_files(self, tmp_path):
        """State-settling step globs staging/truth/*.md."""
        from shenbi.pipeline.chapter_loop import (
            CHAPTER_STEPS,
            resolve_g4_files,
        )

        # Find state-settling step (step 7, index 6)
        ss_step = next(s for s in CHAPTER_STEPS if "state-settling" in s.skill)

        # Create staging/truth/ with some .md files
        staging_truth = tmp_path / "staging" / "truth"
        staging_truth.mkdir(parents=True)
        (staging_truth / "current_state.md").write_text("# state")
        (staging_truth / "character_matrix.md").write_text("# chars")
        (staging_truth / "not_markdown.txt").write_text("nope")

        files = resolve_g4_files(tmp_path, ss_step, chapter=5)
        assert len(files) >= 2
        assert any("current_state.md" in f for f in files)
        assert any("character_matrix.md" in f for f in files)
        # .txt file should NOT be in the list
        assert not any("not_markdown.txt" in f for f in files)

    def test_state_settling_empty_staging_returns_empty(self, tmp_path):
        """No staging/truth/ dir → returns empty list, no crash."""
        from shenbi.pipeline.chapter_loop import (
            CHAPTER_STEPS,
            resolve_g4_files,
        )

        ss_step = next(s for s in CHAPTER_STEPS if "state-settling" in s.skill)
        files = resolve_g4_files(tmp_path, ss_step, chapter=5)
        assert files == []

    def test_non_state_settling_returns_single_file(self, tmp_path):
        """Non-state-settling steps return single path unchanged."""
        from shenbi.pipeline.chapter_loop import (
            CHAPTER_STEPS,
            resolve_g4_files,
        )

        # spec #72: drafting no longer carries an md output_path (staging
        # bundle until split) — the single-file exemplar is planning.
        drafting_step = CHAPTER_STEPS[3]
        assert resolve_g4_files(tmp_path, drafting_step, chapter=3) == []
        planning_step = CHAPTER_STEPS[1]  # step 2: chapter-planning
        files = resolve_g4_files(tmp_path, planning_step, chapter=3)
        assert len(files) == 1
        assert "chapter-3-plan.md" in files[0]


# ---------------------------------------------------------------------------
# A5a: State-settling failure wiring — handle_state_settle_failure
# ---------------------------------------------------------------------------
@pytest.mark.last
class TestStateSettleFailureWiring:
    """Tests that state-settling failure calls handle_state_settle_failure."""

    def test_state_settle_failure_triggers_escalation(self, tmp_path, monkeypatch):
        """State-settling dispatch failure → ESCALATION checkpoint."""
        from shenbi.pipeline.chapter_loop import run_chapter_step
        from shenbi.pipeline.state import CheckpointType, PipelinePhase, PipelineState

        write_chapter_drafts(tmp_path, (3,))
        state = PipelineState.default(str(tmp_path))
        state.phase = PipelinePhase.CHAPTER_LOOP
        state.chapter_loop.current_chapter = 3
        state.chapter_loop.step_index = 8  # spec #72: settling is index 8

        # Mock dispatch to fail for state-settling
        monkeypatch.setattr(
            "shenbi.pipeline.chapter_loop.dispatch_skill",
            lambda *a, **kw: type("R", (), {"success": False})(),
        )
        monkeypatch.setattr(
            "shenbi.pipeline.chapter_loop.run_gate_g4",
            lambda *a, **kw: {"status": "PASS"},
        )

        result = run_chapter_step(state, tmp_path)
        # Should return True (checkpoint raised)
        assert result is True
        # Check chapter status is settling_failed
        cs = state.chapter_loop.chapter_states.get("3")
        assert cs is not None
        assert cs.status == "settling_failed"
        assert state.pending_checkpoint.type == CheckpointType.ESCALATION


# ---------------------------------------------------------------------------
# A5b: Scoring failure wiring — handle_scoring_failure for review-resonance
# ---------------------------------------------------------------------------
class TestScoringFailureWiring:
    """Tests review-resonance exit code handling via handle_scoring_failure.
    Review-resonance is now part of parallel audit dispatch; the scoring
    failure handler is tested directly rather than through run_chapter_step.
    """

    def test_exit_code_2_deterministic_zero_retry(self, tmp_path):
        """C33 (spec #47): exit_code=2 is deterministic_content — zero retry."""
        from shenbi.contracts.enums import FailureClass
        from shenbi.pipeline.error_handler import handle_scoring_failure

        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        assert handle_scoring_failure(state, 2) == (False, FailureClass.DETERMINISTIC_CONTENT)

    def test_exit_code_3_deterministic_zero_retry(self, tmp_path):
        """C33 (spec #47): exit_code=3 is deterministic_gate — zero retry."""
        from shenbi.contracts.enums import FailureClass
        from shenbi.pipeline.error_handler import handle_scoring_failure

        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        assert handle_scoring_failure(state, 3) == (False, FailureClass.DETERMINISTIC_GATE)


# ---------------------------------------------------------------------------
# A4: Escalation-review dispatch wiring
# ---------------------------------------------------------------------------
class TestEscalationWiring:
    """Tests that escalation-review is dispatched before ESCALATION checkpoint."""

    def test_dispatch_escalation_called_before_checkpoint(self, tmp_path, monkeypatch):
        """When retries exhausted, dispatch_escalation is called before set_checkpoint."""
        from shenbi.pipeline.chapter_loop import run_chapter_step
        from shenbi.pipeline.state import CheckpointType, PipelinePhase, PipelineState

        state = PipelineState.default(str(tmp_path))
        state.phase = PipelinePhase.CHAPTER_LOOP
        state.chapter_loop.current_chapter = 1
        # Step 4 (index 3): shenbi-chapter-drafting (non-audit, non-scoring)
        state.chapter_loop.step_index = 3
        state.chapter_loop.retry_counts = {"ch1-shenbi-chapter-drafting": 3}
        state.config.max_revision_retries = 3

        call_order = []

        def fake_dispatch_skill(skill, project_dir, prompt, **kwargs):
            call_order.append(("dispatch", skill))
            return type("R", (), {"success": False, "returncode": 1, "stderr": ""})()

        def fake_dispatch_escalation(
            project_dir, chapter, context="", details=None, failing_skill=None
        ):
            call_order.append(("escalation", chapter))
            return True

        monkeypatch.setattr("shenbi.pipeline.chapter_loop.dispatch_skill", fake_dispatch_skill)
        monkeypatch.setattr(
            "shenbi.pipeline.revision_router.dispatch_escalation",
            fake_dispatch_escalation,
        )
        monkeypatch.setattr(
            "shenbi.pipeline.chapter_loop.run_gate_g4",
            lambda *a, **kw: {"status": "PASS"},
        )

        run_chapter_step(state, tmp_path)
        assert ("escalation", 1) in call_order
        assert state.pending_checkpoint.type == CheckpointType.ESCALATION


# ---------------------------------------------------------------------------
# Resonance Score Parser (A2)
# ---------------------------------------------------------------------------
class TestResonanceScoreParser:
    """Tests parse_resonance_score from audit reports."""

    def test_parses_yaml_frontmatter(self, tmp_path):
        from shenbi.pipeline.chapter_loop import parse_resonance_score

        report = tmp_path / "resonance.md"
        report.write_text("---\nresonance_score: 87\n---\n# Report\n...")
        assert parse_resonance_score(report) == 87

    def test_parses_bold_label(self, tmp_path):
        from shenbi.pipeline.chapter_loop import parse_resonance_score

        report = tmp_path / "resonance.md"
        report.write_text("# Review\n\n**Resonance Score**: 92\n\nDetails...")
        assert parse_resonance_score(report) == 92

    def test_parses_plain_label(self, tmp_path):
        from shenbi.pipeline.chapter_loop import parse_resonance_score

        report = tmp_path / "resonance.md"
        report.write_text("Score: 75")
        assert parse_resonance_score(report) == 75

    def test_missing_file_returns_none(self, tmp_path):
        from shenbi.pipeline.chapter_loop import parse_resonance_score

        assert parse_resonance_score(tmp_path / "nonexistent.md") is None

    def test_no_score_found_returns_none(self, tmp_path):
        from shenbi.pipeline.chapter_loop import parse_resonance_score

        report = tmp_path / "resonance.md"
        report.write_text("# No score here\n\nJust text.")
        assert parse_resonance_score(report) is None


# ---------------------------------------------------------------------------
# Volume Map Alignment Check (Task 3)
# ---------------------------------------------------------------------------
class TestVolumeMapAlignment:
    """Tests _check_volume_map_alignment for blueprint deviation warnings."""

    @pytest.fixture
    def project_with_volume_map_and_chapter(self, tmp_path: Path) -> Path:
        outline_dir = tmp_path / "outline"
        outline_dir.mkdir()
        # CN row shape (2026-08-15, spec #6 R6 Step 3b migration)
        (outline_dir / "volume_map.md").write_text("""# Volume Map
## 第一卷：Awakening（第1-15章）

**章节范围**: 第1章 - 第15章

### 章节节点
| Ch | Role | Content |
|----|------|---------|
| 第1章 | opening | Lin Feng awakens, cultivates, meets elder |
""")
        chapters_dir = tmp_path / "chapters"
        chapters_dir.mkdir()
        return tmp_path

    def test_alignment_check_passes_when_key_terms_present(
        self, project_with_volume_map_and_chapter: Path
    ):
        from shenbi.pipeline.chapter_loop import _check_volume_map_alignment

        chapter_text = "Lin Feng slowly awoke in the dark cave. He began to cultivate, sensing the elder's presence."
        (project_with_volume_map_and_chapter / "chapters" / "chapter-1.md").write_text(chapter_text)

        with patch("shenbi.pipeline.chapter_loop.log") as mock_log:
            _check_volume_map_alignment(project_with_volume_map_and_chapter, chapter=1)
            # Should not warn when terms match
            warn_calls = [
                c for c in mock_log.warning.call_args_list if "volume_map_alignment" in str(c)
            ]
            assert len(warn_calls) == 0

    def test_alignment_check_warns_when_key_terms_missing(
        self, project_with_volume_map_and_chapter: Path
    ):
        from shenbi.pipeline.chapter_loop import _check_volume_map_alignment

        chapter_text = (
            "The sun rose over the mountains. Birds sang in the trees. A gentle breeze blew."
        )
        (project_with_volume_map_and_chapter / "chapters" / "chapter-1.md").write_text(chapter_text)

        with patch("shenbi.pipeline.chapter_loop.log") as mock_log:
            _check_volume_map_alignment(project_with_volume_map_and_chapter, chapter=1)
            mock_log.warning.assert_any_call(
                "volume_map_alignment",
                chapter=1,
                match_rate="0.0%",
                found_terms=[],
                missing_terms=["Lin", "Feng", "awakens", "cultivates", "meets", "elder"],
                expected="Lin Feng awakens, cultivates, meets elder",
            )

    def test_alignment_check_skips_when_no_volume_map(
        self, project_with_volume_map_and_chapter: Path
    ):
        from shenbi.pipeline.chapter_loop import _check_volume_map_alignment

        (project_with_volume_map_and_chapter / "outline" / "volume_map.md").unlink()
        chapter_text = "Anything."
        (project_with_volume_map_and_chapter / "chapters" / "chapter-1.md").write_text(chapter_text)

        with patch("shenbi.pipeline.chapter_loop.log") as mock_log:
            _check_volume_map_alignment(project_with_volume_map_and_chapter, chapter=1)
            warn_calls = [
                c for c in mock_log.warning.call_args_list if "volume_map_alignment" in str(c)
            ]
            assert len(warn_calls) == 0


def test_step_table_has_no_pre_revision_snapshot():
    skills = [s.skill for s in CHAPTER_STEPS]
    assert "pipeline-pre-revision-snapshot" not in skills


def test_revision_step_follows_sensitivity_audit():
    skills = [s.skill for s in CHAPTER_STEPS]
    assert skills.index("shenbi-review-sensitivity") + 1 == skills.index("shenbi-chapter-revision")


class TestAnyAuditHasFindings:
    """F340/F369/F370 (spec #27 T5): scan list single-sourced from the step
    table + audit vocabs + activation matrix; precise BLOCKING/FAIL markers.
    """

    def _state_with_audit(self, tmp_path, filename, content):
        from shenbi.pipeline.state import PipelineState

        proj = tmp_path / "proj"
        (proj / "audits").mkdir(parents=True, exist_ok=True)
        if filename is not None:
            (proj / "audits" / filename).write_text(content, encoding="utf-8")
        state = PipelineState(project_dir=str(proj))
        state.chapter_loop.current_chapter = 3
        return state

    def test_group_factual_blocking_triggers(self, tmp_path):
        """F340 P0: a group-* audit with a BLOCKING section must trigger
        revision gating (old 13-type list missed the group family).
        """
        from shenbi.pipeline.chapter_loop import any_audit_has_findings

        state = self._state_with_audit(
            tmp_path,
            "chapter-3-group-factual.md",
            "# 审计\n\n## BLOCKING Issues\n\n- 事实错误\n",
        )
        assert any_audit_has_findings(state) is True

    def test_genre_dimension_era_triggers(self, tmp_path):
        """F369: genre-activated audit families (era/…) must be scanned."""
        from shenbi.pipeline.chapter_loop import any_audit_has_findings

        state = self._state_with_audit(tmp_path, "chapter-3-era.md", "## BLOCKING\n时代错位\n")
        assert any_audit_has_findings(state) is True

    def test_real_production_blocking_audit_triggers(self, tmp_path):
        """F370: real BLOCKING product (xinghuo chapter audits) triggers;
        prose mentions of FAIL must not (precise marker, not substring).
        """
        import shutil

        from shenbi.pipeline.chapter_loop import any_audit_has_findings

        src = Path("novel-output/xinghuo-ranqiong/audits/chapter-2-memo-compliance.md")
        if not src.exists():  # production tree not present in this checkout
            pytest.skip("xinghuo-ranqiong production tree unavailable")
        proj = tmp_path / "proj"
        (proj / "audits").mkdir(parents=True)
        shutil.copy(src, proj / "audits" / "chapter-3-pacing.md")
        state = self._state_with_audit(tmp_path, None, "")
        state.project_dir = str(proj)
        # chapter-2-memo-compliance.md contains "## BLOCKING" (verified real product)
        assert any_audit_has_findings(state) is True

    def test_prose_fail_mention_does_not_trigger(self, tmp_path):
        """F370: bare 'FAIL' inside prose is not a marker."""
        from shenbi.pipeline.chapter_loop import any_audit_has_findings

        state = self._state_with_audit(
            tmp_path, "chapter-3-pacing.md", "本次审计未出现 FAIL 情况，一切正常。\n"
        )
        assert any_audit_has_findings(state) is False

    def test_every_fixed_audit_report_is_scanned(self, tmp_path):
        """Each per-dimension report the six fixed audit skills write is on the
        scan list (the groups write continuity/pacing/..., not a group file).
        """
        from shenbi.pipeline.chapter_loop import any_audit_has_findings

        reports = sorted(
            {
                Path(rel).name
                for step in CHAPTER_STEPS
                if step.is_audit
                for rel in audit_report_paths(3, step.skill)
                if "chapter-3-" in rel
            }
        )
        assert len(reports) == 14, reports
        for name in reports:
            state = self._state_with_audit(tmp_path, name, "## 审计\n\n- [BLOCKING] L12 事实错误\n")
            assert any_audit_has_findings(state) is True, name


class TestAuditRoutedRevisionQueuesResettle:
    """Probe2 matrix-D gap: an audit-routed (step-15) revision changed the
    chapter AFTER settle, but nothing queued a re-settlement — truth files
    kept the PRE-revision draft's facts (only the checkpoint-routed path,
    a27ccf4e's PER_CHAPTER DERIVED_TRUTH_MAP entries, re-settled). The
    revision step's success path must queue the same settle re-dispatch.
    """

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_revision_success_queues_settle_redispatch(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 15  # spec #72: step 16 = chapter-revision
        audits = tmp_path / "audits"
        audits.mkdir(exist_ok=True)
        (audits / "chapter-1-anti-ai.md").write_text(
            "- [BLOCKING] test finding\n", encoding="utf-8"
        )
        run_chapter_step(state, tmp_path)
        entries = [
            d
            for d in state.pending_re_dispatches
            if d.get("skill") == "shenbi-state-settling" and d.get("chapter") == 1
        ]
        assert entries, "audit-routed revision did not queue a settle re-dispatch"
        assert entries[0]["checkpoint_type"] == CheckpointType.PER_CHAPTER.value

    @patch("shenbi.pipeline.chapter_loop.dispatch_skill")
    @patch("shenbi.pipeline.chapter_loop.run_gate_g4")
    def test_queue_is_deduped(self, mock_g4, mock_disp, tmp_path):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 15  # spec #72: revision idx
        audits = tmp_path / "audits"
        audits.mkdir(exist_ok=True)
        (audits / "chapter-1-anti-ai.md").write_text(
            "- [BLOCKING] test finding\n", encoding="utf-8"
        )
        state.pending_re_dispatches.append(
            {
                "skill": "shenbi-state-settling",
                "checkpoint_type": CheckpointType.PER_CHAPTER.value,
                "chapter": 1,
                "feedback": "already queued",
            }
        )
        run_chapter_step(state, tmp_path)
        entries = [
            d
            for d in state.pending_re_dispatches
            if d.get("skill") == "shenbi-state-settling" and d.get("chapter") == 1
        ]
        assert len(entries) == 1


class TestEscalationInjectsFailingSkillReads:
    """Probe2: escalation reports rendered the REPORT skill's own reads
    instead of the failing skill's contract reads. dispatch_escalation now
    injects the machine-provided availability list when failing_skill is
    passed.
    """

    @patch("shenbi.pipeline.revision_router.dispatch_skill")
    def test_failing_skill_reads_ride_the_prompt(self, mock_disp, tmp_path):
        from shenbi.pipeline.revision_router import dispatch_escalation

        mock_disp.return_value = DispatchResult(False, 1, "", "boom")
        (tmp_path / "novel.json").write_text("{}", encoding="utf-8")
        dispatch_escalation(
            tmp_path,
            None,
            context="Genesis step 3 (x) failed",
            failing_skill="shenbi-worldbuilding",
        )
        prompt = mock_disp.call_args[0][2]
        assert "FAILING SKILL CONTRACT READS" in prompt
        assert "novel.json — AVAILABLE" in prompt

    @patch("shenbi.pipeline.revision_router.dispatch_skill")
    def test_no_failing_skill_keeps_prompt_plain(self, mock_disp, tmp_path):
        from shenbi.pipeline.revision_router import dispatch_escalation

        mock_disp.return_value = DispatchResult(False, 1, "", "boom")
        dispatch_escalation(tmp_path, 5, context="revision cap exceeded")
        prompt = mock_disp.call_args[0][2]
        assert "FAILING SKILL CONTRACT READS" not in prompt


class TestParallelPostDraftFailureFeedback:
    """probe17 ch1 step 7 (adjudication /tmp/probe17-adjudication-006.md): the
    parallel post-draft dispatch-failure branch dropped the guard's pointed
    stderr — retries 2-3 re-ran the ORIGINAL prompt verbatim (identical
    outputs, blind-retry signature) while the serial branch and the parallel
    G4 branch both route corrective feedback. The increment-shape guard's
    teaching message never reached the model; the escalation was
    misattributed to a shape contradiction. Both parallel slots (lifecycle +
    settling) must route stderr into the corrective slot.
    """

    def _state_at_lifecycle(self, tmp_path):
        write_chapter_drafts(tmp_path, (1,))
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = 1
        state.chapter_loop.step_index = 7  # spec #72: foreshadowing-lifecycle (step 8)
        return state

    def test_lifecycle_dispatch_failure_routes_stderr(self, tmp_path):
        state = self._state_at_lifecycle(tmp_path)
        guard_msg = "输出未落盘——append_dedup 增量包含整档脚手架……合法形态：表格行增量"
        with (
            patch(
                "shenbi.pipeline.chapter_loop.run_post_draft_pair",
                return_value=(
                    DispatchResult(False, -1, "", guard_msg),
                    DispatchResult(True, 0, "{}", ""),
                ),
            ),
        ):
            run_chapter_step(state, tmp_path)
        fb = state.chapter_loop.retry_feedback.get("ch1-shenbi-foreshadowing-lifecycle")
        assert fb is not None and guard_msg in fb, state.chapter_loop.retry_feedback

    def test_settling_dispatch_failure_routes_stderr(self, tmp_path):
        state = self._state_at_lifecycle(tmp_path)
        guard_msg = "settle 增量被拒：请只发本章增量行"
        with (
            patch(
                "shenbi.pipeline.chapter_loop.run_post_draft_pair",
                return_value=(
                    DispatchResult(True, 0, "{}", ""),
                    DispatchResult(False, -1, "", guard_msg),
                ),
            ),
        ):
            run_chapter_step(state, tmp_path)
        fb = state.chapter_loop.retry_feedback.get("ch1-shenbi-state-settling")
        assert fb is not None and guard_msg in fb, state.chapter_loop.retry_feedback


def test_should_skip_audit_rejects_invalid_streak() -> None:
    """Spec #109 T4b: an invalid product never feeds the cascade streak."""
    from shenbi.pipeline.chapter_loop import should_skip_audit

    hist_ok = [
        {"skill": "texture", "chapter": c, "passed": True, "hard_failures": 0, "valid": True}
        for c in (1, 2, 3)
    ]
    assert should_skip_audit("texture", hist_ok, current_chapter=4) is True
    hist_bad = [dict(r, valid=False) for r in hist_ok]
    assert should_skip_audit("texture", hist_bad, current_chapter=4) is False
    # legacy entries without the key stay valid (back-compat)
    hist_legacy = [{k: v for k, v in r.items() if k != "valid"} for r in hist_ok]
    assert should_skip_audit("texture", hist_legacy, current_chapter=4) is True
