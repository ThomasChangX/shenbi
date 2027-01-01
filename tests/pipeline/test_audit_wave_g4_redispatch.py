"""Core-audit G4 FAIL in the audit wave: one corrective re-dispatch, then escalate.

A core audit whose report fails its gate owes exactly one re-dispatch for the
chapter. The wave holds its cursor, the re-dispatch prompt carries the report's
``must_fix``, and the attempt is charged to the audit step's durable retry
budget. A FAIL of that re-dispatch escalates through the serial step's path;
the escalation's resolution then branches three ways (spec #12): an approve
accepts the failing report — the audit is marked accepted, the gate manifest
and the wave's summary disclose the human acceptance, and the next entry moves
the cursor past the wave, dispatching nothing over the accepted report whatever
its products say; a reject re-arms the corrective redo (owed, fresh budget)
with or without new feedback; a modify marks the audit edited so the edited
report is judged where it stands, dispatched over no more. A serial step's
escalation — no wave source — keeps its disposition unchanged. A WARN on the
re-dispatch accepts the report and settles it. PASS, WARN, the genre circle
and the boundary circle keep their behaviour: a verdict other than PASS is
disclosed and the cursor moves on.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

import shenbi.pipeline.chapter_loop as cl
import shenbi.pipeline.parallel_dispatch as pd
from shenbi.orchestration.checkpoint_flow import review_checkpoint
from shenbi.pipeline import dispatch_helper
from shenbi.pipeline.audit_layer import chapter_output_paths
from shenbi.pipeline.crash_recovery import reset_emergency_state
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.machine import (
    is_at_checkpoint,
    load_state,
    save_state,
    set_checkpoint,
)
from shenbi.pipeline.state import (
    AUDIT_WAVE_SOURCE,
    CheckpointType,
    PipelinePhase,
    PipelineState,
)

LEADER = 7
FOLLOWER = LEADER + 1
#: A chapter-pattern milestone: the skill fires every 6th chapter.
MILESTONE = 12
PATTERN = "shenbi-chapter-pattern"
ERA = "shenbi-review-era"
CRAFT = "shenbi-review-group-craft"
CHARACTER = "shenbi-review-group-character"
SENSITIVITY = "shenbi-review-sensitivity"
RESONANCE = "shenbi-review-resonance"
#: The core circle's six fixed audits, in step order.
CORE_SKILLS = tuple(s.skill for s in cl.CHAPTER_STEPS if s.is_audit)
FIRST_AUDIT = next(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)
LAST_AUDIT = max(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)

#: Valid products for a wave whose gate is stubbed: past the generic gate's floor.
CLEAN_REPORT = (
    "## 判定: 通过\n\n逐项核对如下：设定一致、人物动机成立、对白自然、"
    "节奏在带内、与章备忘相符，未发现需要修订的问题。\n"
)
#: Products the real gate passes: long enough, no starved verdict.
GATE_CLEAN_REPORT = (
    "# 审计报告\n\n## 判定\n\n通过。逐项核对如下：设定一致、人物动机成立、"
    "对白自然、节奏在带内、与章备忘相符，未发现需要修订的问题。\n"
)
GATE_CLEAN_RESONANCE = """# 第7章 共鸣评审

## 评分明细

| 维度 | 得分 | 满分 | 置信度 | 证据 | 裁判理由 |
|------|------|------|--------|------|----------|
| 情感落地 | 22 | 25 | 高 | chapters/chapter-7.md L12 | 代入充分 |

## 校准门判定

