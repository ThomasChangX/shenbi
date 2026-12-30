"""Audit products have a validity floor: an empty, too short, mis-shaped or
unreadable product is not a completion.

``audit_products_complete`` judges an on-disk product by more than its
existence. A markdown report with fewer characters than the generic gate's
floor (``G4.gen.too_short``, whitespace stripped) is no report; a
classification input JSON that is not a non-empty list of objects each
carrying a pattern is no input; a file that cannot be read as text is no
product. One judgement serves the audit wave's completion filter, its read
pre-check and the boundary circle, so each of them sends the skill back to
dispatch — and the wave's close, which accumulates the classification input,
refuses the same shapes over the same rule and logs a warning instead of
raising.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import pytest
from structlog.testing import capture_logs

import shenbi.pipeline.parallel_dispatch as pd
from shenbi.gates.g4 import generic
from shenbi.pipeline import audit_layer as al
from shenbi.pipeline import chapter_loop as cl
from shenbi.pipeline.audit_layer import (
    audit_report_paths,
    audit_suffix,
    chapter_output_paths,
    run_audit_layer,
)
from shenbi.pipeline.crash_recovery import reset_emergency_state
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.parallel_dispatch import ReviewTask
from shenbi.pipeline.state import CheckpointType, PipelineState

PATCH_DISPATCH = "shenbi.pipeline.audit_layer.dispatch_skill"
PATCH_G4 = "shenbi.pipeline.audit_layer.run_gate_g4"
LEADER = 7
#: A chapter-pattern milestone: the skill fires every 6th chapter.
MILESTONE = 12
PATTERN = "shenbi-chapter-pattern"
CRAFT = "shenbi-review-group-craft"
RESONANCE = "shenbi-review-resonance"
#: The core circle's six fixed audits, in step order.
CORE_SKILLS = tuple(s.skill for s in cl.CHAPTER_STEPS if s.is_audit)
FIRST_AUDIT = next(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)
LAST_AUDIT = max(i for i, s in enumerate(cl.CHAPTER_STEPS) if s.is_audit)

#: A report that owes nothing: past the floor, with no verdict against it.
CLEAN_REPORT = (
    "# 审计报告\n\n## 判定\n\n通过。逐项核对如下：设定一致、人物动机成立、"
    "对白自然、节奏在带内、与章备忘相符，未发现需要修订的问题。\n"
)
PATTERN_REPORT = ("# 章节模式分析\n\n" + "近十章模式分布健康，无连续超限。" * 4).encode()
#: A pattern report past the floor that carries a hard finding.
PATTERN_BLOCKING_REPORT = (
    "# 章节模式分析\n\n- [BLOCKING] 第 3、9 章同为决战型，连用超限。\n"
    "建议下一章改用揭示型，打破连用。\n"
).encode()
PATTERN_INPUT = '[{"num": 12, "pattern": "决战"}]'.encode()
STARVED_REPORT = "**判定**: 待补（正文未提供）\n".encode()
#: Reports that are no report: nothing, whitespace, or a bare verdict line.
EMPTY_REPORT = b""
BLANK_REPORT = b" \n\t\n"
SHORT_REPORT = "## 判定: 通过\n".encode()
#: A report cut off inside a multi-byte character (a crash during the write).
TRUNCATED_REPORT = "审计报告\n审".encode()[:-1]
#: Reports on disk that the judge holds, by what is wrong with them.
DAMAGED_REPORTS = {
    "empty": EMPTY_REPORT,
    "blank": BLANK_REPORT,
    "short": SHORT_REPORT,
    "truncated": TRUNCATED_REPORT,
}
#: Classification inputs that decode but leave the accumulation nothing it
#: can write: no entry, an entry without a pattern, a blank pattern. These
#: fall between a "list of objects" rule and what the reader needs.
UNUSABLE_INPUTS = {
    "empty-list": b"[]",
    "entry-without-pattern": b'[{"num": 12}]',
    "blank-pattern": b'[{"num": 12, "pattern": ""}]',
}
#: Classification inputs that are no input: cut off inside a character, not
#: JSON, JSON of another shape, or one the accumulation cannot write.
BAD_INPUTS = {
    "truncated": b'[{"num": 12, "pattern": "' + "决".encode()[:-1],
    "not-json": b"not json",
    "keyed-object": b'{"scenes": []}',
    "object": '{"num": 12, "pattern": "决战"}'.encode(),
    "list-of-scalars": b"[1, 2]",
    "list-of-lists": b'[["a"]]',
    "string": '"决战"'.encode(),
    "null": b"null",
    **UNUSABLE_INPUTS,
}
#: The no-inputs that decode: what the shape rule itself has to refuse. The
#: other two are named unparseable on both sides before the rule is asked.
DECODED_BAD_INPUTS = {k: v for k, v in BAD_INPUTS.items() if k not in ("truncated", "not-json")}

FIXTURE_AUDITS = Path(__file__).resolve().parents[1] / "fixtures" / "audits"
#: The real reports kept on record: every ``.md`` there but the provenance note.
REAL_REPORTS = sorted(p.name for p in FIXTURE_AUDITS.glob("*.md") if p.name != "PROVENANCE.md")
#: The one of them whose verdict says the audit ran without its inputs.
STARVED_FIXTURE = "chapter-2-memo-compliance.md"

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


def _land_pattern_products(
    project: Path,
    chapter: int,
    *,
    report: bytes = PATTERN_REPORT,
    pattern_input: bytes = PATTERN_INPUT,
) -> None:
    """Write what one chapter-pattern dispatch owes for *chapter*."""
    products = {
        "outline/chapter_patterns.md": report,
        f"context/chapter-pattern-input-{chapter}.json": pattern_input,
    }
    for rel, content in products.items():
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


class _FakeDispatch:
    """Stands in for ``dispatch_skill`` under one name.

    Accepts the keyword form the concurrent wave and the serial dispatcher
    call it in and the positional form the boundary circle calls it in.
    Records every call and lands what a real dispatch of this bundle writes:
    each chapter's own report, a follower's only when the bundle has one. The
    classification input lands as *input* says, so a test can have the
    dispatch leave a damaged input in place.
    """

    def __init__(self, *, chapters: tuple[int, ...], pattern_input: bytes = PATTERN_INPUT) -> None:
        self.chapters = chapters
        self.pattern_input = pattern_input
        self.skills: list[str] = []

    def __call__(self, *args: object, **kwargs: object) -> DispatchResult:
        skill = str(args[0] if args else kwargs["skill"])
        project_dir = Path(str(args[1] if len(args) > 1 else kwargs["project_dir"]))
        self.skills.append(skill)
        if skill == PATTERN:
            _land_pattern_products(project_dir, self.chapters[0], pattern_input=self.pattern_input)
        else:
            for n in self.chapters:
                _land(project_dir, n, skill)
        return DispatchResult(True, 0, "", "")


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
    chapter: int,
    missing_reads: Callable[..., list[str]] | None = _no_gap,
    pattern_input: bytes = PATTERN_INPUT,
) -> _Wave:
    """Enter the audit wave through the public entry with every boundary that
    leaves the process stubbed.

    The concurrent wave, the serial dispatcher and the retry wrapper run for
    real; the two dispatch names (the wave's and the boundary circle's) are
    replaced by recorders, and so are the two G4 names. The read pre-check
    reports what *missing_reads* returns for each skill it interrogates;
    ``None`` leaves the real ``missing_audit_reads`` in place.
    """
    state = PipelineState.default(str(project))
    state.chapter_loop.current_chapter = chapter
    state.chapter_loop.step_index = FIRST_AUDIT
    wave = _FakeDispatch(
        chapters=tuple(cl.bundle_chapters(project, chapter)), pattern_input=pattern_input
    )
    boundary = _FakeDispatch(chapters=(chapter,), pattern_input=pattern_input)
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


def _escalation(wave: _Wave) -> str | None:
    """The context of the ESCALATION checkpoint the entry raised, else None."""
    cp = wave.state.pending_checkpoint
    return (cp.context or "") if cp.type is CheckpointType.ESCALATION else None


# ---------------------------------------------------------------------------
# The judge: what an on-disk product has to be to count
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("report", DAMAGED_REPORTS.values(), ids=DAMAGED_REPORTS)
def test_a_report_that_is_no_report_is_not_a_product(tmp_path: Path, report: bytes) -> None:
    """Nothing in the file, whitespace only, a bare verdict line, or a file cut
    off inside a character: on disk, and no product.
    """
    (tmp_path / "audits").mkdir()
    rel = f"audits/chapter-{LEADER}-texture.md"
    (tmp_path / rel).write_bytes(report)

    assert cl.audit_products_complete(tmp_path, [rel]) is False


def test_a_report_past_the_floor_with_nothing_against_it_is_a_product(tmp_path: Path) -> None:
    (tmp_path / "audits").mkdir()
    rel = f"audits/chapter-{LEADER}-texture.md"
    (tmp_path / rel).write_bytes(CLEAN_REPORT.encode())

    assert cl.audit_products_complete(tmp_path, [rel]) is True


def test_a_report_past_the_floor_whose_verdict_is_starved_is_no_product(tmp_path: Path) -> None:
    """Long enough to clear the floor: held by its verdict, as before."""
    (tmp_path / "audits").mkdir()
    rel = f"audits/chapter-{LEADER}-texture.md"
    (tmp_path / rel).write_bytes(CLEAN_REPORT.encode() + STARVED_REPORT)

    assert cl.audit_products_complete(tmp_path, [rel]) is False


def test_the_floor_is_the_generic_gates_own_number(tmp_path: Path) -> None:
    """One number for both: at the boundary, a report the generic gate fails as
    too short is the report the judge holds, and one character more satisfies
    both.
    """
    # chapter_loop binds the gate's own constant; the ignore covers reading a
    # non-re-exported import.
    assert (
        cl.GENERIC_MIN_MD_CHARS  # pyright: ignore[reportPrivateImportUsage]
        is generic.GENERIC_MIN_MD_CHARS
    )
    assert generic.GENERIC_MIN_MD_CHARS == 50
    (tmp_path / "audits").mkdir()
    report = tmp_path / "audits" / f"chapter-{LEADER}-texture.md"
    for size in (generic.GENERIC_MIN_MD_CHARS - 1, generic.GENERIC_MIN_MD_CHARS):
        report.write_text("字" * size, encoding="utf-8")
        complete = cl.audit_products_complete(tmp_path, [f"audits/{report.name}"])
        gate = json.loads(generic.g4_generic_generative([str(report)]))
        too_short = [
            item for item in gate.get("must_fix", []) if item.startswith("G4.gen.too_short:")
        ]
        assert complete is (size == generic.GENERIC_MIN_MD_CHARS)
        assert (gate["status"] == "PASS") is complete
        assert bool(too_short) is not complete


@pytest.mark.parametrize("name", REAL_REPORTS)
def test_a_real_report_on_record_clears_the_floor(tmp_path: Path, name: str) -> None:
    """Every real report kept under the fixture dir is a valid product where it
    sits — the floor is below the shortest of them — except the one whose
    verdict is starved: that one is held by its verdict, not by its length.
    """
    assert len(REAL_REPORTS) == 16
    (tmp_path / "audits").mkdir()
    shutil.copy(FIXTURE_AUDITS / name, tmp_path / "audits" / name)

    assert cl.audit_products_complete(tmp_path, [f"audits/{name}"]) is (name != STARVED_FIXTURE)


@pytest.mark.parametrize("pattern_input", BAD_INPUTS.values(), ids=BAD_INPUTS)
def test_a_classification_input_that_is_no_input_is_not_a_product(
    tmp_path: Path, pattern_input: bytes
) -> None:
    """Cut off inside a character, not JSON, or JSON that is not a list of
    objects: on disk, and no product.
    """
    _land_pattern_products(tmp_path, MILESTONE, pattern_input=pattern_input)

    assert cl.audit_products_complete(tmp_path, chapter_output_paths(MILESTONE, PATTERN)) is False


def test_another_json_product_is_held_to_being_json(tmp_path: Path) -> None:
    """The list-of-objects shape is what the classification input's reader
    assumes; another JSON product is a product as long as it is JSON.
    """
    rel = "context/another-input-12.json"
    (tmp_path / "context").mkdir()
    (tmp_path / rel).write_text('{"scenes": []}', encoding="utf-8")
    assert cl.audit_products_complete(tmp_path, [rel]) is True

    (tmp_path / rel).write_text("not json", encoding="utf-8")
    assert cl.audit_products_complete(tmp_path, [rel]) is False


@pytest.mark.parametrize("pattern_input", DECODED_BAD_INPUTS.values(), ids=DECODED_BAD_INPUTS)
def test_the_judge_and_the_reader_share_one_shape_rule(pattern_input: bytes) -> None:
    """One rule for both sides. Every input the judge holds, the
    accumulation's own predicate refuses as well; the valid input satisfies
    both. The two inputs that do not decode are out of the predicate's
    reach on both sides: each side names them unparseable before asking.
    """
    from shenbi.pipeline.helper_injection import is_classification_payload

    assert is_classification_payload(json.loads(PATTERN_INPUT)) is True
    assert is_classification_payload(json.loads(pattern_input)) is False


@pytest.mark.parametrize("pattern_input", UNUSABLE_INPUTS.values(), ids=UNUSABLE_INPUTS)
def test_the_reader_leaves_an_input_it_cannot_write_alone(
    tmp_path: Path, pattern_input: bytes
) -> None:
    """No entry, an entry without a pattern, a blank pattern: the
    accumulation writes no row and names the payload malformed once — the
    same refusal the judge makes, not a second shape rule of its own.
    """
    from shenbi.pipeline.helper_injection import accumulate_pattern_classification

    with capture_logs() as logs:
        accumulate_pattern_classification(tmp_path, MILESTONE, json.loads(pattern_input))

    assert [e["event"] for e in logs] == ["pattern_classification_payload_malformed"]
    assert not (tmp_path / "truth" / "chapter_patterns.md").exists()


def test_every_damaged_product_is_read_and_logged_in_one_judgement(tmp_path: Path) -> None:
    """Both of chapter-pattern's products are damaged. The judgement reads
    to the end: each product is judged and each logs its own warning, so one
    look at the log names every product to fix.
    """
    _land_pattern_products(
        tmp_path, MILESTONE, report=SHORT_REPORT, pattern_input=BAD_INPUTS["truncated"]
    )

    with capture_logs() as logs:
        complete = cl.audit_products_complete(tmp_path, chapter_output_paths(MILESTONE, PATTERN))

    assert complete is False
    assert sorted(e["event"] for e in logs) == [
        "audit_product_too_short",
        "audit_product_unreadable",
    ]


# ---------------------------------------------------------------------------
# The audit wave: a skill whose product is no product is dispatched again
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("damage", DAMAGED_REPORTS)
def test_reentry_dispatches_only_the_audit_whose_report_is_no_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    """A singleton wave at chapter 7 with all six audits' reports on disk, one
    dimension report of group-craft damaged: the wave re-dispatches that audit
    once and the other five not at all, then closes.
    """
    _land_core_circle(tmp_path, LEADER)
    (tmp_path / chapter_output_paths(LEADER, CRAFT)[0]).write_bytes(DAMAGED_REPORTS[damage])

    wave = _enter_wave(tmp_path, monkeypatch, chapter=LEADER)

    assert wave.wave.skills == [CRAFT]
    assert wave.state.chapter_loop.step_index > LAST_AUDIT


@pytest.mark.parametrize("damage", DAMAGED_REPORTS)
def test_precheck_counts_an_audit_whose_report_is_no_report_among_the_dispatches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    """The pre-check sees group-craft going to dispatch — also when its report
    cannot be read — and asks for its reads: the chapter draft is missing, so
    the wave is held at an ESCALATION checkpoint before anything is dispatched.
    """
    _land_core_circle(tmp_path, LEADER)
    (tmp_path / chapter_output_paths(LEADER, CRAFT)[0]).write_bytes(DAMAGED_REPORTS[damage])

    wave = _enter_wave(tmp_path, monkeypatch, chapter=LEADER, missing_reads=None)

    context = _escalation(wave)
    assert context is not None
    assert CRAFT in context
    assert f"chapters/chapter-{LEADER}.md" in context
    assert wave.wave.skills == []
    assert wave.state.chapter_loop.step_index == FIRST_AUDIT


def test_serial_reviews_dispatch_a_member_whose_report_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-resonance rides the serial dispatcher; its report on disk is cut
    off inside a character. The member is dispatched, and nothing raises.
    """
    _land(tmp_path, LEADER, RESONANCE, TRUNCATED_REPORT)
    fake = _FakeDispatch(chapters=(LEADER,))
    monkeypatch.setattr(pd, "dispatch_skill", fake)
    task = ReviewTask(
        skill=RESONANCE,
        project_dir=tmp_path,
        prompt="Execute review",
        output_path=f"audits/chapter-{LEADER}-{audit_suffix(RESONANCE)}.md",
        output_paths=audit_report_paths(LEADER, RESONANCE),
    )

    results = cl.dispatch_serial_reviews([task], tmp_path)

    assert fake.skills == [RESONANCE]
    assert [r.success for r in results] == [True]


