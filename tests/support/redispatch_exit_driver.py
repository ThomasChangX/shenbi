"""Subprocess driver for the re-dispatch / exit-cleanup / approve chain (spec #121 T2).

The cleanup under test is the atexit hook ``register_emergency_handlers``
installs, so the scene must run in a child interpreter that exits on its own.

- ``run``: stub the two PUBLIC seams — ``dispatch_skill`` writes a minimal real
  staged product carrying the marker; ``run_gate_g4`` is stubbed only for the
  memo entry — execute the queue via ``cmd_next``. With ``hook=on`` the exit
  handlers are registered AFTER ``cmd_next`` using the state reloaded from
  disk: registering a stale in-memory state would write it back at exit and
  clobber the checkpoint ``cmd_next`` just raised.
- ``review``: approve the pending checkpoint via ``cmd_review``.

Usage:
    python redispatch_exit_driver.py run <project_dir> <settle|memo> <hook:on|hook:off> <marker>
    python redispatch_exit_driver.py review <project_dir>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_CURRENT_STATE_STAGED = (
    "| 章节 | 位置 | 时间锚 | 主角处境 | 势力态势 | 待处理压力 |\n"
    "| ---- | ---- | ------ | -------- | -------- | ---------- |\n"
    "| 第 1 章 | 南仓 | 第1日 | 入仓 | 平稳 | {marker} |\n"
)


def _run(args: argparse.Namespace) -> int:
    project = Path(args.project_dir)
    from shenbi.logging import configure_logging

    configure_logging()
    from shenbi.pipeline import cli, crash_recovery, dispatch_helper
    from shenbi.pipeline.machine import load_state

    def fake_dispatch(skill: str, project_dir: str, prompt: str, **kwargs: object) -> object:
        pd = Path(project_dir)
        if skill == "shenbi-state-settling":
            (pd / "staging" / "truth").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "truth" / "current_state.md").write_text(
                _CURRENT_STATE_STAGED.format(marker=args.marker), encoding="utf-8"
            )
        else:
            (pd / "staging" / "plans").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "plans" / "chapter-1-plan.md").write_text(
                f"# 第1章 章节备忘\n\n{args.marker}\n", encoding="utf-8"
            )
        return dispatch_helper.DispatchResult(True, 0, "", "")

    dispatch_helper.dispatch_skill = fake_dispatch  # type: ignore[assignment]
    if args.entry == "memo":
        cli.run_gate_g4 = lambda *a, **k: {"status": "PASS", "must_fix": []}  # type: ignore[assignment]
    rc = cli.cmd_next(argparse.Namespace(project_dir=str(project)))
    if args.hook == "hook:on":
        crash_recovery.register_emergency_handlers(project, load_state(project))
    return rc


def _review(args: argparse.Namespace) -> int:
    from shenbi.logging import configure_logging

    configure_logging()
    from shenbi.pipeline import cli

    return cli.cmd_review(
        argparse.Namespace(
            project_dir=str(args.project_dir), decision="approve", feedback=None, redo_steps=None
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("project_dir")
    run_p.add_argument("entry", choices=["settle", "memo"])
    run_p.add_argument("hook", choices=["hook:on", "hook:off"])
    run_p.add_argument("marker")
    review_p = sub.add_parser("review")
    review_p.add_argument("project_dir")
    args = parser.parse_args(argv)
    return _run(args) if args.mode == "run" else _review(args)


if __name__ == "__main__":
    sys.exit(main())
