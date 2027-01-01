"""Spec #77 T1 tests: four fingerprint metrics on constructed inputs (G0.9
structural exemption) + real-data calibration notes live in progress.md.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from shenbi.text.style_fingerprint import (
    classify_opener,
    fingerprints,
    question_density,
    simile_domains,
)


def test_question_density_dialogue_domain() -> None:
    body = "他问：「真的吗？为什么？怎么办？」他说完，走了很远很远的路，路过很多地方。"
    per_k, n_chars = question_density(body)
    assert n_chars >= 3
    assert per_k > 0


_SIMILE: dict[str, list[str]] = {
    "纸账册": ["纸", "账", "册", "簿", "卷", "页", "契", "帖", "鉴录"],
    "粮食物": ["米", "面", "饼", "粮", "粟", "谷", "粥", "盐", "糖"],
}
_OPENERS: dict[str, list[str]] = {
    "清点": ["清点", "点数", "数了", "数着", "盘点", "清了清"],
    "数数": ["数到", "数完", "数了三", "数出"],
    "拆包": ["拆开", "解开", "翻开", "打开"],
}
_LEXICON: dict[str, object] = {
    "domain_lexicon": {
        "simile_domains": _SIMILE,
        "opening_verb_families": _OPENERS,
        "monotonous_opener_families": ["清点", "数数"],
    }
}


def test_simile_domains_punctuation_window_and_morpheme_guard() -> None:
    body2 = "像一张纸。像那本账。像半张饼。"
    d2 = simile_domains(body2, _SIMILE)
    assert d2["纸账册"] == 2 and d2["粮食物"] == 1
    # 好像/影像 词素不计
    d3 = simile_domains("好像有光。影像很清楚。画像上无人。", _SIMILE)
    assert sum(d3.values()) == 0
    # 空词表 → 跳过（空计数，不误报其他域）
    assert simile_domains("像一场梦。", {}) == {}


def test_classify_opener_skips_headings_and_quotes() -> None:
    body = "# Chapter 5:\n\n<!--META-->「谁？」\n\n他把米袋数了三遍。"
    # 数了 命中清点族（族序优先于数数族）
    assert classify_opener(body, _OPENERS) == "清点"
    # 空词表 → None
    assert classify_opener(body, {}) is None


def _mk_proj(
    tmp_path: Path, chapters: dict[int, str], lexicon: dict[str, Any] | None = None
) -> Path:
    (tmp_path / "chapters").mkdir(parents=True)
    if lexicon is not None:
        (tmp_path / "genre-config.json").write_text(
            json.dumps(lexicon, ensure_ascii=False), encoding="utf-8"
        )
    for n, text in chapters.items():
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text(text, encoding="utf-8")
    return tmp_path


def test_question_warn_consecutive(tmp_path: Path) -> None:
    noisy = "「真的吗？为什么呢？怎么办呀？到底行不行？谁说了算？」" * 20
    quiet = "他推门，落座，研墨，抄写，一天过去。"
    d = _mk_proj(tmp_path, {1: quiet, 2: quiet, 3: quiet, 4: quiet, 5: noisy})
    rows = fingerprints(d, 5)
    # 窗口 3-5：仅 ch5 超 → 无连续对 → 不 WARN
    assert not any("问号" in r for r in rows), rows
    d2 = _mk_proj(tmp_path / "b", {3: noisy, 4: noisy, 5: noisy})
    rows2 = fingerprints(d2, 5)
    assert any("style-warn:问号密度" in r for r in rows2)


def test_simile_same_domain_warn_constructed(tmp_path: Path) -> None:
    same = "像一张纸。像半本账。像那册子。像一页契。像粗布。像细绳。像旧簿。"
    d = _mk_proj(tmp_path, {1: same, 2: same, 3: same}, lexicon=_LEXICON)
    rows = fingerprints(d, 3)
    assert any("style-warn:喻体域" in r and "纸账册" in r for r in rows), rows


def test_other_domain_info_not_warn(tmp_path: Path) -> None:
    odd = "像一场梦。像某个梦。像另一场梦。像更多的梦。像无穷的梦。像梦中的梦。"
    d = _mk_proj(tmp_path, {1: odd, 2: odd, 3: odd}, lexicon=_LEXICON)
    rows = fingerprints(d, 3)
    assert any("style-info" in r for r in rows)
    assert not any("style-warn:喻体域" in r for r in rows)


def test_opener_run_warn_constructed(tmp_path: Path) -> None:
    counting = "他把米袋数了三遍。然后出门。"
    other = "西仓的门朝北开着。风很大。"
    d = _mk_proj(tmp_path, {1: counting, 2: counting, 3: counting}, lexicon=_LEXICON)
    rows = fingerprints(d, 3)
    assert any("style-warn:开头同构" in r and "清点" in r for r in rows), rows
    d2 = _mk_proj(tmp_path / "b", {1: other, 2: counting, 3: other}, lexicon=_LEXICON)
    assert not any("开头同构" in r for r in fingerprints(d2, 3))


def test_pre_rev_excluded_from_window(tmp_path: Path) -> None:
    counting = "他把米袋数了三遍。"
    other = "西仓的门朝北开着。"
    d = _mk_proj(tmp_path, {1: counting, 2: counting, 3: other}, lexicon=_LEXICON)
    # pre-rev 备份若计入则 1-3 全计数族 → WARN；排除后 ch3 打断 → 不 WARN
    (d / "chapters" / "chapter-3-pre-rev.md").write_text(counting, encoding="utf-8")
    assert not any("开头同构" in r for r in fingerprints(d, 3))


def test_genre_config_style_fingerprint_ranges(tmp_path: Path) -> None:
    import json

    from shenbi.contracts.skills.genre_config import GenreConfig

    gc_path = (
        Path(__file__).resolve().parents[3]
        / "tests"
        / "fixtures"
        / "genre-config-xinghuo-probe17.json"
    )
    base = json.loads(gc_path.read_text(encoding="utf-8"))
    base.setdefault(
        "market_params",
        {"payoff_density": {"window": 3, "min": 1}, "hook_grading": {"max_consecutive_micro": 2}},
    )
    base["market_params"]["style_fingerprint"] = {"question_per_k": 20, "simile_share": 0.6}
    GenreConfig.model_validate(base)
    bad = json.loads(json.dumps(base))
    bad["market_params"]["style_fingerprint"]["question_per_k"] = 99
    import pytest as _pytest

    with _pytest.raises(ValueError, match="style_fingerprint"):
        GenreConfig.model_validate(bad)


def test_hook_appends_style_warn_rows(tmp_path: Path) -> None:
    """接线面：fingerprints 行经 _append_style_warn 落盘（append-only）。"""
    from shenbi.pipeline.chapter_loop import _append_style_warn

    (tmp_path / "truth").mkdir()
    _append_style_warn(tmp_path, "[style-warn:问号密度] ch3 测试行")
    _append_style_warn(tmp_path, "[style-warn:问号密度] ch3 测试行")
    text = (tmp_path / "truth" / "audit_drift.md").read_text(encoding="utf-8")
    assert text.count("测试行") == 2  # append-only：重复行保留（计数器结构性免疫）
    from shenbi.pipeline.triggers import count_drift_alerts

    assert count_drift_alerts(text) == 0  # 结构性排除验证


def test_counting_opener_share_warn_constructed(tmp_path: Path) -> None:
    """指标 4：≥6 章窗内计数开篇占比超上限 → WARN（构造真阳性）。"""
    counting = "他把米袋数了三遍。然后出门。"
    other = "西仓的门朝北开着。风很大。"
    chapters = {n: (counting if n != 4 else other) for n in range(1, 7)}
    chapters[6] = counting  # 审计锚章
    d = _mk_proj(tmp_path, chapters, lexicon=_LEXICON)
    # pre-rev 备份不得膨胀分母
    (d / "chapters" / "chapter-4-pre-rev.md").write_text(other, encoding="utf-8")
    rows = fingerprints(d, 6)
    assert any("style-warn:数数开头" in r and "5/6" in r for r in rows), rows
    # 占比不过半不报
    d2 = _mk_proj(
        tmp_path / "b",
        {n: (other if n % 2 else counting) for n in range(1, 7)},
        lexicon=_LEXICON,
    )
    assert not any("数数开头" in r for r in fingerprints(d2, 6))


def test_empty_lexicon_skips_simile_and_opener_metrics(tmp_path: Path) -> None:
    """Empty domain_lexicon → no 其他域 INFO and no opener metrics (neutral default)."""
    counting = "他把米袋数了三遍。然后出门。"
    same = "像一场梦。像某个梦。像另一场梦。像更多的梦。像无穷的梦。像梦中的梦。"
    d = _mk_proj(
        tmp_path,
        {n: (same if n == 5 else counting) for n in range(1, 7)},
        lexicon={"domain_lexicon": {}},
    )
    rows = fingerprints(d, 6)
    assert not any("喻体域" in r for r in rows), rows
    assert not any("开头同构" in r for r in rows), rows
    assert not any("数数开头" in r for r in rows), rows


def test_monotonous_opener_families_controls_metric_four(tmp_path: Path) -> None:
    """Metric 4 counts only configured monotonous_opener_families."""
    counting = "他把米袋数了三遍。然后出门。"
    other = "西仓的门朝北开着。风很大。"
    chapters = {n: (other if n == 4 else counting) for n in range(1, 7)}
    lexicon = {
        "domain_lexicon": {
            "opening_verb_families": {"清点": ["数了"]},
            "monotonous_opener_families": ["拆包"],
        }
    }
    d = _mk_proj(tmp_path / "a", chapters, lexicon=lexicon)
    assert not any("数数开头" in r for r in fingerprints(d, 6))
    lexicon2 = {
        "domain_lexicon": {
            "opening_verb_families": {"清点": ["数了"]},
            "monotonous_opener_families": ["清点"],
        }
    }
    d2 = _mk_proj(tmp_path / "b", chapters, lexicon=lexicon2)
    assert any("数数开头" in r for r in fingerprints(d2, 6))
