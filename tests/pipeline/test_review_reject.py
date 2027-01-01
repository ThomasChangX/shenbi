"""F340/F341/F304: REJECT redo semantics + parallel staging commit + budget-capture checkpoint."""

from shenbi.exceptions import RetryExhaustedError
from shenbi.pipeline.machine import clear_checkpoint, set_checkpoint
from shenbi.pipeline.state import CheckpointType, PipelineState, ReviewDecision


def _state() -> PipelineState:
    return PipelineState.default("/tmp/proj")


def test_reject_genesis_complete_rolls_back_cursor():
    """Acceptance: genesis-complete reject -> current_step rolls back (step 17 redo)."""
    from shenbi.orchestration.checkpoint_flow import apply_reject_redo

    state = _state()
    state.genesis.current_step = 17
    set_checkpoint(state, CheckpointType.GENESIS_COMPLETE)
    apply_reject_redo(state, state.pending_checkpoint)
    assert state.genesis.current_step == 16


def test_genesis_complete_rollback_unmarks_redo_skill():
    """Fixcheck escalation (2026-09-29): rolling the cursor back without
    un-marking the step's skill left it in genesis.skills_done, so the step-17
    re-dispatch recorded the scorer route as also a generator route and G3.4
    (scorer == generator) failed deterministically 3/3.
    """
    from shenbi.orchestration.checkpoint_flow import apply_reject_redo

    state = _state()
    state.genesis.current_step = 17
    state.genesis.skills_done = [
        "shenbi-worldbuilding",
        "shenbi-foundation-review",
    ]
    set_checkpoint(state, CheckpointType.GENESIS_COMPLETE)
    apply_reject_redo(state, state.pending_checkpoint)
    assert state.genesis.current_step == 16
    assert "shenbi-foundation-review" not in state.genesis.skills_done
    assert "shenbi-worldbuilding" in state.genesis.skills_done  # others intact


def test_modify_per_chapter_also_queues_revision():
    """PER_CHAPTER MODIFY also queues chapter-revision (desirable semantics)."""
    from shenbi.orchestration.checkpoint_flow import queue_re_dispatches

    state = _state()
    set_checkpoint(state, CheckpointType.PER_CHAPTER, chapter=5)
    queue_re_dispatches(state, state.pending_checkpoint, feedback="改紧节奏")
    assert any(
        d["skill"] == "shenbi-chapter-revision" and d.get("feedback") == "改紧节奏"
        for d in state.pending_re_dispatches
    )


def test_reject_escalation_resets_retry_budget():
    """Acceptance: escalation reject-redo gets a full retry budget."""
    from shenbi.orchestration.checkpoint_flow import apply_reject_redo

    state = _state()
    state.chapter_loop.retry_counts["ch55-shenbi-chapter-drafting"] = 4
    state.chapter_loop.retry_budget_consumed["ch55-shenbi-chapter-drafting"] = 9
    state.chapter_loop.retry_budget_consumed["ch12-shenbi-other"] = 1
    set_checkpoint(state, CheckpointType.ESCALATION, chapter=55)
    apply_reject_redo(state, state.pending_checkpoint)
    assert "ch55-shenbi-chapter-drafting" not in state.chapter_loop.retry_counts
    assert "ch55-shenbi-chapter-drafting" not in state.chapter_loop.retry_budget_consumed
    assert (
        state.chapter_loop.retry_budget_consumed["ch12-shenbi-other"] == 1
    )  # other chapter untouched


def test_parallel_auto_mode_commits_staging_no_checkpoint(tmp_path, monkeypatch):
    """Acceptance: --auto parallel post-draft sets no checkpoint, truth lands,
    staging cleared.
    """
    from shenbi.pipeline import chapter_loop as cl

    proj = tmp_path / "proj"
    staging_truth = proj / "staging" / "truth"
    staging_truth.mkdir(parents=True)
    (staging_truth / "world_state.md").write_text("# 世界状态\n", encoding="utf-8")

    state = _state()
    state.project_dir = str(proj)
    state.config.state_settle_review_required = False

    raised = []
    monkeypatch.setattr(cl, "set_checkpoint", lambda *a, **k: raised.append(a))

    # True = auto-commit ran (caller skips the checkpoint and falls through)
    assert cl._auto_settle_parallel(state, proj, chapter=55) is True
    assert not raised, "--auto must not raise a STATE_SETTLE checkpoint"
    assert (proj / "truth" / "world_state.md").exists()
    assert not (proj / "staging" / "truth" / "world_state.md").exists()


