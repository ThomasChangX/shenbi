"""Reads of an audit report that cannot be read: warn, name the file, walk on.

The audit wave's close reads ``audits/chapter-N-*.md`` in several places —
the consolidation, the blocking probe, the per-skill history entries, the
boundary circle's content scan — and the integrity journal behind them. A
file cut off inside a multi-byte character (a crash during the write) used to
raise ``UnicodeDecodeError`` out of the close: the dispatches were done, the
summary was never written, the cursor stayed on the wave, and every re-entry
hit the same file. Each read now logs one warning naming the file and goes on
without it; the other reports are consolidated as usual.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import pytest
from structlog.testing import capture_logs

import shenbi.pipeline.parallel_dispatch as pd
from shenbi.pipeline import chapter_loop as cl
from shenbi.pipeline.audit_layer import (
    audit_suffix,
    chapter_output_paths,
    run_audit_layer,
)
from shenbi.pipeline.crash_recovery import reset_emergency_state
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.revision_router import collect_audit_issues
from shenbi.pipeline.state import PipelineState

PATCH_DISPATCH = "shenbi.pipeline.audit_layer.dispatch_skill"
PATCH_G4 = "shenbi.pipeline.audit_layer.run_gate_g4"
LEADER = 7
#: A chapter-pattern milestone: the skill fires every 6th chapter.
MILESTONE = 12
PATTERN = "shenbi-chapter-pattern"
SENSITIVITY = "shenbi-review-sensitivity"
CRAFT = "shenbi-review-group-craft"
#: The core circle's six fixed audits, in step order.
CORE_SKILLS = tuple(s.skill for s in cl.CHAPTER_STEPS if s.is_audit)
FIRST_AUDIT = next(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)
LAST_AUDIT = max(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)

#: A report that owes nothing: past the floor, with no verdict against it.
CLEAN_REPORT = (
    "# 审计报告\n\n## 判定\n\n通过。逐项核对如下：设定一致、人物动机成立、"
    "对白自然、节奏在带内、与章备忘相符，未发现需要修订的问题。\n"
)
#: A report carrying one hard finding, in the form every sensor reads.
BLOCKING_REPORT = (
    "# 审计报告\n\n**BLOCKING** 第 7 章设定与世界观规则冲突，需修订。\n建议下一章修订。\n"
)
#: A report whose verdict line says the audit ran without its inputs.
STARVED_REPORT = "**判定**: 待补（正文未提供）\n"
#: A report cut off inside a multi-byte character (a crash during the write).
TRUNCATED_REPORT = "审计报告\n审".encode()[:-1]
#: A report in the audits dir that no skill declares: the wave's close still
#: scans it, and nothing re-dispatches over it.
NOTES = f"audits/chapter-{LEADER}-notes.md"
SUMMARY = f"audits/chapter-{LEADER}-review-summary.md"
SENSITIVITY_REPORT = f"audits/chapter-{LEADER}-{audit_suffix(SENSITIVITY)}.md"
PATTERN_REPORT = "outline/chapter_patterns.md"
PATTERN_INPUT = '[{"num": 12, "pattern": "决战"}]'
#: The chapter's integrity journal, whole: a FAIL finding over the sensitivity
#: report on the first line, a torn tail on the second. A crash can leave the
#: tail as text that is not JSON (the reader skips it, as before) or as text
#: that is not UTF-8 at all (the reader could not get past it).
JOURNAL = f"audits/.integrity-findings-{LEADER}.jsonl"
STARVE_FINDING = f"G4.av.starve_verdict:{Path(SENSITIVITY_REPORT).name} — L1:判定行饿死形态「待补」"
JOURNAL_HEAD = (
    json.dumps({"file": SENSITIVITY_REPORT, "finding": STARVE_FINDING}, ensure_ascii=False) + "\n"
)
TORN_TAIL = '{"file": "' + SENSITIVITY_REPORT + '", "finding": "G4.av.vocab: not json'
TRUNCATED_JOURNAL = (JOURNAL_HEAD + TORN_TAIL + "决").encode()[:-1]
READABLE_JOURNAL = (JOURNAL_HEAD + TORN_TAIL).encode()

_PASS: dict[str, str] = {"status": "PASS"}


@pytest.fixture(autouse=True)
def _reset_crash_state() -> None:
    """A shutdown flag leaked from another file returns before the wave runs."""
    reset_emergency_state()


def _land(project: Path, chapter: int, skill: str, report: bytes = CLEAN_REPORT.encode()) -> None:
    """Write the products *skill* owes for *chapter* on its own."""
    for rel in chapter_output_paths(chapter, skill):
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(report)


def _land_core_circle(project: Path, chapter: int) -> None:
    for skill in CORE_SKILLS:
        _land(project, chapter, skill)


def _land_pattern_products(project: Path, chapter: int, *, report: bytes) -> None:
    """Write what one chapter-pattern dispatch owes for *chapter*."""
    products = {
        PATTERN_REPORT: report,
        f"context/chapter-pattern-input-{chapter}.json": PATTERN_INPUT.encode(),
    }
    for rel, content in products.items():
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def _drop(project: Path, rel: str, body: bytes) -> None:
    """Put a file at *rel* under *project*, parents included."""
    path = project / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def _write_journal(project: Path, body: bytes) -> None:
    _drop(project, JOURNAL, body)


def _named(logs: Sequence[Mapping[str, object]], event: str) -> list[str]:
    """The ``path`` of every captured *event*, in order."""
    return [str(e["path"]) for e in logs if e["event"] == event]


class _FakeDispatch:
    """Stands in for ``dispatch_skill`` under one name.

    Accepts the keyword form the concurrent wave and the serial dispatcher
    call it in and the positional form the boundary circle calls it in.
    Records every call and leaves *leaving* as what a dispatch of this bundle
    writes: each chapter's own report, a follower's only when the bundle has
    one.
    """

    def __init__(
        self, *, chapters: tuple[int, ...], leaving: bytes = CLEAN_REPORT.encode()
    ) -> None:
        self.chapters = chapters
        self.leaving = leaving
        self.skills: list[str] = []

    def __call__(self, *args: object, **kwargs: object) -> DispatchResult:
        skill = str(args[0] if args else kwargs["skill"])
        project_dir = Path(str(args[1] if len(args) > 1 else kwargs["project_dir"]))
        self.skills.append(skill)
        if skill == PATTERN:
            _land_pattern_products(project_dir, self.chapters[0], report=self.leaving)
        else:
            for n in self.chapters:
                _land(project_dir, n, skill, self.leaving)
        return DispatchResult(True, 0, "", "")


@dataclass
class _Wave:
    """What one audit-wave entry handed to the world outside the chapter loop."""

    state: PipelineState
    wave: _FakeDispatch
    boundary: _FakeDispatch


def _no_gap(*_args: object, **_kwargs: object) -> list[str]:
    return []


def _enter_wave(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    chapter: int,
    leaving: bytes = CLEAN_REPORT.encode(),
    missing_reads: Callable[..., list[str]] | None = _no_gap,
) -> _Wave:
    """Enter the audit wave through the public entry with every boundary that
    leaves the process stubbed.

    The concurrent wave, the serial dispatcher and the retry wrapper run for
    real; the two dispatch names (the wave's and the boundary circle's) are
    replaced by recorders, and so are the two G4 names. The read pre-check
    reports what *missing_reads* returns for each skill it interrogates.
    """
    state = PipelineState.default(str(project))
    state.chapter_loop.current_chapter = chapter
    state.chapter_loop.step_index = FIRST_AUDIT
    wave = _FakeDispatch(chapters=tuple(cl.bundle_chapters(project, chapter)), leaving=leaving)
    boundary = _FakeDispatch(chapters=(chapter,), leaving=leaving)

    def _gate(*args: object, **kwargs: object) -> dict[str, str]:
        return _PASS

    monkeypatch.setattr(pd, "dispatch_skill", wave)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.dispatch_skill", boundary)
    monkeypatch.setattr("shenbi.pipeline.parallel_dispatch.time.sleep", lambda _s: None)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.run_gate_g4", _gate)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", missing_reads)
    monkeypatch.setattr(cl, "_g3_parallel_wave", lambda *a, **kw: [])
    monkeypatch.setattr(cl, "run_gate_g4", lambda *a, **kw: _PASS)
    monkeypatch.setattr(cl, "dispatch_escalation", lambda *a, **kw: None)
    monkeypatch.setattr(
        "shenbi.pipeline.revision_router.dispatch_escalation", lambda *a, **kw: None
    )
    cl.run_chapter_step(state, project)
    return _Wave(state=state, wave=wave, boundary=boundary)


# ---------------------------------------------------------------------------
# The consolidation: the other reports are summarized, the unreadable one named
# ---------------------------------------------------------------------------


def test_consolidation_walks_over_a_report_that_cannot_be_read(tmp_path: Path) -> None:
    """A clean sensitivity report with one hard finding sits beside a notes
    file cut off inside a character. The finding is summarized under its skill,
    the unreadable file is named once in the log, and nothing raises.
    """
    _land(tmp_path, LEADER, SENSITIVITY, BLOCKING_REPORT.encode())
    _drop(tmp_path, NOTES, TRUNCATED_REPORT)

    with capture_logs() as logs:
        summary = pd.consolidate_review_results(
            [], LEADER, skills=list(CORE_SKILLS), project_dir=tmp_path
        )

    assert f"- {SENSITIVITY} (chapter-{LEADER}-sensitivity.md):" in summary
    assert "**BLOCKING Issues" in summary
    assert _named(logs, "audit_report_unreadable") == [str(tmp_path / NOTES)]


def test_a_summary_over_an_unreadable_report_is_no_clean_bill(tmp_path: Path) -> None:
    """The unreadable file is the only report: its content is unknown, so the
    summary neither declares the reviews clean nor stays silent about it — the
    file is named as the one that could not be scanned.
    """
    _drop(tmp_path, NOTES, TRUNCATED_REPORT)

    with capture_logs() as logs:
        summary = pd.consolidate_review_results([], LEADER, project_dir=tmp_path)

    assert "No BLOCKING or CRITICAL issues found" not in summary
    naming = [line for line in summary.splitlines() if Path(NOTES).name in line]
    assert len(naming) == 1
    assert "unreadable" in naming[0]
    assert _named(logs, "audit_report_unreadable") == [str(tmp_path / NOTES)]


# ---------------------------------------------------------------------------
# The wave's close through the public entry
# ---------------------------------------------------------------------------


def test_the_wave_close_walks_over_a_report_that_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A singleton wave at chapter 7 with all six audits' reports on disk and
    valid, and an undeclared notes file cut off inside a character beside
    them. Nothing is dispatched, nothing raises, the summary is written, and
    the cursor leaves the wave.
    """
    _land_core_circle(tmp_path, LEADER)
    (tmp_path / NOTES).write_bytes(TRUNCATED_REPORT)

    with capture_logs() as logs:
        wave = _enter_wave(tmp_path, monkeypatch, chapter=LEADER)

    assert wave.wave.skills == []
    assert wave.state.chapter_loop.step_index > LAST_AUDIT
    assert f"Chapter {LEADER} — Consolidated Review Results" in (tmp_path / SUMMARY).read_text(
        encoding="utf-8"
    )
    assert set(_named(logs, "audit_report_unreadable")) == {str(tmp_path / NOTES)}


