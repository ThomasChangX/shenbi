"""Routing semantics guards (probe21 adjudication #009 附记):

1. ``blocking_found=True`` must disable the NO_REVISION route — the ghost
   chain's audits found blocking findings yet the chapter was routed
   no-revision and marked complete. ``route_chapter_revision``'s *blocking*
   parameter was dead (never read in the body).
2. A resonance report whose verdict is 待人机复核 (resonance_pending — the
   hard gate could not evaluate, e.g. its inputs were absent) must be
   recorded as PENDING, never as passed, and must block the chapter's silent
   completion by raising an ESCALATION for human adjudication.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from shenbi.pipeline import chapter_loop as cl
from shenbi.pipeline.revision_router import route_chapter_revision
from shenbi.pipeline.state import CheckpointType, PipelinePhase, PipelineState
from shenbi.skill_utils.revision_routing.route import RevisionMode

PENDING_REPORT = """# 共鸣评估

```verdict
**章节**: 第 2 章 | **计划角色**: 推进 | **判定**: 待人机复核 (resonance_pending)
```

硬门无法评估：chapter-2.md 与 chapter-2-plan.md 均未传入。
"""


class _RecordingLog:
    """Record structlog calls without patching the module's lazy logger proxy.

    ``monkeypatch.setattr(cl.log, "info", ...)`` is a cross-test leak: the
    structlog ``BoundLoggerLazyProxy`` resolves attributes through
    ``__getattr__``, so monkeypatch's restore writes the *bound method* back
    as an instance attribute — permanently shadowing the proxy and routing
    later tests' log output to a dead capture stream (spec #126 post-merge
    CI flake: ``test_parallel_wave_resonance`` failed deterministically
    whenever this file ran first in the same xdist worker). Replacing the
    module-level ``log`` object itself restores cleanly.
    """

    def __init__(self) -> None:
        self.seen: list[tuple[str, str, dict[str, object]]] = []

    def __getattr__(self, level: str) -> Callable[..., None]:
        def _record(event: str, **kw: object) -> None:
            self.seen.append((level, event, kw))

        return _record


def test_blocking_flag_forces_a_revision_route():
    """blocking=True with unparseable issues still routes revision (SPOT_FIX
    floor); blocking=False keeps the empty→NO_REVISION semantics.
    """
    assert route_chapter_revision([], blocking=False) == RevisionMode.NO_REVISION
    assert route_chapter_revision([], blocking=True) != RevisionMode.NO_REVISION
    assert route_chapter_revision([], blocking=True) == RevisionMode.SPOT_FIX


def test_resonance_pending_report_records_pending_not_passed(tmp_path: Path):
    report = tmp_path / "audits" / "chapter-2-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(PENDING_REPORT, encoding="utf-8")

    assert cl.parse_resonance_score(report) is None  # no score to adopt

    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    cl._parse_and_persist_resonance(state, tmp_path, 2, source="serial_step")

    cs = state.chapter_loop.chapter_states["2"]
    assert cs.resonance_score is None
    assert cs.audit_results.get("resonance_pending") is True


def test_resonance_pending_blocks_chapter_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The per-chapter checkpoint must not rise silently over an
    unevaluatable hard gate — routing raises ESCALATION for adjudication,
    and chapter completion must retain it (spec #126).
    """
    recorder = _RecordingLog()
    monkeypatch.setattr(cl, "log", recorder)  # module attr, not proxy methods (see class doc)

    report = tmp_path / "audits" / "chapter-2-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(PENDING_REPORT, encoding="utf-8")

    state = PipelineState.default(str(tmp_path))
    assert state.chapter_loop.per_chapter_review_enabled is True  # spec #126: discriminator
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    cl._parse_and_persist_resonance(state, tmp_path, 2, source="serial_step")
    assert state.pending_checkpoint.type == CheckpointType.NONE  # parsing alone does not block

    cl.route_revision_after_resonance(state, tmp_path, 2)
    cp = state.pending_checkpoint
    assert cp is not None and cp.type == CheckpointType.ESCALATION, cp
    assert "resonance_pending" in (cp.context or "") or "待人机复核" in (cp.context or "")

    # spec #126: chapter completion must not overwrite the pending hard gate.
    result = cl._complete_chapter(state, 2)
    assert result is True
    cp = state.pending_checkpoint
    assert cp.type == CheckpointType.ESCALATION, cp
    assert "resonance 硬门" in (cp.context or "")
    assert state.chapter_loop.current_chapter == 3
    assert state.chapter_loop.step_index == 0

    deferred = [
        (lvl, kw) for lvl, ev, kw in recorder.seen if ev == "per_chapter_deferred_by_checkpoint"
    ]
    assert len(deferred) == 1
    assert deferred[0][0] == "warning"  # spec T1 pins log.warning，info 不算
    assert deferred[0][1]["chapter"] == 2
    assert deferred[0][1]["checkpoint"] == CheckpointType.ESCALATION.value


