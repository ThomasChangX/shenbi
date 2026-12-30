"""Audit-wave re-entry: the close, the boundary circle and the read pre-check
agree with the wave's completion filter.

A re-entered wave dispatches only what its bundle still owes
(``test_audit_wave_completion``). Three things around that dispatch list have
to agree with it: the close labels a dispatched result's stdout lines with
the skill that produced them, the boundary circle leaves a skill alone while
the products it owes are on disk and valid, and the read pre-check
interrogates only the skills the wave will dispatch.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

import shenbi.pipeline.parallel_dispatch as pd
from shenbi.pipeline import chapter_loop as cl
from shenbi.pipeline.audit_layer import chapter_output_paths
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.state import ChapterState, CheckpointType, PipelineState

LEADER = 7
FOLLOWER = LEADER + 1
#: A chapter-pattern milestone: the skill fires every 6th chapter.
MILESTONE = 12
PATTERN = "shenbi-chapter-pattern"
CHARACTER = "shenbi-review-group-character"
SENSITIVITY = "shenbi-review-sensitivity"
#: The core circle's six fixed audits, in step order.
CORE_SKILLS = tuple(s.skill for s in cl.CHAPTER_STEPS if s.is_audit)
FIRST_AUDIT = next(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)
LAST_AUDIT = max(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)

#: A clean report: past the generic gate's floor, with no verdict against it.
CLEAN_REPORT = (
    "## 判定: 通过\n\n逐项核对如下：设定一致、人物动机成立、对白自然、"
    "节奏在带内、与章备忘相符，未发现需要修订的问题。\n"
)
#: Past the floor too: held by its starved verdict line alone.
STARVED_REPORT = (
    "**判定**: 待补（正文未提供）\n\n正文未注入，本项无从评估；"
    "请核对输入产物后重派，不要据本报告下结论。\n"
)
#: Past the floor too: a chapter-pattern report that owes nothing.
PATTERN_REPORT = (
    "## 判定: 通过\n\n既有报告，未被重写。这一段只是为了让它长过通用门对报告的下限，"
    "内容本身没有别的意思。\n"
)
PATTERN_INPUT = '[{"num": 12, "pattern": "决战"}]'

_PASS: dict[str, str] = {"status": "PASS"}


def _project(tmp_path: Path, *, two_chapter_bundle: bool = False) -> Path:
    """An empty project. Without a volume map every chapter is a singleton
    wave; with one spanning both bundle chapters, the leader and its follower
    share a wave.
    """
    if two_chapter_bundle:
        (tmp_path / "outline").mkdir()
        (tmp_path / "outline" / "volume_map.md").write_text(
            "## 第一卷：甲（第 1-36 章）\n", encoding="utf-8"
        )
    return tmp_path


def _land(project: Path, chapter: int, skill: str, text: str = CLEAN_REPORT) -> None:
    """Write the products *skill* owes for *chapter* on its own."""
    for rel in chapter_output_paths(chapter, skill):
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _land_core_circle(project: Path, *chapters: int) -> None:
    for chapter in chapters:
        for skill in CORE_SKILLS:
            _land(project, chapter, skill)


def _land_pattern_products(project: Path, chapter: int, *, report: str = PATTERN_REPORT) -> None:
    """Write what one chapter-pattern dispatch owes for *chapter*."""
    products = {
        "outline/chapter_patterns.md": report,
        f"context/chapter-pattern-input-{chapter}.json": PATTERN_INPUT,
    }
    for rel, text in products.items():
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _owe_pattern_product(project: Path, gap: str) -> None:
    """Leave chapter-pattern owing a dispatch for :data:`MILESTONE`: one of its
    two products missing, or its report on disk but starved.
    """
    report = STARVED_REPORT if gap == "starved-report" else PATTERN_REPORT
    _land_pattern_products(project, MILESTONE, report=report)
    missing = {
        "missing-report": "outline/chapter_patterns.md",
        "missing-input": f"context/chapter-pattern-input-{MILESTONE}.json",
    }
    if gap in missing:
        (project / missing[gap]).unlink()


class _FakeDispatch:
    """Stands in for ``dispatch_skill`` under one name.

    Accepts the keyword form the concurrent wave and the serial dispatcher
    call it in and the positional form the boundary circle calls it in.
    Records every call and lands what a real dispatch of this bundle writes: a
    bundle skill writes its follower reports only when the bundle has one.
    *stdout* is what a skill's result carries.
    """

    def __init__(self, *, chapters: tuple[int, ...], stdout: dict[str, str] | None = None) -> None:
        self.chapters = chapters
        self.stdout = stdout or {}
        self.skills: list[str] = []

    def __call__(self, *args: object, **kwargs: object) -> DispatchResult:
        skill = str(args[0] if args else kwargs["skill"])
        project_dir = Path(str(args[1] if len(args) > 1 else kwargs["project_dir"]))
        self.skills.append(skill)
        if skill == PATTERN:
            _land_pattern_products(project_dir, self.chapters[0])
        else:
            for n in self.chapters:
                _land(project_dir, n, skill)
        return DispatchResult(True, 0, self.stdout.get(skill, ""), "")


@dataclass
class _Wave:
    """What one audit-wave entry handed to the world outside the chapter loop."""

    state: PipelineState
    wave: _FakeDispatch
    boundary: _FakeDispatch
    #: Every boundary-circle G4 call: positional arguments, then keyword arguments.
    boundary_gates: list[tuple[tuple[object, ...], dict[str, object]]]


def _no_gap(*_args: object, **_kwargs: object) -> list[str]:
    return []


def _enter_wave(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    chapter: int = LEADER,
    state: PipelineState | None = None,
    stdout: dict[str, str] | None = None,
    missing_reads: Callable[..., list[str]] | None = _no_gap,
) -> _Wave:
    """Enter the audit wave through the public entry with every boundary that
    leaves the process stubbed.

    The concurrent wave, the serial dispatcher and the retry wrapper run for
    real; the two dispatch names (the wave's and the boundary circle's) are
    replaced by recorders, and so are the two G4 names. The read pre-check
    reports what *missing_reads* returns for each skill it interrogates;
    ``None`` leaves the real ``missing_audit_reads`` in place.
    """
    if state is None:
        state = PipelineState.default(str(project))
        state.chapter_loop.current_chapter = chapter
        state.chapter_loop.step_index = FIRST_AUDIT
    wave = _FakeDispatch(chapters=tuple(cl.bundle_chapters(project, chapter)), stdout=stdout)
    boundary = _FakeDispatch(chapters=(chapter,), stdout=stdout)
    gates: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def _gate(*args: object, **kwargs: object) -> dict[str, str]:
        gates.append((args, kwargs))
        return _PASS

    monkeypatch.setattr(pd, "dispatch_skill", wave)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.dispatch_skill", boundary)
    monkeypatch.setattr("shenbi.pipeline.parallel_dispatch.time.sleep", lambda _s: None)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.run_gate_g4", _gate)
    if missing_reads is not None:
        monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", missing_reads)
    monkeypatch.setattr(cl, "_g3_parallel_wave", lambda *a, **kw: [])
    monkeypatch.setattr(cl, "run_gate_g4", lambda *a, **kw: _PASS)
    monkeypatch.setattr(cl, "dispatch_escalation", lambda *a, **kw: None)
    monkeypatch.setattr(
        "shenbi.pipeline.revision_router.dispatch_escalation", lambda *a, **kw: None
    )
    cl.run_chapter_step(state, project)
    return _Wave(state=state, wave=wave, boundary=boundary, boundary_gates=gates)


def _reenter(project: Path, monkeypatch: pytest.MonkeyPatch, previous: _Wave) -> _Wave:
    """Enter the wave again on the same chapter, on the state *previous* left."""
    previous.state.chapter_loop.step_index = FIRST_AUDIT
    chapter = previous.state.chapter_loop.current_chapter
    return _enter_wave(project, monkeypatch, chapter=chapter, state=previous.state)


def _escalation(wave: _Wave) -> str | None:
    """The context of the ESCALATION checkpoint the entry raised, else None."""
    cp = wave.state.pending_checkpoint
    return (cp.context or "") if cp.type is CheckpointType.ESCALATION else None


# ---------------------------------------------------------------------------
# Wave close: stdout lines are labelled with the skill that produced them
# ---------------------------------------------------------------------------


def test_close_labels_a_redispatched_result_with_its_own_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only group-character owes a product, so it is the only audit dispatched.
    A BLOCKING line in its stdout is recorded under its name, not under the
    first skill of the wave.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    (project / "audits" / f"chapter-{LEADER}-pov.md").unlink()
    finding = "BLOCKING pov 视角在第 3 段漂移"
    wave = _enter_wave(project, monkeypatch, stdout={CHARACTER: f"{finding}\n"})

    assert wave.wave.skills == [CHARACTER]
    summary = (project / "audits" / f"chapter-{LEADER}-review-summary.md").read_text(
        encoding="utf-8"
    )
    assert [line for line in summary.splitlines() if finding in line] == [
        f"- {CHARACTER}: {finding}"
    ]


def test_close_keeps_an_undispatched_skills_report_under_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sensitivity owes nothing and is not dispatched. The BLOCKING in its
    on-disk report stays recorded under the skill name, as it was before the
    wave filtered its dispatches.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    _land(
        project,
        LEADER,
        SENSITIVITY,
        "## 敏感题材评审\n\n**BLOCKING** 敏感题材未按配置降级，第 3 段的冲突超出了配置的尺度。\n",
    )
    (project / "audits" / f"chapter-{LEADER}-pov.md").unlink()  # only group-character owes
    wave = _enter_wave(project, monkeypatch)

    assert wave.wave.skills == [CHARACTER]
    summary = (project / "audits" / f"chapter-{LEADER}-review-summary.md").read_text(
        encoding="utf-8"
    )
    assert f"- {SENSITIVITY} (chapter-{LEADER}-sensitivity.md): " in summary


def test_close_keeps_an_undispatched_groups_report_under_its_file_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A grouped skill's report file carries no short name (``chapter-7-texture.md``),
    so the summary records it under the file name. Re-entry does not change
    that.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    _land(
        project,
        LEADER,
        "shenbi-review-group-craft",
        "## 文本质地评审\n\n**BLOCKING** 问答体连用三段，第 2 场整场都是一问一答，节奏发闷。\n",
    )
    (project / "audits" / f"chapter-{LEADER}-pov.md").unlink()  # only group-character owes
    wave = _enter_wave(project, monkeypatch)

    assert wave.wave.skills == [CHARACTER]
    summary = (project / "audits" / f"chapter-{LEADER}-review-summary.md").read_text(
        encoding="utf-8"
    )
    assert f"- chapter-{LEADER}-texture.md (chapter-{LEADER}-texture.md): " in summary


# ---------------------------------------------------------------------------
# Boundary circle: a skill that owes nothing is not dispatched again
# ---------------------------------------------------------------------------


def test_boundary_circle_leaves_complete_products_alone_across_reentries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Chapter 12 owes chapter-pattern nothing: both its products are on disk
    and valid. Two wave entries dispatch it zero times and leave the report
    as it was; its G4 still runs on every entry.
    """
    project = _project(tmp_path)
    _land_core_circle(project, MILESTONE)
    _land_pattern_products(project, MILESTONE)
    report = project / "outline" / "chapter_patterns.md"

    first = _enter_wave(project, monkeypatch, chapter=MILESTONE)
    second = _reenter(project, monkeypatch, first)

    assert first.boundary.skills == []
    assert second.boundary.skills == []
    assert report.read_text(encoding="utf-8") == PATTERN_REPORT
    owed = chapter_output_paths(MILESTONE, PATTERN)
    for wave in (first, second):
        assert wave.boundary_gates == [
            ((PATTERN, owed, project), {"chapter": MILESTONE, "phase": "chapter_loop"})
        ]


