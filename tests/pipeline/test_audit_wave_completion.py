"""Audit-wave completion: a re-entered wave dispatches only what its bundle still owes.

The completion filter judges a task by the products the wave owes, not by the
contract's full write set: a singleton wave never lands the follower-chapter
(``{N+1}``) reports, so those paths are not owed there. The serial
(WRITE_SHARED) members go through the same filter as the concurrent wave.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import shenbi.pipeline.parallel_dispatch as pd
from shenbi.pipeline import chapter_loop as cl
from shenbi.pipeline.audit_layer import audit_report_paths, audit_suffix, chapter_output_paths
from shenbi.pipeline.crash_recovery import reset_emergency_state
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.parallel_dispatch import ReviewTask
from shenbi.pipeline.state import PipelineState

LEADER = 7
FOLLOWER = LEADER + 1
RESONANCE = "shenbi-review-resonance"
CHARACTER = "shenbi-review-group-character"
#: The core circle's six fixed audits, in step order.
CORE_SKILLS = tuple(s.skill for s in cl.CHAPTER_STEPS if s.is_audit)
#: Concurrent-wave members: the core circle minus its WRITE_SHARED skill.
WAVE_SKILLS = tuple(s for s in CORE_SKILLS if s != RESONANCE)
FIRST_AUDIT = next(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)
#: Where the cursor lands after a wave ran its close: right past the last audit.
PAST_AUDITS = next(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.skill == CORE_SKILLS[-1]) + 1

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


@pytest.fixture(autouse=True)
def _reset_crash_state() -> None:
    """A shutdown flag leaked from another file returns before the wave runs."""
    reset_emergency_state()


def _project(tmp_path: Path, *, two_chapter_bundle: bool) -> Path:
    """An empty project whose wave is entered at chapter 7.

    With *two_chapter_bundle* the volume map makes chapters 7 and 8 one
    bundle; without it (no volume map) every chapter is a singleton wave.
    """
    if two_chapter_bundle:
        (tmp_path / "outline").mkdir(exist_ok=True)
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


class _FakeDispatch:
    """Stands in for ``dispatch_skill``: records the skill and lands what a real
    dispatch of this bundle writes — a bundle skill writes its follower reports
    only when the bundle has one.
    """

    def __init__(self, *, two_chapter_bundle: bool) -> None:
        self.chapters = (LEADER, FOLLOWER) if two_chapter_bundle else (LEADER,)
        self.skills: list[str] = []

    def __call__(self, *, skill: str, project_dir: Path, **_rest: object) -> DispatchResult:
        self.skills.append(skill)
        for n in self.chapters:
            _land(project_dir, n, skill)
        return DispatchResult(True, 0, "", "")


def _drive_wave(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, two_chapter_bundle: bool
) -> tuple[_FakeDispatch, PipelineState]:
    """Enter the audit wave through the public entry with every boundary that
    leaves the process stubbed. The concurrent wave, the serial dispatcher and
    the retry wrapper all run for real; only ``dispatch_skill`` is replaced.
    """
    project = _project(tmp_path, two_chapter_bundle=two_chapter_bundle)
    state = PipelineState.default(str(project))
    state.chapter_loop.current_chapter = LEADER
    state.chapter_loop.step_index = FIRST_AUDIT
    fake = _FakeDispatch(two_chapter_bundle=two_chapter_bundle)
    monkeypatch.setattr(pd, "dispatch_skill", fake)
    monkeypatch.setattr("shenbi.pipeline.parallel_dispatch.time.sleep", lambda _seconds: None)
    # Guards with their own coverage, orthogonal to completion: read-readiness,
    # scoring independence, the report gate, escalation dispatch.
    monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", lambda *a, **kw: [])
    monkeypatch.setattr(cl, "_g3_parallel_wave", lambda *a, **kw: [])
    monkeypatch.setattr(cl, "run_gate_g4", lambda *a, **kw: {"status": "PASS"})
    monkeypatch.setattr(cl, "dispatch_escalation", lambda *a, **kw: None)
    monkeypatch.setattr(
        "shenbi.pipeline.revision_router.dispatch_escalation", lambda *a, **kw: None
    )
    cl.run_chapter_step(state, project)
    return fake, state


def _resonance_task(project: Path) -> ReviewTask:
    """The serial member's task, built the way the audit wave builds it."""
    return ReviewTask(
        skill=RESONANCE,
        project_dir=project,
        prompt="Execute review",
        output_path=f"audits/chapter-{LEADER}-resonance.md",
        output_paths=audit_report_paths(LEADER, RESONANCE),
    )


