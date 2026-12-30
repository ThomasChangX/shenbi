"""Spec #121 T2: re-dispatch / exit cleanup / approve chain (2 entries x hook on/off).

The loss this pins: a re-dispatch raises STATE_SETTLE / CHAPTER_MEMO over
staged products; the atexit cleanup (registered when the process ran a
chapter's step 0 earlier) keeps only marked products; without the mark the
redo products are wiped before the approve, which then commits nothing and
still returns ok. Hook-off cells are the controls; the hook-on cells go red
the moment the marking is missing.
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
MARKER = "spec121-redo-marker"
# The checkpoint_type values are the queue entry's serialized form (cp.type.value as
# cli.py writes it to disk) -- pinned as literals on purpose: a rename of the enum
# value must surface here, in the round trip, not hide behind a derived constant.
ENTRIES: dict[str, tuple[dict[str, Any], CheckpointType, str, str]] = {
    "settle": (
        {
            "skill": "shenbi-state-settling",
            "checkpoint_type": "per-chapter",
            "chapter": 1,
            "feedback": "Re-settle after revision",
        },
        CheckpointType.STATE_SETTLE,
        "truth/current_state.md",
        "staging/truth/current_state.md",
    ),
    "memo": (
        {
            "skill": "shenbi-chapter-planning",
            "checkpoint_type": "chapter-memo",
            "chapter": 1,
            "feedback": "Re-plan after review redo",
        },
        CheckpointType.CHAPTER_MEMO,
        "plans/chapter-1-plan.md",
        "staging/plans/chapter-1-plan.md",
    ),
}


def _seed(project: Path, entry: dict[str, Any]) -> None:
    (project / "chapters").mkdir()
    (project / "chapters" / "chapter-1.md").write_text("# Chapter 1\n正文\n", encoding="utf-8")
    state = PipelineState.default(str(project))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    state.chapter_loop.step_index = 0
    state.pending_checkpoint = CheckpointData(type=CheckpointType.NONE)
    state.pending_re_dispatches = [entry]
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
@pytest.mark.parametrize("entry_name", ["settle", "memo"])
def test_redo_products_survive_exit_cleanup_and_commit(
    tmp_path: Path, hook: str, entry_name: str
) -> None:
    entry, cp_type, live_rel, staged_rel = ENTRIES[entry_name]
    _seed(tmp_path, entry)

    run = _driver("run", str(tmp_path), entry_name, hook, MARKER)
    assert run.returncode == 0, run.stderr
    assert load_state(tmp_path).pending_checkpoint.type == cp_type
    staged = tmp_path / staged_rel
    assert staged.exists(), f"exit cleanup wiped the redo product ({entry_name}, {hook})"
    assert MARKER in staged.read_text(encoding="utf-8")

    review = _driver("review", str(tmp_path))
    assert review.returncode == 0, review.stderr
    assert MARKER in (tmp_path / live_rel).read_text(encoding="utf-8")
