"""Spec #75 registry seeding: deterministic name_registry bootstrap.

Seeding is a one-shot 卷层初值 (pipeline producer); rolling updates belong
to state-settling. Idempotence rule: an existing registry is NEVER
overwritten by the seeder.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from shenbi.pipeline.registry_seeding import main, seed_name_registry


def _project(tmp_path: Path) -> Path:
    (tmp_path / "characters").mkdir(parents=True, exist_ok=True)
    (tmp_path / "characters" / "protagonist.md").write_text(
        "---\nname: 主角\n性别: 男\n登记名: 临\n---\n卡。\n", encoding="utf-8"
    )
    (tmp_path / "genre-config.json").write_text(
        json.dumps({"domain_lexicon": {"reserved_names": ["灯"]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    return tmp_path


def test_seed_creates_registry_from_card_and_domain_lexicon(tmp_path: Path) -> None:
    target = seed_name_registry(_project(tmp_path))
    assert target == tmp_path / "truth" / "name_registry.md"
    text = target.read_text(encoding="utf-8")
    assert "| 登记名 | 临 |" in text
    assert "| 代词白名单 | 他 |" in text
    assert "| 禁用名 | 灯 |" in text


def test_seed_missing_sources_writes_header_only(tmp_path: Path) -> None:
    target = seed_name_registry(tmp_path)
    rows = [
        ln
        for ln in target.read_text(encoding="utf-8").splitlines()
        if ln.startswith("|") and not ln.startswith("|---") and "| 类别 |" not in ln
    ]
    assert rows == []
    assert "| 类别 | 名 | 备注 |" in target.read_text(encoding="utf-8")


def test_seed_is_idempotent_existing_registry_untouched(tmp_path: Path) -> None:
    seed_name_registry(_project(tmp_path))
    target = tmp_path / "truth" / "name_registry.md"
    target.write_text("# 已由 settling 演进的字典\n", encoding="utf-8")
    seed_name_registry(tmp_path)
    assert "已由 settling 演进的字典" in target.read_text(encoding="utf-8")


def test_cli_main_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = main([str(_project(tmp_path))])
    assert rc == 0
    assert (tmp_path / "truth" / "name_registry.md").is_file()
