"""06 ticket: domain_lexicon schema validation + all tracked genre-config fixtures."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from shenbi.contracts.ownership import GENRE_KEYS
from shenbi.contracts.skills.genre_config import (
    CounterAnchorRule,
    DomainLexiconConfig,
    EndingArchetypeRule,
    GenreConfig,
)
from tests.unit.contracts.test_genre_config_platform import _base


def test_domain_lexicon_is_13th_optional_key() -> None:
    assert "domain_lexicon" in GENRE_KEYS
    assert len(GENRE_KEYS) == 13
    cfg = GenreConfig.model_validate(_base())
    assert cfg.domain_lexicon.voice_verbs == []
    assert cfg.domain_lexicon.simile_domains == {}
    assert cfg.domain_lexicon.counter_anchors == []
    assert cfg.domain_lexicon.ending_archetypes == []


def test_domain_lexicon_accepts_full_block() -> None:
    cfg = GenreConfig.model_validate(
        _base()
        | {
            "domain_lexicon": {
                "voice_verbs": ["入账", "对账"],
                "simile_domains": {"器物": ["刀", "锁"]},
                "opening_verb_families": {"清点": ["清点"]},
                "monotonous_opener_families": ["清点"],
                "counter_anchors": [{"counter": "名数", "family": ["名字"], "anchors": ["册子"]}],
                "ending_archetypes": [{"name": "自定义收束", "pattern": "收束$"}],
                "currency_units": ["灵石"],
                "drift_system_terms": ["系统"],
                "drift_pattern_fingerprints": ["面板"],
                "reserved_names": ["禁用名"],
                "known_orgs": ["某机构"],
            }
        }
    )
    assert cfg.domain_lexicon.currency_units == ["灵石"]
    assert cfg.domain_lexicon.counter_anchors[0].counter == "名数"


def test_models_use_extra_forbid_without_computed_fields() -> None:
    for cls in (DomainLexiconConfig, CounterAnchorRule, EndingArchetypeRule):
        assert not cls.model_computed_fields
        with pytest.raises(ValidationError):
            cls.model_validate({"unknown_key": 1})


def test_voice_verbs_rejects_single_char() -> None:
    with pytest.raises(ValidationError, match="voice_verbs"):
        DomainLexiconConfig.model_validate({"voice_verbs": ["记"]})
    DomainLexiconConfig.model_validate({"voice_verbs": ["入账"]})


def test_ending_archetype_pattern_must_compile() -> None:
    with pytest.raises(ValidationError, match="pattern"):
        DomainLexiconConfig.model_validate(
            {"ending_archetypes": [{"name": "坏模式", "pattern": "([unclosed"}]}
        )
    DomainLexiconConfig.model_validate(
        {"ending_archetypes": [{"name": "好模式", "pattern": "收束$"}]}
    )


def test_top_level_keyset_error_mentions_domain_lexicon() -> None:
    with pytest.raises(ValidationError, match="domain_lexicon"):
        GenreConfig.model_validate(_base() | {"not_a_key": {}})


def test_all_tracked_genre_config_fixtures_validate() -> None:
    files = subprocess.check_output(["git", "ls-files", "*genre-config*.json"], text=True).split()
    # 排除 .provenance.json 伴生文件，只校验真实配置夹具
    configs = [f for f in files if not f.endswith(".provenance.json")]
    assert configs, "expected tracked genre-config fixtures"
    for rel in configs:
        data = json.loads(Path(rel).read_text(encoding="utf-8"))
        GenreConfig.model_validate(data)
        assert "示例" not in json.dumps(data.get("domain_lexicon", {}), ensure_ascii=False), (
            f"{rel}: domain_lexicon must not carry placeholder lexicon entries"
        )


def test_domain_lexicon_rejects_placeholder_entries() -> None:
    placeholders = [
        {"voice_verbs": ["示例动词"]},
        {"simile_domains": {"示例域": ["示例词"]}},
        {"opening_verb_families": {"示例族": ["示例动作"]}},
        {"monotonous_opener_families": ["示例族"]},
        {
            "counter_anchors": [
                {"counter": "示例计数", "family": ["示例量词"], "anchors": ["示例锚词"]}
            ]
        },
        {"ending_archetypes": [{"name": "示例收束", "pattern": "示例.*收束"}]},
        {"currency_units": ["示例币"]},
        {"drift_system_terms": ["示例系统词"]},
        {"drift_pattern_fingerprints": ["示例指纹"]},
        {"reserved_names": ["示例禁用名"]},
        {"known_orgs": ["示例机构"]},
        {"known_orgs": ["占位机构"]},
    ]
    for block in placeholders:
        with pytest.raises(ValidationError, match="placeholder"):
            DomainLexiconConfig.model_validate(block)


def test_domain_lexicon_rejects_blank_entries() -> None:
    with pytest.raises(ValidationError, match="blank"):
        DomainLexiconConfig.model_validate({"currency_units": ["  "]})
    with pytest.raises(ValidationError, match="blank"):
        DomainLexiconConfig.model_validate({"known_orgs": [""]})
