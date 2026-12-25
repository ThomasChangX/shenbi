"""Spec #36 T4: chapter-completion + closure nodes auto-render cost/report.md."""

from __future__ import annotations

import builtins
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from shenbi.cost import report as rep_mod
from shenbi.cost.ledger import TokenLedger
from shenbi.cost.report import write_report


def test_write_report_creates_file(tmp_path):
    TokenLedger(tmp_path).record("s", 1, {"prompt_tokens": 5, "total_tokens": 5})
    out = write_report(tmp_path)
    assert out is not None
    assert out == tmp_path / "cost" / "report.md"
    report_text = out.read_text(encoding="utf-8")
    assert "Cost Report" in report_text and "Total tokens" in report_text


def test_write_report_fail_safe(tmp_path, monkeypatch):
    def boom(p):
        raise RuntimeError("render exploded")

    monkeypatch.setattr(rep_mod, "render_report", boom)
    assert write_report(tmp_path) is None  # WARN, never raises


def test_complete_chapter_renders_report(tmp_path, monkeypatch):
    from typing import cast

    from shenbi.pipeline import chapter_loop
    from shenbi.pipeline.state import PipelineState

    monkeypatch.setattr("shenbi.pipeline.product_contracts.check_product_contracts", lambda pd: [])
    state = SimpleNamespace(
        project_dir=str(tmp_path),
        chapter_loop=SimpleNamespace(
            chapter_states={},
            current_chapter=1,
            step_index=0,
            current_step="",
            per_chapter_review_enabled=False,
            retry_feedback={},
            streak_monitor_rewinds={},  # spec #83 T4 字段入 mock
        ),
        # spec #91 T4: chapter-close sweep routes through the locked accessor.
        clear_retry_feedback_prefix=lambda prefix: None,
    )
    with (
        patch.object(chapter_loop, "_check_world_file_freshness", return_value=None),
        patch.object(chapter_loop, "_print_timing_summary", return_value=None),
        patch.object(chapter_loop, "print_token_summary", return_value=None),
    ):
        chapter_loop._complete_chapter(cast(PipelineState, state), 1)
    assert (tmp_path / "cost" / "report.md").exists()


def test_closure_completed_renders_report(tmp_path):
    from typing import cast

    from shenbi.pipeline import closure as clo
    from shenbi.pipeline.state import ClosureState, PipelineState

    state = SimpleNamespace(
        closure_step=len(clo.CLOSURE_STEPS),
        closure=None,
        closure_retry_counts={},
        project_dir=str(tmp_path),
    )
    assert clo.run_closure_step(cast(PipelineState, state), tmp_path) is True
    assert state.closure == ClosureState.COMPLETED
    assert (tmp_path / "cost" / "report.md").exists()


def _complete_chapter_harness(tmp_path: Path, monkeypatch) -> None:
    """Drive chapter_loop._complete_chapter on a bare state, heavy neighbours stubbed.

    ``check_product_contracts``, ``print_token_summary`` and ``write_report``
    stay REAL: the ledger reads the caller counts all happen inside them.
    """
    from typing import cast

    from shenbi.pipeline import chapter_loop
    from shenbi.pipeline.state import PipelineState

    state = SimpleNamespace(
        project_dir=str(tmp_path),
        chapter_loop=SimpleNamespace(
            chapter_states={},
            current_chapter=1,
            step_index=0,
            current_step="",
            per_chapter_review_enabled=False,
            retry_feedback={},
            streak_monitor_rewinds={},
        ),
        clear_retry_feedback_prefix=lambda prefix: None,
    )
    with (
        patch.object(chapter_loop, "_check_world_file_freshness", return_value=None),
        patch.object(chapter_loop, "_print_timing_summary", return_value=None),
    ):
        chapter_loop._complete_chapter(cast(PipelineState, state), 1)


def _seed_three_rows(tmp_path: Path) -> Path:
    ledger = TokenLedger(tmp_path)
    for skill, chapter, tokens in (
        ("drafting", 1, 1500),
        ("review", 1, 400),
        ("drafting", 2, 2500),
    ):
        ledger.record(
            skill,
            chapter,
            {"prompt_tokens": tokens - 100, "completion_tokens": 100, "total_tokens": tokens},
        )
    return tmp_path / "cost" / "token-ledger.jsonl"


#: A buffered read pulls at most this many bytes per block from the OS, so a
#: probe that hands out no more than one block is bounded at any file size.
_ONE_IO_BLOCK = 8192

#: The shape the dispatcher writes: scorer bookkeeping plus the per-skill
#: progress fields (``skills``, ``completed_skill_names``) that rule out F1309.
_PROGRESS = {
    "current_scorer_agent": "pipeline-g3-scorer",
    "scoring_history": [],
    "skills": {"shenbi-chapter-drafting": {"generative": {"score": 90}}},
    "completed_skill_names": ["shenbi-chapter-drafting"],
}


