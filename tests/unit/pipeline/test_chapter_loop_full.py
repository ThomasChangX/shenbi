"""Integration test: full chapter loop with audit + staging + context (W5T2).

Verifies the complete per-chapter flow exercising all three layers together:
staging (steps 2 + 7), context assembly (step 4), and the audit core circle
+ revision routing. The brief's canonical flow
is: plan(staging) -> checkpoint -> context -> draft -> settle(staging) ->
checkpoint -> audit(7 core) -> resonance -> revision (pre-revision snapshot step removed, spec #26 path 3).

The test drives the real chapter_loop orchestrator (``run_chapter_step``) and,
for the CLI surface, ``main(["next", ...])``. Only the external subprocess
boundaries (skill dispatch, G3/G4 gate CLIs) and the I/O-heavy context
retrieval (assemble_context/write_context_file) are stubbed. The orchestrator
logic under test is the real code.

NOTE on location: placed in ``tests/unit/pipeline/`` rather than the brief's
``tests/integration/pipeline/`` to honour the project-wide convention recorded
in the SDD progress ledger ("Tests in tests/unit/pipeline/") and to share the
``sample_seed_content`` fixture from the pipeline conftest. (Same rationale as
W5T1's test_genesis_to_loop.py.)
"""

from __future__ import annotations

import io
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from shenbi.pipeline.chapter_loop import CHAPTER_STEPS, run_chapter_step
from shenbi.pipeline.cli import main
from shenbi.pipeline.context_assemble import ContextPackage, ContextSection
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.machine import clear_checkpoint, load_state, save_state
from shenbi.pipeline.revision_router import RevisionRoute
from shenbi.pipeline.state import (
    CheckpointType,
    PipelinePhase,
    PipelineState,
    ReviewDecision,
)


@pytest.fixture(autouse=True)
def _audit_reads_precheck_stub(monkeypatch):
    """Spec #105 T3 orthogonal guard stub (audit-T5 C1).

    This file tests state-machine/wave mechanics; its minimal tmp project
    omits contract-required reads. Read-readiness has dedicated coverage in
    tests/unit/pipeline/test_audit_readiness.py (zero-dispatch red tests plus
    the production false-positive sweep).
    """
    monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", lambda *a, **kw: [])


