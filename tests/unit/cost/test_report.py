"""Tests for the cost report CLI (spec §3.5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from shenbi.cost.ledger import TokenLedger
from shenbi.cost.report import main, render_report


def _seed_ledger(tmp_path: Path) -> None:
    led = TokenLedger(tmp_path)
    led.record(
        "drafting", 1, {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500}
    )
    led.record(
        "drafting", 2, {"prompt_tokens": 2000, "completion_tokens": 500, "total_tokens": 2500}
    )
    led.record("review", 1, {"prompt_tokens": 300, "completion_tokens": 100, "total_tokens": 400})


class TestRenderReport:
    def test_report_has_total_and_breakdown(self, tmp_path: Path):
        _seed_ledger(tmp_path)
        out = render_report(tmp_path)
        assert "Total" in out
        assert "drafting" in out
        assert "review" in out
        # per-skill percentage
        assert "%" in out

    def test_report_on_empty_ledger(self, tmp_path: Path):
        out = render_report(tmp_path)
        assert "No token usage recorded" in out  # exact empty-ledger copy


class TestCli:
    def test_main_returns_zero_on_existing(self, tmp_path: Path, capsys):
        _seed_ledger(tmp_path)
        rc = main(["report", str(tmp_path)])
        assert rc == 0
        captured = capsys.readouterr()
        assert "drafting" in captured.out

    def test_main_returns_nonzero_on_missing_dir(self, tmp_path: Path):
        rc = main(["report", str(tmp_path / "does-not-exist")])
        assert rc != 0


_SUPPLIED_SUMMARY = {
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


class TestSuppliedSummary:
    def test_supplied_summary_is_rendered_without_parsing_the_ledger(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        _seed_ledger(tmp_path)
        calls = {"n": 0}

        def never(self):
            calls["n"] += 1
            raise AssertionError("a supplied summary must not be re-parsed from the ledger")

        monkeypatch.setattr(TokenLedger, "summarize", never)
        # The keyword travels in a typed mapping: the parameter does not exist on the
        # base commit, where render_report always parsed the ledger itself.
        kwargs: dict[str, Any] = {"summary": _SUPPLIED_SUMMARY}
        out = render_report(tmp_path, **kwargs)
        assert calls["n"] == 0
        assert "supplied" in out and "**Total calls**: 1" in out


class TestAvgG3ScoreLookup:
    """The best-effort score lookup stays out of the project tree's deep directories."""

    @staticmethod
    def _seed(tmp_path: Path) -> None:
        TokenLedger(tmp_path).record("s", 1, {"prompt_tokens": 5, "total_tokens": 5})

    def test_score_file_in_root_or_one_subdirectory_down_is_found(self, tmp_path: Path):
        self._seed(tmp_path)
        (tmp_path / "cost").mkdir(exist_ok=True)  # the ledger seed already created it
        (tmp_path / "cost" / "g3-score.json").write_text(
            json.dumps({"final_score": 80}), encoding="utf-8"
        )
        (tmp_path / "volume-scores.json").write_text(json.dumps({"score": 60}), encoding="utf-8")
        out = render_report(tmp_path)
        assert "avg_g3_score=70.0" in out

    def test_score_file_deeper_than_one_directory_is_not_walked(self, tmp_path: Path):
        self._seed(tmp_path)
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        (deep / "g3-score.json").write_text(json.dumps({"final_score": 80}), encoding="utf-8")
        out = render_report(tmp_path)
        assert "Cost per quality point" not in out

    def test_score_lookup_never_globs_recursively(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        self._seed(tmp_path)
        patterns: list[str] = []
        real_glob = Path.glob

        def recording(self: Path, pattern: str, *a: object, **k: object):
            patterns.append(pattern)
            return real_glob(self, pattern, *a, **k)  # type: ignore[arg-type]

        monkeypatch.setattr(Path, "glob", recording)
        render_report(tmp_path)
        assert patterns, "the score lookup should still run"
        assert not any("**" in p for p in patterns), patterns

    def test_no_score_file_keeps_the_report_without_a_quality_point(self, tmp_path: Path):
        self._seed(tmp_path)
        assert "Cost per quality point" not in render_report(tmp_path)
