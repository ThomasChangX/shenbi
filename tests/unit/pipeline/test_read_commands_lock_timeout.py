"""``read_status`` / ``list_chapters`` while another process holds the state lock."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from shenbi.orchestration import checkpoint_flow
from shenbi.orchestration.checkpoint_flow import CommandResult, list_chapters, read_status
from shenbi.pipeline.filelock_utils import ReadLock, WriteLock
from shenbi.pipeline.machine import save_state
from shenbi.pipeline.state import PipelineState
from shenbi.status import CommandStatus

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="flock POSIX-only")


@pytest.mark.parametrize("read", [read_status, list_chapters], ids=["status", "chapters"])
def test_read_command_reports_the_lock_timeout_instead_of_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, read: Callable[[Path], CommandResult]
) -> None:
    save_state(tmp_path, PipelineState.default(str(tmp_path)))
    # The default read timeout is 30s; the lock is contended right now, so do not wait for it.
    monkeypatch.setattr(
        checkpoint_flow, "ReadLock", lambda project_dir: ReadLock(project_dir, timeout=0)
    )

    with WriteLock(tmp_path):
        try:
            result = read(tmp_path)
        except TimeoutError as exc:
            pytest.fail(f"{read.__name__} raised {exc!r} instead of returning a CommandResult")

    assert result.exit_code == 1
    assert result.payload["status"] == CommandStatus.ERROR
    message = result.payload["message"]
    assert "lock" in message and "timed out" in message

    # The same command answers normally once the writer is gone.
    assert read(tmp_path).exit_code == 0