def test_parallel_review_required_defers_to_checkpoint(tmp_path):
    """review_required=True -> _auto_settle_parallel returns False without
    committing (the caller raises the STATE_SETTLE checkpoint).
    """
    from shenbi.pipeline import chapter_loop as cl

    proj = tmp_path / "proj"
    staging_truth = proj / "staging" / "truth"
    staging_truth.mkdir(parents=True)
    (staging_truth / "world_state.md").write_text("# 世界状态\n", encoding="utf-8")

    state = _state()
    state.project_dir = str(proj)
    state.config.state_settle_review_required = True

    assert cl._auto_settle_parallel(state, proj, chapter=55) is False
    # staging untouched — the human review flow owns it now
    assert (proj / "staging" / "truth" / "world_state.md").exists()
    assert not (proj / "truth" / "world_state.md").exists()


def test_orchestrate_captures_retry_exhausted(tmp_path, monkeypatch):
    """Acceptance: budget exhaustion produces an ESCALATION checkpoint (no
    traceback) and the budget trail survives on state for save_state.
    """
    from shenbi.orchestration import checkpoint_flow
    from shenbi.pipeline.state import PipelinePhase

    state = _state()
    state.project_dir = str(tmp_path)
    state.chapter_loop.retry_budget_consumed["ch55-x"] = 99

    def boom(*a, **k):
        raise RetryExhaustedError("budget gone")

    monkeypatch.setattr("shenbi.pipeline.chapter_loop.run_chapter_step", boom)
    monkeypatch.setattr("shenbi.pipeline.genesis.run_genesis_step", boom)
    monkeypatch.setattr("shenbi.pipeline.closure.run_closure_step", boom)
    state.phase = PipelinePhase.CHAPTER_LOOP

    checkpoint_flow.orchestrate_to_checkpoint(state, tmp_path)  # must NOT raise

    assert state.pending_checkpoint is not None
    assert state.pending_checkpoint.type == CheckpointType.ESCALATION
    assert state.chapter_loop.retry_budget_consumed["ch55-x"] == 99


def test_cmd_review_reject_wired(tmp_path, monkeypatch):
    """F340 wiring: cmd_review's REJECT path actually calls _apply_reject_redo."""
    import argparse

    from shenbi.orchestration import checkpoint_flow
    from shenbi.pipeline import cli as cli_mod

    proj = tmp_path / "proj"
    proj.mkdir()
    state = PipelineState.default(str(proj))
    state.genesis.current_step = 17
    set_checkpoint(state, CheckpointType.GENESIS_COMPLETE)

    monkeypatch.setattr(checkpoint_flow, "_load_state_locked", lambda pd: state)
    monkeypatch.setattr(checkpoint_flow, "_save_state_locked", lambda pd, st: None)
    monkeypatch.setattr(cli_mod, "emit_json", lambda payload: None)
    args = argparse.Namespace(decision="reject", feedback=None, project_dir=str(proj))

    rc = cli_mod.cmd_review(args)
    assert rc in (0, None)
    assert state.genesis.current_step == 16  # redo cursor via the real path


