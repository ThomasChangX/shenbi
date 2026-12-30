"""Spec #125: one checkpoint per queue drain — batch semantics of the re-dispatch queue.

Public seams only (zero private imports):
- ``cli.cmd_next`` performs the loop-top drain (``cli.py:525-530``). ``chapter_loop.run_chapter_step``
  (public) is stubbed to "at checkpoint", so the loop returns right after the queue and the state
  stays a genuine CHAPTER_LOOP state (``_chapter_mismatch`` keeps its meaning).
- ``cli.cmd_review`` decides the raised checkpoint — the public entry for reject / modify / approve.
- LLM dispatch and the structural gate are stubbed on their PUBLIC module attributes
  (``dispatch_helper.dispatch_skill``, ``checkpoint_flow.run_gate_g4``), as tests/support/redispatch_exit_driver.py does.
Scripted facts: a settle records the chapter text it computed from; a revision rewrites the
chapter text; derived-truth re-syncs record the live truth they read — "computed on the committed
text" is assertable.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from shenbi.orchestration import checkpoint_flow
from shenbi.pipeline import chapter_loop, cli, dispatch_helper
from shenbi.pipeline.machine import load_state, save_state, set_checkpoint
from shenbi.pipeline.state import (
    ChapterState,
    CheckpointData,
    CheckpointType,
    PipelinePhase,
    PipelineState,
)


# ----------------------------------------------------------------- helpers (alarms-file spy pattern)
def _spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, object]]]:
    seen: list[tuple[str, dict[str, object]]] = []
    for level in ("info", "warning", "error"):
        monkeypatch.setattr(
            checkpoint_flow.log, level, lambda event, _s=seen, **kw: _s.append((event, kw))
        )
    return seen


def _events(seen: list[tuple[str, dict[str, object]]], name: str) -> list[dict[str, object]]:
    return [kw for ev, kw in seen if ev == name]


def _entry(skill: str, chapter: int | None, cp: str = "per-chapter", **kw: Any) -> dict[str, Any]:
    return {
        "skill": f"shenbi-{skill}",
        "checkpoint_type": cp,
        "chapter": chapter,
        "feedback": None,
        **kw,
    }


def _project(
    tmp_path: Path,
    queue: list[dict[str, Any]],
    *,
    drafts: tuple[int, ...] = (1, 2),
    current_chapter: int = 1,
    pending: tuple[CheckpointType, int] | None = None,
    live_truth: str | None = None,
) -> Path:
    for sub in ("chapters", "truth", "plans"):
        (tmp_path / sub).mkdir()
    for n in drafts:
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text(f"T1 ch{n}\n", encoding="utf-8")
    if live_truth is not None:
        (tmp_path / "truth" / "current_state.md").write_text(live_truth, encoding="utf-8")
    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = current_chapter
    state.chapter_loop.step_index = 1  # != 0: the loop skips the trigger fan-out
    state.pending_re_dispatches = [dict(e) for e in queue]
    if pending:
        state.pending_checkpoint = CheckpointData(type=pending[0], chapter=pending[1])
    save_state(tmp_path, state)
    return tmp_path


def _next(project: Path) -> int:
    return cli.cmd_next(argparse.Namespace(project_dir=str(project)))


def _review(project: Path, decision: str, feedback: str | None = None) -> int:
    fb = None
    if feedback:
        fb = project / "feedback.txt"
        fb.write_text(feedback, encoding="utf-8")
    return cli.cmd_review(
        argparse.Namespace(
            project_dir=str(project),
            decision=decision,
            feedback=str(fb) if fb else None,
            redo_steps=None,
        )
    )


class _World:
    """Dispatch trace with scripted failures and G4 verdicts; derived resyncs record what they read."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fail: dict[tuple[str, int | None], list[str]] | None = None,
    ):
        self.calls: list[str] = []
        self.fail = {k: list(v) for k, v in (fail or {}).items()}
        self.g4: list[dict[str, Any]] = []
        self.seen: dict[str, str | None] = {}
        monkeypatch.setattr(dispatch_helper, "dispatch_skill", self._dispatch)
        monkeypatch.setattr(checkpoint_flow, "run_gate_g4", self._g4)
        monkeypatch.setattr(chapter_loop, "run_chapter_step", lambda state, pd: True)

    def _g4(self, *a: Any, **k: Any) -> dict[str, Any]:
        return self.g4.pop(0) if self.g4 else {"status": "PASS", "must_fix": []}

    def _dispatch(
        self, skill: str, project_dir: str, prompt: str, uses_staging: bool = False, **kw: Any
    ):
        pd = Path(project_dir)
        ch = (
            int(prompt.split("[Chapter ")[1].split("]", maxsplit=1)[0])
            if "[Chapter " in prompt
            else None
        )
        self.calls.append(f"{skill}@{ch}")
        seq = self.fail.get((skill, ch))
        if seq and seq.pop(0) == "FAIL":
            return SimpleNamespace(success=False, stderr="truncated", returncode=1)
        if skill == "shenbi-state-settling" and ch is not None:
            base = (pd / "chapters" / f"chapter-{ch}.md").read_text(encoding="utf-8").strip()
            (pd / "staging" / "truth").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "truth" / "current_state.md").write_text(
                f"SETTLE ch{ch} base={base}\n", encoding="utf-8"
            )
        elif skill == "shenbi-chapter-planning" and ch is not None:
            (pd / "staging" / "plans").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "plans" / f"chapter-{ch}-plan.md").write_text(
                f"PLAN ch{ch}\n", encoding="utf-8"
            )
        elif skill == "shenbi-chapter-revision" and ch is not None:
            (pd / "chapters" / f"chapter-{ch}.md").write_text(f"T2 ch{ch}\n", encoding="utf-8")
        elif skill.removeprefix("shenbi-") in (
            "relationship-map",
            "foreshadowing-resolve",
            "pacing-design",
        ):
            live = pd / "truth" / "current_state.md"
            self.seen[skill.removeprefix("shenbi-")] = (
                live.read_text(encoding="utf-8").strip() if live.exists() else None
            )
        return SimpleNamespace(success=True, stderr="", returncode=0)

    def since(self, mark: int) -> list[str]:
        return self.calls[mark:]


