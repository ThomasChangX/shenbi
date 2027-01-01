"""Crash recovery: signal handlers, emergency snapshots, graceful shutdown.

Handles SIGTERM, SIGINT, and atexit to preserve pipeline state before exit;
the step marker and emergency snapshot belong to shutdown-signal exits only.
The chapter loop checks is_shutdown_requested() at step boundaries to avoid
interrupting an active LLM call.
"""

from __future__ import annotations

import atexit
import signal
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from shenbi.pipeline.state import PipelineState

logger = structlog.get_logger(__name__)

# Module-level state for signal handlers
_shutdown_requested = False
_emergency_flag = False
_emergency_state: dict[str, Any] = {}
# One-shot latch (spec #37 T604): signal path and atexit can BOTH fire
# _emergency_cleanup on graceful shutdown — without this the state is saved
# twice and two "emergency" snapshots are created.
_cleanup_done = (
    False  # one-shot latch; read/reset via global in _emergency_cleanup/reset_emergency_state
)


def reset_emergency_state() -> None:
    """Reset all module-level emergency state to defaults.

    Tests that interact with signal handlers or shutdown flags MUST call
    this (usually via an autouse fixture) to prevent cross-test contamination
    under xdist, where workers share module-level globals across test modules.
    """
    global _shutdown_requested, _emergency_flag, _cleanup_done  # noqa: PLW0603
    _shutdown_requested = False
    _emergency_flag = False
    _cleanup_done = False
    _emergency_state.clear()
    # Restore default signal disposition so a second SIGTERM kills immediately.
    # (atexit handlers registered by register_emergency_handlers are NOT removed
    # here — signal defaults make them unreachable; F394 comment/impl aligned.)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def is_shutdown_requested() -> bool:
    """Check if emergency shutdown has been requested.

    Called by chapter loop at step boundaries.
    """
    return _shutdown_requested


def register_emergency_handlers(
    project_dir: Path,
    state: PipelineState,
) -> None:
    """Register signal handlers and atexit hook for crash recovery.

    Must be called at pipeline startup, before the chapter loop begins.
    """
    _emergency_state["project_dir"] = project_dir
    _emergency_state["pipeline_state"] = state

    signal.signal(signal.SIGTERM, _handle_emergency_signal)
    signal.signal(signal.SIGINT, _handle_emergency_signal)
    atexit.register(_atexit_cleanup)


def _handle_emergency_signal(signum: int, frame: object) -> None:
    """Signal handler: ONLY sets atomic flags. No I/O, no locks."""
    global _emergency_flag, _shutdown_requested  # noqa: PLW0603
    _emergency_flag = True
    _shutdown_requested = True
    # Restore default disposition so a second signal terminates immediately
    signal.signal(signum, signal.SIG_DFL)


def check_emergency_flag(
    project_dir: Path,
) -> None:
    """Called at step boundaries in main loop. Performs cleanup if flag set."""
    global _emergency_flag  # noqa: PLW0603
    if _emergency_flag:
        # Clear before cleanup: if the process survives this step boundary,
        # the next call must not re-enter cleanup. This reset is load-bearing
        # re-entry state, read at line 81 above and set by the signal handler.
        _emergency_flag = False
        try:
            _emergency_cleanup(project_dir)
        except Exception:
            pass  # Best-effort cleanup


def _atexit_safe_log(level: str, event: str, **kw: object) -> None:
    """Log without ever raising.

    _emergency_cleanup runs in atexit/signal context where captured or
    piped streams may already be closed — one ValueError at a logger call
    escapes the callback and the interpreter skips the REST of it (state
    save, emergency snapshot, staging clear all silently lost; reproduced
    under pytest stream teardown, where the closed-stream exception also
    surfaces as ignored-atexit noise). The surgery below matters more than
    the log line, so even the logging failure itself is swallowed.
    """
    try:
        getattr(logger, level)(event, **kw)
    except (
        Exception
    ):  # atexit 流已关时日志必须哑——状态手术优先于日志行（本文件 BLE001 已 per-file-ignores）
        pass


def _atexit_cleanup() -> None:
    """Interpreter exit: the emergency cleanup only after a shutdown signal."""
    _emergency_cleanup(emergency=is_shutdown_requested())