# ---------------------------------------------------------------------------
# The boundary circle: the same judgement over chapter-pattern's products
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "report",
    [EMPTY_REPORT, BLANK_REPORT, SHORT_REPORT, TRUNCATED_REPORT],
    ids=["empty", "blank", "short", "truncated"],
)
def test_boundary_circle_dispatches_over_a_report_that_is_no_report(
    tmp_path: Path, report: bytes
) -> None:
    """Chapter 12 owes chapter-pattern a report: what sits at its path is no
    report, so the skill is dispatched once.
    """
    _land_pattern_products(tmp_path, MILESTONE, report=report)
    with patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched:
        run_audit_layer(tmp_path, MILESTONE, {})

    assert dispatched.call_count == 1


@pytest.mark.parametrize("pattern_input", BAD_INPUTS.values(), ids=BAD_INPUTS)
def test_boundary_circle_dispatches_over_a_classification_input_that_is_no_input(
    tmp_path: Path, pattern_input: bytes
) -> None:
    _land_pattern_products(tmp_path, MILESTONE, pattern_input=pattern_input)
    with patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched:
        run_audit_layer(tmp_path, MILESTONE, {})

    assert dispatched.call_count == 1


def test_boundary_circle_leaves_a_report_past_the_floor_alone_and_still_gates_it(
    tmp_path: Path,
) -> None:
    """A report past the floor with no starved verdict owes nothing: not
    dispatched — and its G4 and its content scan run as on any entry.
    """
    _land_pattern_products(tmp_path, MILESTONE, report=PATTERN_BLOCKING_REPORT)
    with (
        patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched,
        patch(PATCH_G4, return_value=_PASS) as g4,
    ):
        result = run_audit_layer(tmp_path, MILESTONE, {})

    dispatched.assert_not_called()
    owed = chapter_output_paths(MILESTONE, PATTERN)
    assert g4.call_args == (
        (PATTERN, owed, tmp_path),
        {"chapter": MILESTONE, "phase": "chapter_loop"},
    )
    assert result.blocking_found is True
    assert result.audit_reports == ["outline/chapter_patterns.md"]