def _queue(project: Path) -> list[str]:
    return [
        f"{e['skill'].replace('shenbi-', '')}@{e.get('chapter')}"
        + (f"[{e['deferred_reason']}]" if e.get("deferred_reason") else "")
        for e in load_state(project).pending_re_dispatches
    ]


def _pending(project: Path) -> str:
    return load_state(project).pending_checkpoint.type.value


def _context(project: Path) -> str:
    return load_state(project).pending_checkpoint.context or ""


def _read(project: Path, rel: str) -> str | None:
    p = project / rel
    return p.read_text(encoding="utf-8").strip() if p.exists() else None


# ----------------------------------------------------------------- rule 1: defer after a raise
@pytest.mark.parametrize(
    ("first", "second", "first_cp", "second_cp", "first_live", "second_live", "first_context"),
    [
        (
            "state-settling",
            "chapter-planning",
            "state-settle",
            "chapter-memo",
            "truth/current_state.md",
            "plans/chapter-2-plan.md",
            "Re-settlement after chapter 1 revision — review the staged truth increments before the chapter closes",
        ),
        (
            "chapter-planning",
            "state-settling",
            "chapter-memo",
            "state-settle",
            "plans/chapter-1-plan.md",
            "truth/current_state.md",
            "Re-planned chapter 1 after a review redo — review the staged chapter plan before the chapter resumes",
        ),
    ],
)
def test_two_raisers_each_get_their_own_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    first,
    second,
    first_cp,
    second_cp,
    first_live,
    second_live,
    first_context,
) -> None:
    """Shape A: the FIRST entry's checkpoint owns the batch; the second waits its turn."""
    cp = "state-settle" if first == "state-settling" else "chapter-memo"
    project = _project(tmp_path, [_entry(first, 1, cp), _entry(second, 2)])
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)

    assert _next(project) == 0
    assert _pending(project) == first_cp  # HEAD: the second entry's checkpoint
    assert world.calls == [f"shenbi-{first}@1"]  # HEAD: both dispatched
    assert _queue(project) == [f"{second}@2[checkpoint_raised]"]  # HEAD: queue emptied
    assert len(_events(seen, "re_dispatch_deferred")) == 1
    assert (
        load_state(project).pending_checkpoint.context == first_context
    )  # raise context unchanged
    assert _events(seen, "staging_marked_orphans_cleared") == []

    assert _review(project, "approve") == 0
    assert _read(project, first_live) is not None
    m = len(world.calls)
    assert _next(project) == 0
    assert _pending(project) == second_cp
    assert world.since(m) == [f"shenbi-{second}@2"]
    assert _queue(project) == []
    assert _review(project, "approve") == 0
    assert _read(project, second_live) is not None and _read(project, first_live) is not None
    assert _events(seen, "staging_marked_orphans_cleared") == []
    assert _next(project) == 0 and _pending(project) == "none"