_GATE_PASS = {"status": "PASS"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_singleton_bundle(project_dir: Path, n: int) -> None:
    """Write a spec #72 minimal valid singleton staging bundle (test-side)."""
    staging = Path(project_dir) / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    hook_a = "数目又数了一遍？"
    hook_b = "门在身后合上了，他为什么没回头？"
    parts = [
        f"===CH:{n}===",
        "## PRE_WRITE_CHECK",
        "",
        "- x",
        "",
        f"# 第{n}章",
        f"# 测试章{n}题",
        "",
        "<!--SCENE-->",
        "灯" * 1900,
        hook_a,
        "<!--SCENE-->",
        "灯" * 1900,
        hook_b,
        "",
        "## POST_WRITE_SELF_CHECK",
        "",
        "- y",
        "",
    ]
    (staging / f"chapter-{n}-bundle.md").write_text("\n".join(parts), encoding="utf-8")
    side = staging / "chapters" / f"chapter-{n}-decisions.json"
    side.parent.mkdir(parents=True, exist_ok=True)
    side.write_text("{}", encoding="utf-8")


def _drive_to_checkpoint(state: PipelineState, project_dir: Path) -> None:
    """Call run_chapter_step until it returns True (checkpoint reached)."""
    while not run_chapter_step(state, project_dir):
        pass


def _run(argv: list[str], monkeypatch: pytest.MonkeyPatch) -> int:
    """Invoke main() with argv, capturing stdout to avoid structlog coupling.

    configure_logging() binds structlog to sys.stderr on first use; capsys
    closes its capture streams at teardown which raises across tests. An
    explicit StringIO avoids that coupling (same convention as test_e2e.py).
    """
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    return main(argv)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def chapter_state(tmp_path: Path) -> PipelineState:
    """PipelineState positioned at chapter 1, step 0, in chapter-loop phase."""
    from tests.unit.pipeline.conftest import write_chapter_drafts

    # #51: the draft-consuming steps (lifecycle/settle/revision) precheck
    # chapters/chapter-1.md — dispatch is mocked, so the draft never lands
    # via the drafting step and must exist up front.
    write_chapter_drafts(tmp_path, (1,))
    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 1
    # Minimal token ledger so chapter completion's product-contract check
    # (z11 F1313) sees a non-empty cost ledger. Dispatch is mocked in these
    # tests, so no real ledger entries are ever appended.
    (tmp_path / "cost").mkdir(exist_ok=True)
    (tmp_path / "cost" / "token-ledger.jsonl").write_text(
        '{"event": "dispatch", "skill": "test-setup", "total_tokens": 0}\n',
        encoding="utf-8",
    )
    return state


@pytest.fixture
def chapter_succeeds():
    """Stub all external boundaries for a clean full-chapter run.

    Mocks dispatch/G4/G3, parallel review dispatch, safe_write, context
    retrieval (assemble + write), and revision routing (no audit issues ->
    NO_REVISION -> revision skipped). Returns the started mocks so tests can
    assert call counts and arguments.
    """
    pkg = ContextPackage(
        chapter_role="推进/转折",
        sections=[
            ContextSection(
                source="route-c:book_spine",
                priority=0.6,
                text="The book spine.",
                category="route-c",
                estimated_tokens=10,
            )
        ],
        total_tokens=10,
    )
    with ExitStack() as stack:

        def _dispatch_and_stage_bundle(skill, project_dir, prompt, **_kw):
            # spec #72: the drafting dispatch must leave a REAL staging bundle
            # for the pipeline-scene-split step (deterministic, unmocked).
            if skill == "shenbi-chapter-drafting":
                from shenbi.pipeline.chapter_loop import bundle_chapters

                ctx = _kw.get("ctx")
                st = ctx.state if ctx is not None else None
                n = st.chapter_loop.current_chapter if st is not None else 1
                for m in bundle_chapters(Path(project_dir), n):
                    _write_singleton_bundle(Path(project_dir), m)
            return DispatchResult(True, 0, "{}", "")

        dispatch = stack.enter_context(
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                side_effect=_dispatch_and_stage_bundle,
            )
        )
        # Serial WRITE_SHARED member (review-resonance) dispatches through the
        # parallel_dispatch seam inside dispatch_with_retry (C32 R4 follow-up).
        serial_disp = stack.enter_context(
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            )
        )
        g4 = stack.enter_context(
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value=_GATE_PASS)
        )
        g3 = stack.enter_context(
            patch("shenbi.pipeline.chapter_loop.run_gate_g3", return_value=_GATE_PASS)
        )
        req = stack.enter_context(
            patch(
                "shenbi.pipeline.chapter_loop.requires_independent",
                side_effect=lambda skill: skill == "shenbi-review-resonance",
            )
        )
        # Parallel dispatch: return success results for all tasks.
        par_disp = stack.enter_context(
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel",
                side_effect=lambda tasks, on_task_complete=None, state=None: [
                    DispatchResult(True, 0, "{}", "") for _ in tasks
                ],
            )
        )
        # Consolidation: return clean summary (no BLOCKING).
        par_cons = stack.enter_context(
            patch(
                "shenbi.pipeline.parallel_dispatch.consolidate_review_results",
                return_value="# Chapter 1 — Consolidated Review Results\n\nNo BLOCKING or CRITICAL issues found across all reviews.\n",
            )
        )
        assemble = stack.enter_context(
            patch(
                "shenbi.pipeline.context_assemble.assemble_context",
                return_value=pkg,
            )
        )
        write_ctx = stack.enter_context(
            patch(
                "shenbi.pipeline.context_assemble.write_context_file",
                return_value=Path("context/chapter-1-context.md"),
            )
        )
        collect = stack.enter_context(
            patch(
                "shenbi.pipeline.chapter_loop.collect_audit_issues",
                return_value=([], False),
            )
        )
        route = stack.enter_context(
            patch(
                "shenbi.pipeline.chapter_loop.route_chapter_revision",
                return_value=RevisionRoute.NO_REVISION,
            )
        )
        # Dispatch is stubbed, so declared outputs never materialize here —
        # neutralize the F1112 output guard (it has dedicated tests).
        stack.enter_context(
            patch(
                "shenbi.pipeline.chapter_loop._step_output_exists",
                return_value=True,
            )
        )
        yield SimpleNamespace(
            dispatch=dispatch,
            serial_disp=serial_disp,
            g4=g4,
            g3=g3,
            req=req,
            par_disp=par_disp,
            par_cons=par_cons,
            assemble=assemble,
            write_ctx=write_ctx,
            collect=collect,
            route=route,
        )


