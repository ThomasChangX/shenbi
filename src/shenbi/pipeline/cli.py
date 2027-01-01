"""CLI entry point for the novel pipeline.

Spec: docs/superpowers/specs/archive/2026-07-01-novel-pipeline-design.md Section 2.2.

Commands:
    init <seed-file> [--project-dir <dir>]
    next <project-dir>
    status <project-dir>
    review <project-dir> approve|reject|modify [--feedback <file>]
    resume <project-dir>
    chapters <project-dir>

All machine-readable output goes to stdout via :func:`emit_json`; human
diagnostics go to stderr via structlog (see ``cli_utils`` module docstring).
Every file write is routed through :func:`safe_write` (atomic, fsync, locked)
to satisfy the src/shenbi purity lint. Result-envelope status values use the
typed :class:`CommandStatus` vocabulary (spec D3) rather than bare literals.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from shenbi.cli_utils import echo, emit_json
from shenbi.logging import configure_logging
from shenbi.orchestration.checkpoint_flow import (
    backfill_context,
    init_project,
    list_chapters,
    override_resonance,
    read_status,
    resume_pipeline,
    review_checkpoint,
    run_lock_busy,
    run_to_checkpoint,
)


def cmd_init(args: argparse.Namespace) -> int:
    """Initialize a new novel project from a seed file."""
    result = init_project(
        seed_file=args.seed_file,
        project_dir_arg=args.project_dir,
        target_chapters=getattr(args, "target_chapters", None),
        auto=args.auto,
    )
    emit_json(result.payload)
    return result.exit_code


def cmd_status(args: argparse.Namespace) -> int:
    """Query current pipeline state and emit it as a JSON snapshot."""
    result = read_status(Path(args.project_dir))
    emit_json(result.payload)
    return result.exit_code


def cmd_review(args: argparse.Namespace) -> int:
    """Submit a review decision for the pending checkpoint."""
    result = review_checkpoint(
        Path(args.project_dir),
        args.decision,
        feedback_path=args.feedback,
        redo_steps_raw=getattr(args, "redo_steps", None),
    )
    emit_json(result.payload)
    return result.exit_code


def cmd_next(args: argparse.Namespace) -> int:
    """Execute toward the next checkpoint (loop-until-checkpoint)."""
    result = run_to_checkpoint(Path(args.project_dir))
    emit_json(result.payload)
    return result.exit_code


def cmd_resume(args: argparse.Namespace) -> int:
    """Resume after a checkpoint review."""
    result = resume_pipeline(Path(args.project_dir))
    emit_json(result.payload)
    return result.exit_code


def cmd_chapters(args: argparse.Namespace) -> int:
    """Show per-chapter progress overview."""
    result = list_chapters(Path(args.project_dir))
    emit_json(result.payload)
    return result.exit_code


def cmd_override_resonance(args: argparse.Namespace) -> int:
    """Spec #106 T3c: mark a chapter's resonance trend row human_overridden."""
    dims: dict[str, int] = {}
    if args.dims:
        for part in args.dims.split(","):
            key, _, val = part.partition("=")
            dims[key.strip()] = int(val)
    row = override_resonance(
        args.project_dir, args.chapter, args.overall, dims=dims, note=args.note
    )
    echo(f"override persisted: {row.strip()}")
    return 0


def cmd_backfill_context(args: argparse.Namespace) -> int:
    """Re-run deterministic context assembly for a chapter range."""
    project_path = Path(args.project_dir)

    chapters = args.chapters
    if "-" in chapters:
        start, end = chapters.split("-")
        chapter_range = range(int(start), int(end) + 1)
    else:
        ch = int(chapters)
        chapter_range = range(ch, ch + 1)

    # Ticket 11 / review I1: the run lock is taken lazily on the first pull,
    # so a busy pipeline surfaces here as TimeoutError instead of a
    # CommandResult. Answer with the same BLOCKED envelope as the other four
    # long-write entries rather than an uncaught traceback.
    try:
        for message, is_error in backfill_context(project_path, chapter_range):
            echo(message, err=is_error)
    except TimeoutError as exc:
        result = run_lock_busy(exc)
        emit_json(result.payload)
        return result.exit_code
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entry point; parses ``argv`` (defaults to ``sys.argv[1:]``)."""
    configure_logging()
    parser = argparse.ArgumentParser(prog="pipeline", description="Novel pipeline orchestrator")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize novel project from seed file")
    p_init.add_argument("seed_file", type=str, help="Path to seed file")
    p_init.add_argument("--project-dir", type=str, default=None)
    p_init.add_argument(
        "--target-chapters",
        type=int,
        default=None,
        help="Authoritative total chapter count (overrides seed-declared 目标章节数; volume-outlining derives volume structure from it instead of target_word_count)",
    )
    p_init.add_argument(
        "--auto",
        action="store_true",
        help="Reduce checkpoints for automated/Codex-driven runs (disables per-chapter review, chapter-memo review, and state-settle review)",
    )
    p_init.set_defaults(func=cmd_init)

    p_next = sub.add_parser("next", help="Execute to next checkpoint")
    p_next.add_argument("project_dir", type=str)
    p_next.set_defaults(func=cmd_next)

    p_status = sub.add_parser("status", help="Query pipeline state")
    p_status.add_argument("project_dir", type=str)
    p_status.set_defaults(func=cmd_status)

    p_review = sub.add_parser("review", help="Submit checkpoint review")
    p_review.add_argument("project_dir", type=str)
    p_review.add_argument("decision", choices=["approve", "reject", "modify"])
    p_review.add_argument("--feedback", type=str, default=None)
    p_review.add_argument(
        "--redo-steps",
        type=str,
        default=None,
        help=(
            "genesis-complete reject only: comma list of genesis step numbers "
            "to re-dispatch (scoped redo, probe8). Steps not listed stay done "
            "and are skipped on resume."
        ),
    )
    p_review.set_defaults(func=cmd_review)

    p_resume = sub.add_parser("resume", help="Resume after checkpoint review")
    p_resume.add_argument("project_dir", type=str)
    p_resume.set_defaults(func=cmd_resume)

    p_chapters = sub.add_parser("chapters", help="Show chapter progress")
    p_chapters.add_argument("project_dir", type=str)
    p_chapters.set_defaults(func=cmd_chapters)

    p_backfill = sub.add_parser(
        "backfill-context", help="Re-run context assembly for a chapter range"
    )
    p_backfill.add_argument(
        "--chapters", type=str, required=True, help="Chapter range, e.g. '13-54'"
    )
    p_backfill.add_argument("--project-dir", type=str, default=".", help="Project directory")
    p_backfill.set_defaults(func=cmd_backfill_context)

    p_override = sub.add_parser(
        "override-resonance",
        help="Mark a chapter's resonance trend row human_overridden (spec #106 T3)",
    )
    p_override.add_argument("project_dir", type=str)
    p_override.add_argument("chapter", type=int)
    p_override.add_argument("--overall", type=int, required=True)
    p_override.add_argument("--dims", type=str, default=None, help="逗号分隔 维=分")
    p_override.add_argument("--note", type=str, default=None)
    p_override.set_defaults(func=cmd_override_resonance)

    args = parser.parse_args(argv)
    # argparse stores set_defaults(func=...) as Any; annotate so the dispatched
    # cmd_* return type (int) flows into main's declared return type for mypy.
    func: Callable[[argparse.Namespace], int] = args.func
    return func(args)


if __name__ == "__main__":
    sys.exit(main())
