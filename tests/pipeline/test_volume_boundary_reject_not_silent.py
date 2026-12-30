"""Volume-boundary REJECT at a chapter mismatch: refused out loud, checkpoint kept.

The trigger block raises VOLUME_BOUNDARY for the chapter that just closed while
the cursor already sits on the next bundle's leader (boundary ch24, cursor ch25),
so ``chapter_mismatch`` holds on every production review. The step-0 rewind is
positional and stays guarded; a REJECT there is an explicit failure that leaves
the checkpoint pending for a human rewind. It used to clear the checkpoint, log
one warning and let the loop roll on (ticket 03, shenbi-core-optimization-
followups).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, NoReturn

import pytest
from structlog.testing import capture_logs

from shenbi.orchestration import checkpoint_flow
from shenbi.pipeline import cli
from shenbi.pipeline.machine import is_at_checkpoint, load_state, save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType, PipelinePhase, PipelineState

REFUSAL = "卷界检查点的拒绝需要人工回退重做"
BOUNDARY = CheckpointType.VOLUME_BOUNDARY.value

#: Products ``verify_truth_integrity`` demands before a resume reaches its
#: checkpoint guard; empty files satisfy it.
_INTEGRITY_FILES = (
    "world/story_bible.md",
    "genre-config.json",
    "characters/protagonist.md",
    "outline/story_frame.md",
    "outline/volume_map.md",
    "outline/rhythm_principles.md",
    "outline/thread_map.md",
    "truth/pending_hooks.md",
    "world/power_system.md",
    "world/locations.md",
    "characters/relationships.md",
    "truth/book_spine.md",
    "truth/author_intent.md",
    "style/style_profile.md",
    "world/factions.md",
    "foundation/review_report.md",
)


def _boundary_state(*, cursor: int = 25, boundary: int = 24, step: int = 1) -> PipelineState:
    """The state the trigger block leaves behind: the boundary chapter's
    checkpoint is pending while the cursor sits on the next bundle's leader.
    """
    state = PipelineState.default("/tmp/volume-boundary-reject")
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = cursor
    state.chapter_loop.step_index = step
    state.pending_checkpoint = CheckpointData(
        type=CheckpointType.VOLUME_BOUNDARY,
        chapter=boundary,
        artifact="truth/book_spine.md",
        context=f"Volume boundary at chapter {boundary}.",
    )
    return state


def _boundary_project(project: Path, *, committed_through: int = 0, **shape: int) -> None:
    """Persist the boundary state; with *committed_through* also lay down the
    committed chapters a resume's cursor clamp and integrity check read.
    """
    save_state(project, _boundary_state(**shape))
    # The chapter-top trigger pass only runs under a known chapter count.
    (project / "novel.json").write_text('{"total_chapters": 48}\n', encoding="utf-8")
    if not committed_through:
        return
    chapters = project / "chapters"
    chapters.mkdir()
    for n in range(1, committed_through + 1):
        (chapters / f"chapter-{n}.md").write_text(f"# Chapter {n}\n正文\n", encoding="utf-8")
    for rel in _INTEGRITY_FILES:
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text("", encoding="utf-8")
    (project / "plans").mkdir()
    (project / f"plans/chapter-{committed_through}-plan.md").write_text("", encoding="utf-8")


def _no_model(*args: object, **kwargs: object) -> NoReturn:
    pytest.fail("the refused volume-boundary reject must not run anything", pytrace=False)


def _record_the_loop(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[int]]:
    """Stand in for everything the orchestrate loop would run.

    Records the chapter each entry point is reached on. The fan-out stand-in
    reports "nothing raised" and the chapter-step stand-in stops the loop, so a
    run that slips past the checkpoint guard terminates instead of spinning.
    Every dispatch is forbidden: no model is ever called.
    """
    seen: dict[str, list[int]] = {"fanout": [], "chapter_step": []}

    def _fanout(state: PipelineState, project_dir: Path, total: int) -> bool:
        seen["fanout"].append(state.chapter_loop.current_chapter)
        return False

    def _chapter_step(state: PipelineState, project_dir: Path) -> bool:
        seen["chapter_step"].append(state.chapter_loop.current_chapter)
        return True

    monkeypatch.setattr(checkpoint_flow, "_run_closed_bundle_triggers", _fanout)
    monkeypatch.setattr("shenbi.pipeline.chapter_loop.run_chapter_step", _chapter_step)
    for name in (
        "shenbi.pipeline.dispatch_helper.dispatch_skill",
        "shenbi.pipeline.triggers.dispatch_skill",
        "shenbi.pipeline.genesis.run_genesis_step",
        "shenbi.pipeline.closure.run_closure_step",
    ):
        monkeypatch.setattr(name, _no_model)
    return seen


def test_reject_at_the_production_mismatch_is_an_explicit_failure(tmp_path: Path) -> None:
    """Cursor 25, boundary checkpoint ch24: non-zero, and the message says why."""
    _boundary_project(tmp_path)

    result = checkpoint_flow.review_checkpoint(tmp_path, "reject")

    assert result.exit_code != 0
    payload = result.payload
    assert payload["status"] == "error"
    assert REFUSAL in payload["message"]
    assert "24" in payload["message"] and "25" in payload["message"]
    assert payload["checkpoint"] == BOUNDARY
    assert payload["checkpoint_chapter"] == 24
    assert payload["current_chapter"] == 25


def test_the_refusal_names_the_reason_in_the_log(tmp_path: Path) -> None:
    _boundary_project(tmp_path)

    with capture_logs() as logs:
        checkpoint_flow.review_checkpoint(tmp_path, "reject")

    refusals = [e for e in logs if e.get("event") == "volume_boundary_redo_refused"]
    assert len(refusals) == 1, [e.get("event") for e in logs]
    entry = refusals[0]
    assert entry.get("log_level") == "error"
    assert entry.get("checkpoint_chapter") == 24
    assert entry.get("current_chapter") == 25
    assert REFUSAL in str(entry.get("reason"))


def test_the_refused_reject_writes_nothing_and_keeps_the_checkpoint(tmp_path: Path) -> None:
    """State file byte-identical, no history row, no queue entry, cursor where
    it was, another checkpoint's staging untouched.
    """
    _boundary_project(tmp_path)
    staged = tmp_path / "staging" / "truth" / "current_state.md"
    staged.parent.mkdir(parents=True)
    staged.write_text("# state\n", encoding="utf-8")
    feedback = tmp_path / "fb.md"
    feedback.write_text("扩卷节奏不对", encoding="utf-8")
    state_file = tmp_path / "pipeline-state.json"
    before = state_file.read_bytes()

    result = checkpoint_flow.review_checkpoint(tmp_path, "reject", feedback_path=str(feedback))

    assert result.exit_code == 1
    assert state_file.read_bytes() == before
    assert staged.read_text(encoding="utf-8") == "# state\n"
    state = load_state(tmp_path)
    assert is_at_checkpoint(state)
    assert state.pending_checkpoint.type == CheckpointType.VOLUME_BOUNDARY
    assert state.pending_checkpoint.chapter == 24
    assert state.chapter_loop.current_chapter == 25
    assert state.chapter_loop.step_index == 1
    assert state.pending_re_dispatches == []
    assert state.checkpoint_history == []


def test_after_the_refusal_the_loop_stays_blocked_and_no_fanout_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The old shape was "checkpoint cleared, step_index unchanged, nothing
    re-dispatched, loop rolls on": the next run must stay blocked instead, and
    nothing may replay the trigger fan-out at the cursor's chapter top.
    """
    _boundary_project(tmp_path)
    seen = _record_the_loop(monkeypatch)
    assert checkpoint_flow.review_checkpoint(tmp_path, "reject").exit_code == 1

    result = checkpoint_flow.run_to_checkpoint(tmp_path)

    assert result.exit_code == 1
    assert result.payload["status"] == "blocked"
    assert result.payload["checkpoint"] == BOUNDARY
    assert seen == {"fanout": [], "chapter_step": []}