def _emergency_cleanup(
    project_dir: Path | None = None,
    state: PipelineState | None = None,
    *,
    emergency: bool = True,
) -> None:
    """Exit-time cleanup, best effort: save state, and on an emergency also
    mark the step, snapshot the chapter and clear staging.

    ``check_emergency_flag`` runs it at a step boundary after a shutdown
    signal. The atexit hook runs it with ``emergency`` false when the process
    ends without one: the step name stays as it was, no ``emergency`` snapshot
    is written and staging is left alone. All operations wrapped in
    try/except -- failure must not prevent process exit.
    """
    if project_dir is None:
        project_dir = _emergency_state.get("project_dir")
    if state is None:
        state = _emergency_state.get("pipeline_state")

    global _cleanup_done  # noqa: PLW0603
    if _cleanup_done:
        return  # one-shot latch: atexit after the signal path must not re-run
    _cleanup_done = True

    if not project_dir or not state:
        return

    if emergency:
        _atexit_safe_log("info", "emergency_cleanup_started")

    # 1. Mark current step
    if emergency:
        try:
            if hasattr(state, "chapter_loop") and state.chapter_loop:
                cl = state.chapter_loop
                current_skill = getattr(cl, "current_step", "") or "unknown"
                cl.current_step = f"EMERGENCY_SHUTDOWN_AT_{current_skill}"
        except Exception:
            # Best-effort annotation only; must not abort the cleanup sequence.
            pass

    # 2. Save pipeline state — under the state-file lock unless this thread
    # already holds it (flock conflicts across fds even in-process; a blind
    # WriteLock here self-blocks to the 300s timeout when cleanup runs inside
    # a locked critical section). Two-layer lock order (ticket
    # shenbi/shenbi-core-optimization/11): a run interrupted between state
    # writes holds only the outer RunLock, so holder_mode() is None and the
    # transact_state branch takes the inner state WriteLock to save safely.
    try:
        from shenbi.pipeline.filelock_utils import holder_mode
        from shenbi.pipeline.machine import save_state

        mode = holder_mode()
        if mode == "write":
            save_state(project_dir, state)  # already exclusive in this thread
        elif mode == "read":
            # Cannot release another frame's ReadLock from here; a direct
            # WriteLock acquisition would deterministically self-deadlock.
            _atexit_safe_log("error", "emergency_save_skipped_read_lock_holder")
        else:
            from shenbi.pipeline.machine import transact_state

            def _overlay(loaded: object) -> None:
                # Wholesale reference copy: nested dataclass fields (genesis,
                # chapter_loop) are replaced with the emergency state's
                # objects — intentional for this terminal one-shot path; the
                # in-memory emergency state is authoritative over disk.
                # Overlay the in-memory emergency state onto the freshest
                # on-disk state inside the same critical section (locked RMW
                # instead of a blind overwrite).
                if hasattr(loaded, "__dict__") and hasattr(state, "__dict__"):
                    loaded.__dict__.update(state.__dict__)

            transact_state(project_dir, _overlay)
        _atexit_safe_log("info", "pipeline_state_saved")
    except Exception as e:
        _atexit_safe_log("error", "pipeline_state_save_failed", error=str(e))

    # 3. Create emergency snapshot
    if emergency:
        try:
            chapter = (
                getattr(state.chapter_loop, "current_chapter", 0)
                if hasattr(state, "chapter_loop")
                else 0
            )
            _snapshot_chapter_files(project_dir, chapter, label="emergency")
            _atexit_safe_log("info", "emergency_snapshot_created")
        except Exception as e:
            _atexit_safe_log("error", "emergency_snapshot_failed", error=str(e))

    # 4. Clear staging — C30 R1 (F318): preserve products that already
    # entered a checkpoint (pending an explicit review decision); only
    # never-checkpointed temporaries are destroyed here.
    if emergency:
        try:
            from shenbi.pipeline.checkpoint import clear_staging

            clear_staging(project_dir, preserve_checkpointed=True)
            _atexit_safe_log("info", "staging_cleared_preserving_checkpointed")
        except Exception as e:
            # Best-effort staging wipe; failures here must not block process exit.
            _atexit_safe_log("warning", "emergency_staging_clear_failed", error=str(e))


def _snapshot_chapter_files(
    project_dir: Path,
    chapter: int,
    label: str = "emergency",
) -> None:
    """Create a snapshot of current chapter files.

    Copies chapter-N.md to chapter-N-{label}.md for recovery.
    """
    from shenbi.safe_write import safe_write

    if chapter <= 0:
        return

    chapter_path = project_dir / "chapters" / f"chapter-{chapter}.md"
    if not chapter_path.exists():
        return

    snapshot_dir = project_dir / "snapshots"
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    snap_path = snapshot_dir / f"chapter-{chapter}-{label}.md"
    safe_write(snap_path, chapter_path.read_bytes())
