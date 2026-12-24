from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from shenbi.contracts.skills.genre_config import GenreConfig

# Base valid config (minimal structure that passes all validators)
_BASE = {
    "approval": {"decision": "approved", "reviewer": "test", "date": "2026-01-01"},
    "audit_dimensions": {f"dim{i}": True for i in range(5)},
    "chapter_types": {f"ch{i}": {"max_consecutive": 3, "warning_threshold": 4} for i in range(8)},
    "custom_rules": [],
    "fatigue_words": {
        "forbidden": ["word1"],
        "caution": ["word2"],
        "replacements": {"word1": ["alt1"], "word2": ["alt2"]},
    },
    "pacing": {},
    "updated": "2026-01-01",
    "version": "1.0",
}


def test_valid_config_passes() -> None:
    GenreConfig.model_validate(_BASE)


def test_invalid_approval_decision() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["approval"]["decision"] = "maybe"
    with pytest.raises(ValidationError, match="approved"):
        GenreConfig.model_validate(bad)


def test_too_many_banned_words() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["fatigue_words"]["forbidden"] = [f"w{i}" for i in range(51)]
    with pytest.raises(ValidationError, match="> 50"):
        GenreConfig.model_validate(bad)


def test_banned_word_without_replacement() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["fatigue_words"]["forbidden"].append("noreplacement")
    with pytest.raises(ValidationError, match="noreplacement"):
        GenreConfig.model_validate(bad)


def test_legacy_chinese_fatigue_keys_rejected() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["fatigue_words"] = {
        "禁用": ["word1"],
        "慎用": ["word2"],
        "替换建议": {"word1": ["alt1"], "word2": ["alt2"]},
    }
    with pytest.raises(ValidationError, match="extra_forbidden"):
        GenreConfig.model_validate(bad)


def test_cautioned_word_without_replacement() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["fatigue_words"]["caution"].append("noreplacement")
    with pytest.raises(ValidationError, match="noreplacement"):
        GenreConfig.model_validate(bad)


def test_too_few_chapter_types() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["chapter_types"] = {f"ch{i}": {} for i in range(5)}
    with pytest.raises(ValidationError, match="chapter_types"):
        GenreConfig.model_validate(bad)


def test_too_many_chapter_types() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["chapter_types"] = {f"ch{i}": {} for i in range(11)}
    with pytest.raises(ValidationError, match="chapter_types"):
        GenreConfig.model_validate(bad)


def test_too_few_audit_dimensions() -> None:
    bad = json.loads(json.dumps(_BASE))
    bad["audit_dimensions"] = {f"d{i}": True for i in range(4)}
    with pytest.raises(ValidationError, match="audit_dimensions"):
        GenreConfig.model_validate(bad)


def test_registry_includes_genre_config() -> None:
    from shenbi.contracts.registry import REGISTRY

    assert "shenbi-genre-config" in REGISTRY


def test_disabled_dim_with_empty_custom_rules_rejected() -> None:
    """F216: empty custom_rules must NOT skip the disabled-dimension rule check."""
    cfg = json.loads(json.dumps(_BASE))
    cfg["audit_dimensions"]["dim0"] = False  # disable one dimension
    # custom_rules stays [] — old code skipped the whole check
    with pytest.raises(ValidationError, match="no custom_rules reason found"):
        GenreConfig.model_validate(cfg)


def test_disabled_dim_with_matching_rule_still_passes() -> None:
    cfg = json.loads(json.dumps(_BASE))
    cfg["audit_dimensions"]["dim0"] = False
    cfg["custom_rules"] = [{"id": "r1", "description": "dim0 disabled because X"}]
    GenreConfig.model_validate(cfg)