def test_deferred_only_batch_never_raises_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deferred entries must not enter ``remaining``: a false ESCALATION would overwrite the raise."""
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2, "chapter-memo"),
            _entry("pacing-design", None, "chapter-memo"),
        ],
    )
    _World(monkeypatch)
    assert _next(project) == 0
    assert _pending(project) == "state-settle"  # not "escalation"
    assert _queue(project) == [
        "chapter-planning@2[checkpoint_raised]",
        "pacing-design@None[checkpoint_raised]",
    ]


def test_three_entries_advance_one_checkpoint_per_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2, "chapter-memo"),
            _entry("pacing-design", None, "chapter-memo"),
        ],
    )
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "chapter-memo"
    assert world.calls == ["shenbi-state-settling@1", "shenbi-chapter-planning@2"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.calls == [
        "shenbi-state-settling@1",
        "shenbi-chapter-planning@2",
        "shenbi-pacing-design@None",
    ]
    assert _queue(project) == []


def test_deferred_reason_cleared_when_entry_executes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deferred raiser that fails on its own round must not keep a stale deferred_reason."""
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2, "chapter-memo"),
        ],
    )
    _World(monkeypatch, fail={("shenbi-chapter-planning", 2): ["FAIL"]})
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert _review(project, "approve") == 0
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert _queue(project) == ["chapter-planning@2"]  # no stale [checkpoint_raised]


# ----------------------------------------------------------------- rule 2: stop the batch after a failure
def test_failure_before_raiser_defers_raiser_and_keeps_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shape B: settle must not compute truth for a chapter whose revision has not landed."""
    project = _project(
        tmp_path, [_entry("chapter-revision", 1), _entry("state-settling", 1)], current_chapter=2
    )
    seen = _spy(monkeypatch)
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})

    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == ["shenbi-chapter-revision@1"]  # HEAD: settle dispatched too
    assert not (
        project / "staging" / "truth" / "current_state.md"
    ).exists()  # HEAD: staged T1 truth
    assert _queue(project) == ["chapter-revision@1", "state-settling@1[prior_failure]"]
    assert (  # the held raiser is named, with the "will be reviewed" wording
        "已顺延的升检查点条目 shenbi-state-settling@ch1 将在队列排空后各自提请人审"
        in _context(project)
    )
    assert _review(project, "approve") == 0
    m = len(world.calls)
    assert _next(project) == 0
    assert _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-chapter-revision@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert (
        _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"
    )  # HEAD: never committed
    assert _read(project, "chapters/chapter-1.md") == "T2 ch1"
    assert _events(seen, "staging_marked_orphans_cleared") == []
    assert _queue(project) == [] and not (project / "staging").exists()


def test_dropped_predecessor_lets_settle_run_on_unchanged_chapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cap-dropped revision is a failure too; the settle then runs on the UNCHANGED text — which is correct."""
    project = _project(
        tmp_path,
        [_entry("chapter-revision", 1, attempts=2), _entry("state-settling", 1)],
        current_chapter=2,
    )
    _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0 and _pending(project) == "escalation"
    assert _queue(project) == ["state-settling@1[prior_failure]"]  # revision dropped at cap
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T1 ch1"