@pytest.mark.parametrize("gap", ["missing-report", "missing-input", "starved-report"])
def test_boundary_circle_dispatches_once_per_entry_while_a_product_is_owed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gap: str
) -> None:
    """A missing product, or a report on disk whose verdict is starved, keeps
    the skill owed: every wave entry dispatches it once.
    """
    project = _project(tmp_path)
    _land_core_circle(project, MILESTONE)
    state: PipelineState | None = None
    dispatched: list[list[str]] = []
    for _ in range(2):
        # Each dispatch here leaves the skill owing the same product again.
        _owe_pattern_product(project, gap)
        wave = _enter_wave(project, monkeypatch, chapter=MILESTONE, state=state)
        state = wave.state
        state.chapter_loop.step_index = FIRST_AUDIT  # re-enter on the same chapter
        dispatched.append(wave.boundary.skills)

    assert dispatched == [[PATTERN], [PATTERN]]


# ---------------------------------------------------------------------------
# Read pre-check: only the skills the wave will dispatch are interrogated
# ---------------------------------------------------------------------------


def test_precheck_passes_while_the_chapter_products_are_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A singleton chapter whose six audits owe nothing. The project has no
    chapter draft, a required read of all six, but none of them is dispatched:
    no ESCALATION, and the cursor walks past the last audit step.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    wave = _enter_wave(project, monkeypatch, missing_reads=None)

    assert _escalation(wave) is None, _escalation(wave)
    assert wave.wave.skills == []
    assert wave.state.chapter_loop.step_index > LAST_AUDIT


