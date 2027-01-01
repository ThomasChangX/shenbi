"""Two-layer lock architecture (ticket shenbi/shenbi-core-optimization/11).

Long-write mutual exclusion moves from the state-file WriteLock (previously
held across a whole generation) to the independent RunLock on its own lockfile
(``pipeline-run.lockfile``); the state-file locks narrow to the short
read/write critical sections around pipeline-state.json itself.

The tests pin the behaviours the ticket names:

- a reader gets the state lock immediately while a writer holds the run lock
  (status/chapters no longer wait out a generation);
- a second concurrent writer is blocked by the run lock, and a timed-out
  acquisition leaks no file descriptor;
- an interruption holding ONLY the run lock still saves state through
  transact_state (the inner state WriteLock), while the read-holder skip and
  the holder-tracking isolation (run lock never touches _HOLDER_MODE) hold;
- a writer that hits the run-lock timeout answers with the same structured
  BLOCKED envelope as the other long-write entries (backfill-context via its
  CLI surface, review r-20270102-04 I1), and the busy answer names the
  lockfile that actually timed out instead of blaming the run lock blindly
  (review r-20270102-04 M1).
"""

from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from shenbi.orchestration import checkpoint_flow
from shenbi.orchestration.checkpoint_flow import list_chapters, read_status, run_to_checkpoint
from shenbi.pipeline import crash_recovery, filelock_utils, machine
from shenbi.pipeline.cli import main as pipeline_main
from shenbi.pipeline.filelock_utils import (
    LOCKFILE_NAME,
    RUN_LOCKFILE_NAME,
    ReadLock,
    RunLock,
    WriteLock,
    holder_mode,
    run_holder_mode,
)
from shenbi.pipeline.machine import load_state, save_state
from shenbi.pipeline.state import PipelineState
from shenbi.status import CommandStatus

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="flock POSIX-only")

_STEP = "shenbi-chapter-drafting"


class TestRunLockBasics:
    def test_acquire_and_release(self, tmp_project: Path) -> None:
        with RunLock(tmp_project):
            assert (tmp_project / RUN_LOCKFILE_NAME).exists()
            assert run_holder_mode() == "run"
        assert run_holder_mode() is None

    def test_run_lock_uses_its_own_lockfile(self, tmp_project: Path) -> None:
        """The run lock must live on a DIFFERENT lockfile than the state lock."""
        w = WriteLock(tmp_project)
        r = RunLock(tmp_project)
        assert w._lockfile.name == LOCKFILE_NAME
        assert r._lockfile.name == RUN_LOCKFILE_NAME
        assert r._lockfile != w._lockfile

    def test_release_allows_reacquire(self, tmp_project: Path) -> None:
        with RunLock(tmp_project):
            pass
        with RunLock(tmp_project, timeout=1.0):
            pass  # must not time out

    def test_creates_parent_dir(self, tmp_path: Path) -> None:
        nested = tmp_path / "deeply" / "nested"
        with RunLock(nested):
            assert (nested / RUN_LOCKFILE_NAME).exists()


class TestRunHolderIsolation:
    def test_run_lock_never_touches_holder_mode(self, tmp_project: Path) -> None:
        """_HOLDER_MODE tracks the state lock only; the run lock uses _RUN_HOLDERS."""
        with RunLock(tmp_project):
            assert holder_mode() is None
            assert run_holder_mode() == "run"
            assert filelock_utils._HOLDER_MODE == {}
        assert filelock_utils._RUN_HOLDERS == {}

    def test_state_lock_never_touches_run_holders(self, tmp_project: Path) -> None:
        with WriteLock(tmp_project):
            assert run_holder_mode() is None
            assert holder_mode() == "write"
            assert filelock_utils._RUN_HOLDERS == {}
        assert filelock_utils._HOLDER_MODE == {}

    def test_lock_order_run_outer_state_inner(self, tmp_project: Path) -> None:
        """The mandated order — RunLock outer, state WriteLock inner — nests cleanly."""
        with RunLock(tmp_project), WriteLock(tmp_project):
            assert run_holder_mode() == "run"
            assert holder_mode() == "write"