def test_a_crash_after_the_refused_reject_recovers_onto_the_same_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing of the refusal lives in memory: a later process, reading only
    what is on disk, finds the checkpoint where it was and stays blocked.
    """
    _boundary_project(tmp_path, committed_through=24)
    seen = _record_the_loop(monkeypatch)
    assert checkpoint_flow.review_checkpoint(tmp_path, "reject").exit_code == 1

    reloaded = load_state(tmp_path)
    assert reloaded.pending_checkpoint.type == CheckpointType.VOLUME_BOUNDARY
    assert reloaded.pending_checkpoint.chapter == 24
    for resume in (checkpoint_flow.run_to_checkpoint, checkpoint_flow.resume_pipeline):
        result = resume(tmp_path)
        assert result.exit_code == 1, resume.__name__
        assert result.payload["status"] == "blocked", resume.__name__
        assert result.payload["checkpoint"] == BOUNDARY, resume.__name__
    assert is_at_checkpoint(load_state(tmp_path))
    assert seen == {"fanout": [], "chapter_step": []}


def test_apply_reject_redo_reports_the_refusal_and_leaves_the_cursor_alone() -> None:
    """The guard stays; the redo helper says so instead of only logging."""
    state = _boundary_state()

    refusal = checkpoint_flow.apply_reject_redo(
        state, state.pending_checkpoint, feedback="扩卷节奏不对"
    )

    assert refusal is not None
    assert REFUSAL in refusal
    assert state.chapter_loop.step_index == 1
    assert state.chapter_loop.current_chapter == 25
    assert state.pending_re_dispatches == []
    assert is_at_checkpoint(state)  # clearing it is the caller's decision to make


def test_apply_reject_redo_same_chapter_still_rearms_the_fanout() -> None:
    state = _boundary_state(cursor=24, boundary=24, step=7)

    assert checkpoint_flow.apply_reject_redo(state, state.pending_checkpoint) is None

    assert state.chapter_loop.step_index == 0


def test_same_chapter_reject_is_unchanged_and_re_arms_the_fanout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Boundary chapter reviewed while the cursor still sits on it: exit 0,
    step 0, and the next run enters the trigger pass for that chapter.
    """
    _boundary_project(tmp_path, cursor=24, boundary=24, step=5)
    seen = _record_the_loop(monkeypatch)

    result = checkpoint_flow.review_checkpoint(tmp_path, "reject")

    assert result.exit_code == 0
    state = load_state(tmp_path)
    assert not is_at_checkpoint(state)
    assert state.chapter_loop.step_index == 0
    assert state.checkpoint_history[-1]["decision"] == "reject"
    assert state.checkpoint_history[-1]["chapter"] == 24
    assert checkpoint_flow.run_to_checkpoint(tmp_path).exit_code == 0
    assert seen["fanout"] == [24]
    assert seen["chapter_step"] == [24]