@pytest.mark.parametrize("damage", ["missing", "starved"])
@pytest.mark.parametrize("skill", CORE_SKILLS)
def test_precheck_escalates_while_any_audit_owes_a_product(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skill: str, damage: str
) -> None:
    """One product missing or starved sends its audit back to dispatch, and
    its missing reads hold the wave as before.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    owed = project / chapter_output_paths(LEADER, skill)[0]
    if damage == "missing":
        owed.unlink()
    else:
        owed.write_text(STARVED_REPORT, encoding="utf-8")
    wave = _enter_wave(project, monkeypatch, missing_reads=None)

    context = _escalation(wave)
    assert context is not None
    assert skill in context
    assert f"chapters/chapter-{LEADER}.md" in context
    assert wave.state.chapter_loop.step_index == FIRST_AUDIT
    assert wave.wave.skills == []


def test_precheck_passes_while_both_bundle_chapters_are_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A two-chapter wave owes both chapters' products; with both complete no
    audit is dispatched and no read is required.
    """
    project = _project(tmp_path, two_chapter_bundle=True)
    _land_core_circle(project, LEADER, FOLLOWER)
    wave = _enter_wave(project, monkeypatch, missing_reads=None)

    assert _escalation(wave) is None, _escalation(wave)
    assert wave.wave.skills == []
    assert wave.state.chapter_loop.step_index > LAST_AUDIT


