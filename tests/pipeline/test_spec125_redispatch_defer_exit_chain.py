"""Spec #125 (a) hook-on cells + (j) save-time state consistency, via the subprocess driver.

The cleanup under test is the atexit hook, so the scene runs in a child interpreter.
- hook:off cells are the controls;
- hook:on cells prove the FIRST raiser's marked product survives the exit cleanup while the
  second entry waits its turn (HEAD: both dispatched, the second's checkpoint wins, the first's
  product is cleared as an orphan at approve);
- unsaved:on is (j): the driver swallows cmd_next's save_state so the exit hook sees exactly the
  executor's in-memory result (pending + deferred queue) — and persists THAT.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from shenbi.pipeline.machine import load_state, save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType, PipelinePhase, PipelineState

DRIVER = Path(__file__).resolve().parents[1] / "support" / "redispatch_exit_driver.py"
MARKER = "spec125-defer-marker"
# checkpoint_type values are the queue entry's serialized form (cp.type.value as cli.py writes it).
_SETTLE_1 = {"skill": "shenbi-state-settling", "checkpoint_type": "per-chapter", "chapter": 1}
_MEMO_1 = {"skill": "shenbi-chapter-planning", "checkpoint_type": "chapter-memo", "chapter": 1}
_SETTLE_2 = {"skill": "shenbi-state-settling", "checkpoint_type": "per-chapter", "chapter": 2}
_MEMO_2 = {"skill": "shenbi-chapter-planning", "checkpoint_type": "chapter-memo", "chapter": 2}
#: order → (queue, first checkpoint, second checkpoint, first live/staged product, second live/staged product)
ORDERS: dict[
    str, tuple[list[dict[str, Any]], CheckpointType, CheckpointType, str, str, str, str]
] = {
    "settle:memo": (
        [_SETTLE_1, _MEMO_2],
        CheckpointType.STATE_SETTLE,
        CheckpointType.CHAPTER_MEMO,
        "truth/current_state.md",
        "staging/truth/current_state.md",
        "plans/chapter-2-plan.md",
        "staging/plans/chapter-2-plan.md",
    ),
    "memo:settle": (
        [_MEMO_1, _SETTLE_2],
        CheckpointType.CHAPTER_MEMO,
        CheckpointType.STATE_SETTLE,
        "plans/chapter-1-plan.md",
        "staging/plans/chapter-1-plan.md",
        "truth/current_state.md",
        "staging/truth/current_state.md",
    ),
}


def _seed(project: Path, queue: list[dict[str, Any]]) -> None:
    (project / "chapters").mkdir()
    for n in (1, 2):
        (project / "chapters" / f"chapter-{n}.md").write_text(
            f"# Chapter {n}\n正文\n", encoding="utf-8"
        )
    state = PipelineState.default(str(project))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 3
    state.chapter_loop.step_index = 0
    state.pending_checkpoint = CheckpointData(type=CheckpointType.NONE)
    state.pending_re_dispatches = [dict(e) for e in queue]
    save_state(project, state)


def _driver(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DRIVER), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@pytest.mark.parametrize("hook", ["hook:on", "hook:off"])
@pytest.mark.parametrize("order", ["settle:memo", "memo:settle"])
def test_first_raiser_survives_the_exit_cleanup_and_gets_its_review(
    tmp_path: Path, hook: str, order: str
) -> None:
    queue, first_cp, second_cp, first_live, first_staged, second_live, second_staged = ORDERS[order]
    _seed(tmp_path, queue)
    first, second = order.split(":")

    run = _driver("run2", str(tmp_path), first, second, hook, "unsaved:off", MARKER)
    assert run.returncode == 0, run.stderr
    st = load_state(tmp_path)
    assert st.pending_checkpoint.type == first_cp  # HEAD: the second's checkpoint
    assert [e.get("deferred_reason") for e in st.pending_re_dispatches] == ["checkpoint_raised"]
    staged = tmp_path / first_staged
    assert staged.exists(), f"exit cleanup wiped the first raiser's product ({order}, {hook})"
    assert MARKER in staged.read_text(encoding="utf-8")
    assert not (tmp_path / second_staged).exists()  # the second entry has not run yet

    review = _driver("review", str(tmp_path))
    assert review.returncode == 0, review.stderr
    assert "staging_marked_orphans_cleared" not in review.stderr  # (j): zero orphan-sentinel fires
    assert MARKER in (tmp_path / first_live).read_text(encoding="utf-8")
    assert (
        _driver("run2", str(tmp_path), first, second, "hook:off", "unsaved:off", MARKER).returncode
        == 0
    )
    assert load_state(tmp_path).pending_checkpoint.type == second_cp
    review = _driver("review", str(tmp_path))
    assert review.returncode == 0, review.stderr
    assert "staging_marked_orphans_cleared" not in review.stderr  # (j): zero orphan-sentinel fires
    assert MARKER in (tmp_path / second_live).read_text(encoding="utf-8")


def test_exit_hook_persists_the_executors_in_memory_result(tmp_path: Path) -> None:
    """(j) The hook fires between the executor's return and save_state: the in-memory state IS the final state."""
    queue, first_cp, _, first_live, first_staged, _, _ = ORDERS["settle:memo"]
    _seed(tmp_path, queue)

    run = _driver("run2", str(tmp_path), "settle", "memo", "hook:on", "unsaved:on", MARKER)
    assert run.returncode == 0, run.stderr
    st = load_state(tmp_path)
    assert st.pending_checkpoint.type == first_cp  # persisted by the hook, not by cmd_next
    assert [e.get("deferred_reason") for e in st.pending_re_dispatches] == ["checkpoint_raised"]
    assert (tmp_path / first_staged).exists()
    review = _driver("review", str(tmp_path))
    assert review.returncode == 0, review.stderr
    assert "staging_marked_orphans_cleared" not in review.stderr  # (j): zero orphan-sentinel fires
    assert MARKER in (tmp_path / first_live).read_text(encoding="utf-8")
    assert (
        _driver(
            "run2", str(tmp_path), "settle", "memo", "hook:off", "unsaved:off", MARKER
        ).returncode
        == 0
    )
    assert load_state(tmp_path).pending_checkpoint.type == CheckpointType.CHAPTER_MEMO
    review = _driver("review", str(tmp_path))
    assert review.returncode == 0, review.stderr
    assert "staging_marked_orphans_cleared" not in review.stderr  # (j): zero orphan-sentinel fires
    assert MARKER in (tmp_path / "plans" / "chapter-2-plan.md").read_text(encoding="utf-8")