def _serial_reviews(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, two_chapter_bundle: bool
) -> tuple[list[DispatchResult], list[str]]:
    """Dispatch the serial member for real; returns its results and the skills dispatched."""
    project = _project(tmp_path, two_chapter_bundle=two_chapter_bundle)
    fake = _FakeDispatch(two_chapter_bundle=two_chapter_bundle)
    monkeypatch.setattr(pd, "dispatch_skill", fake)
    results = cl.dispatch_serial_reviews([_resonance_task(project)], project)
    return results, fake.skills


class TestSingletonReentry:
    def test_dispatches_nothing_while_the_chapter_products_are_complete(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _land_core_circle(_project(tmp_path, two_chapter_bundle=False), LEADER)
        fake, state = _drive_wave(tmp_path, monkeypatch, two_chapter_bundle=False)
        assert fake.skills == []
        assert state.chapter_loop.step_index == PAST_AUDITS
        assert set(CORE_SKILLS) <= set(state.chapter_loop.chapter_states[str(LEADER)].steps_done)

    def test_dispatches_only_the_skill_that_owes_a_product(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One chapter product missing: only that skill re-enters dispatch, and
        its result is still paired with its own task at the wave close.
        """
        project = _project(tmp_path, two_chapter_bundle=False)
        _land_core_circle(project, LEADER)
        (project / "audits" / f"chapter-{LEADER}-pov.md").unlink()
        fake, state = _drive_wave(tmp_path, monkeypatch, two_chapter_bundle=False)
        assert fake.skills == [CHARACTER]
        cs = state.chapter_loop.chapter_states[str(LEADER)]
        assert cs.audit_results["group-character"] == {
            "passed": True,
            "hard_failures": 0,
            "valid": True,
        }
        assert state.chapter_loop.step_index == PAST_AUDITS
        assert set(CORE_SKILLS) <= set(cs.steps_done)

    def test_dispatches_the_skill_whose_product_is_invalid(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """On disk but starved: the fresh starve re-check keeps the task."""
        project = _project(tmp_path, two_chapter_bundle=False)
        _land_core_circle(project, LEADER)
        (project / "audits" / f"chapter-{LEADER}-motivation.md").write_text(
            STARVED_REPORT, encoding="utf-8"
        )
        fake, _state = _drive_wave(tmp_path, monkeypatch, two_chapter_bundle=False)
        assert fake.skills == [CHARACTER]


class TestTwoChapterReentry:
    def test_dispatches_everything_while_the_follower_products_are_missing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _land_core_circle(_project(tmp_path, two_chapter_bundle=True), LEADER)
        fake, _state = _drive_wave(tmp_path, monkeypatch, two_chapter_bundle=True)
        assert sorted(fake.skills) == sorted(CORE_SKILLS)

    def test_dispatches_nothing_while_both_chapters_are_complete(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _land_core_circle(_project(tmp_path, two_chapter_bundle=True), LEADER, FOLLOWER)
        fake, state = _drive_wave(tmp_path, monkeypatch, two_chapter_bundle=True)
        assert fake.skills == []
        assert state.chapter_loop.step_index == PAST_AUDITS


class TestSerialReviewsCompletion:
    def test_not_dispatched_while_the_chapter_product_is_complete(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _land(_project(tmp_path, two_chapter_bundle=False), LEADER, RESONANCE)
        results, dispatched = _serial_reviews(tmp_path, monkeypatch, two_chapter_bundle=False)
        assert dispatched == []
        assert results == []

    def test_not_dispatched_while_both_bundle_products_are_complete(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        project = _project(tmp_path, two_chapter_bundle=True)
        _land(project, LEADER, RESONANCE)
        _land(project, FOLLOWER, RESONANCE)
        results, dispatched = _serial_reviews(tmp_path, monkeypatch, two_chapter_bundle=True)
        assert dispatched == []
        assert results == []

    @pytest.mark.parametrize("two_chapter_bundle", [False, True], ids=["singleton", "two-chapter"])
    def test_dispatched_while_a_product_is_missing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, two_chapter_bundle: bool
    ) -> None:
        """Nothing on disk (singleton), or the follower's report missing (bundle)."""
        project = _project(tmp_path, two_chapter_bundle=two_chapter_bundle)
        if two_chapter_bundle:
            _land(project, LEADER, RESONANCE)
        results, dispatched = _serial_reviews(
            tmp_path, monkeypatch, two_chapter_bundle=two_chapter_bundle
        )
        assert dispatched == [RESONANCE]
        assert [r.success for r in results] == [True]

    def test_dispatched_while_the_product_is_invalid(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """On disk, with a FAIL-class finding the post-write hook journaled for it."""
        project = _project(tmp_path, two_chapter_bundle=False)
        report = project / "audits" / f"chapter-{LEADER}-resonance.md"
        report.parent.mkdir(parents=True)
        report.write_text(CLEAN_REPORT + "严重度: 严重\n", encoding="utf-8")
        (project / "audits" / f".integrity-findings-{LEADER}.jsonl").write_text(
            json.dumps(
                {
                    "file": f"audits/chapter-{LEADER}-resonance.md",
                    "finding": f"G4.av.vocab:chapter-{LEADER}-resonance.md — L1:x",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        results, dispatched = _serial_reviews(tmp_path, monkeypatch, two_chapter_bundle=False)
        assert dispatched == [RESONANCE]
        assert [r.success for r in results] == [True]


class TestCompletionFilterScope:
    """What a singleton wave owes: the chapter's own products, nothing else."""

    @staticmethod
    def _wave_tasks(project: Path) -> list[ReviewTask]:
        """The concurrent wave's tasks, built the way the audit wave builds them."""
        return [
            ReviewTask(
                skill=skill,
                project_dir=project,
                prompt="Execute",
                output_path=f"audits/chapter-{LEADER}-{audit_suffix(skill)}.md",
                output_paths=audit_report_paths(LEADER, skill),
            )
            for skill in WAVE_SKILLS
        ]

    def test_a_follower_product_on_disk_is_not_judged(self, tmp_path: Path) -> None:
        """A starved follower-chapter report is the follower's own wave's business:
        it does not send an otherwise complete task back to dispatch.
        """
        project = _project(tmp_path, two_chapter_bundle=False)
        _land_core_circle(project, LEADER)
        _land(project, FOLLOWER, "shenbi-review-group-craft", text=STARVED_REPORT)
        remaining = cl._filter_completed_audit_tasks(self._wave_tasks(project), project)
        assert [t.skill for t in remaining] == []

    def test_a_missing_chapter_product_is_still_owed(self, tmp_path: Path) -> None:
        """Complete follower-chapter reports do not complete a task that owes a
        chapter product.
        """
        project = _project(tmp_path, two_chapter_bundle=False)
        _land_core_circle(project, LEADER, FOLLOWER)
        (project / "audits" / f"chapter-{LEADER}-pov.md").unlink()
        remaining = cl._filter_completed_audit_tasks(self._wave_tasks(project), project)
        assert [t.skill for t in remaining] == [CHARACTER]

    def test_a_task_carrying_no_leader_chapter_is_kept(self, tmp_path: Path) -> None:
        """Nothing names the task's chapter, so what it owes cannot be
        established: it goes to dispatch even with a report for the skill on disk.
        """
        project = _project(tmp_path, two_chapter_bundle=False)
        _land(project, LEADER, RESONANCE)
        task = ReviewTask(
            skill=RESONANCE, project_dir=project, prompt="Execute", output_path="reviews/x.md"
        )
        remaining = cl._filter_completed_audit_tasks([task], project)
        assert [t.skill for t in remaining] == [RESONANCE]
