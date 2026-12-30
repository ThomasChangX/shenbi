"""Trigger pass over a closed two-chapter bundle.

Bundles tile a volume from its first chapter, so after an odd-length volume
(whose last bundle is a singleton) every later leader is an even chapter and
the 12/36-multiples land on leaders. The orchestrator must check every
chapter of the closed bundle, not only ``current_chapter - 1``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shenbi.orchestration import checkpoint_flow
from shenbi.pipeline.machine import clear_checkpoint, set_checkpoint
from shenbi.pipeline.state import (
    CheckpointType,
    PipelinePhase,
    PipelineState,
    ReviewDecision,
)

#: 100-chapter book whose first volume has an odd length.
VOLUMES_1_37_73_100 = (
    "## 第一卷：甲（第1-37章）\n\n## 第二卷：乙（第38-73章）\n\n## 第三卷：丙（第74-100章）\n"
)
#: Second volume ends at 49, one chapter after the 12-multiple 48.
VOLUMES_1_37_49_73 = (
    "## 第一卷：甲（第1-37章）\n\n## 第二卷：乙（第38-49章）\n\n## 第三卷：丙（第50-73章）\n"
)
#: The book ends at 61, one chapter after the 12-multiple 60.
VOLUMES_1_37_61 = "## 第一卷：甲（第1-37章）\n\n## 第二卷：乙（第38-61章）\n"


@pytest.fixture(autouse=True)
def _no_agent_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test here may spawn a real agent: the API key is stripped by the
    suite, so an unpatched dispatch would fall through to an IDE CLI on PATH.
    """
    monkeypatch.setattr("shenbi.pipeline.dispatch_helper._find_ide_cli", lambda: None)


def _project(tmp_path: Path, volume_map: str | None, *, total: int) -> Path:
    project = tmp_path / "proj"
    project.mkdir()
    if volume_map is not None:
        (project / "outline").mkdir()
        (project / "outline" / "volume_map.md").write_text(volume_map, encoding="utf-8")
    (project / "novel.json").write_text(json.dumps({"total_chapters": total}), encoding="utf-8")
    return project


def _chapter_loop_state(project: Path, next_chapter: int) -> PipelineState:
    """The cursor sits on *next_chapter*, step 0: the bundle before it just closed."""
    state = PipelineState.default(str(project))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = next_chapter
    state.chapter_loop.step_index = 0
    return state


@pytest.fixture
def fanouts(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, object]]:
    """Trigger fan-outs the orchestrator starts, in order; every one passes."""
    started: list[tuple[int, object]] = []

    def fake_run(state, project_dir, chapter, result):
        started.append((chapter, result))
        return True

    monkeypatch.setattr("shenbi.pipeline.triggers.run_triggered_skills", fake_run)
    # Stop right after the trigger pass: the chapter step reports "checkpoint".
    monkeypatch.setattr(
        "shenbi.pipeline.chapter_loop.run_chapter_step", lambda state, project_dir: True
    )
    return started


@pytest.mark.parametrize(
    ("next_chapter", "leader", "leader_flags"),
    [
        (50, 48, ("l2_distill",)),
        (62, 60, ("l2_distill",)),
        (74, 72, ("l2_distill", "l4_distill")),
    ],
)
def test_periodic_trigger_on_a_bundle_leader_is_checked(
    tmp_path: Path,
    fanouts: list[tuple[int, object]],
    next_chapter: int,
    leader: int,
    leader_flags: tuple[str, ...],
) -> None:
    project = _project(tmp_path, VOLUMES_1_37_73_100, total=100)
    state = _chapter_loop_state(project, next_chapter)

    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    results = dict(fanouts)
    assert leader in results, (
        f"chapter {leader} leads the closed bundle; its periodic trigger was never checked"
    )
    assert all(getattr(results[leader], flag) for flag in leader_flags)


@pytest.mark.parametrize(
    ("next_chapter", "expected_chapters"),
    [
        (37, [36]),  # [35, 36]: the 12/36-multiple is the trailing member
        (38, [37]),  # [37]: the odd-length volume ends on a singleton
    ],
)
def test_trailing_and_singleton_chapters_are_still_checked(
    tmp_path: Path,
    fanouts: list[tuple[int, object]],
    next_chapter: int,
    expected_chapters: list[int],
) -> None:
    project = _project(tmp_path, VOLUMES_1_37_73_100, total=100)
    state = _chapter_loop_state(project, next_chapter)

    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert [chapter for chapter, _ in fanouts] == expected_chapters