class TestReaderRunsDuringGeneration:
    def test_reader_acquires_state_lock_while_writer_holds_run_lock(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A reader gets the state lock at once while a writer holds the run lock."""
        save_state(tmp_project, PipelineState.default(str(tmp_project)))
        # Contended readers must answer fast, not wait out the default 30s.
        monkeypatch.setattr(checkpoint_flow, "ReadLock", lambda d: ReadLock(d, timeout=2.0))
        acquired = threading.Event()
        release = threading.Event()

        def writer() -> None:
            with RunLock(tmp_project):
                acquired.set()
                release.wait(timeout=10)

        t = threading.Thread(target=writer)
        t.start()
        assert acquired.wait(timeout=10)
        try:
            start = time.monotonic()
            with ReadLock(tmp_project, timeout=5.0):
                elapsed = time.monotonic() - start
            assert elapsed < 5.0  # 秒返：未等满超时
            status = read_status(tmp_project)
            assert status.exit_code == 0
            chapters = list_chapters(tmp_project)
            assert chapters.exit_code == 0
        finally:
            release.set()
            t.join(timeout=10)


class TestSecondWriterBlocked:
    def test_second_writer_times_out_in_process(self, tmp_project: Path) -> None:
        with RunLock(tmp_project):
            second = RunLock(tmp_project, timeout=0.2)
            with pytest.raises(TimeoutError):
                second.__enter__()
            assert second._fd is None

    def test_second_writer_times_out_in_thread(self, tmp_project: Path) -> None:
        blocked = threading.Event()

        def contender() -> None:
            with pytest.raises(TimeoutError), RunLock(tmp_project, timeout=0.5):
                pass
            blocked.set()

        with RunLock(tmp_project):
            t = threading.Thread(target=contender)
            t.start()
            assert blocked.wait(timeout=10), "second writer was NOT mutually excluded"
        t.join(timeout=10)

    def test_timed_out_fd_closed_at_os_level(self, tmp_project: Path) -> None:
        """The fd opened before flock must be closed at the OS level on timeout."""
        real_open = os.open
        opened_fds: list[int] = []

        def spy_open(path, *args, **kwargs):  # type: ignore[no-untyped-def]
            fd = real_open(path, *args, **kwargs)
            opened_fds.append(fd)
            return fd

        with RunLock(tmp_project):
            os.open = spy_open  # type: ignore[assignment]
            try:
                blocked = RunLock(tmp_project, timeout=0.2)
                with pytest.raises(TimeoutError):
                    blocked.__enter__()
                assert blocked._fd is None
                leaked_fd = opened_fds[-1]
                with pytest.raises(OSError):
                    os.fstat(leaked_fd)
            finally:
                os.open = real_open  # type: ignore[assignment]


class TestEmergencyCleanupUnderRunLock:
    def test_save_goes_through_transact_state_when_only_run_lock_is_held(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Interrupted with ONLY the run lock held: the save takes the inner state
        WriteLock via transact_state, not the raw unlocked save_state.
        """
        save_state(tmp_project, PipelineState.default(str(tmp_project)))
        state = load_state(tmp_project)
        state.chapter_loop.current_step = _STEP

        transact_calls: list[str] = []
        real_transact = machine.transact_state

        def spy_transact(project_dir: Path, mutator):  # type: ignore[no-untyped-def]
            transact_calls.append("transact")
            return real_transact(project_dir, mutator)

        monkeypatch.setattr(machine, "transact_state", spy_transact)

        crash_recovery._emergency_state["project_dir"] = tmp_project
        crash_recovery._emergency_state["pipeline_state"] = state
        try:
            with RunLock(tmp_project):
                assert holder_mode() is None  # the raw-save branch must not fire
                crash_recovery._emergency_cleanup(tmp_project, state, emergency=True)
        finally:
            crash_recovery.reset_emergency_state()

        assert transact_calls == ["transact"]
        disk = load_state(tmp_project)
        assert disk.chapter_loop.current_step == f"EMERGENCY_SHUTDOWN_AT_{_STEP}"

    def test_read_holder_still_skips_the_save(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A read-mode holder cannot take the inner WriteLock: the save stays skipped."""
        save_state(tmp_project, PipelineState.default(str(tmp_project)))
        state = load_state(tmp_project)
        state.chapter_loop.current_step = _STEP  # not on disk yet

        transact_calls: list[str] = []
        real_transact = machine.transact_state

        def spy_transact(project_dir: Path, mutator):  # type: ignore[no-untyped-def]
            transact_calls.append("transact")
            return real_transact(project_dir, mutator)

        monkeypatch.setattr(machine, "transact_state", spy_transact)

        crash_recovery._emergency_state["project_dir"] = tmp_project
        crash_recovery._emergency_state["pipeline_state"] = state
        try:
            with ReadLock(tmp_project):
                crash_recovery._emergency_cleanup(tmp_project, state, emergency=True)
        finally:
            crash_recovery.reset_emergency_state()

        assert transact_calls == []
        disk = load_state(tmp_project)
        assert disk.chapter_loop.current_step == ""  # disk untouched


class TestRunLockBusyContract:
    """A timed-out run-lock acquisition answers the BLOCKED envelope (ticket
    criterion 1), and the busy answer names the lockfile that timed out.

    Review r-20270102-04: I1 (backfill-context leaked a bare TimeoutError
    through the generator instead of the structured BLOCKED answer the other
    four long-write entries give) and M1 (the blanket ``except TimeoutError``
    handlers also cover the short inner state-lock critical sections, so the
    busy message must surface which lockfile actually timed out — and
    ``init_project`` must not swallow a state-lock timeout as "unreadable").
    """

    @staticmethod
    def _hold_lock_in_thread(lock: RunLock | WriteLock) -> tuple[threading.Thread, threading.Event]:
        """Hold the given lock object in a daemon thread until released."""
        acquired = threading.Event()
        release = threading.Event()

        def holder() -> None:
            with lock:
                acquired.set()
                release.wait(timeout=30)

        t = threading.Thread(target=holder, daemon=True)
        t.start()
        assert acquired.wait(timeout=10), "holder thread never acquired the lock"
        return t, release

    def test_backfill_cli_answers_blocked_while_run_lock_is_held(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A busy backfill-context run emits the BLOCKED JSON and exits 1 —
        no uncaught traceback (review I1's falsifier: structured stdout,
        non-empty, exit code 1).
        """
        real_run_lock = filelock_utils.RunLock
        monkeypatch.setattr(checkpoint_flow, "RunLock", lambda d: real_run_lock(d, timeout=0.3))
        t, release = self._hold_lock_in_thread(real_run_lock(tmp_project))
        out = io.StringIO()
        monkeypatch.setattr(sys, "stdout", out)
        try:
            rc = pipeline_main(
                ["backfill-context", "--chapters", "1-2", "--project-dir", str(tmp_project)]
            )
        finally:
            release.set()
            t.join(timeout=10)
        assert rc == 1
        payload = json.loads(out.getvalue())
        assert payload["status"] == CommandStatus.BLOCKED.value
        assert "run lock" in payload["message"]
        assert "pipeline-run.lockfile" in payload["message"]

    def test_run_to_checkpoint_busy_names_the_run_lock(
        self, tmp_project: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The long-write BLOCKED answer surfaces the timed-out lockfile, so an
        inner state-lock timeout is distinguishable from a run-lock one (M1).
        """
        real_run_lock = filelock_utils.RunLock
        monkeypatch.setattr(checkpoint_flow, "RunLock", lambda d: real_run_lock(d, timeout=0.3))
        t, release = self._hold_lock_in_thread(real_run_lock(tmp_project))
        try:
            result = run_to_checkpoint(tmp_project)
        finally:
            release.set()
            t.join(timeout=10)
        assert result.exit_code == 1
        assert result.payload["status"] == CommandStatus.BLOCKED.value
        assert "pipeline-run.lockfile" in result.payload["message"]

    def test_init_state_lock_timeout_is_busy_not_unreadable(
        self,
        tmp_project: Path,
        monkeypatch: pytest.MonkeyPatch,
        sample_seed_content: str,
    ) -> None:
        """A state-file lock timeout under the run lock must not be mislabeled
        "unreadable" (M1): it answers BLOCKED naming the state lockfile.
        """
        save_state(tmp_project, PipelineState.default(str(tmp_project)))
        real_read_lock = filelock_utils.ReadLock
        real_write_lock = filelock_utils.WriteLock
        monkeypatch.setattr(filelock_utils, "ReadLock", lambda d: real_read_lock(d, timeout=0.3))
        t, release = self._hold_lock_in_thread(real_write_lock(tmp_project))
        seed_file = tmp_project / "seed.md"
        seed_file.write_text(sample_seed_content, encoding="utf-8")
        try:
            result = checkpoint_flow.init_project(str(seed_file), str(tmp_project))
        finally:
            release.set()
            t.join(timeout=10)
        assert result.exit_code == 1
        assert result.payload["status"] == CommandStatus.BLOCKED.value
        assert "pipeline-state.json.lockfile" in result.payload["message"]
        assert "unreadable" not in result.payload["message"]