def test_unrelated_failure_still_holds_a_raiser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(b-prime) The raiser sits in ANOTHER group than the failing entry — rule 2 stops the batch regardless."""
    project = _project(
        tmp_path,
        [_entry("relationship-map", 2, "state-settle"), _entry("state-settling", 1)],
        current_chapter=3,
    )
    world = _World(monkeypatch, fail={("shenbi-relationship-map", 2): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"  # HEAD: settle raised over the failure
    assert world.calls == ["shenbi-relationship-map@2"]  # HEAD: settle dispatched too
    assert not (project / "staging" / "truth" / "current_state.md").exists()
    assert _queue(project) == ["relationship-map@2", "state-settling@1[prior_failure]"]
    assert _review(project, "approve") == 0
    m = len(world.calls)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-relationship-map@2", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T1 ch1"


@pytest.mark.parametrize("kind", ["dispatch-fail", "g4-must-fix", "draft-missing"])
def test_every_failure_kind_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    if kind == "dispatch-fail":
        project = _project(
            tmp_path,
            [_entry("chapter-revision", 1), _entry("state-settling", 2)],
            current_chapter=3,
        )
        world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
        expect_queue = ["chapter-revision@1", "state-settling@2[prior_failure]"]
    elif kind == "g4-must-fix":
        project = _project(
            tmp_path,
            [
                _entry("state-settling", 1, "state-settle"),
                _entry("chapter-planning", 2, "chapter-memo"),
            ],
        )
        world = _World(monkeypatch)
        world.g4 = [{"status": "FAIL", "must_fix": ["G4.ss.missing_evidence: x"]}]
        expect_queue = ["state-settling@1", "chapter-planning@2[prior_failure]"]
    else:  # draft-missing: the dropped entry and the held-back raiser target DIFFERENT chapters
        project = _project(
            tmp_path,
            [_entry("chapter-revision", 1), _entry("state-settling", 2)],
            drafts=(2,),
            current_chapter=3,
        )
        world = _World(monkeypatch)
        expect_queue = ["state-settling@2[prior_failure]"]
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert _queue(project) == expect_queue
    assert "。。" not in _context(project)  # the appended sentence never doubles a period
    if kind == "draft-missing":
        # the "阻断原因" clause carries no terminal period: the appended sentence must still start clean
        assert (
            "。 已顺延的升检查点条目 shenbi-state-settling@ch2 将在队列排空后各自提请人审。"
            in _context(project)
        )
    assert (
        "shenbi-state-settling@2" not in world.calls
        and "shenbi-chapter-planning@2" not in world.calls
    )


def test_failure_holds_unrelated_entries_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 2 is a full stop: an entry from another group waits behind a failure as well."""
    project = _project(
        tmp_path,
        [
            _entry("chapter-revision", 1),
            _entry("state-settling", 1),
            _entry("relationship-map", 2, "state-settle"),
        ],
        current_chapter=3,
    )
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == ["shenbi-chapter-revision@1"]  # HEAD: three dispatched
    assert _queue(project) == [
        "chapter-revision@1",
        "state-settling@1[prior_failure]",
        "relationship-map@2[prior_failure]",
    ]


@pytest.mark.parametrize("decision", ["reject", "modify"])
def test_escalation_decision_keeps_deferred_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    """ESCALATION reject / modify do not touch the queue: the deferred raiser stays for the next drain."""
    project = _project(
        tmp_path, [_entry("chapter-revision", 1), _entry("state-settling", 1)], current_chapter=2
    )
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0 and _pending(project) == "escalation"
    assert _review(project, decision, feedback="tighten pacing") == 0
    assert _pending(project) == "none"
    assert _queue(project) == ["chapter-revision@1", "state-settling@1[prior_failure]"]
    m = len(world.calls)
    assert _next(project) == 0
    assert _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-chapter-revision@1", "shenbi-state-settling@1"]


# ----------------------------------------------------------------- rule 3: causal order at the consumer
@pytest.mark.parametrize("decision", ["reject", "modify"])
def test_per_chapter_decision_puts_revision_before_queued_settle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    """Shape C: the audit-routed settle is already queued when PER_CHAPTER is decided."""
    project = _project(
        tmp_path,
        [_entry("state-settling", 1)],
        current_chapter=2,
        pending=(CheckpointType.PER_CHAPTER, 1),
    )
    assert _review(project, decision, feedback="tighten the ending") == 0
    assert _queue(project) == [
        "state-settling@1",
        "chapter-revision@1",
    ]  # enqueue is unchanged on disk
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == [
        "shenbi-chapter-revision@1",
        "shenbi-state-settling@1",
    ]  # HEAD: settle first
    reordered = _events(seen, "re_dispatch_causal_reordered")
    assert len(reordered) == 1 and reordered[0]["groups"] == ["per-chapter@ch1"]
    assert _review(project, "approve") == 0
    assert (
        _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"
    )  # HEAD: base=T1, silent
    assert _queue(project) == []