def test_f304_checkpoint_carries_chapter_and_reject_resets(tmp_path, monkeypatch):
    """I1 interplay: F304's ESCALATION carries the chapter (chapter-loop phase)
    so a REJECT resets that step's durable budget; a chapter-less fallback
    clears all chapter-scoped budgets.
    """
    from shenbi.pipeline.state import PipelinePhase

    state = _state()
    state.project_dir = str(tmp_path)
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 57
    state.chapter_loop.retry_budget_consumed["ch57-x"] = 99

    def boom(*a, **k):
        raise RetryExhaustedError("budget gone")

    monkeypatch.setattr("shenbi.pipeline.chapter_loop.run_chapter_step", boom)
    monkeypatch.setattr("shenbi.pipeline.genesis.run_genesis_step", boom)
    monkeypatch.setattr("shenbi.pipeline.closure.run_closure_step", boom)
    from shenbi.orchestration import checkpoint_flow

    checkpoint_flow.orchestrate_to_checkpoint(state, tmp_path)
    assert state.pending_checkpoint.chapter == 57

    from shenbi.orchestration.checkpoint_flow import apply_reject_redo

    apply_reject_redo(state, state.pending_checkpoint)
    assert "ch57-x" not in state.chapter_loop.retry_budget_consumed

    # chapter-less fallback clears everything chapter-scoped
    state2 = _state()
    state2.chapter_loop.retry_budget_consumed["ch3-a"] = 5
    state2.chapter_loop.retry_budget_consumed["ch9-b"] = 6
    set_checkpoint(state2, CheckpointType.ESCALATION)  # no chapter
    apply_reject_redo(state2, state2.pending_checkpoint)
    assert state2.chapter_loop.retry_budget_consumed == {}


def test_reject_cursor_rollback_chapter_memo_and_state_settle():
    from shenbi.orchestration.checkpoint_flow import apply_reject_redo

    state = _state()
    state.chapter_loop.step_index = 4
    set_checkpoint(state, CheckpointType.CHAPTER_MEMO, chapter=3)
    apply_reject_redo(state, state.pending_checkpoint)
    assert state.chapter_loop.step_index == 1

    set_checkpoint(state, CheckpointType.STATE_SETTLE, chapter=3)
    state.chapter_loop.step_index = 10
    apply_reject_redo(state, state.pending_checkpoint)
    # spec #72: settling at index 8 after pipeline-scene-split insertion
    assert state.chapter_loop.step_index == 8


def test_reject_volume_boundary_rearms_trigger_fanout():
    from shenbi.orchestration.checkpoint_flow import apply_reject_redo

    state = _state()
    state.chapter_loop.step_index = 5
    set_checkpoint(state, CheckpointType.VOLUME_BOUNDARY, chapter=55)
    apply_reject_redo(state, state.pending_checkpoint)
    assert state.chapter_loop.step_index == 0


def test_cmd_review_chapter_escalation_reject_feedback_is_wired(tmp_path, monkeypatch):
    """GAP-a (fixcheck ch1, 17:17 evidence): a chapter-phase ESCALATION
    reject's 1385-char repair feedback never entered any 17:22-17:33
    re-dispatch prompt — the routing block was gated on phase == GENESIS
    and _apply_reject_redo only resets budgets. The feedback must land in
    chapter_loop.retry_feedback[chN-skill] for the failing step
    (step_index points at the un-completed step); the redo dispatch
    injects it via _append_feedback_injections.
    """
    import argparse

    from shenbi.orchestration import checkpoint_flow
    from shenbi.pipeline import cli as cli_mod
    from shenbi.pipeline.state import PipelinePhase

    proj = tmp_path / "proj"
    proj.mkdir()
    state = PipelineState.default(str(proj))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 3
    state.chapter_loop.step_index = 8  # spec #72: CHAPTER_STEPS[8] = state-settling
    set_checkpoint(state, CheckpointType.ESCALATION, chapter=3)

    monkeypatch.setattr(checkpoint_flow, "_load_state_locked", lambda pd: state)
    monkeypatch.setattr(checkpoint_flow, "_save_state_locked", lambda pd, st: None)
    monkeypatch.setattr(cli_mod, "emit_json", lambda payload: None)

    fb = tmp_path / "fb.md"
    fb.write_text("重做指令：逐字保留 live 基底", encoding="utf-8")
    args = argparse.Namespace(decision="reject", feedback=str(fb), project_dir=str(proj))

    rc = cli_mod.cmd_review(args)
    assert rc in (0, None)
    assert (
        state.chapter_loop.retry_feedback.get("ch3-shenbi-state-settling")
        == "重做指令：逐字保留 live 基底"
    ), state.chapter_loop.retry_feedback