def test_precheck_escalates_on_a_follower_product_the_bundle_owes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The follower's missing report sends its audit back to dispatch, and its
    missing reads hold the wave.
    """
    project = _project(tmp_path, two_chapter_bundle=True)
    _land_core_circle(project, LEADER, FOLLOWER)
    (project / "audits" / f"chapter-{FOLLOWER}-pov.md").unlink()
    wave = _enter_wave(project, monkeypatch, missing_reads=None)

    context = _escalation(wave)
    assert context is not None
    assert CHARACTER in context
    assert wave.state.chapter_loop.step_index == FIRST_AUDIT
    assert wave.wave.skills == []


def test_precheck_leaves_a_cascade_skipped_skill_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A genre audit the N-streak cascade skips this chapter is not dispatched,
    so the pre-check does not interrogate it; the genre audit without a streak
    is interrogated.
    """
    project = _project(tmp_path)
    (project / "genre-config.json").write_text(
        '{"audit_dimensions": {"era": true, "fanfic": true}}', encoding="utf-8"
    )
    state = PipelineState.default(str(project))
    state.chapter_loop.current_chapter = LEADER
    state.chapter_loop.step_index = FIRST_AUDIT
    for chapter in (4, 5, 6):  # three passed chapters behind era: the streak
        streak = ChapterState()
        streak.audit_results["era"] = {"passed": True, "hard_failures": 0}
        state.chapter_loop.chapter_states[str(chapter)] = streak
    interrogated: list[str] = []

    def _record(project_dir: Path, skill: str, chapter: int, **_kw: object) -> list[str]:
        interrogated.append(skill)
        return []

    wave = _enter_wave(project, monkeypatch, state=state, missing_reads=_record)

    assert wave.state.chapter_loop.chapter_states[str(LEADER)].audit_results["cascade_skipped"] == [
        "shenbi-review-era"
    ]
    assert "shenbi-review-era" not in interrogated
    assert "shenbi-review-fanfic" in interrogated
