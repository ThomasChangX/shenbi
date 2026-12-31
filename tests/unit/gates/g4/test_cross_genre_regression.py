"""06 acceptance 7: cross-genre regression (system / xianxia / modern suspense) zero lexicon false positives."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shenbi.gates.g4 import cross_chapter as xc
from shenbi.gates.g4.chapter_drafting import check_counter_reconciliation, ending_archetype_of
from shenbi.skill_utils.drift_detection.linguistic_drift import (
    DriftConfig,
    compute_linguistic_metrics,
)
from shenbi.text import recall_weight, voice_lexicon
from shenbi.text.style_fingerprint import fingerprints
from shenbi.text.voice_lexicon import distinct_voice_signals, load_domain_lexicon

_PROSE: dict[str, str] = {
    "system": "系统提示：任务面板刷新。宿主获得积分十点。他抬头看向窗外。",
    "xianxia": "他御剑而行，灵气自灵石涌入丹田。山风掠过云海，远处钟声沉沉。",
    "suspense": "档案室的灯忽明忽暗。他翻到那页失踪记录，窗外传来脚步声。",
}
_CONFIG: dict[str, dict[str, object]] = {
    "system": {"voice_verbs": ["面板"], "currency_units": ["积分"]},
    "xianxia": {"currency_units": ["灵石"], "known_orgs": ["青云宗"]},
    "suspense": {},
}


def _genre_project(tmp_path: Path, name: str, config: dict[str, object]) -> Path:
    (tmp_path / "chapters").mkdir(parents=True, exist_ok=True)
    (tmp_path / "genre-config.json").write_text(
        json.dumps({"domain_lexicon": config}, ensure_ascii=False), encoding="utf-8"
    )
    for n in (1, 2):
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text(_PROSE[name], encoding="utf-8")
    return tmp_path


def test_neutral_defaults_carry_no_single_novel_lexicon() -> None:
    assert voice_lexicon.ACCOUNTING_VERBS == ()
    assert voice_lexicon.SIMILE_DOMAINS == {}
    assert voice_lexicon.OPENING_VERB_FAMILIES == {}
    assert xc._BOOTSTRAP_WHITELIST == ()
    assert xc._BOOTSTRAP_RESERVED == ()
    assert xc._BOOTSTRAP_ORGS == ()
    cfg = DriftConfig()
    assert not (
        set(cfg.system_terms) & {"系统", "历法", "在场于", "冷在场", "冷值", "在场度", "冷知道"}
    )
    assert cfg.pattern_fingerprints == []


@pytest.mark.parametrize("genre", sorted(_PROSE))
def test_three_genres_have_zero_genre_lexicon_false_positives(tmp_path: Path, genre: str) -> None:
    prose = _PROSE[genre]
    project = _genre_project(tmp_path, genre, {})
    # 空词表：声口/收束/喻体/开头同构/机构默认全部中性
    assert distinct_voice_signals(prose, []) == 0
    assert ending_archetype_of(prose) not in {"账目形态"}
    assert fingerprints(project, 2) == []
    # 无系统词误报（系统流含「系统」词也按 0 计）
    assert compute_linguistic_metrics(prose)["system_term_density"] == 0.0
    # 无计数锚词、无机构/称谓 bootstrap 误报
    assert check_counter_reconciliation(prose, "- 计数: 某计数 1+1", {"某计数": {"value": 1}}) == []
    assert xc.load_name_registry(None) == ((), ())
    assert xc.load_known_orgs(None, project) == set()


@pytest.mark.parametrize("genre", sorted(_PROSE))
def test_three_genres_with_tailored_domain_lexicon(tmp_path: Path, genre: str) -> None:
    _genre_project(tmp_path, genre, _CONFIG[genre])
    lex = load_domain_lexicon(tmp_path)
    if genre == "system":
        assert lex.voice_verbs == ["面板"]
        assert lex.currency_units == ["积分"]
        # 配置仅声口词，不改变 系统 默认零误报
        assert compute_linguistic_metrics(_PROSE[genre], tmp_path)["system_term_density"] == 0.0
    elif genre == "xianxia":
        assert lex.currency_units == ["灵石"]
        assert lex.known_orgs == ["青云宗"]
    else:
        assert lex.currency_units == []


def test_recall_death_patterns_are_generic() -> None:
    for word in ("身故", "遇害", "阵亡", "离世", "陨落", "毙命", "死于"):
        assert recall_weight._DEATH_PATTERNS.search(word), word
    assert recall_weight._DEATH_PATTERNS.search("萤死") is None