def test_per_chapter_decision_with_failing_revision_escalates_before_settle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(
        tmp_path,
        [_entry("state-settling", 1)],
        current_chapter=2,
        pending=(CheckpointType.PER_CHAPTER, 1),
    )
    assert _review(project, "reject", feedback="tighten the ending") == 0
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"  # HEAD: settle raised over the failure
    assert world.calls == ["shenbi-chapter-revision@1"]
    assert _queue(project) == ["chapter-revision@1", "state-settling@1[prior_failure]"]
    assert _review(project, "approve") == 0
    m = len(world.calls)  # the retry lands first; the settle only then gets its turn
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-chapter-revision@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"


def test_in_flight_inverted_queue_is_normalised_at_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queue HEAD wrote before the upgrade ([settle, revision]) is corrected at the first drain."""
    project = _project(
        tmp_path, [_entry("state-settling", 1), _entry("chapter-revision", 1)], current_chapter=2
    )
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == [
        "shenbi-chapter-revision@1",
        "shenbi-state-settling@1",
    ]  # HEAD: settle first
    reordered = _events(seen, "re_dispatch_causal_reordered")
    assert len(reordered) == 1 and reordered[0]["groups"] == ["per-chapter@ch1"]
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"


# ----------------------------------------------------------------- derived resyncs never run ahead of their producer
_DERIVED_QUEUE = [
    _entry("state-settling", 1, "state-settle"),
    _entry("relationship-map", 1, "state-settle"),
    _entry("foreshadowing-resolve", 1, "state-settle"),
]


@pytest.mark.parametrize("decision", ["reject", "modify"])
def test_redo_of_rejected_settle_lands_before_derived_resyncs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    """(f) success branch: the mismatch redo is normalised ahead of the deferred resyncs."""
    project = _project(tmp_path, _DERIVED_QUEUE, current_chapter=5, live_truth="OLD-TRUTH")
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == [
        "shenbi-state-settling@1"
    ]  # HEAD: three dispatched, resyncs read OLD-TRUTH
    assert world.seen == {}
    assert _review(project, decision, feedback="fix rows") == 0
    assert _queue(project) == [
        "relationship-map@1[checkpoint_raised]",
        "foreshadowing-resolve@1[checkpoint_raised]",
        "state-settling@1",
    ]
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.calls[-2:] == ["shenbi-relationship-map@1", "shenbi-foreshadowing-resolve@1"]
    assert world.seen == {
        "relationship-map": "SETTLE ch1 base=T1 ch1",
        "foreshadowing-resolve": "SETTLE ch1 base=T1 ch1",
    }


def test_failed_settle_holds_derived_resyncs_until_it_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(f) failure branch: resyncs must not read the pre-redo truth while the settle is failing."""
    project = _project(tmp_path, _DERIVED_QUEUE, current_chapter=5, live_truth="OLD-TRUTH")
    world = _World(monkeypatch, fail={("shenbi-state-settling", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == ["shenbi-state-settling@1"]  # HEAD: resyncs dispatched on OLD-TRUTH
    assert world.seen == {}
    assert _queue(project) == [
        "state-settling@1",
        "relationship-map@1[prior_failure]",
        "foreshadowing-resolve@1[prior_failure]",
    ]
    assert (
        "已顺延条目 shenbi-relationship-map@ch1、shenbi-foreshadowing-resolve@ch1 将在队列排空后执行"
        in _context(project)
    )
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.seen == {
        "relationship-map": "SETTLE ch1 base=T1 ch1",
        "foreshadowing-resolve": "SETTLE ch1 base=T1 ch1",
    }


def test_dropped_settle_lets_resyncs_recompute_on_live_truth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(f) dropped branch: the redo never happened, so the resyncs recompute from the live truth — and say so."""
    project = _project(
        tmp_path,
        [dict(_DERIVED_QUEUE[0], attempts=2), *_DERIVED_QUEUE[1:]],
        current_chapter=5,
        live_truth="OLD-TRUTH",
    )
    world = _World(monkeypatch, fail={("shenbi-state-settling", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == [
        "shenbi-state-settling@1"
    ]  # HEAD: resyncs ran before the ESCALATION was decided
    assert _queue(project) == [
        "relationship-map@1[prior_failure]",
        "foreshadowing-resolve@1[prior_failure]",
    ]
    assert "将在队列排空后执行" in _context(project)
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.calls[-2:] == ["shenbi-relationship-map@1", "shenbi-foreshadowing-resolve@1"]
    assert world.seen == {"relationship-map": "OLD-TRUTH", "foreshadowing-resolve": "OLD-TRUTH"}


# ----------------------------------------------------------------- dedup / unknown
def test_reject_ping_pong_never_duplicates_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2, "chapter-memo"),
        ],
        current_chapter=5,
    )
    world = _World(monkeypatch)
    rounds = (
        ("state-settle", "shenbi-state-settling@1"),
        ("chapter-memo", "shenbi-chapter-planning@2"),
    ) * 3
    for expected_pending, call in rounds:
        before = len(world.calls)
        assert _next(project) == 0
        assert _pending(project) == expected_pending  # HEAD: both dispatched, the second wins
        assert world.since(before) == [call]
        assert _review(project, "reject", feedback="again") == 0
        skills = [e["skill"] for e in load_state(project).pending_re_dispatches]
        assert sorted(skills) == [
            "shenbi-chapter-planning",
            "shenbi-state-settling",
        ]  # two, never a duplicate


@pytest.mark.parametrize("after", ["raise", "failure"])
def test_unknown_entry_never_survives_a_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after: str
) -> None:
    """Current HEAD contract kept: unknown-type entries are skipped in the drain that meets them."""
    bogus = _entry("no-such-skill", 7, "no-such-type")
    if after == "raise":
        project = _project(tmp_path, [_entry("state-settling", 1, "state-settle"), bogus])
        _World(monkeypatch)
        expect_queue: list[str] = []
    else:
        project = _project(tmp_path, [_entry("chapter-revision", 1), bogus], current_chapter=2)
        _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
        expect_queue = ["chapter-revision@1"]
    assert _next(project) == 0
    assert _queue(project) == expect_queue


def test_stale_rejected_settle_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 2 counts the pre-settle stale rejection as a failure too (the fifth failure branch)."""
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2, "chapter-memo"),
        ],
    )
    st = load_state(project)
    st.chapter_loop.chapter_states["1"] = ChapterState(declarations_stale=True)
    save_state(project, st)
    (project / "genre-config.json").write_text(
        '{"market_params": {"stale_declarations": {"shadow": false}}}', encoding="utf-8"
    )
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "escalation"  # HEAD: planning dispatched
    assert world.calls == []
    assert _queue(project) == ["state-settling@1", "chapter-planning@2[prior_failure]"]


# ----------------------------------------------------------------- rule 4: the slot guard (natural path)
def test_step_raised_escalation_holds_the_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shape E: a step raises ESCALATION and lets the loop continue with a queued raiser behind it."""
    project = _project(tmp_path, [], current_chapter=2)
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)

    def step(state: PipelineState, pd: Path) -> bool:
        # mirrors chapter_loop.py:3456-3467 -> :4878 -> :2772
        set_checkpoint(state, CheckpointType.ESCALATION, chapter=1, context="resonance_pending")
        state.pending_re_dispatches.append(_entry("state-settling", 1))
        return False

    monkeypatch.setattr(chapter_loop, "run_chapter_step", step)
    assert _next(project) == 0
    st = load_state(project)
    assert st.pending_checkpoint.type == CheckpointType.ESCALATION  # HEAD: state-settle
    assert st.pending_checkpoint.context == "resonance_pending"
    assert _queue(project) == [
        "state-settling@1"
    ]  # order intact: the guard hit before normalisation
    assert world.calls == []
    assert len(_events(seen, "re_dispatch_deferred_by_checkpoint")) == 1
    assert _events(seen, "re_dispatch_causal_reordered") == []
    # the human decides the ESCALATION first; the raiser gets its turn afterwards
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1"]
