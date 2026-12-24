"""Spec #36 T4: chapter-completion + closure nodes auto-render cost/report.md."""

from __future__ import annotations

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

    ``print_token_summary`` and ``write_report`` stay REAL: the ledger parse
    they share is what the caller counts.
    """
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


def test_complete_chapter_parses_the_ledger_once(tmp_path, monkeypatch):
    """Chapter completion feeds ONE TokenLedger parse to both the token summary
    and the cost report (they each parsed the whole ledger before).
    """
    ledger_file = _seed_three_rows(tmp_path)
    counts = {"read": 0, "parse": 0}
    real_read = Path.read_text

    def counting_read(self, *a, **k):
        if self == ledger_file:
            counts["read"] += 1
        return real_read(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", counting_read)
    real_summarize = TokenLedger.summarize

    def counting_summarize(self):
        counts["parse"] += 1
        return real_summarize(self)

    monkeypatch.setattr(TokenLedger, "summarize", counting_summarize)

    _complete_chapter_harness(tmp_path, monkeypatch)

    assert counts == {"read": 1, "parse": 1}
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