```verdict
判定: 通过
共振: 88/100
```
"""
#: The real generic gate FAILs it: too short.
SHORT_REPORT = "略。\n"
PATTERN_REPORT = (
    "## 判定: 通过\n\n既有报告，未被重写。这一段只是为了让它长过通用门对报告的下限，"
    "内容本身没有别的意思。\n"
)
PATTERN_INPUT = '[{"num": 12, "pattern": "决战"}]'

_PASS: dict[str, object] = {"status": "PASS", "checks": [], "must_fix": []}
_WARN: dict[str, object] = {"status": "WARN", "checks": [], "must_fix": []}
_CRAFT_ITEM = "G4.gen.too_short:audits/chapter-7-texture.md: 去空白后 9 字符，少于 50"
_SENSITIVITY_ITEM = "G4.gen.too_short:audits/chapter-7-sensitivity.md: 去空白后 2 字符，少于 50"
_RESONANCE_ITEM = "G4.rr.verdict:audits/chapter-7-resonance.md: 缺少 verdict 围栏"


def _fail(*must_fix: str) -> dict[str, object]:
    return {"status": "FAIL", "checks": [], "must_fix": list(must_fix)}


@pytest.fixture(autouse=True)
def _reset_crash_state() -> None:
    """A shutdown flag leaked from another file returns before the wave runs."""
    reset_emergency_state()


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


def _land_core_circle(project: Path, *chapters: int, gate_clean: bool = False) -> None:
    for chapter in chapters:
        for skill in CORE_SKILLS:
            if not gate_clean:
                _land(project, chapter, skill)
            elif skill == RESONANCE:
                _land(project, chapter, skill, GATE_CLEAN_RESONANCE)
            else:
                _land(project, chapter, skill, GATE_CLEAN_REPORT)


def _land_pattern_products(project: Path, chapter: int) -> None:
    """Write what one chapter-pattern dispatch owes for *chapter*."""
    products = {
        "outline/chapter_patterns.md": PATTERN_REPORT,
        f"context/chapter-pattern-input-{chapter}.json": PATTERN_INPUT,
    }
    for rel, text in products.items():
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _seed_trace(project: Path) -> None:
    from shenbi.trace.writer import TraceWriter

    TraceWriter(project).append(actor="test", actor_role="SYSTEM", action="INIT", target="t")


def _events(project: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (project / "trace.jsonl").read_text().splitlines()]


def _no_gap(*_args: object, **_kwargs: object) -> list[str]:
    return []


@dataclass
class _FakeDispatch:
    """Stands in for ``dispatch_skill`` under one name.

    Accepts the keyword form the concurrent wave and the serial dispatcher call
    it in and the positional form the boundary circle calls it in, and records
    every call's skill and prompt. A dispatch lands what a real one writes for
    the bundle — each chapter's own report, a follower's only when the bundle
    has one — with the text *reports* gives the skill. A skill in *failures*
    lands nothing and fails like an API outage.
    """

    chapters: tuple[int, ...]
    reports: dict[str, str] = field(default_factory=dict)
    failures: frozenset[str] = frozenset()
    failure: DispatchResult | None = None
    calls: list[tuple[str, str]] = field(default_factory=list)

    @property
    def skills(self) -> list[str]:
        return [skill for skill, _ in self.calls]

    def prompt(self, skill: str) -> str:
        return next(text for called, text in self.calls if called == skill)

    def __call__(self, *args: object, **kwargs: object) -> DispatchResult:
        skill = str(args[0] if args else kwargs["skill"])
        project_dir = Path(str(args[1] if len(args) > 1 else kwargs["project_dir"]))
        self.calls.append((skill, str(kwargs.get("prompt", ""))))
        if skill in self.failures:
            return self.failure or DispatchResult(False, -1, "", "api down")
        if skill == PATTERN:
            _land_pattern_products(project_dir, self.chapters[0])
        else:
            for chapter in self.chapters:
                _land(project_dir, chapter, skill, self.reports.get(skill, CLEAN_REPORT))
        return DispatchResult(True, 0, "", "")


@dataclass
class _Gate:
    """Stands in for ``run_gate_g4``.

    Hands each skill its scripted verdicts in order and PASS once its script is
    spent; with *real* set it asks the real gate instead. Records every call.
    """

    script: dict[str, list[dict[str, object]]] = field(default_factory=dict)
    real: Callable[..., dict[str, Any]] | None = None
    calls: list[tuple[str, list[str]]] = field(default_factory=list)
    _seen: dict[str, int] = field(default_factory=dict)

    def judged(self, skill: str) -> list[list[str]]:
        return [files for called, files in self.calls if called == skill]

    def __call__(
        self,
        skill: str,
        files: list[str],
        project_dir: Path,
        chapter: int | None = None,
        phase: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append((skill, list(files)))
        if self.real is not None:
            return self.real(skill, files, project_dir, chapter=chapter, phase=phase)
        seen = self._seen.get(skill, 0)
        self._seen[skill] = seen + 1
        verdicts = self.script.get(skill, [])
        return dict(verdicts[seen]) if seen < len(verdicts) else dict(_PASS)


@dataclass
class _Escalations:
    """Stands in for ``dispatch_escalation`` under both of its names."""

    calls: list[dict[str, object]] = field(default_factory=list)

    def __call__(
        self,
        project_dir: Path,
        chapter: int | None,
        context: str = "",
        details: str | None = None,
        failing_skill: str | None = None,
    ) -> bool:
        self.calls.append(
            {
                "chapter": chapter,
                "context": context,
                "details": details,
                "failing_skill": failing_skill,
            }
        )
        return True


@dataclass
class _Wave:
    """What one audit-wave entry handed to the world outside the chapter loop."""

    state: PipelineState
    reached: bool
    wave: _FakeDispatch
    boundary: _FakeDispatch
    gate: _Gate
    escalations: _Escalations
    logs: Sequence[Mapping[str, Any]]

    @property
    def checkpoint(self) -> CheckpointType:
        return self.state.pending_checkpoint.type

    @property
    def context(self) -> str:
        return self.state.pending_checkpoint.context or ""

    def g4_log(self, skill: str) -> list[str]:
        return [
            e["log_level"]
            for e in self.logs
            if e["event"] == "parallel_wave_g4_failed" and e.get("skill") == skill
        ]


def _enter_wave(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    chapter: int = LEADER,
    state: PipelineState | None = None,
    gate: _Gate | None = None,
    real_gate: bool = False,
    reports: dict[str, str] | None = None,
    failures: frozenset[str] = frozenset(),
    failure: DispatchResult | None = None,
    boundary_gate: _Gate | None = None,
    missing_reads: Callable[..., list[str]] | None = _no_gap,
    orchestrate: bool = False,
) -> _Wave:
    """Enter the audit wave through the public entry with every boundary that
    leaves the process stubbed.

    The concurrent wave, the serial dispatcher and the retry wrapper run for
    real; the two dispatch names (the wave's and the boundary circle's) are
    replaced by recorders, and so are the two G4 names — the wave's by *gate*,
    or by a recorder wrapping the real gate when *real_gate* is set. The read
    pre-check reports what *missing_reads* returns for each skill it
    interrogates; ``None`` leaves the real ``missing_audit_reads`` in place.
    """
    if state is None:
        state = PipelineState.default(str(tmp_path))
        state.chapter_loop.current_chapter = chapter
        state.chapter_loop.step_index = FIRST_AUDIT
    if orchestrate:
        state.phase = PipelinePhase.CHAPTER_LOOP
    wave = _FakeDispatch(
        chapters=tuple(cl.bundle_chapters(tmp_path, chapter)),
        reports=reports or {},
        failures=failures,
        failure=failure,
    )
    boundary = _FakeDispatch(chapters=(chapter,), reports=reports or {})
    gate = gate or _Gate()
    if real_gate:
        gate.real = dispatch_helper.run_gate_g4
    escalations = _Escalations()

    monkeypatch.setattr(pd, "dispatch_skill", wave)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.dispatch_skill", boundary)
    monkeypatch.setattr("shenbi.pipeline.parallel_dispatch.time.sleep", lambda _s: None)
    monkeypatch.setattr("shenbi.pipeline.chapter_loop.time.sleep", lambda _s: None)
    monkeypatch.setattr("shenbi.pipeline.audit_layer.run_gate_g4", boundary_gate or _Gate())
    if missing_reads is not None:
        monkeypatch.setattr("shenbi.pipeline.audit_layer.missing_audit_reads", missing_reads)
    monkeypatch.setattr(cl, "_g3_parallel_wave", lambda *a, **kw: [])
    monkeypatch.setattr(cl, "run_gate_g4", gate)
    monkeypatch.setattr(cl, "dispatch_escalation", escalations)
    monkeypatch.setattr("shenbi.pipeline.revision_router.dispatch_escalation", escalations)
    with capture_logs() as logs:
        if orchestrate:
            from shenbi.orchestration.checkpoint_flow import orchestrate_to_checkpoint

            orchestrate_to_checkpoint(state, tmp_path)
            reached = is_at_checkpoint(state)
        else:
            reached = cl.run_chapter_step(state, tmp_path)
    return _Wave(
        state=state,
        reached=reached,
        wave=wave,
        boundary=boundary,
        gate=gate,
        escalations=escalations,
        logs=list(logs),
    )


def _reenter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, previous: _Wave, **kw: Any) -> _Wave:
    """Enter the wave again on the same chapter, on the state *previous* left.

    Both waves share that state: what the earlier entry left in it is read
    before the next entry runs.
    """
    previous.state.chapter_loop.step_index = FIRST_AUDIT
    return _enter_wave(
        tmp_path,
        monkeypatch,
        chapter=previous.state.chapter_loop.current_chapter,
        state=previous.state,
        **kw,
    )


def _verdicts(project: Path, skill: str) -> list[dict[str, Any]]:
    """Every G4 verdict the gate manifest holds for *skill* on the leader, oldest first."""
    manifest = json.loads((project / "pipeline-manifest.json").read_text(encoding="utf-8"))
    entries = manifest["gates"]["chapter_loop"][str(LEADER)][skill]["G4"]
    return [entry["result"] for entry in (entries if isinstance(entries, list) else [entries])]


# ---------------------------------------------------------------------------
# A core report that fails its gate: the cursor stays, one re-dispatch follows
# ---------------------------------------------------------------------------


def test_core_report_g4_fail_holds_the_cursor_and_redispatches_once_with_the_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every report is on disk, so the first entry dispatches nothing: the FAIL
    holds the cursor. The next entry re-dispatches the failing audit alone, its
    prompt carrying the report's must_fix; the gate passes and the wave closes.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)

    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))

    assert first.wave.skills == []
    assert [skill for skill, _files in first.gate.calls] == list(CORE_SKILLS)
    assert first.reached is False
    assert first.state.chapter_loop.step_index == FIRST_AUDIT
    assert first.checkpoint is CheckpointType.NONE
    assert first.g4_log(CRAFT) == ["error"]
    assert not (project / "audits" / f"chapter-{LEADER}-review-summary.md").exists()

    second = _reenter(tmp_path, monkeypatch, previous=first)

    assert second.wave.skills == [CRAFT]
    assert "CORRECTIVE FEEDBACK" in second.wave.prompt(CRAFT)
    assert _CRAFT_ITEM in second.wave.prompt(CRAFT)
    assert second.state.chapter_loop.step_index > LAST_AUDIT
    assert second.checkpoint is CheckpointType.NONE
    assert set(CORE_SKILLS) <= set(second.state.chapter_loop.chapter_states[str(LEADER)].steps_done)
    assert second.state.get_retry_feedback(f"ch{LEADER}-{CRAFT}") is None


def test_the_redispatch_is_charged_to_the_audit_steps_durable_retry_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    key = f"ch{LEADER}-{CRAFT}"

    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))

    assert first.state.chapter_loop.retry_budget_consumed == {key: 1}
    assert first.state.chapter_loop.retry_counts == {key: 1}

    second = _reenter(tmp_path, monkeypatch, previous=first)

    assert second.wave.skills == [CRAFT]
    assert second.state.chapter_loop.retry_budget_consumed == {key: 1}
    assert second.state.chapter_loop.retry_counts == {}


def test_a_resonance_report_g4_fail_is_redispatched_with_the_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-resonance rides the serial dispatcher; its re-dispatch carries
    the verdict-fence example the retry feedback holds for that check.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)

    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({RESONANCE: [_fail(_RESONANCE_ITEM)]}))

    assert first.wave.skills == []
    assert first.state.chapter_loop.step_index == FIRST_AUDIT

    second = _reenter(tmp_path, monkeypatch, previous=first)

    assert second.wave.skills == [RESONANCE]
    assert _RESONANCE_ITEM in second.wave.prompt(RESONANCE)
    assert "判定: 通过" in second.wave.prompt(RESONANCE)
    assert second.state.chapter_loop.step_index > LAST_AUDIT


def test_a_fail_without_must_fix_still_leaves_corrective_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)

    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail()]}))
    assert first.reached is False
    second = _reenter(tmp_path, monkeypatch, previous=first)

    assert second.wave.skills == [CRAFT]
    assert "CORRECTIVE FEEDBACK" in second.wave.prompt(CRAFT)


def test_the_redispatch_leaves_a_retry_trace_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A loop-level re-dispatch is a RETRY event in the trace, keyed to the
    budget unit the attempt consumed.
    """
    project = _project(tmp_path)
    _seed_trace(project)
    _land_core_circle(project, LEADER)

    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))

    retries = [event for event in _events(project) if event["action"] == "RETRY"]
    assert [
        (event["skill"], event["payload"]["reason"]["kind"], event["payload"]["loop_id"])
        for event in retries
    ] == [(CRAFT, "g4_hard", 1)]
    assert first.state.chapter_loop.step_index == FIRST_AUDIT