def _pad_past_one_io_block(ledger_file: Path) -> None:
    """Append blank lines until the ledger outgrows one IO block.

    The ledger reader skips blank lines, so the report's totals stay those of
    the seeded records.
    """
    with ledger_file.open("a", encoding="utf-8") as handle:
        handle.write("\n" * 70_000)


def _count_reads_of(monkeypatch, target: Path) -> list[dict[str, int]]:
    """One entry per file object opened on *target*, holding the bytes it handed out.

    Hooked at ``io.open`` and ``builtins`` ``open`` so every read style shows
    up once: ``Path.read_text``, ``Path.open().read()`` and a bare ``open()``.
    """
    sessions: list[dict[str, int]] = []
    real_open = io.open

    def _as_bytes(data: object) -> int:
        if isinstance(data, str):
            return len(data.encode("utf-8"))
        if isinstance(data, bytes):
            return len(data)
        if isinstance(data, list):
            return sum(_as_bytes(item) for item in data)
        return 0

    class _Counting:
        def __init__(self, handle: Any) -> None:
            self._handle = handle
            self._session = {"bytes": 0}

        def read(self, *a: Any, **k: Any) -> Any:
            data = self._handle.read(*a, **k)
            self._session["bytes"] += _as_bytes(data)
            return data

        def __enter__(self) -> _Counting:
            self._handle.__enter__()
            return self

        def __exit__(self, *exc: Any) -> None:
            self._handle.__exit__(*exc)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._handle, name)

    def counting_open(file: Any, *a: Any, **k: Any) -> Any:
        handle = real_open(file, *a, **k)
        if isinstance(file, (str, os.PathLike)) and Path(file) == target:
            counting = _Counting(handle)
            sessions.append(counting._session)
            return counting
        return handle

    monkeypatch.setattr(io, "open", counting_open)
    monkeypatch.setattr(builtins, "open", counting_open)
    return sessions


def test_complete_chapter_parses_the_ledger_once(tmp_path, monkeypatch):
    """One chapter completion reads the whole token ledger exactly once.

    That one read is the parse behind the token summary and the cost report
    (they each parsed the whole ledger before). progress.json is present, as
    in a real project, so F1313's emptiness check of the ledger runs first:
    it must only look at the ledger's first characters. Both read styles count
    — ``read_text`` and ``open`` followed by ``read`` both open the ledger
    through ``io.open`` — by the bytes each opened file object hands out: one
    whole pass, plus at most one bounded probe.
    """
    ledger_file = _seed_three_rows(tmp_path)
    _pad_past_one_io_block(ledger_file)
    (tmp_path / "progress.json").write_text(json.dumps(_PROGRESS), encoding="utf-8")
    size = ledger_file.stat().st_size
    sessions = _count_reads_of(monkeypatch, ledger_file)
    parses = {"n": 0}
    real_summarize = TokenLedger.summarize

    def counting_summarize(self):
        parses["n"] += 1
        return real_summarize(self)

    monkeypatch.setattr(TokenLedger, "summarize", counting_summarize)

    _complete_chapter_harness(tmp_path, monkeypatch)

    whole_reads = [s["bytes"] for s in sessions if s["bytes"] >= size]
    bounded_probes = [s["bytes"] for s in sessions if s["bytes"] < size]
    assert len(whole_reads) == 1, (whole_reads, bounded_probes)
    assert len(bounded_probes) <= 1, (whole_reads, bounded_probes)
    assert all(0 < read <= _ONE_IO_BLOCK for read in bounded_probes), (whole_reads, bounded_probes)
    assert parses["n"] == 1
    report = (tmp_path / "cost" / "report.md").read_text(encoding="utf-8")
    assert "**Total calls**: 3" in report
    assert "drafting" in report and "review" in report


def test_write_report_uses_a_supplied_summary_without_parsing(tmp_path, monkeypatch):
    _seed_three_rows(tmp_path)
    calls = {"n": 0}

    def never(self):
        calls["n"] += 1
        raise AssertionError("the supplied summary must be used as-is")

    monkeypatch.setattr(TokenLedger, "summarize", never)
    summary = {
        "total": {
            "calls": 1,
            "total_tokens": 10,
            "prompt_tokens": 4,
            "completion_tokens": 6,
            "estimated_cost_usd": 0.0,
        },
        "by_skill": {"supplied": {"calls": 1, "total_tokens": 10, "estimated_cost_usd": 0.0}},
        "by_chapter": {},
    }

    # The keyword travels in a typed mapping: the parameter does not exist on the base
    # commit, where write_report always parsed the ledger itself.
    kwargs: dict[str, Any] = {"summary": summary}
    out = write_report(tmp_path, **kwargs)

    assert calls["n"] == 0
    assert out is not None
    assert "supplied" in out.read_text(encoding="utf-8")
