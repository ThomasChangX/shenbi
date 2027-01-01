"""Spec #76 T1: voice lexicon + genre_params domains."""

from __future__ import annotations

from pathlib import Path

import pytest

from shenbi.text.voice_lexicon import (
    ACCOUNTING_VERBS,
    catchphrases_from_card,
    distinct_voice_signals,
)

FIX = Path(__file__).resolve().parents[3] / "tests/fixtures"


def test_no_single_char_verbs_in_lexicon() -> None:
    """裸单字排除（「记」在旧九章 8-26 次/章——plan R1 实测）。"""
    assert all(len(v) >= 2 for v in ACCOUNTING_VERBS)


def test_catchphrases_extracted_with_annotation_stripping() -> None:
    card = (
        "---\nname: 林烽\nvoice_profile:\n  catchphrases:\n"
        "    - 这笔我先记下。\n    - 折旧完了，人就自由了。（初期）\n---\n\n正文卡。\n"
    )
    assert catchphrases_from_card(card) == ["这笔我先记下", "折旧完了，人就自由了"]


@pytest.mark.parametrize(
    "card",
    [
        "---\nname: 林烽\nvoice_profile:\n  catchphrases: 这笔我先记下\n---\n\n正文卡。\n",
        '---\nname: 林烽\nvoice_profile:\n  catchphrases: "这笔我先记下"\n---\n\n正文卡。\n',
    ],
    ids=["plain-scalar", "quoted-scalar"],
)
def test_catchphrases_scalar_string_treated_as_one_phrase(card: str) -> None:
    assert catchphrases_from_card(card) == ["这笔我先记下"]


@pytest.mark.parametrize(
    "value",
    ["123", "{a: b}", "true"],
    ids=["int", "mapping", "bool"],
)
def test_catchphrases_non_list_non_string_ignored(value: str) -> None:
    card = f"---\nname: 林烽\nvoice_profile:\n  catchphrases: {value}\n---\n\n正文卡。\n"
    assert catchphrases_from_card(card) == []


@pytest.mark.parametrize(
    ("card", "expected"),
    [
        (
            '---\nname: 林烽\nvoice_profile:\n  catchphrases: "先记下---再说"\n---\n\n正文卡。\n',
            ["先记下---再说"],
        ),
        (
            "---\nname: 林烽\nvoice_profile:\n"
            '  catchphrases: [先记下---再说, "折旧---完了"]\n---\n\n正文卡。\n',
            ["先记下---再说", "折旧---完了"],
        ),
        (
            "---\nname: 林烽\nvoice_profile:\n  catchphrases: 先记下---再说\n---\n\n正文卡。\n",
            ["先记下---再说"],
        ),
    ],
    ids=["quoted-string", "flow-list", "plain-scalar"],
)
def test_catchphrases_value_containing_fence(card: str, expected: list[str]) -> None:
    assert catchphrases_from_card(card) == expected


def test_distinct_signals_counting() -> None:
    body = "他心里想：这笔我先记下。利息又涨了。这买卖不亏吧？\n他又数了一遍。"
    # catchphrase 命中(1) + 配置动词族命中(1, 利息) + 自嘲反问(1) = 3
    assert distinct_voice_signals(body, ["这笔我先记下"], voice_verbs=("利息",)) == 3
    # 中性默认空词表：动词族不计 → 2
    assert distinct_voice_signals(body, ["这笔我先记下"]) == 2


def test_distinct_signals_empty_body() -> None:
    assert distinct_voice_signals("他推门。", ["这笔我先记下"]) == 0


def test_genre_params_domains() -> None:
    import json

    from shenbi.contracts.skills.genre_config import GenreConfig

    gc_path = (
        Path(__file__).resolve().parents[3]
        / "tests"
        / "fixtures"
        / "genre-config-xinghuo-probe17.json"
    )
    base = json.loads(gc_path.read_text(encoding="utf-8"))
    mp = base.setdefault(
        "market_params",
        {"payoff_density": {"window": 3, "min": 1}, "hook_grading": {"max_consecutive_micro": 2}},
    )
    # 现值合法
    GenreConfig.model_validate(base)
    # quote_type_quota 可选键合法加入
    ok = dict(base, market_params=dict(mp, quote_type_quota={"burning_per_volume": 2}))
    GenreConfig.model_validate(ok)
    # 越域三例
    for key, sub, val in (
        ("voice_density_min", "min_per_chapter", 9),
        ("meme_quota", "per_volume", 0),
        ("quote_type_quota", "burning_per_volume", 11),
    ):
        bad = dict(base, market_params=dict(mp, **{key: {sub: val}}))
        with pytest.raises(ValueError, match=key):
            GenreConfig.model_validate(bad)