# ---------------------------------------------------------------------------
# The re-dispatch fails too: escalate, and never dispatch the audit again
# ---------------------------------------------------------------------------


def test_second_fail_escalates_and_the_manifest_keeps_both_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real gate over a craft report too short for it, before and after
    the re-dispatch: two FAIL verdicts in the gate manifest, an ESCALATION
    checkpoint, one escalation review told what the gate objected to.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER, gate_clean=True)
    short = chapter_output_paths(LEADER, CRAFT)[0]
    (project / short).write_text(SHORT_REPORT, encoding="utf-8")
    key = f"ch{LEADER}-{CRAFT}"

    first = _enter_wave(tmp_path, monkeypatch, real_gate=True, reports={CRAFT: SHORT_REPORT})
    assert first.reached is False
    assert first.state.chapter_loop.step_index == FIRST_AUDIT
    second = _reenter(
        tmp_path, monkeypatch, previous=first, real_gate=True, reports={CRAFT: SHORT_REPORT}
    )

    assert second.wave.skills == [CRAFT]
    assert "too_short" in second.wave.prompt(CRAFT)
    assert second.reached is True
    assert second.checkpoint is CheckpointType.ESCALATION
    assert CRAFT in second.context
    assert "failed after 2 g4 attempts" in second.context
    assert second.state.pending_checkpoint.source == AUDIT_WAVE_SOURCE
    assert second.state.pending_checkpoint.failed_skills == [CRAFT]
    assert len(second.escalations.calls) == 1
    review = second.escalations.calls[0]
    assert review["failing_skill"] == CRAFT
    assert "too_short" in str(review["details"])
    assert second.state.chapter_loop.retry_budget_consumed == {key: 1}
    assert second.state.chapter_loop.step_index == FIRST_AUDIT
    verdicts = _verdicts(project, CRAFT)
    assert [verdict["status"] for verdict in verdicts] == ["FAIL", "FAIL"]


