"""Spec #121 T2: approve-face alarms for staged products, via the public cmd_review seam."""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from shenbi.orchestration import checkpoint_flow
from shenbi.pipeline import cli
from shenbi.pipeline.checkpoint import mark_staging_checkpointed
from shenbi.pipeline.machine import save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType, PipelineState


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, object]]]:
    seen: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        checkpoint_flow.log, "warning", lambda event, **kw: seen.append((event, kw))
    )
    monkeypatch.setattr(checkpoint_flow.log, "error", lambda event, **kw: seen.append((event, kw)))
    return seen


def _events(seen: list[tuple[str, dict[str, object]]], name: str) -> list[dict[str, object]]:
    return [kw for ev, kw in seen if ev == name]


def _pending(project: Path, cp_type: CheckpointType) -> None:
    state = PipelineState.default(str(project))
    state.pending_checkpoint = CheckpointData(type=cp_type, chapter=1)
    save_state(project, state)


def _approve(project: Path) -> int:
    return cli.cmd_review(
        argparse.Namespace(
            project_dir=str(project), decision="approve", feedback=None, redo_steps=None
        )
    )


def _staged(project: Path, rel: str, text: str) -> None:
    p = project / "staging" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_state_settle_approve_without_staged_truth_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The settle approve that commits nothing used to be silent."""
    _pending(tmp_path, CheckpointType.STATE_SETTLE)
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    hits = _events(seen, "state_settle_no_staged_truth")
    assert hits and hits[0].get("chapter") == 1


def test_state_settle_approve_with_staged_truth_is_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pending(tmp_path, CheckpointType.STATE_SETTLE)
    _staged(
        tmp_path,
        "truth/current_state.md",
        "# state\n| 章节 | 位置 |\n| --- | --- |\n| 第 1 章 | 南仓 |\n",
    )
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    assert _events(seen, "state_settle_no_staged_truth") == []
    assert "南仓" in (tmp_path / "truth" / "current_state.md").read_text(encoding="utf-8")


def test_marked_orphan_cleared_on_approve_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A marked product owned by no pending checkpoint (the #125 multi-entry shape)
    is cleared with this approve — loudly.
    """
    _pending(tmp_path, CheckpointType.CHAPTER_MEMO)
    _staged(tmp_path, "plans/chapter-1-plan.md", "# 第1章 章节备忘\n")
    _staged(tmp_path, "truth/current_state.md", "# orphan\n")
    mark_staging_checkpointed(tmp_path, ["plans/chapter-1-plan.md", "truth/current_state.md"])
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    hits = _events(seen, "staging_marked_orphans_cleared")
    assert len(hits) == 1 and hits[0]["orphans"] == ["truth/current_state.md"]
    assert (tmp_path / "plans" / "chapter-1-plan.md").exists()
    assert not (tmp_path / "staging" / "truth" / "current_state.md").exists()


def test_no_orphan_no_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _pending(tmp_path, CheckpointType.CHAPTER_MEMO)
    _staged(tmp_path, "plans/chapter-1-plan.md", "# 第1章 章节备忘\n")
    mark_staging_checkpointed(tmp_path, ["plans/chapter-1-plan.md"])
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    assert _events(seen, "staging_marked_orphans_cleared") == []


def test_stale_mark_without_file_is_not_an_orphan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mark whose product was wiped before the approve is a missing-target event,
    not an "orphan cleared" ERROR (the file-exists clause is load bearing).
    """
    _pending(tmp_path, CheckpointType.STATE_SETTLE)
    _staged(tmp_path, "truth/current_state.md", "# state\n")
    mark_staging_checkpointed(tmp_path, ["truth/current_state.md", "truth/prop_registry.md"])
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    assert _events(seen, "staging_marked_orphans_cleared") == []
