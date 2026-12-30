"""Tests for chapter-pattern structured accumulation + historical-half injection (spec #33 T1a-2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shenbi.pipeline.helper_injection import (
    accumulate_pattern_classification,
    inject_helper_precompute,
)


def _write_input(project_dir: Path, chapter: int, payload: list[dict[str, str]]) -> None:
    ctx = project_dir / "context"
    ctx.mkdir(exist_ok=True)
    (ctx / f"chapter-pattern-input-{chapter}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_accumulate_appends_keyed_row(tmp_path: Path) -> None:
    # Pattern strings follow the test_compute_pattern inline-input precedent.
    payload = [{"num": 1, "pattern": "引入"}, {"num": 2, "pattern": "转折"}]
    accumulate_pattern_classification(tmp_path, 1, payload)
    text = (tmp_path / "truth" / "chapter_patterns.md").read_text(encoding="utf-8")
    assert "| 1 | 引入 |" in text


def test_accumulate_dedups_same_chapter(tmp_path: Path) -> None:
    accumulate_pattern_classification(tmp_path, 1, [{"num": 1, "pattern": "引入"}])
    accumulate_pattern_classification(tmp_path, 1, [{"num": 1, "pattern": "转折"}])
    text = (tmp_path / "truth" / "chapter_patterns.md").read_text(encoding="utf-8")
    assert text.count("| 1 |") == 1


def test_injection_includes_entropy(tmp_path: Path) -> None:
    for n, pat in enumerate(["引入", "转折", "揭示", "升级", "决战", "收束"], start=1):
        accumulate_pattern_classification(tmp_path, n, [{"num": n, "pattern": pat}])
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    assert "## Helper Precompute (chapter pattern history, deterministic)" in user
    assert "entropy" in user
    assert "PROMPT" in user  # original prompt preserved after block


def test_injection_empty_history_returns_unchanged(tmp_path: Path) -> None:
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    assert user == "PROMPT"


def test_accumulate_keys_rows_on_entry_num(tmp_path: Path) -> None:
    # Payload covers chapters 1-6 dispatched at boundary chapter 6: every
    # entry accumulates keyed on its own num, not the dispatch chapter.
    payload = [
        {"num": n, "pattern": pat}
        for n, pat in enumerate(["引入", "转折", "揭示", "升级", "决战", "收束"], start=1)
    ]
    accumulate_pattern_classification(tmp_path, 6, payload)
    text = (tmp_path / "truth" / "chapter_patterns.md").read_text(encoding="utf-8")
    for n, pat in enumerate(["引入", "转折", "揭示", "升级", "决战", "收束"], start=1):
        assert f"| {n} | {pat} |" in text
    assert "| 6 | 引入 |" not in text  # dispatch chapter must not steal entry 1's row


def test_switch_off_disables_pattern_injection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accumulate_pattern_classification(tmp_path, 1, [{"num": 1, "pattern": "引入"}])
    monkeypatch.setattr(
        "shenbi.pipeline.helper_injection.load_executor_config",
        lambda: {"helper_injection_disabled": ["shenbi-chapter-pattern"]},
    )
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    assert "## Helper Precompute" not in user


def test_injection_consecutive_uses_trailing_window(tmp_path: Path) -> None:
    """The production injection block applies the same trailing window as the CLI.

    An early 决战 run older than CONSECUTIVE_WINDOW chapters must not keep
    warning forever from the Helper Precompute block.
    """
    from shenbi.skill_utils.chapter_pattern.compute_pattern import CONSECUTIVE_WINDOW

    patterns = ["决战"] * 3 + ["引入"] * CONSECUTIVE_WINDOW
    for n, pat in enumerate(patterns, start=1):
        accumulate_pattern_classification(tmp_path, n, [{"num": n, "pattern": pat}])
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    start = user.index("```json", user.index("## Helper Precompute"))
    end = user.index("```", start + 7)
    analytics = json.loads(user[start + 7 : end])
    assert analytics["consecutive"] == {"引入": CONSECUTIVE_WINDOW}


def test_injection_exposes_normalized_entropy_and_rating(tmp_path: Path) -> None:
    """The injection block carries raw and normalized entropy plus raw rating."""
    from shenbi.skill_utils.chapter_pattern.compute_pattern import PATTERNS

    for n, pat in enumerate(PATTERNS[:5], start=1):
        accumulate_pattern_classification(tmp_path, n, [{"num": n, "pattern": pat}])
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    start = user.index("```json", user.index("## Helper Precompute"))
    end = user.index("```", start + 7)
    analytics = json.loads(user[start + 7 : end])
    assert analytics["entropy"] == pytest.approx(2.3219, abs=1e-4)
    assert analytics["entropy_normalized"] == 1.0
    # Raw 2.3219 is 2.0 < H <= 2.5 -> 健康 on the contract's raw table.
    assert analytics["entropy_rating"] == "健康"
    assert analytics["entropy_rating_description"]
    assert analytics["entropy_rating_scale"] == "raw_shannon"


def test_injection_entropy_rating_matches_contract_raw_scale(tmp_path: Path) -> None:
    """Rating follows the contract's raw table, not the normalized [0, 1] scale."""
    from shenbi.skill_utils.chapter_pattern.compute_pattern import PATTERNS

    patterns = PATTERNS[:6] * 3  # 18 chapters: each of 6 patterns appears 3 times
    for n, pat in enumerate(patterns, start=1):
        accumulate_pattern_classification(tmp_path, n, [{"num": n, "pattern": pat}])
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    start = user.index("```json", user.index("## Helper Precompute"))
    end = user.index("```", start + 7)
    analytics = json.loads(user[start + 7 : end])
    assert analytics["entropy"] == pytest.approx(2.585, abs=1e-3)
    assert analytics["entropy_normalized"] == pytest.approx(0.6986, abs=1e-4)
    assert analytics["entropy_rating"] == "优秀"
    assert analytics["entropy_window"] == 18


def test_injection_entropy_rating_uses_trailing_window(tmp_path: Path) -> None:
    """Entropy stats are labelled and computed over the trailing window."""
    from shenbi.skill_utils.chapter_pattern.compute_pattern import (
        CONSECUTIVE_WINDOW,
        PATTERNS,
    )

    patterns = PATTERNS * 2 + ["决战"] * CONSECUTIVE_WINDOW
    for n, pat in enumerate(patterns, start=1):
        accumulate_pattern_classification(tmp_path, n, [{"num": n, "pattern": pat}])
    user = inject_helper_precompute("shenbi-chapter-pattern", tmp_path, "PROMPT")
    start = user.index("```json", user.index("## Helper Precompute"))
    end = user.index("```", start + 7)
    analytics = json.loads(user[start + 7 : end])
    assert analytics["entropy"] == 0.0
    assert analytics["entropy_normalized"] == 0.0
    assert analytics["entropy_rating"] == "严重单调"
    assert analytics["entropy_window"] == CONSECUTIVE_WINDOW
    assert len(analytics["window"]) == CONSECUTIVE_WINDOW
