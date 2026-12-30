"""Exit-time behaviour of the handlers ``register_emergency_handlers`` installs."""

from __future__ import annotations

import signal
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import pytest

from shenbi.pipeline import crash_recovery
from shenbi.pipeline.machine import load_state
from shenbi.pipeline.state import PipelineState

_STEP = "shenbi-chapter-drafting"


def _state_mid_chapter(project_dir: Path) -> PipelineState:
    chapters = project_dir / "chapters"
    chapters.mkdir()
    (chapters / "chapter-2.md").write_text("# 第2章\n正文\n", encoding="utf-8")
    state = PipelineState(project_dir=str(project_dir))
    state.chapter_loop.current_chapter = 2
    state.chapter_loop.current_step = _STEP
    return state


def _registered_exit_hook(project_dir: Path, state: PipelineState) -> Callable[[], None]:
    """The callback ``atexit`` was given when the chapter loop registered its handlers."""
    registered: list[Callable[[], None]] = []
    with patch("atexit.register", side_effect=registered.append):
        crash_recovery.register_emergency_handlers(project_dir, state)
    assert len(registered) == 1
    return registered[0]


def test_exit_without_a_shutdown_signal_leaves_the_step_name_and_writes_no_snapshot(
    tmp_path: Path,
) -> None:
    state = _state_mid_chapter(tmp_path)
    exit_hook = _registered_exit_hook(tmp_path, state)

    exit_hook()  # the interpreter shuts down on its own: no SIGTERM or SIGINT arrived

    assert state.chapter_loop.current_step == _STEP
    assert load_state(tmp_path).chapter_loop.current_step == _STEP
    assert not (tmp_path / "snapshots").exists()


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
def test_exit_after_a_shutdown_signal_runs_the_emergency_cleanup(
    tmp_path: Path, signum: int
) -> None:
    state = _state_mid_chapter(tmp_path)
    exit_hook = _registered_exit_hook(tmp_path, state)
    with patch("signal.signal"):  # keep the test interpreter's own disposition
        crash_recovery._handle_emergency_signal(signum, None)

    exit_hook()

    assert state.chapter_loop.current_step == f"EMERGENCY_SHUTDOWN_AT_{_STEP}"
    assert (tmp_path / "snapshots" / "chapter-2-emergency.md").read_text(
        encoding="utf-8"
    ) == "# 第2章\n正文\n"