# ---------------------------------------------------------------------------
# The wave's close: a mis-shaped classification input warns, nothing raises
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("pattern_input", BAD_INPUTS.values(), ids=BAD_INPUTS)
def test_accumulating_a_classification_input_that_is_no_input_warns_and_returns(
    tmp_path: Path, pattern_input: bytes
) -> None:
    """One warning, no classification row, no exception — whether the input
    cannot be decoded, cannot be parsed, or parses to another shape.
    """
    (tmp_path / "context").mkdir()
    (tmp_path / "context" / f"chapter-pattern-input-{MILESTONE}.json").write_bytes(pattern_input)

    with capture_logs() as logs:
        al._accumulate_pattern_input(tmp_path, MILESTONE)

    assert [e["log_level"] for e in logs] == ["warning"]
    assert not (tmp_path / "truth" / "chapter_patterns.md").exists()


@pytest.mark.parametrize("pattern_input", BAD_INPUTS.values(), ids=BAD_INPUTS)
def test_the_wave_close_walks_over_a_classification_input_that_is_no_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pattern_input: bytes
) -> None:
    """The input on disk is no input, so the boundary circle dispatches
    chapter-pattern; the dispatch leaves the same input in place. The close
    accumulates it, warns, and walks on to the end of the wave.
    """
    _land_core_circle(tmp_path, MILESTONE)
    _land_pattern_products(tmp_path, MILESTONE, pattern_input=pattern_input)

    wave = _enter_wave(tmp_path, monkeypatch, chapter=MILESTONE, pattern_input=pattern_input)

    assert wave.boundary.skills == [PATTERN]
    assert wave.state.chapter_loop.step_index > LAST_AUDIT