def test_the_wave_close_walks_over_a_report_its_dispatch_left_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """group-craft owes its report (missing before the entry), and the
    dispatch leaves it cut off inside a character. The close counts no hard
    finding over it, writes the summary, and the cursor leaves the wave.
    """
    _land_core_circle(tmp_path, LEADER)
    for rel in chapter_output_paths(LEADER, CRAFT):
        (tmp_path / rel).unlink()

    with capture_logs() as logs:
        wave = _enter_wave(tmp_path, monkeypatch, chapter=LEADER, leaving=TRUNCATED_REPORT)

    assert wave.wave.skills == [CRAFT]
    assert wave.state.chapter_loop.step_index > LAST_AUDIT
    craft = cl._get_chapter_state(wave.state, LEADER).audit_results[cl._audit_short_name(CRAFT)]
    assert craft["hard_failures"] == 0
    assert (tmp_path / SUMMARY).is_file()
    assert set(_named(logs, "audit_report_unreadable")) == {
        str(tmp_path / rel) for rel in chapter_output_paths(LEADER, CRAFT)
    }


# ---------------------------------------------------------------------------
# The blocking probe: the unreadable report is no BLOCKING
# ---------------------------------------------------------------------------


def test_the_blocking_probe_walks_over_a_report_that_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The probe is the only reader here: the consolidation is stood out and
    the close stops before the routing. The unreadable report counts as no
    BLOCKING, and is named once.
    """
    _land_core_circle(tmp_path, LEADER)
    (tmp_path / NOTES).write_bytes(TRUNCATED_REPORT)
    monkeypatch.setattr(pd, "consolidate_review_results", lambda *a, **kw: "# consolidated\n")
    monkeypatch.setattr(cl, "route_revision_after_resonance", lambda *a, **kw: None)
    monkeypatch.setattr(cl, "_record_drift_warnings", lambda *a, **kw: False)
    state = PipelineState.default(str(tmp_path))

    with capture_logs() as logs:
        cl._wave_close_for_n(state, tmp_path, LEADER, [], list(CORE_SKILLS), [])

    cs = cl._get_chapter_state(state, LEADER)
    assert cs.audit_results["blocking_found"] is False
    assert _named(logs, "audit_report_unreadable") == [str(tmp_path / NOTES)]


# ---------------------------------------------------------------------------
# The revision router's issue collection: the third reader of the same glob
# ---------------------------------------------------------------------------


def test_issue_collection_walks_over_a_report_that_cannot_be_read(tmp_path: Path) -> None:
    """The routing's own collection reads the chapter's reports in the wave's
    close. The sensitivity finding is collected, the unreadable notes file is
    named once, and nothing raises.
    """
    _land(tmp_path, LEADER, SENSITIVITY, BLOCKING_REPORT.encode())
    _drop(tmp_path, NOTES, TRUNCATED_REPORT)

    with capture_logs() as logs:
        issues, blocking = collect_audit_issues(tmp_path, LEADER)

    assert blocking is True
    assert issues == [
        {"severity": "BLOCKING", "category": "unmet_goal", "file": SENSITIVITY_REPORT}
    ]
    assert _named(logs, "audit_report_unreadable") == [str(tmp_path / NOTES)]


# ---------------------------------------------------------------------------
# The boundary circle's content scan
# ---------------------------------------------------------------------------


def test_the_content_scan_walks_over_a_report_that_cannot_be_read(tmp_path: Path) -> None:
    """Chapter 12 owes chapter-pattern a report that is cut off inside a
    character; the dispatch leaves it in place and the gate stands in as
    passing. The scan names the report once and records no content issue;
    the report stays among the layer's reports, as one the gate accepted.
    """
    _land_pattern_products(tmp_path, MILESTONE, report=TRUNCATED_REPORT)
    with (
        patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched,
        patch(PATCH_G4, return_value=_PASS),
        capture_logs() as logs,
    ):
        result = run_audit_layer(tmp_path, MILESTONE, {})

    assert dispatched.call_count == 1
    assert result.blocking_found is False
    assert result.critical_found is False
    assert [i for i in result.issues if i["source"] == "content"] == []
    assert result.audit_reports == [PATTERN_REPORT]
    assert _named(logs, "audit_report_unreadable") == [str(tmp_path / PATTERN_REPORT)]


def test_the_real_gate_fails_a_report_that_cannot_be_read_before_the_content_scan(
    tmp_path: Path,
) -> None:
    """With the real gate in place the unreadable report never reaches the
    scan: the gate fails it, the layer records that BLOCKING issue from the
    gate, and no read of the report is attempted after it.
    """
    _land_pattern_products(tmp_path, MILESTONE, report=TRUNCATED_REPORT)
    with (
        patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched,
        capture_logs() as logs,
    ):
        result = run_audit_layer(tmp_path, MILESTONE, {})

    assert dispatched.call_count == 1
    assert result.blocking_found is True
    assert [(i["source"], i["severity"]) for i in result.issues] == [("g4", "BLOCKING")]
    assert _named(logs, "audit_report_unreadable") == []


# ---------------------------------------------------------------------------
# The integrity journal: one that cannot be read holds nothing
# ---------------------------------------------------------------------------


def test_a_journal_that_cannot_be_read_holds_nothing(tmp_path: Path) -> None:
    """The chapter's journal is cut off inside a character on its second
    line. Every report looked up against it comes back without a hit — the
    starved sensitivity report included — and the journal is named once, not
    once per report.
    """
    _land_core_circle(tmp_path, LEADER)
    _land(tmp_path, LEADER, SENSITIVITY, STARVED_REPORT.encode())
    _write_journal(tmp_path, TRUNCATED_JOURNAL)
    report_paths = [
        rel for skill in (SENSITIVITY, CRAFT) for rel in chapter_output_paths(LEADER, skill)
    ]

    with capture_logs() as logs:
        hits = cl._fail_findings_for_reports(report_paths, tmp_path)

    assert hits == []
    assert _named(logs, "integrity_journal_unreadable") == [str(tmp_path / JOURNAL)]


def test_a_journal_with_a_torn_tail_is_read_to_its_last_whole_line(tmp_path: Path) -> None:
    """The same journal with a tail that decodes but is not JSON: read as
    before. The whole line still holds, the tail is skipped, and nothing is
    named unreadable.
    """
    _land_core_circle(tmp_path, LEADER)
    _land(tmp_path, LEADER, SENSITIVITY, STARVED_REPORT.encode())
    _write_journal(tmp_path, READABLE_JOURNAL)

    with capture_logs() as logs:
        hits = cl._fail_findings_for_reports([SENSITIVITY_REPORT], tmp_path)

    assert hits == [SENSITIVITY_REPORT]
    assert _named(logs, "integrity_journal_unreadable") == []


def test_the_judgement_walks_over_a_journal_that_cannot_be_read(tmp_path: Path) -> None:
    """The completion judge asks the journal about a report that owes
    nothing: the journal cannot be read, the report stands as complete, and
    the judge does not raise.
    """
    _land(tmp_path, LEADER, SENSITIVITY)
    _write_journal(tmp_path, TRUNCATED_JOURNAL)

    with capture_logs() as logs:
        complete = cl.audit_products_complete(tmp_path, chapter_output_paths(LEADER, SENSITIVITY))

    assert complete is True
    assert _named(logs, "integrity_journal_unreadable") == [str(tmp_path / JOURNAL)]


def test_the_wave_close_walks_over_a_journal_that_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The chapter's journal cannot be read; all six audits' reports are on
    disk and valid. The pre-check, the completion filter and the close all
    ask the journal: none raises, nothing is dispatched, and the cursor leaves
    the wave.
    """
    _land_core_circle(tmp_path, LEADER)
    _write_journal(tmp_path, TRUNCATED_JOURNAL)

    with capture_logs() as logs:
        wave = _enter_wave(tmp_path, monkeypatch, chapter=LEADER)

    assert wave.wave.skills == []
    assert wave.state.chapter_loop.step_index > LAST_AUDIT
    assert str(tmp_path / JOURNAL) in _named(logs, "integrity_journal_unreadable")
    assert _named(logs, "audit_report_unreadable") == []


def test_a_finding_over_a_report_that_cannot_be_read_is_kept(tmp_path: Path) -> None:
    """The journal reads fine and holds a FAIL finding for a report that is
    itself cut off inside a character. Whether the finding still reproduces
    cannot be told: the finding is kept, and the report is named once.
    """
    _drop(tmp_path, SENSITIVITY_REPORT, TRUNCATED_REPORT)
    _write_journal(
        tmp_path,
        (
            json.dumps({"file": SENSITIVITY_REPORT, "finding": "G4.pi.model_leakage: x"}) + "\n"
        ).encode(),
    )

    with capture_logs() as logs:
        hits = cl._fail_findings_for_reports([SENSITIVITY_REPORT], tmp_path)

    assert hits == [SENSITIVITY_REPORT]
    assert _named(logs, "audit_report_unreadable") == [str(tmp_path / SENSITIVITY_REPORT)]