def test_complete_chapter_sets_per_chapter_without_pending(tmp_path: Path) -> None:
    """Characterization (spec #126): the no-pending path keeps the exact HEAD
    behaviour — PER_CHAPTER with the generic completion context.
    """
    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    assert state.pending_checkpoint.type == CheckpointType.NONE

    result = cl._complete_chapter(state, 2)
    assert result is True
    cp = state.pending_checkpoint
    assert cp.type == CheckpointType.PER_CHAPTER
    assert "Chapter 2 complete" in (cp.context or "")
    assert state.chapter_loop.current_chapter == 3
    assert state.chapter_loop.step_index == 0


def test_complete_chapter_auto_mode_keeps_pending_and_returns_false(tmp_path: Path) -> None:
    """Characterization (spec #126): the per_chapter_review_enabled=False branch
    is unchanged — returns False and does not clear an existing pending
    checkpoint (the loop top stops on it, not this function).
    """
    from shenbi.pipeline.machine import set_checkpoint

    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    # _complete_chapter reads the chapter_loop copy (:2544); --auto syncs both
    # copies at cli.py:1105-1110. Set both to mirror the production state.
    state.chapter_loop.per_chapter_review_enabled = False
    state.config.per_chapter_review_enabled = False
    set_checkpoint(state, CheckpointType.ESCALATION, chapter=2, context="pending hard gate")

    result = cl._complete_chapter(state, 2)
    assert result is False
    cp = state.pending_checkpoint
    assert cp.type == CheckpointType.ESCALATION
    assert cp.context == "pending hard gate"


def test_resonance_normal_verdict_still_completes(tmp_path: Path):
    """Regression: a normal scored verdict records the score, no pending flag,
    no escalation.
    """
    report = tmp_path / "audits" / "chapter-2-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(
        "# 共鸣评估\n\n```verdict\n**章节**: 第 2 章 | **判定**: 通过 (82/100)\n共振: 82/100\n```\n",
        encoding="utf-8",
    )

    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    cl._parse_and_persist_resonance(state, tmp_path, 2, source="serial_step")
    cs = state.chapter_loop.chapter_states["2"]
    assert cs.resonance_score == 82
    assert not cs.audit_results.get("resonance_pending")

    cl.route_revision_after_resonance(state, tmp_path, 2)
    assert state.pending_checkpoint.type == CheckpointType.NONE


def test_wave_audit_entry_marks_resonance_pending_not_passed(tmp_path: Path):
    """The parallel wave's per-audit entry recorded ``passed=True`` for the
    resonance report whose verdict was 待人机复核 (probe21 ghost ch2) — a
    pending hard gate is not a pass.
    """
    report = tmp_path / "audits" / "chapter-2-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(PENDING_REPORT, encoding="utf-8")

    entry = cl._wave_audit_entry(True, 0, ["audits/chapter-2-resonance.md"], tmp_path)
    assert entry == {"passed": False, "hard_failures": 0, "resonance_pending": True, "valid": True}


def test_wave_audit_entry_clean_resonance_report_passes(tmp_path: Path):
    report = tmp_path / "audits" / "chapter-2-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(
        "# 共鸣评估\n\n```verdict\n**章节**: 第 2 章 | **判定**: 通过 (82/100)\n共振: 82/100\n```\n",
        encoding="utf-8",
    )

    entry = cl._wave_audit_entry(True, 0, ["audits/chapter-2-resonance.md"], tmp_path)
    assert entry == {"passed": True, "hard_failures": 0, "valid": True}


def test_wave_audit_entry_hard_failure_still_fails(tmp_path: Path):
    report = tmp_path / "audits" / "chapter-2-factual.md"
    report.parent.mkdir(parents=True)
    report.write_text("| P1 | x | **BLOCKING** |\n", encoding="utf-8")

    entry = cl._wave_audit_entry(True, 1, ["audits/chapter-2-factual.md"], tmp_path)
    assert entry == {"passed": False, "hard_failures": 1, "valid": True}
