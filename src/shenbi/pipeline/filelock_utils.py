"""Read/write lock separation for multi-user pipeline concurrency.

Spec: docs/superpowers/specs/archive/2026-07-01-novel-pipeline-design.md Section 2.4.

Two layers (ticket shenbi/shenbi-core-optimization/11):

- RunLock: exclusive (fcntl LOCK_EX) on ``pipeline-run.lockfile``. Held by the
  long-write entry points (next/resume/review/init/backfill-context) across a
  whole run so concurrent writers cannot double-dispatch LLM work or race on
  staging/chapters. It never touches the state lockfile, so readers are not
  excluded during generation.
- WriteLock: exclusive (fcntl LOCK_EX) on ``pipeline-state.json.lockfile``,
  narrowed to the short state-file write critical sections.
- ReadLock: shared (fcntl LOCK_SH) on the same state lockfile, narrowed to the
  short state-file read critical sections (status/chapters).

Lock order is RunLock outermost, then WriteLock/ReadLock; the reverse order is
forbidden. Both state locks operate on the SAME lockfile so that LOCK_EX and
LOCK_SH provide correct reader-writer mutual exclusion on POSIX.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from shenbi.logging import get_logger

log = get_logger(__name__)

LOCKFILE_NAME = "pipeline-state.json.lockfile"
RUN_LOCKFILE_NAME = "pipeline-run.lockfile"

# In-process holder self-check (spec #37): flock conflicts across fds even
# within one process, so a second WriteLock acquisition by the same process
# self-blocks to timeout. Emergency paths consult holder_mode() before
# re-acquiring. Records lock mode + owning thread id; cleared in finally.
_HOLDER_LOCK = threading.Lock()
_HOLDER_MODE: dict[int, str] = {}  # thread id -> "read" | "write"

# RunLock holder self-check (ticket shenbi/shenbi-core-optimization/11): the
# run lock is tracked SEPARATELY — _RUN_HOLDERS must never be written by the
# state locks and _HOLDER_MODE must never be written by RunLock, because
# holder_mode() means "holds the state-file lock" for the emergency paths.
_RUN_HOLDERS: dict[int, str] = {}  # thread id -> "run"


def holder_mode() -> str | None:
    """Return the state-lock mode held by the *current thread*, or None."""
    with _HOLDER_LOCK:
        return _HOLDER_MODE.get(threading.get_ident())


def run_holder_mode() -> str | None:
    """Return the run-lock marker held by the *current thread*, or None."""
    with _HOLDER_LOCK:
        return _RUN_HOLDERS.get(threading.get_ident())


DEFAULT_RUN_TIMEOUT = 30.0
DEFAULT_WRITE_TIMEOUT = 300.0
DEFAULT_READ_TIMEOUT = 30.0
_POLL_INTERVAL = 0.05  # seconds between non-blocking flock retries

if TYPE_CHECKING:
    from collections.abc import Callable


def _flock_acquire(fd: int, shared: bool, timeout: float, lockfile: Path) -> None:
    """Acquire a POSIX advisory lock via non-blocking flock with retry.

    Polls every ``_POLL_INTERVAL`` until the lock is granted or ``timeout``
    elapses, then raises :class:`TimeoutError`.
    """
    import fcntl

    operation = fcntl.LOCK_SH if shared else fcntl.LOCK_EX  # type: ignore[attr-defined, unused-ignore]
    deadline = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(fd, operation | fcntl.LOCK_NB)  # type: ignore[attr-defined, unused-ignore]
            return
        except (BlockingIOError, OSError):
            if time.monotonic() > deadline:
                raise TimeoutError(f"Lock timed out after {timeout}s on {lockfile}") from None
            time.sleep(_POLL_INTERVAL)


def _flock_release(fd: int) -> None:
    """Release a POSIX advisory lock."""
    import fcntl

    fcntl.flock(fd, fcntl.LOCK_UN)  # type: ignore[attr-defined, unused-ignore]


def _windows_acquire(lockfile: Path, timeout: float) -> tuple[Any, Callable[[], None]]:
    """Acquire a Windows-exclusive lock via the filelock package.

    Returns (lock_obj, release_fn). On POSIX this is never called.
    """
    # importlib avoids a static ``import filelock`` that would fail mypy
    # in the pre-commit venv (which lacks the filelock dependency).
    import importlib

    filelock_cls = importlib.import_module("filelock").FileLock
    lock = filelock_cls(str(lockfile), timeout=timeout)
    lock.acquire()
    return lock, lock.release


class WriteLock:
    """Exclusive write lock (fcntl LOCK_EX).

    Blocks all readers and other writers until released. Default 300s timeout
    because next-chapter generation can run for minutes.
    """

    def __init__(self, project_dir: Path | str, timeout: float = DEFAULT_WRITE_TIMEOUT) -> None:
        """Store lockfile path, timeout, and initial fd/fallback state."""
        self._lockfile = Path(project_dir) / LOCKFILE_NAME
        self._lockfile.parent.mkdir(parents=True, exist_ok=True)
        self._timeout = timeout
        self._fd: int | None = None
        self._release_fn: Callable[[], None] | None = None

    def __enter__(self) -> WriteLock:
        """Acquire the exclusive lock (blocks competing readers and writers)."""
        if sys.platform != "win32":
            self._fd = os.open(str(self._lockfile), os.O_CREAT | os.O_RDONLY)
            try:
                _flock_acquire(
                    self._fd, shared=False, timeout=self._timeout, lockfile=self._lockfile
                )
            except BaseException:
                os.close(self._fd)
                self._fd = None
                raise
        else:  # pragma: no cover
            _, self._release_fn = _windows_acquire(self._lockfile, self._timeout)
        with _HOLDER_LOCK:
            _HOLDER_MODE[threading.get_ident()] = "write"
        log.debug("write_lock_acquired", lockfile=str(self._lockfile))
        return self

    def __exit__(self, *args: object) -> None:
        """Release the exclusive lock and close the underlying file descriptor."""
        if self._fd is not None:
            _flock_release(self._fd)
            os.close(self._fd)
            self._fd = None
        if self._release_fn is not None:  # pragma: no cover
            self._release_fn()
            self._release_fn = None
        with _HOLDER_LOCK:
            _HOLDER_MODE.pop(threading.get_ident(), None)
        log.debug("write_lock_released", lockfile=str(self._lockfile))


class ReadLock:
    """Shared read lock (fcntl LOCK_SH).

    Multiple readers can hold the lock simultaneously; a WriteLock (LOCK_EX)
    blocks until all readers release. Default 30s timeout.
    """

    def __init__(self, project_dir: Path | str, timeout: float = DEFAULT_READ_TIMEOUT) -> None:
        """Store lockfile path, timeout, and initial fd/fallback state."""
        self._lockfile = Path(project_dir) / LOCKFILE_NAME
        self._lockfile.parent.mkdir(parents=True, exist_ok=True)
        self._timeout = timeout
        self._fd: int | None = None
        self._release_fn: Callable[[], None] | None = None

    def __enter__(self) -> ReadLock:
        """Acquire the shared lock (allows concurrent readers, blocks writers)."""
        if sys.platform != "win32":
            self._fd = os.open(str(self._lockfile), os.O_CREAT | os.O_RDONLY)
            try:
                _flock_acquire(
                    self._fd, shared=True, timeout=self._timeout, lockfile=self._lockfile
                )
            except BaseException:
                os.close(self._fd)
                self._fd = None
                raise
        else:  # pragma: no cover
            _, self._release_fn = _windows_acquire(self._lockfile, self._timeout)
        with _HOLDER_LOCK:
            _HOLDER_MODE[threading.get_ident()] = "read"
        log.debug("read_lock_acquired", lockfile=str(self._lockfile))
        return self

    def __exit__(self, *args: object) -> None:
        """Release the shared lock and close the underlying file descriptor."""
        if self._fd is not None:
            _flock_release(self._fd)
            os.close(self._fd)
            self._fd = None
        if self._release_fn is not None:  # pragma: no cover
            self._release_fn()
            self._release_fn = None
        with _HOLDER_LOCK:
            _HOLDER_MODE.pop(threading.get_ident(), None)
        log.debug("read_lock_released", lockfile=str(self._lockfile))


class RunLock:
    """Exclusive run lock (fcntl LOCK_EX) on its own lockfile.

    Single-writer mutual exclusion for the whole-run entry points
    (next/resume/review/init/backfill-context): a second concurrent writer
    fails to this lock instead of double-dispatching LLM work or racing on
    staging/chapters. Because the lockfile differs from the state lockfile,
    readers (status/chapters) acquire their shared state lock immediately
    while a run is in progress.

    Default 30s timeout: a doomed second writer fails fast to BLOCKED instead
    of queueing behind a run that can hold this lock for minutes.
    """

    def __init__(self, project_dir: Path | str, timeout: float = DEFAULT_RUN_TIMEOUT) -> None:
        """Store lockfile path, timeout, and initial fd/fallback state."""
        self._lockfile = Path(project_dir) / RUN_LOCKFILE_NAME
        self._lockfile.parent.mkdir(parents=True, exist_ok=True)
        self._timeout = timeout
        self._fd: int | None = None
        self._release_fn: Callable[[], None] | None = None

    def __enter__(self) -> RunLock:
        """Acquire the exclusive run lock (blocks competing writers only)."""
        if sys.platform != "win32":
            self._fd = os.open(str(self._lockfile), os.O_CREAT | os.O_RDONLY)
            try:
                _flock_acquire(
                    self._fd, shared=False, timeout=self._timeout, lockfile=self._lockfile
                )
            except BaseException:
                os.close(self._fd)
                self._fd = None
                raise
        else:  # pragma: no cover
            _, self._release_fn = _windows_acquire(self._lockfile, self._timeout)
        with _HOLDER_LOCK:
            _RUN_HOLDERS[threading.get_ident()] = "run"
        log.debug("run_lock_acquired", lockfile=str(self._lockfile))
        return self

    def __exit__(self, *args: object) -> None:
        """Release the run lock and close the underlying file descriptor."""
        if self._fd is not None:
            _flock_release(self._fd)
            os.close(self._fd)
            self._fd = None
        if self._release_fn is not None:  # pragma: no cover
            self._release_fn()
            self._release_fn = None
        with _HOLDER_LOCK:
            _RUN_HOLDERS.pop(threading.get_ident(), None)
        log.debug("run_lock_released", lockfile=str(self._lockfile))