@pytest.mark.parametrize("decision", ["approve", "modify"])
def test_approve_and_modify_still_clear_the_mismatched_checkpoint(
    tmp_path: Path, decision: str
) -> None:
    """The refusal is REJECT-only: the reviewer's other two decisions still
    apply, so a refused reject never traps the pipeline at the checkpoint.
    """
    _boundary_project(tmp_path)

    result = checkpoint_flow.review_checkpoint(tmp_path, decision)

    assert result.exit_code == 0
    state = load_state(tmp_path)
    assert not is_at_checkpoint(state)
    assert state.checkpoint_history[-1]["decision"] == decision
    assert state.checkpoint_history[-1]["chapter"] == 24
    assert state.chapter_loop.step_index == 1


def test_cmd_review_returns_the_refusal_as_a_non_zero_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the CLI shell: exit code and emitted payload carry the refusal."""
    _boundary_project(tmp_path)
    emitted: list[dict[str, Any]] = []
    monkeypatch.setattr(cli, "emit_json", emitted.append)

    rc = cli.cmd_review(
        argparse.Namespace(
            project_dir=str(tmp_path), decision="reject", feedback=None, redo_steps=None
        )
    )

    assert rc == 1
    assert len(emitted) == 1
    assert emitted[0]["status"] == "error"
    assert REFUSAL in emitted[0]["message"]
    assert is_at_checkpoint(load_state(tmp_path))