def test_per_chapter_reject_queues_settle_redispatch_with_staging(tmp_path, monkeypatch):
    """Fixcheck P2: PER_CHAPTER reject/modify queued ONLY chapter-revision —
    the truth files were settled from the PRE-revision draft and nothing
    ever re-settled them (ch1/ch2 truth rode placeholders while the revised
    chapters advanced). The queue now carries state-settling after the
    revision; staging-gated skills dispatch with uses_staging=True and a
    successful settle re-dispatch re-raises STATE_SETTLE so the human
    reviews the re-settled increments (approve commits staging).
    """
    from shenbi.orchestration import checkpoint_flow
    from shenbi.pipeline.state import PipelinePhase

    proj = tmp_path / "proj"
    proj.mkdir()
    state = PipelineState.default(str(proj))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    # #51 precondition: the queued revision+settle re-dispatches consume the
    # chapter draft — the executor below runs against tmp_path, so the draft
    # lives there
    (tmp_path / "chapters").mkdir(exist_ok=True)
    (tmp_path / "chapters" / "chapter-2.md").write_text("# Chapter 2\n正文\n", encoding="utf-8")
    set_checkpoint(state, CheckpointType.PER_CHAPTER, chapter=2)

    # reject queues the re-dispatch set (revision THEN settle)
    checkpoint_flow.queue_re_dispatches(state, state.pending_checkpoint, feedback="重写指令")
    skills = [e["skill"] for e in state.pending_re_dispatches]
    assert skills == ["shenbi-chapter-revision", "shenbi-state-settling"], skills

    calls: list[tuple[str, bool]] = []

    class _OK:
        success = True
        returncode = 0
        stdout = ""
        stderr = ""

    def _fake_dispatch(skill, project_dir, prompt, **kwargs):
        ctx = kwargs.get("ctx")
        calls.append((skill, bool(ctx is not None and ctx.uses_staging)))
        return _OK()

    monkeypatch.setattr("shenbi.pipeline.dispatch_helper.dispatch_skill", _fake_dispatch)

    clear_checkpoint(state, ReviewDecision.REJECT)  # spec #125 rule 4: slot empty before a resume
    ran = checkpoint_flow.execute_pending_re_dispatches(state, tmp_path)
    assert ran is True
    assert calls == [
        ("shenbi-chapter-revision", False),
        ("shenbi-state-settling", True),
    ], calls
    cp = state.pending_checkpoint
    assert cp is not None and cp.type == CheckpointType.STATE_SETTLE, cp
    assert cp.chapter == 2
    assert state.pending_re_dispatches == []  # both consumed


def test_cmd_review_triggered_escalation_feedback_routes_to_failing_skill(tmp_path, monkeypatch):
    """Phase3 volume-boundary dead route: a TRIGGERED skill failure raises
    ESCALATION while the loop sits at next-chapter step_index=0, so GAP-a's
    CHAPTER_STEPS[step_index] lookup pinned every reviewer feedback to
    pipeline-volume-align — a deterministic step that never consumes
    retry_feedback. The feedback must route to state.last_trigger_failure's
    skill instead (esc#5: consolidation, adjudication 191 observation item).
    """
    import argparse

    from shenbi.orchestration import checkpoint_flow
    from shenbi.pipeline import cli as cli_mod
    from shenbi.pipeline.state import PipelinePhase

    proj = tmp_path / "proj"
    proj.mkdir()
    state = PipelineState.default(str(proj))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 48
    state.chapter_loop.step_index = 0  # the trigger block runs at step_index 0
    set_checkpoint(state, CheckpointType.ESCALATION, chapter=47)
    state.last_trigger_failure = {
        "chapter": 47,
        "skill": "shenbi-volume-consolidation",
        "mode": "L3",
        "stage": "g4",
        "timestamp": "2026-10-08T00:00:00Z",
    }

    monkeypatch.setattr(checkpoint_flow, "_load_state_locked", lambda pd: state)
    monkeypatch.setattr(checkpoint_flow, "_save_state_locked", lambda pd, st: None)
    monkeypatch.setattr(cli_mod, "emit_json", lambda payload: None)

    fb = tmp_path / "fb.md"
    fb.write_text("重跑说明：consolidation 头寸按裁决 156 收窄", encoding="utf-8")
    args = argparse.Namespace(decision="approve", feedback=str(fb), project_dir=str(proj))

    rc = cli_mod.cmd_review(args)
    assert rc in (0, None)
    assert (
        state.chapter_loop.retry_feedback.get("ch47-shenbi-volume-consolidation:L3")
        == "重跑说明：consolidation 头寸按裁决 156 收窄"
    ), state.chapter_loop.retry_feedback
    # the bogus step_index-0 alias must NOT be written (dead-route symptom)
    assert "ch47-pipeline-volume-align" not in state.chapter_loop.retry_feedback