def _drive_three_segments(state: PipelineState, project_dir: Path) -> None:
    """Run the full chapter: chapter-memo -> state-settle -> per-chapter."""
    _drive_to_checkpoint(state, project_dir)
    clear_checkpoint(state, ReviewDecision.APPROVE)
    _drive_to_checkpoint(state, project_dir)
    clear_checkpoint(state, ReviewDecision.APPROVE)
    _drive_to_checkpoint(state, project_dir)


# ---------------------------------------------------------------------------
# Full chapter sequence: staging + context + audit together
# ---------------------------------------------------------------------------


class TestFullChapterSequence:
    """Drive a complete chapter through all steps with all layers active."""

    def test_plan_checkpoint_raised_at_step_2(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """Steps 1-2 advance; chapter-planning raises the chapter-memo checkpoint."""
        _drive_to_checkpoint(chapter_state, tmp_path)
        assert chapter_state.pending_checkpoint.type == CheckpointType.CHAPTER_MEMO
        assert chapter_state.chapter_loop.step_index == 2
        # Step 1 (volume-align) is pipeline-internal (not dispatched); only step 2 is.
        assert chapter_succeeds.dispatch.call_count == 1

    def test_settle_checkpoint_raised_at_step_7(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """After clearing chapter-memo, steps 3-8 advance to state-settle (now at step 8)."""
        _drive_to_checkpoint(chapter_state, tmp_path)
        clear_checkpoint(chapter_state, ReviewDecision.APPROVE)
        _drive_to_checkpoint(chapter_state, tmp_path)
        assert chapter_state.pending_checkpoint.type == CheckpointType.STATE_SETTLE
        # spec #72: after parallel dispatch of steps 8-9, step_index advances past both → 9.
        assert chapter_state.chapter_loop.step_index == 9
        # Steps 2,4 (seg 2) + lifecycle + settling (parallel, 2 calls) = 4 dispatches.
        assert chapter_succeeds.dispatch.call_count == 4

    def test_full_chapter_completes_with_per_chapter_checkpoint(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """All 16 steps run; chapter completes and raises per-chapter checkpoint."""
        _drive_three_segments(chapter_state, tmp_path)

        assert chapter_state.pending_checkpoint.type == CheckpointType.PER_CHAPTER
        assert chapter_state.chapter_loop.current_chapter == 2
        assert chapter_state.chapter_loop.step_index == 0
        # 4 dispatched steps via the chapter_loop seam: chapter-planning,
        # chapter-drafting, lifecycle, settling (the other audits are
        # parallel-dispatched).
        # review-resonance runs serially through the parallel_dispatch seam
        # (its contract updates shared truth files, F532/C32 R4; since the
        # R4 follow-up it retries via dispatch_with_retry like wave members).
        # (volume-align, context-prepare, post-draft-extract, linguistic-drift-check
        #  are pipeline-internal;
        #  revision is skipped with NO_REVISION route).
        assert chapter_succeeds.dispatch.call_count == 4
        assert chapter_succeeds.serial_disp.call_count == 1
        # spec #72: +scene-split per-chapter G4.cd; +the six core audit
        # reports the audit wave gates itself.
        assert chapter_succeeds.g4.call_count == 11
        # G3 is not called in the parallel-dispatch audit path.
        assert chapter_succeeds.g3.call_count == 0
        # Parallel dispatch called once (wave 1).
        assert chapter_succeeds.par_disp.call_count >= 1

    def test_all_steps_recorded_in_steps_done(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """steps_done includes every step (internal, dispatched, and skipped)."""
        _drive_three_segments(chapter_state, tmp_path)

        cs = chapter_state.chapter_loop.chapter_states["1"]
        all_skills = [s.skill for s in CHAPTER_STEPS]
        assert cs.steps_done == all_skills
        assert len(cs.steps_done) == len(CHAPTER_STEPS)


# ---------------------------------------------------------------------------
# Staging + checkpoint artifacts
# ---------------------------------------------------------------------------


class TestStagingAndCheckpointArtifacts:
    """Staging steps raise checkpoints whose G4 validates the staging copy."""

    def test_chapter_planning_g4_validates_staging_path(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """G4 for chapter-planning receives staging/plans/chapter-1-plan.md."""
        _drive_to_checkpoint(chapter_state, tmp_path)
        g4_calls = chapter_succeeds.g4.call_args_list
        # First G4 call is step 2 (chapter-planning); step 1 is pipeline-internal.
        planning_files = g4_calls[0][0][1]
        assert any("staging/plans/chapter-1-plan.md" in f for f in planning_files)

    def test_chapter_planning_checkpoint_artifact(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """chapter-memo checkpoint points at the chapter plan artifact."""
        _drive_to_checkpoint(chapter_state, tmp_path)
        assert chapter_state.pending_checkpoint.artifact == "plans/chapter-1-plan.md"
        assert chapter_state.pending_checkpoint.chapter == 1

    def test_state_settling_checkpoint_artifact(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """state-settle checkpoint has a non-null artifact (state-settling has
        no single output file, so the artifact falls back to chapter-N/name).
        """
        _drive_to_checkpoint(chapter_state, tmp_path)
        clear_checkpoint(chapter_state, ReviewDecision.APPROVE)
        _drive_to_checkpoint(chapter_state, tmp_path)
        cp = chapter_state.pending_checkpoint
        assert cp.type == CheckpointType.STATE_SETTLE
        assert cp.artifact is not None
        assert "state-settling" in cp.artifact

    def test_staging_prompt_includes_staging_dir(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """Dispatch prompt for staging skills tells the skill to use staging/."""
        _drive_to_checkpoint(chapter_state, tmp_path)
        # step 2 (chapter-planning) is the only dispatched step in this segment;
        # step 1 (volume-align) is pipeline-internal and not dispatched.
        planning_prompt = chapter_succeeds.dispatch.call_args_list[0][0][2]
        assert "staging/" in planning_prompt


# ---------------------------------------------------------------------------
# Context assembly integration
# ---------------------------------------------------------------------------


class TestContextAssemblyIntegration:
    """Steps 2-3 materialize the three-route context package before drafting."""

    def _approve_with_committed_plan(self, state: PipelineState, project_dir: Path) -> None:
        """Drive to the CHAPTER_MEMO checkpoint, approve, and materialize the
        committed plan (C30 R3: dispatch is stubbed, so the committed plan the
        step-3 assembly guard requires must be created explicitly).
        """
        _drive_to_checkpoint(state, project_dir)
        clear_checkpoint(state, ReviewDecision.APPROVE)
        plans = project_dir / "plans"
        plans.mkdir(parents=True, exist_ok=True)
        (plans / "chapter-1-plan.md").write_text("# plan\n", encoding="utf-8")

    def test_assemble_context_called_with_chapter_plan(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """assemble_context receives the project dir and chapter-1 plan path
        (once: step-3 context-prepare only — C30 R3 moved assembly off step 2).
        """
        self._approve_with_committed_plan(chapter_state, tmp_path)
        _drive_to_checkpoint(chapter_state, tmp_path)
        assert chapter_succeeds.assemble.call_count == 1
        chapter_succeeds.assemble.assert_any_call(tmp_path, "plans/chapter-1-plan.md")

    def test_write_context_file_called_once(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """write_context_file materializes context/chapter-1-context.md once
        (step-3 only — C30 R3 moved assembly off step 2).
        """
        self._approve_with_committed_plan(chapter_state, tmp_path)
        _drive_to_checkpoint(chapter_state, tmp_path)
        assert chapter_succeeds.write_ctx.call_count == 1

    def test_context_assembly_before_drafting(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """Context materialization (step 3) happens before chapter-drafting (step 4)."""
        self._approve_with_committed_plan(chapter_state, tmp_path)
        _drive_to_checkpoint(chapter_state, tmp_path)
        assert chapter_succeeds.assemble.call_count == 1
        dispatch_skills = [c[0][0] for c in chapter_succeeds.dispatch.call_args_list]
        assert "shenbi-chapter-drafting" in dispatch_skills


# ---------------------------------------------------------------------------
# Audit circle + revision routing
# ---------------------------------------------------------------------------


class TestAuditCircleAndRevisionRouting:
    """6 domain-grouped audits run in parallel, then revision routing decides the revision step."""

    def test_all_seven_core_audits_recorded(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """All 6 core-circle audit skills appear in steps_done."""
        _drive_three_segments(chapter_state, tmp_path)
        cs = chapter_state.chapter_loop.chapter_states["1"]
        for step in CHAPTER_STEPS:
            if step.is_audit:
                assert step.skill in cs.steps_done

    def test_audit_wave_g4_covers_every_core_report(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """G4 validates every core audit's report files in the audit wave.

        The wave dispatches all six audits itself, so their reports never
        reach the serial step's G4; the wave runs the gate over each skill's
        leader-chapter report paths and names the chapter and phase, which
        is what records the verdict in the gate manifest.
        """
        from shenbi.pipeline.audit_layer import audit_report_paths

        _drive_three_segments(chapter_state, tmp_path)
        gated: dict[str, list[list[str]]] = {}
        for call in chapter_succeeds.g4.call_args_list:
            files = call[0][1]
            if call.kwargs.get("phase") == "chapter_loop" and any("audits/" in f for f in files):
                gated.setdefault(call[0][0], []).append(files)
        for step in CHAPTER_STEPS:
            if step.is_audit:
                assert gated.get(step.skill) == [
                    [p for p in audit_report_paths(1, step.skill) if "chapter-1-" in p]
                ], step.skill

    def test_revision_routing_runs_after_resonance(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """collect_audit_issues + route_chapter_revision fire after all reviews."""
        _drive_three_segments(chapter_state, tmp_path)
        chapter_succeeds.collect.assert_called_once_with(tmp_path, 1)
        chapter_succeeds.route.assert_called_once()

    def test_revision_skipped_when_no_issues(
        self, chapter_state: PipelineState, chapter_succeeds, tmp_path: Path
    ) -> None:
        """Step 16 (chapter-revision) is skipped when route is NO_REVISION."""
        _drive_three_segments(chapter_state, tmp_path)
        cs = chapter_state.chapter_loop.chapter_states["1"]
        assert cs.audit_results["revision_route"] == RevisionRoute.NO_REVISION.value
        # chapter-revision is still recorded in steps_done (ran as a no-op).
        assert "shenbi-chapter-revision" in cs.steps_done
        # 4 dispatches via the chapter_loop seam: chapter-planning,
        # chapter-drafting, lifecycle, settling; review-resonance runs serially
        # through the parallel_dispatch seam (WRITE_SHARED contract writes,
        # F532/C32 R4; other audits are parallel-dispatched).
        # (volume-align, context-prepare, post-draft-extract, linguistic-drift-check
        #  are pipeline-internal; revision is skipped).
        assert chapter_succeeds.dispatch.call_count == 4
        assert chapter_succeeds.serial_disp.call_count == 1

    def test_revision_dispatched_when_issues_found(
        self, chapter_state: PipelineState, tmp_path: Path
    ) -> None:
        """Revision step dispatches when audit issues are found and route != NO_REVISION."""
        issues = [
            {
                "severity": "CRITICAL",
                "category": "craft",
                "file": "audits/chapter-1-anti-ai.md",
            }
        ]
        with (
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                side_effect=lambda skill, project_dir, prompt, **_kw: (
                    _write_singleton_bundle(Path(project_dir), 1)
                    if skill == "shenbi-chapter-drafting"
                    else None,
                    DispatchResult(True, 0, "{}", ""),
                )[1],
            ) as mock_disp,
            # Serial review-resonance dispatches through the parallel_dispatch
            # seam inside dispatch_with_retry (C32 R4 follow-up).
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ) as mock_serial_disp,
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value=_GATE_PASS),
            patch("shenbi.pipeline.chapter_loop._step_output_exists", return_value=True),
            patch("shenbi.pipeline.chapter_loop.run_gate_g3", return_value=_GATE_PASS),
            patch(
                "shenbi.pipeline.chapter_loop.requires_independent",
                side_effect=lambda skill: skill == "shenbi-review-resonance",
            ),
            # Parallel dispatch mocks (Task 7).
            patch(
                "shenbi.pipeline.parallel_dispatch.dispatch_reviews_parallel",
                side_effect=lambda tasks, on_task_complete=None, state=None: [
                    DispatchResult(True, 0, "{}", "") for _ in tasks
                ],
            ),
            patch(
                "shenbi.pipeline.parallel_dispatch.consolidate_review_results",
                return_value="# Chapter 1 — Consolidated Review Results\n\nNo BLOCKING or CRITICAL issues found across all reviews.\n",
            ),
            patch(
                "shenbi.pipeline.context_assemble.assemble_context",
                return_value=ContextPackage(),
            ),
            patch("shenbi.pipeline.context_assemble.write_context_file"),
            patch(
                "shenbi.pipeline.chapter_loop.collect_audit_issues",
                return_value=(issues, False),
            ),
            patch(
                "shenbi.pipeline.chapter_loop.route_chapter_revision",
                return_value=RevisionRoute.SPOT_FIX,
            ),
            # any_audit_has_findings scans disk files; mock it since audit
            # output files are not written to disk in this test.
            patch(
                "shenbi.pipeline.chapter_loop.any_audit_has_findings",
                return_value=True,
            ),
        ):
            _drive_three_segments(chapter_state, tmp_path)
            assert chapter_state.pending_checkpoint.type == CheckpointType.PER_CHAPTER
            # 5 dispatches via the chapter_loop seam: chapter-planning,
            # chapter-drafting, lifecycle, settling, + chapter-revision
            # (SPOT_FIX route); review-resonance rides the serial
            # parallel_dispatch seam (1 call, F532/C32 R4 + follow-up).
            assert mock_disp.call_count == 5
            assert mock_serial_disp.call_count == 1
            assert mock_serial_disp.call_args.kwargs["skill"] == "shenbi-review-resonance"
            cs = chapter_state.chapter_loop.chapter_states["1"]
            assert cs.audit_results["revision_route"] == RevisionRoute.SPOT_FIX.value


# ---------------------------------------------------------------------------
# CLI-driven chapter loop
# ---------------------------------------------------------------------------


class TestCLIChapterLoop:
    """main(['next', ...]) drives the chapter loop through the real CLI."""

    def test_next_stops_at_chapter_memo(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Brief example: next drives to chapter-memo checkpoint after step 2."""
        project = tmp_path / "novel"
        project.mkdir()
        state = PipelineState.default(str(project))
        state.phase = PipelinePhase.CHAPTER_LOOP
        state.chapter_loop.current_chapter = 1
        save_state(project, state)

        with (
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value=_GATE_PASS),
            patch("shenbi.pipeline.chapter_loop._step_output_exists", return_value=True),
        ):
            rc = _run(["next", str(project)], monkeypatch)

        assert rc == 0
        state = load_state(project)
        assert state.pending_checkpoint.type.value == "chapter-memo"

    def test_review_approve_commits_staging(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Review approve commits staging file to its final path."""
        project = tmp_path / "novel"
        project.mkdir()
        state = PipelineState.default(str(project))
        state.phase = PipelinePhase.CHAPTER_LOOP
        state.chapter_loop.current_chapter = 1
        save_state(project, state)

        with (
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value=_GATE_PASS),
            patch("shenbi.pipeline.chapter_loop._step_output_exists", return_value=True),
        ):
            _run(["next", str(project)], monkeypatch)

        # Simulate the dispatched skill having written to staging.
        staging_file = project / "staging" / "plans" / "chapter-1-plan.md"
        staging_file.parent.mkdir(parents=True, exist_ok=True)
        staging_file.write_text("# Chapter 1 Plan", encoding="utf-8")

        rc = _run(["review", str(project), "approve"], monkeypatch)
        assert rc == 0

        final = project / "plans" / "chapter-1-plan.md"
        assert final.exists()
        assert final.read_text(encoding="utf-8") == "# Chapter 1 Plan"
        # Staging is cleared after commit.
        assert not staging_file.exists()

    def test_review_reject_clears_staging(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Review reject clears staging without committing."""
        project = tmp_path / "novel"
        project.mkdir()
        state = PipelineState.default(str(project))
        state.phase = PipelinePhase.CHAPTER_LOOP
        state.chapter_loop.current_chapter = 1
        save_state(project, state)

        with (
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                return_value=DispatchResult(True, 0, "{}", ""),
            ),
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value=_GATE_PASS),
            patch("shenbi.pipeline.chapter_loop._step_output_exists", return_value=True),
        ):
            _run(["next", str(project)], monkeypatch)

        staging_file = project / "staging" / "plans" / "chapter-1-plan.md"
        staging_file.parent.mkdir(parents=True, exist_ok=True)
        staging_file.write_text("# Chapter 1 Plan", encoding="utf-8")

        rc = _run(["review", str(project), "reject"], monkeypatch)
        assert rc == 0

        assert not staging_file.exists()
        assert not (project / "plans" / "chapter-1-plan.md").exists()
        state = load_state(project)
        assert state.pending_checkpoint.type == CheckpointType.NONE

    def test_next_blocked_while_checkpoint_pending(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Next is refused when a checkpoint is already pending."""
        project = tmp_path / "novel"
        project.mkdir()
        state = PipelineState.default(str(project))
        state.phase = PipelinePhase.CHAPTER_LOOP
        state.chapter_loop.current_chapter = 1
        save_state(project, state)

        with (
            patch(
                "shenbi.pipeline.chapter_loop.dispatch_skill",
                side_effect=lambda skill, project_dir, prompt, **_kw: (
                    _write_singleton_bundle(Path(project_dir), 1)
                    if skill == "shenbi-chapter-drafting"
                    else None,
                    DispatchResult(True, 0, "{}", ""),
                )[1],
            ) as mock_disp,
            patch("shenbi.pipeline.chapter_loop.run_gate_g4", return_value=_GATE_PASS),
            patch("shenbi.pipeline.chapter_loop._step_output_exists", return_value=True),
        ):
            rc1 = _run(["next", str(project)], monkeypatch)
            assert rc1 == 0
            dispatches_after_first = mock_disp.call_count

            # Second next is blocked (checkpoint still pending).
            rc2 = _run(["next", str(project)], monkeypatch)
            assert rc2 != 0
            assert mock_disp.call_count == dispatches_after_first