def test_approve_accepts_the_failing_report_and_moves_the_cursor_past_the_wave(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Approving the wave's escalation takes the failing report as it stands
    (spec #12): the audit is marked accepted and the gate manifest discloses
    the human acceptance, while the corrective feedback in its key is not the
    approve's to clear. The next entry dispatches nothing, discloses the
    accepted FAIL once more, and the wave closes with the cursor past it and
    the acceptance in its summary — no second escalation over the same
    verdict.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    second = _reenter(tmp_path, monkeypatch, previous=first, gate=_Gate({CRAFT: [_fail()]}))
    assert second.checkpoint is CheckpointType.ESCALATION
    assert second.state.pending_checkpoint.source == AUDIT_WAVE_SOURCE

    approved = _review(project, second.state, "approve")

    audit_results = approved.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert audit_results.get("g4_redispatch_accepted") == [CRAFT]
    assert "g4_redispatch_spent" not in audit_results
    assert _CRAFT_ITEM in (approved.get_retry_feedback(f"ch{LEADER}-{CRAFT}") or "")
    manifest = json.loads((project / "pipeline-manifest.json").read_text(encoding="utf-8"))
    entries = manifest["gates"]["chapter_loop"][str(LEADER)][CRAFT]["G4"]
    entries = entries if isinstance(entries, list) else [entries]
    disclosure = entries[-1]["result"]
    assert disclosure["accepted"] is True
    assert disclosure["note"] == "G4 FAIL 已由人接受"

    third = _enter_wave(
        project, monkeypatch, chapter=LEADER, state=approved, gate=_Gate({CRAFT: [_fail()]})
    )

    assert third.wave.skills == []
    assert third.escalations.calls == []
    assert third.checkpoint is CheckpointType.NONE
    assert third.state.chapter_loop.step_index > LAST_AUDIT
    assert CRAFT in third.state.chapter_loop.chapter_states[str(LEADER)].steps_done
    summary = (project / "audits" / f"chapter-{LEADER}-review-summary.md").read_text(
        encoding="utf-8"
    )
    assert "G4 FAIL 已由人接受" in summary
    assert CRAFT in summary


def test_reject_without_feedback_re_arms_the_corrective_redispatch_with_the_existing_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rejecting the wave's escalation without new feedback still re-arms the
    corrective redo (spec #12): spent is cleared and the audit goes explicitly
    back to owed, the retry budget starts fresh, and the corrective feedback
    the first FAIL left in its key survives — the next entry re-dispatches
    once carrying it.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    key = f"ch{LEADER}-{CRAFT}"
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    second = _reenter(tmp_path, monkeypatch, previous=first, gate=_Gate({CRAFT: [_fail()]}))
    assert second.checkpoint is CheckpointType.ESCALATION

    rejected = _review(project, second.state, "reject")

    audit_results = rejected.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert audit_results.get("g4_redispatch_owed") == [CRAFT]
    assert "g4_redispatch_spent" not in audit_results
    assert rejected.chapter_loop.retry_budget_consumed == {}
    assert _CRAFT_ITEM in (rejected.get_retry_feedback(key) or "")

    third = _enter_wave(
        project, monkeypatch, chapter=LEADER, state=rejected, gate=_Gate({CRAFT: [_PASS]})
    )

    assert third.wave.skills == [CRAFT]
    assert _CRAFT_ITEM in third.wave.prompt(CRAFT)
    assert third.state.chapter_loop.step_index > LAST_AUDIT
    assert third.checkpoint is CheckpointType.NONE
    # A first-attempt success charges nothing: the re-dispatch rode the fresh
    # budget the reject handed it, and passing consumed none of it.
    assert third.state.chapter_loop.retry_budget_consumed == {}


def test_modify_hands_the_report_back_for_a_fresh_judgement_without_redispatching_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Modifying the wave's escalation marks the audit edited (spec #12): the
    next entry dispatches nothing — the human-edited report is judged as it
    stands, never overwritten by a re-dispatch — and a PASS settles the edit
    (marker cleared) and closes the wave with the cursor past it. The marker
    is the modify's own: the corrective feedback in the key survives untouched.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    second = _reenter(tmp_path, monkeypatch, previous=first, gate=_Gate({CRAFT: [_fail()]}))
    assert second.checkpoint is CheckpointType.ESCALATION

    modified = _review(project, second.state, "modify")

    audit_results = modified.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert audit_results.get("g4_redispatch_edited") == [CRAFT]
    assert _CRAFT_ITEM in (modified.get_retry_feedback(f"ch{LEADER}-{CRAFT}") or "")

    third = _enter_wave(
        project, monkeypatch, chapter=LEADER, state=modified, gate=_Gate({CRAFT: [_PASS]})
    )

    assert third.wave.skills == []
    assert third.escalations.calls == []
    assert third.checkpoint is CheckpointType.NONE
    assert third.state.chapter_loop.step_index > LAST_AUDIT
    settled = third.state.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert not any(k.startswith("g4_redispatch_") for k in settled)


def test_modify_on_a_report_that_still_fails_owes_its_corrective_redispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The edited report fails the fresh gate judgement too: the FAIL is a
    first verdict again (the edit's marker is spent by its own judgement), so
    the audit owes its corrective re-dispatch — the cursor stays on the wave,
    no escalation.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    second = _reenter(tmp_path, monkeypatch, previous=first, gate=_Gate({CRAFT: [_fail()]}))
    modified = _review(project, second.state, "modify")
    audit_results = modified.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert audit_results.get("g4_redispatch_edited") == [CRAFT]

    third = _enter_wave(
        project, monkeypatch, chapter=LEADER, state=modified, gate=_Gate({CRAFT: [_fail()]})
    )

    assert third.wave.skills == []
    assert third.escalations.calls == []
    assert third.checkpoint is CheckpointType.NONE
    assert third.state.chapter_loop.step_index == FIRST_AUDIT
    audit_results = third.state.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert audit_results.get("g4_redispatch_owed") == [CRAFT]


def test_approve_with_an_invalid_product_on_disk_still_never_redispatches_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real gate's production FAIL form — a craft report under the generic
    gate's floor is no valid product, and the completion filter judges a
    completed audit by its products. Not one the human accepted: the accepted
    phase dispatches nothing, whatever its products say (spec #12). The
    accepted report survives verbatim, the entry discloses the acceptance and
    moves the cursor past the wave, and the summary names the acceptance.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER, gate_clean=True)
    rel = chapter_output_paths(LEADER, CRAFT)[0]
    (project / rel).write_text(SHORT_REPORT, encoding="utf-8")
    reports = {CRAFT: SHORT_REPORT}
    first = _enter_wave(tmp_path, monkeypatch, real_gate=True, reports=reports)
    second = _reenter(tmp_path, monkeypatch, previous=first, real_gate=True, reports=reports)
    assert second.checkpoint is CheckpointType.ESCALATION
    assert second.state.pending_checkpoint.failed_skills == [CRAFT]

    approved = _review(project, second.state, "approve")
    third = _enter_wave(
        project, monkeypatch, chapter=LEADER, state=approved, real_gate=True, reports=reports
    )

    assert third.wave.skills == []
    assert (project / rel).read_text(encoding="utf-8") == SHORT_REPORT
    assert third.escalations.calls == []
    assert third.checkpoint is CheckpointType.NONE
    assert third.state.chapter_loop.step_index > LAST_AUDIT
    summary = (project / "audits" / f"chapter-{LEADER}-review-summary.md").read_text(
        encoding="utf-8"
    )
    assert "G4 FAIL 已由人接受" in summary
    assert CRAFT in summary


def test_modify_with_an_invalid_product_on_disk_judges_the_edit_without_redispatching_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real gate's production FAIL form under a modify: the human's edit is
    itself under the generic gate's floor — no valid product, which the
    completion filter used to answer with a re-dispatch that overwrote the
    edit before any gate judgement. The edited phase holds the dispatch off
    instead: the entry judges the edit where it stands, the edit survives
    verbatim, and only the FAIL that judgement itself returned re-arms the
    corrective redo — one re-dispatch carrying the edit's own must_fix rides
    the next entry.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER, gate_clean=True)
    rel = chapter_output_paths(LEADER, CRAFT)[0]
    (project / rel).write_text(SHORT_REPORT, encoding="utf-8")
    reports = {CRAFT: SHORT_REPORT}
    first = _enter_wave(tmp_path, monkeypatch, real_gate=True, reports=reports)
    second = _reenter(tmp_path, monkeypatch, previous=first, real_gate=True, reports=reports)
    assert second.checkpoint is CheckpointType.ESCALATION

    modified = _review(project, second.state, "modify")
    audit_results = modified.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert audit_results.get("g4_redispatch_edited") == [CRAFT]

    edited = "略（人改）。\n"
    (project / rel).write_text(edited, encoding="utf-8")
    third = _enter_wave(
        project, monkeypatch, chapter=LEADER, state=modified, real_gate=True, reports=reports
    )

    assert third.wave.skills == []
    assert (project / rel).read_text(encoding="utf-8") == edited
    assert [skill for skill, _files in third.gate.calls if skill == CRAFT] == [CRAFT]
    assert third.escalations.calls == []
    assert third.checkpoint is CheckpointType.NONE
    assert third.state.chapter_loop.step_index == FIRST_AUDIT

    fourth = _reenter(tmp_path, monkeypatch, previous=third, real_gate=True, reports=reports)
    assert fourth.wave.skills == [CRAFT]
    assert "too_short" in fourth.wave.prompt(CRAFT)


def test_serial_escalation_disposition_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A serial step's ESCALATION — no wave source — resolves as before: no
    accepted/owed marker is written for any audit, the manifest gains no
    acceptance disclosure, and approve/reject keep resetting the step's
    retry state (C33).
    """
    project = _project(tmp_path)
    state = PipelineState.default(str(project))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = LEADER
    key = f"ch{LEADER}-{CRAFT}"
    state.chapter_loop.retry_counts[key] = 2
    state.chapter_loop.retry_budget_consumed[key] = 2
    set_checkpoint(
        state, CheckpointType.ESCALATION, chapter=LEADER, context="serial step failed after retries"
    )
    assert state.pending_checkpoint.source is None

    approved = _review(project, state, "approve")

    assert approved.pending_checkpoint.type is CheckpointType.NONE
    assert approved.chapter_loop.retry_counts == {}
    assert approved.chapter_loop.retry_budget_consumed == {}
    assert not (project / "pipeline-manifest.json").exists()
    assert not any(
        k.startswith("g4_redispatch_")
        for cs in approved.chapter_loop.chapter_states.values()
        for k in cs.audit_results
    )

    set_checkpoint(
        approved,
        CheckpointType.ESCALATION,
        chapter=LEADER,
        context="serial step failed again",
    )
    rejected = _review(project, approved, "reject")

    assert rejected.pending_checkpoint.type is CheckpointType.NONE
    assert rejected.chapter_loop.retry_budget_consumed == {}
    assert not any(
        k.startswith("g4_redispatch_")
        for cs in rejected.chapter_loop.chapter_states.values()
        for k in cs.audit_results
    )


def test_a_failed_redispatch_dispatch_stays_on_the_dispatch_failure_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The re-dispatch itself dies on an API outage. The stale report still on
    disk fails the gate again, but that verdict is not a second attempt: the
    dispatch failure holds the cursor its own way, nothing escalates, and the
    corrective feedback survives for the next try.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    key = f"ch{LEADER}-{CRAFT}"
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    second = _reenter(
        tmp_path,
        monkeypatch,
        previous=first,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}),
        failures=frozenset({CRAFT}),
    )

    assert second.wave.skills == [CRAFT, CRAFT, CRAFT]
    assert second.reached is False
    assert second.checkpoint is CheckpointType.NONE
    assert second.escalations.calls == []
    assert second.state.chapter_loop.retry_counts == {key: 2}
    assert _CRAFT_ITEM in (second.state.get_retry_feedback(key) or "")

    third = _reenter(tmp_path, monkeypatch, previous=second)

    assert third.wave.skills == [CRAFT]
    assert _CRAFT_ITEM in third.wave.prompt(CRAFT)
    assert third.state.chapter_loop.step_index > LAST_AUDIT


# ---------------------------------------------------------------------------
# Several audits, and a two-chapter bundle
# ---------------------------------------------------------------------------


def test_simultaneous_fails_each_owe_their_own_redispatch_and_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)

    first = _enter_wave(
        tmp_path,
        monkeypatch,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)], SENSITIVITY: [_fail(_SENSITIVITY_ITEM)]}),
    )
    assert first.reached is False
    assert first.state.chapter_loop.retry_budget_consumed == {
        f"ch{LEADER}-{CRAFT}": 1,
        f"ch{LEADER}-{SENSITIVITY}": 1,
    }
    second = _reenter(tmp_path, monkeypatch, previous=first)

    assert sorted(second.wave.skills) == sorted([CRAFT, SENSITIVITY])
    assert _CRAFT_ITEM in second.wave.prompt(CRAFT)
    assert _SENSITIVITY_ITEM not in second.wave.prompt(CRAFT)
    assert _SENSITIVITY_ITEM in second.wave.prompt(SENSITIVITY)
    assert _CRAFT_ITEM not in second.wave.prompt(SENSITIVITY)
    assert second.state.chapter_loop.step_index > LAST_AUDIT


def test_in_a_two_chapter_bundle_one_chapters_fail_redispatches_the_whole_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate judges both chapters' reports together. The follower's craft
    report is the short one: under the generic gate's floor, it sends the task
    back to dispatch on the first entry — one dispatch covering both chapters —
    and the dispatch leaves the same short report, so the FAIL holds the
    cursor. The next entry re-dispatches the whole task with the feedback and
    rewrites both chapters' reports.
    """
    project = _project(tmp_path, two_chapter_bundle=True)
    _land_core_circle(project, LEADER, FOLLOWER, gate_clean=True)
    (project / chapter_output_paths(FOLLOWER, CRAFT)[0]).write_text(SHORT_REPORT, encoding="utf-8")

    first = _enter_wave(tmp_path, monkeypatch, real_gate=True, reports={CRAFT: SHORT_REPORT})
    judged = first.gate.judged(CRAFT)
    assert len(judged) == 1
    assert any(f"chapter-{LEADER}-" in path for path in judged[0])
    assert any(f"chapter-{FOLLOWER}-" in path for path in judged[0])
    assert first.wave.skills == [CRAFT]
    assert first.reached is False
    second = _reenter(
        tmp_path,
        monkeypatch,
        previous=first,
        real_gate=True,
        reports={CRAFT: GATE_CLEAN_REPORT},
    )

    assert second.wave.skills == [CRAFT]
    assert f"chapters {LEADER},{FOLLOWER}" in second.wave.prompt(CRAFT)
    assert "CORRECTIVE FEEDBACK" in second.wave.prompt(CRAFT)
    assert second.state.chapter_loop.step_index > LAST_AUDIT


# ---------------------------------------------------------------------------
# The re-dispatch draws a WARN: the report is accepted, nothing is owed any more
# ---------------------------------------------------------------------------


def test_a_warn_after_the_redispatch_settles_it_and_no_later_entry_redispatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The re-dispatched report draws a WARN: it is disclosed, the wave closes
    and the audit owes nothing any more. A later entry finds the report on disk
    and dispatches nothing.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)

    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    assert first.state.chapter_loop.step_index == FIRST_AUDIT
    second = _reenter(tmp_path, monkeypatch, previous=first, gate=_Gate({CRAFT: [_WARN]}))

    assert second.wave.skills == [CRAFT]
    assert second.g4_log(CRAFT) == ["warning"]
    assert second.state.chapter_loop.step_index > LAST_AUDIT
    assert second.checkpoint is CheckpointType.NONE

    third = _reenter(tmp_path, monkeypatch, previous=second, gate=_Gate({CRAFT: [_WARN]}))

    assert third.wave.skills == []
    assert third.state.chapter_loop.step_index > LAST_AUDIT
    assert third.checkpoint is CheckpointType.NONE
    audit_results = third.state.chapter_loop.chapter_states[str(LEADER)].audit_results
    assert CRAFT not in (audit_results.get("g4_redispatch_owed") or [])
    assert CRAFT not in (audit_results.get("g4_redispatch_spent") or [])


# ---------------------------------------------------------------------------
# Unchanged verdicts and circles
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("verdict", [_PASS, _WARN], ids=["pass", "warn"])
def test_pass_and_warn_neither_redispatch_nor_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: dict[str, object]
) -> None:
    """One audit owes a product and is dispatched as on any first entry: its
    prompt is the plain one. The verdict under test adds no dispatch, no
    feedback and no budget.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    (project / "audits" / f"chapter-{LEADER}-pov.md").unlink()

    wave = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [verdict]}))

    assert wave.wave.skills == [CHARACTER]
    assert wave.wave.prompt(CHARACTER) == (
        f"Execute {CHARACTER} for chapter {LEADER}. Project dir: {project}"
    )
    assert wave.state.chapter_loop.step_index > LAST_AUDIT
    assert wave.checkpoint is CheckpointType.NONE
    assert wave.g4_log(CRAFT) == (["warning"] if verdict is _WARN else [])
    assert wave.state.chapter_loop.retry_budget_consumed == {}
    assert wave.state.get_retry_feedback(f"ch{LEADER}-{CRAFT}") is None


def test_genre_and_boundary_g4_fails_stay_disclosed_and_the_cursor_moves_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path)
    (project / "genre-config.json").write_text(
        '{"audit_dimensions": {"era": true}}', encoding="utf-8"
    )
    _land_core_circle(project, MILESTONE)
    _land_pattern_products(project, MILESTONE)

    wave = _enter_wave(
        tmp_path,
        monkeypatch,
        chapter=MILESTONE,
        gate=_Gate({ERA: [_fail("G4.gen.not_found:audits/chapter-12-era.md")]}),
        boundary_gate=_Gate({PATTERN: [_fail("G4.gen.too_short:outline/chapter_patterns.md")]}),
    )

    assert wave.wave.skills == [ERA]
    assert wave.g4_log(ERA) == ["error"]
    assert [
        e["log_level"]
        for e in wave.logs
        if e["event"] == "audit_g4_failed" and e.get("skill") == PATTERN
    ] == ["error"]
    assert wave.state.chapter_loop.step_index > LAST_AUDIT
    assert wave.checkpoint is CheckpointType.NONE
    assert wave.state.chapter_loop.retry_budget_consumed == {}
    assert wave.escalations.calls == []


# ---------------------------------------------------------------------------
# Read pre-check: an audit that owes a re-dispatch will be dispatched
# ---------------------------------------------------------------------------


def test_precheck_interrogates_the_reads_of_an_audit_that_owes_a_redispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No chapter draft on disk, so the real pre-check holds the wave for any
    audit it is about to dispatch. Nothing is dispatched while the reports are
    merely on disk — also not once one of them failed its gate. The audit that
    owes its re-dispatch is about to be dispatched, so its missing reads hold
    the wave before it is.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)

    first = _enter_wave(
        tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}), missing_reads=None
    )
    assert first.checkpoint is CheckpointType.NONE
    assert first.reached is False
    second = _reenter(tmp_path, monkeypatch, previous=first, missing_reads=None)

    assert second.checkpoint is CheckpointType.ESCALATION
    assert CRAFT in second.context
    assert f"chapters/chapter-{LEADER}.md" in second.context
    assert second.wave.skills == []
    assert second.state.chapter_loop.step_index == FIRST_AUDIT


# ---------------------------------------------------------------------------
# The escalation checkpoint names the failed audits and routes reject feedback
# to their retry-feedback keys
# ---------------------------------------------------------------------------


def _review(
    project: Path, state: PipelineState, decision: str, text: str | None = None
) -> PipelineState:
    """Save *state*, review the pending checkpoint with *decision*, reload.

    *text* rides along as reviewer feedback through a file, the way the CLI
    takes it.
    """
    state.phase = PipelinePhase.CHAPTER_LOOP
    save_state(project, state)
    feedback_path: str | None = None
    if text is not None:
        feedback_file = project / "review-feedback.txt"
        feedback_file.write_text(text, encoding="utf-8")
        feedback_path = str(feedback_file)
    result = review_checkpoint(project, decision, feedback_path=feedback_path)
    assert result.exit_code == 0, result.payload
    return load_state(project)


def _reject_with_feedback(project: Path, state: PipelineState, text: str) -> PipelineState:
    """Save *state*, reject the pending checkpoint with *text*, reload the state."""
    return _review(project, state, "reject", text)


def test_reject_feedback_routes_to_the_failed_audit_skill_and_reaches_its_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the wave re-dispatch fails, rejecting the ESCALATION with feedback
    writes the feedback into the failed skill's retry-feedback key — not the
    first audit step's — and a later dispatch of that skill carries it.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]}))
    second = _reenter(
        tmp_path, monkeypatch, previous=first, gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)]})
    )
    assert second.checkpoint is CheckpointType.ESCALATION

    feedback = "人审反馈：craft 报告的节奏段按章备忘重写。"
    rejected = _reject_with_feedback(project, second.state, feedback)

    assert feedback in (rejected.get_retry_feedback(f"ch{LEADER}-{CRAFT}") or "")
    assert rejected.get_retry_feedback(f"ch{LEADER}-{CORE_SKILLS[0]}") is None, (
        "the first audit step must not receive another skill's feedback"
    )

    # The rejection is a redo: the next wave entry re-dispatches the failed
    # audit, and its prompt carries the human feedback from its own key.
    third = _enter_wave(project, monkeypatch, chapter=LEADER, state=rejected)

    assert third.wave.skills == [CRAFT]
    assert feedback in third.wave.prompt(CRAFT)


def test_reject_feedback_routes_to_the_serial_resonance_skill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The serial-path resonance audit routes its reject feedback to its own
    retry-feedback key, not the first audit step's, and the next dispatch
    carries it.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(tmp_path, monkeypatch, gate=_Gate({RESONANCE: [_fail(_RESONANCE_ITEM)]}))
    second = _reenter(
        tmp_path, monkeypatch, previous=first, gate=_Gate({RESONANCE: [_fail(_RESONANCE_ITEM)]})
    )
    assert second.checkpoint is CheckpointType.ESCALATION

    feedback = "人审反馈：resonance 的评分明细补上证据列。"
    rejected = _reject_with_feedback(project, second.state, feedback)

    assert feedback in (rejected.get_retry_feedback(f"ch{LEADER}-{RESONANCE}") or "")
    assert rejected.get_retry_feedback(f"ch{LEADER}-{CORE_SKILLS[0]}") is None

    third = _enter_wave(project, monkeypatch, chapter=LEADER, state=rejected)

    assert third.wave.skills == [RESONANCE]
    assert feedback in third.wave.prompt(RESONANCE)


def test_two_failed_audits_share_one_escalation_with_both_failure_details(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two core audits that both fail their corrective re-dispatch raise one
    ESCALATION and dispatch one escalation review naming both skills, with
    both hard failures in its details; neither audit is dispatched again and
    each keeps a persistent retry budget of one.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(
        tmp_path,
        monkeypatch,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)], SENSITIVITY: [_fail(_SENSITIVITY_ITEM)]}),
    )
    assert first.checkpoint is CheckpointType.NONE
    second = _reenter(
        tmp_path,
        monkeypatch,
        previous=first,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)], SENSITIVITY: [_fail(_SENSITIVITY_ITEM)]}),
    )

    assert second.checkpoint is CheckpointType.ESCALATION
    assert second.reached is True
    assert len(second.escalations.calls) == 1
    review = second.escalations.calls[0]
    assert CRAFT in str(review["context"])
    assert SENSITIVITY in str(review["context"])
    assert _CRAFT_ITEM in str(review["details"])
    assert _SENSITIVITY_ITEM in str(review["details"])
    assert CRAFT in second.context
    assert SENSITIVITY in second.context
    assert second.state.chapter_loop.step_index == FIRST_AUDIT
    assert second.state.chapter_loop.retry_budget_consumed == {
        f"ch{LEADER}-{CRAFT}": 1,
        f"ch{LEADER}-{SENSITIVITY}": 1,
    }
    assert second.state.pending_checkpoint.source == AUDIT_WAVE_SOURCE
    assert CRAFT in second.state.pending_checkpoint.failed_skills
    assert SENSITIVITY in second.state.pending_checkpoint.failed_skills
    done = second.state.chapter_loop.chapter_states[str(LEADER)].steps_done
    assert CRAFT not in done
    assert SENSITIVITY not in done

    approved = _review(project, second.state, "approve")
    accepted = approved.chapter_loop.chapter_states[str(LEADER)].audit_results.get(
        "g4_redispatch_accepted"
    )
    assert CRAFT in (accepted or [])
    assert SENSITIVITY in (accepted or [])

    third = _enter_wave(
        project,
        monkeypatch,
        chapter=LEADER,
        state=approved,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)], SENSITIVITY: [_fail(_SENSITIVITY_ITEM)]}),
    )
    assert third.wave.skills == []
    assert third.escalations.calls == []
    assert third.checkpoint is CheckpointType.NONE
    assert third.state.chapter_loop.step_index > LAST_AUDIT


def test_multi_audit_escalation_logs_each_audits_attempt_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two audits that both fail their corrective re-dispatch log one
    escalation event carrying each audit's own attempt count, not the call
    site's placeholder zero.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    first = _enter_wave(
        tmp_path,
        monkeypatch,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)], SENSITIVITY: [_fail(_SENSITIVITY_ITEM)]}),
    )
    second = _reenter(
        tmp_path,
        monkeypatch,
        previous=first,
        gate=_Gate({CRAFT: [_fail(_CRAFT_ITEM)], SENSITIVITY: [_fail(_SENSITIVITY_ITEM)]}),
    )

    events = [e for e in second.logs if e.get("event") == "chapter_step_escalation"]
    assert len(events) == 1
    assert events[0]["skills"] == [CRAFT, SENSITIVITY]
    assert events[0]["attempts"] == [2, 2]


def test_dispatch_failure_escalation_carries_the_failed_audit_and_routes_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A core audit whose dispatch keeps failing escalates through
    _handle_failure's retry-exhausted branch. The checkpoint names that audit
    and a reject with feedback lands in its own retry-feedback key.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    for rel in chapter_output_paths(LEADER, CRAFT):
        (project / rel).unlink()
    state = PipelineState.default(str(tmp_path))
    state.config.max_audit_retries = 5
    state.chapter_loop.current_chapter = LEADER
    state.chapter_loop.step_index = FIRST_AUDIT

    first = _enter_wave(tmp_path, monkeypatch, state=state, failures=frozenset({CRAFT}))
    assert first.checkpoint is CheckpointType.NONE
    second = _reenter(tmp_path, monkeypatch, previous=first, failures=frozenset({CRAFT}))
    assert second.checkpoint is CheckpointType.NONE
    third = _reenter(tmp_path, monkeypatch, previous=second, failures=frozenset({CRAFT}))

    assert third.checkpoint is CheckpointType.ESCALATION
    assert third.state.pending_checkpoint.failed_skills == [CRAFT]

    feedback = "人审反馈：craft 的派发重新跑一遍。"
    rejected = _reject_with_feedback(project, third.state, feedback)

    assert feedback in (rejected.get_retry_feedback(f"ch{LEADER}-{CRAFT}") or "")
    assert rejected.get_retry_feedback(f"ch{LEADER}-{CORE_SKILLS[0]}") is None


def test_deterministic_dispatch_failure_escalation_carries_the_failed_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deterministic dispatch failure escalates on its first entry through
    _handle_failure's zero-retry branch; the checkpoint still names the failed
    audit and a reject routes feedback to its own key.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    for rel in chapter_output_paths(LEADER, CRAFT):
        (project / rel).unlink()

    wave = _enter_wave(
        tmp_path,
        monkeypatch,
        failures=frozenset({CRAFT}),
        failure=DispatchResult(False, 2, "", "validation failed"),
    )

    assert wave.checkpoint is CheckpointType.ESCALATION
    assert wave.state.pending_checkpoint.failed_skills == [CRAFT]

    feedback = "人审反馈：craft 的输出不符合校验，请修正后重跑。"
    rejected = _reject_with_feedback(project, wave.state, feedback)

    assert feedback in (rejected.get_retry_feedback(f"ch{LEADER}-{CRAFT}") or "")
    assert rejected.get_retry_feedback(f"ch{LEADER}-{CORE_SKILLS[0]}") is None


def test_retry_budget_exhaustion_carries_the_failed_audit_and_routes_feedback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A core audit whose dispatch failures exhaust the durable retry budget
    still names that audit on the RetryExhaustedError checkpoint, so a reject
    with feedback reaches its own key instead of the first audit step's.
    """
    project = _project(tmp_path)
    _land_core_circle(project, LEADER)
    for rel in chapter_output_paths(LEADER, CRAFT):
        (project / rel).unlink()

    wave = _enter_wave(
        tmp_path,
        monkeypatch,
        failures=frozenset({CRAFT}),
        orchestrate=True,
    )

    assert wave.checkpoint is CheckpointType.ESCALATION
    assert wave.state.pending_checkpoint.failed_skills == [CRAFT]

    feedback = "人审反馈：craft 的预算用尽了，请按反馈重做。"
    rejected = _reject_with_feedback(project, wave.state, feedback)

    assert feedback in (rejected.get_retry_feedback(f"ch{LEADER}-{CRAFT}") or "")
    assert rejected.get_retry_feedback(f"ch{LEADER}-{CORE_SKILLS[0]}") is None