def test_without_a_volume_map_only_the_last_chapter_is_checked(
    tmp_path: Path, fanouts: list[tuple[int, object]]
) -> None:
    project = _project(tmp_path, None, total=73)
    state = _chapter_loop_state(project, next_chapter=13)

    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert [chapter for chapter, _ in fanouts] == [12]


def test_closed_fanout_is_not_restarted_when_a_later_member_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bundle [48, 49] with the volume ending at 49: the leader's arc fan-out
    passes, the volume fan-out fails and escalates. The re-entered pass must
    not dispatch the leader's fan-out a second time.
    """
    project = _project(tmp_path, VOLUMES_1_37_49_73, total=73)
    state = _chapter_loop_state(project, next_chapter=50)
    started: list[int] = []

    def fake_run(state, project_dir, chapter, result):
        started.append(chapter)
        # The ch49 volume fan-out fails on its first run only.
        return chapter != 49 or len(started) > 2

    monkeypatch.setattr("shenbi.pipeline.triggers.run_triggered_skills", fake_run)
    monkeypatch.setattr(
        "shenbi.pipeline.chapter_loop.run_chapter_step", lambda state, project_dir: True
    )

    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert started == [48, 49]
    assert state.pending_checkpoint.type == CheckpointType.ESCALATION
    assert state.pending_checkpoint.chapter == 49
    assert state.chapter_loop.step_index == 0

    clear_checkpoint(state, ReviewDecision.APPROVE)  # the reviewer approves; the pass re-enters
    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert started == [48, 49, 49]


def test_progress_marks_do_not_outlive_their_bundle(
    tmp_path: Path, fanouts: list[tuple[int, object]]
) -> None:
    project = _project(tmp_path, VOLUMES_1_37_73_100, total=100)
    state = _chapter_loop_state(project, next_chapter=50)

    checkpoint_flow.orchestrate_to_checkpoint(state, project)  # bundle [48, 49] closes
    assert [chapter for chapter, _ in fanouts] == [48]

    state.chapter_loop.current_chapter = 52  # bundle [50, 51] closes
    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert [chapter for chapter, _ in fanouts] == [48]
    assert state.trigger_steps_done == []


def test_book_closure_after_a_leader_fan_out_still_enters_closure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bundle [60, 61] ends the book at 61: the leader's arc cycle runs, then
    the closure phase takes over in the same orchestration call.
    """
    project = _project(tmp_path, VOLUMES_1_37_61, total=61)
    state = _chapter_loop_state(project, next_chapter=62)
    started: list[int] = []
    closure_steps = 0

    def fake_run(state, project_dir, chapter, result):
        started.append(chapter)
        return True

    def fake_closure_step(state, project_dir):
        nonlocal closure_steps
        closure_steps += 1
        set_checkpoint(state, CheckpointType.BOOK_CLOSURE)
        return True

    monkeypatch.setattr("shenbi.pipeline.triggers.run_triggered_skills", fake_run)
    monkeypatch.setattr("shenbi.pipeline.closure.run_closure_step", fake_closure_step)

    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert started == [60, 61]
    assert state.phase == PipelinePhase.CLOSURE
    assert closure_steps == 1
    assert state.pending_checkpoint.type == CheckpointType.BOOK_CLOSURE


def test_volume_checkpoint_raised_for_the_last_member_keeps_the_step_index_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bundle [48, 49] with the volume ending at 49: the volume checkpoint
    survives, the loop stays in the chapter-loop phase with step_index 1, and
    no chapter step runs.
    """
    project = _project(tmp_path, VOLUMES_1_37_49_73, total=73)
    state = _chapter_loop_state(project, next_chapter=50)
    started: list[int] = []
    chapter_steps = 0

    def fake_run(state, project_dir, chapter, result):
        started.append(chapter)
        if chapter == 49:
            set_checkpoint(state, CheckpointType.VOLUME_BOUNDARY, chapter=chapter)
        return True

    def fake_chapter_step(state, project_dir):
        nonlocal chapter_steps
        chapter_steps += 1
        return True

    monkeypatch.setattr("shenbi.pipeline.triggers.run_triggered_skills", fake_run)
    monkeypatch.setattr("shenbi.pipeline.chapter_loop.run_chapter_step", fake_chapter_step)

    checkpoint_flow.orchestrate_to_checkpoint(state, project)

    assert started == [48, 49]
    assert state.pending_checkpoint.type == CheckpointType.VOLUME_BOUNDARY
    assert state.pending_checkpoint.chapter == 49
    assert state.phase == PipelinePhase.CHAPTER_LOOP
    assert state.chapter_loop.step_index == 1
    assert chapter_steps == 0