def test_review_feedback_for_a_failed_distill_mode_reaches_only_that_mode(tmp_path, monkeypatch):
    """Review → re-dispatch round trip: feedback left for the L4 step of a
    memory-distill fan-out is injected into the L4 dispatch only.
    """
    import argparse
    from unittest.mock import patch

    from shenbi.orchestration import checkpoint_flow
    from shenbi.pipeline import cli as cli_mod
    from shenbi.pipeline.dispatch_helper import DispatchResult
    from shenbi.pipeline.state import PipelinePhase
    from shenbi.pipeline.triggers import TriggerResult, run_triggered_skills

    proj = tmp_path / "proj"
    proj.mkdir()
    # Scoring skills of the fan-out run G3, which is fail-closed without progress.json.
    (proj / "progress.json").write_text(
        '{"current_scorer_agent": "fixture-scorer", '
        '"agent_trace": {"shenbi-score-arc": "fixture-generator"}}',
        encoding="utf-8",
    )
    state = PipelineState.default(str(proj))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 37
    state.chapter_loop.step_index = 0
    set_checkpoint(state, CheckpointType.ESCALATION, chapter=36)
    state.last_trigger_failure = {
        "chapter": 36,
        "skill": "shenbi-memory-distill",
        "mode": "L4",
        "stage": "g4",
        "timestamp": "2026-10-08T00:00:00Z",
    }

    monkeypatch.setattr(checkpoint_flow, "_load_state_locked", lambda pd: state)
    monkeypatch.setattr(checkpoint_flow, "_save_state_locked", lambda pd, st: None)
    monkeypatch.setattr(cli_mod, "emit_json", lambda payload: None)

    feedback = "重跑说明：L4 第四层补上中期弧线的收束"
    fb = tmp_path / "fb.md"
    fb.write_text(feedback, encoding="utf-8")
    args = argparse.Namespace(decision="approve", feedback=str(fb), project_dir=str(proj))
    cli_mod.cmd_review(args)

    with (
        patch("shenbi.pipeline.triggers.dispatch_skill") as mock_disp,
        patch("shenbi.pipeline.triggers.run_gate_g4") as mock_g4,
    ):
        mock_disp.return_value = DispatchResult(True, 0, "{}", "")
        mock_g4.return_value = {"status": "PASS"}
        run_triggered_skills(state, proj, 36, TriggerResult(l2_distill=True, l4_distill=True))

    distill_prompts = [c.args[2] for c in mock_disp.call_args_list if "memory-distill" in c.args[0]]
    l2_prompts = [p for p in distill_prompts if "Mode: L2." in p]
    l4_prompts = [p for p in distill_prompts if "Mode: L4." in p]
    assert len(l4_prompts) == 1, "the L4 step was not re-dispatched"
    assert len(l2_prompts) == 1, "the L2 step was not dispatched"
    assert feedback not in l2_prompts[0]
    assert feedback in l4_prompts[0]
    assert state.chapter_loop.retry_feedback == {}
