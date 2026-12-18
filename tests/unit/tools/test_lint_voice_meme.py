"""Unit tests for tools/lint_voice_meme.py (spec #76 T3).

Constructed structural inputs (G0.9 exemption).
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tools.lint_voice_meme import _meme_list, lint_blind, lint_chapter, lint_volume


def _mk_project(tmp_path: Path) -> Path:
    (tmp_path / "outline").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "major").mkdir()
    (tmp_path / "plans").mkdir()
    (tmp_path / "outline" / "volume_map.md").write_text(
        "## 第一卷：测试（第1—6章）\n\n**金句、母题物象与梗位**: 梗位复用：「班味的内核全球统一」、记账式吐槽｜金句：x\n\n"
        "  | 第1章 | 开篇 | 双钩 |\n  | 第3章 | 转折 | 老驼 |\n\n## 第二卷：后（第7—20章）\n",
        encoding="utf-8",
    )
    (tmp_path / "genre-config.json").write_text(
        '{"market_params": {"voice_density_min": {"min_per_chapter": 2}, '
        '"meme_quota": {"per_volume": 3}, "payoff_density": {"window": 3, "min": 1}, '
        '"emotion_band": {"window": 1, "min": 1}, "hook_grading": {"max_consecutive_micro": 2}}}',
        encoding="utf-8",
    )
    (tmp_path / "characters" / "protagonist.md").write_text(
        "---\nname: 林烽\nvoice_profile:\n  catchphrases:\n    - 这笔我先记下。\n---\n卡。\n",
        encoding="utf-8",
    )
    return tmp_path


def test_meme_list_extraction(tmp_path: Path) -> None:
    d = _mk_project(tmp_path)
    assert _meme_list(d / "outline" / "volume_map.md", 1) == ["班味的内核全球统一"]


def test_volume_meme_deficit_warn(tmp_path: Path) -> None:
    d = _mk_project(tmp_path)
    (d / "chapters" / "chapter-1.md").write_text("正文。", encoding="utf-8")
    rows = lint_volume(d, 1)
    assert any("班味的内核全球统一" in r and "0/3" in r and "补触" in r for r in rows), rows


def test_chapter_density_v1_warn_domain(tmp_path: Path) -> None:
    d = _mk_project(tmp_path)
    (d / "chapters" / "chapter-1.md").write_text("他推门。", encoding="utf-8")
    rows = lint_chapter(d, 1)
    assert any("v1" in r and "WARN" in r for r in rows), rows


def test_chapter_density_v2_fail_domain(tmp_path: Path) -> None:
    """Spec #118 T1 repin: v2 density shortfall is advisory (WARN domain; FAIL is presence-only)."""
    d = _mk_project(tmp_path)
    (d / "chapters" / "chapter-1.md").write_text("他推门。", encoding="utf-8")
    (d / "plans" / "chapter-1-plan.md").write_text(
        "# 第1章 章节备忘\nplan_format: v2\n", encoding="utf-8"
    )
    rows = lint_chapter(d, 1)
    assert any("v2" in r and "WARN 密度域" in r for r in rows), rows


def test_file_predicate_excludes_pre_rev(tmp_path: Path) -> None:
    d = _mk_project(tmp_path)
    (d / "chapters" / "chapter-1.md").write_text("「班味的内核全球统一」出现了。", encoding="utf-8")
    (d / "chapters" / "chapter-1-pre-rev.md").write_text(
        "「班味的内核全球统一」「班味的内核全球统一」「班味的内核全球统一」", encoding="utf-8"
    )
    rows = lint_volume(d, 1)
    # pre-rev 双份不计——仍 1/3 缺额（若计入则 4/3 达标）
    assert any("1/3" in r for r in rows), rows


def test_blind_rollup_five_chars() -> None:
    correct, total, details = lint_blind()
    assert total == 5
    assert correct >= 4, details
    # 平票/零标记行以无归属披露
    assert any("no-attribution" in d for d in details)


def test_catchphrase_window_appearance_conditioned(tmp_path: Path) -> None:
    """Appearance-conditioned window: present + zero catchphrase = WARN."""
    d = _mk_project(tmp_path)
    (d / "characters" / "major" / "lao-tuo.md").write_text(
        "---\nname: 老驼\nvoice_profile:\n  catchphrases:\n    - 别烂在肚里。\n---\n卡。\n",
        encoding="utf-8",
    )
    (d / "outline" / "volume_map.md").write_text(
        "## 第一卷：测试（第1—6章）\n\n**金句、母题物象与梗位**: 梗位复用：「班味的内核全球统一」｜金句：x\n\n"
        "  | 第1章 | 开篇 | 双钩 |\n  | 第3章 | 转折 | 老驼客串 |\n\n## 第二卷：后（第7—20章）\n  | 第9章 | 承接 | 老驼 |\n",
        encoding="utf-8",
    )
    (d / "chapters" / "chapter-1.md").write_text("正文。", encoding="utf-8")
    rows = lint_volume(d, 1)
    assert any("老驼" in r and "口癖 0 次" in r for r in rows), rows
    # 未登场卡（名不在本卷节点行、口癖不在正文）不检
    (d / "characters" / "major" / "bai-shuang.md").write_text(
        "---\nname: 白霜\nvoice_profile:\n  catchphrases:\n    - 体面得像账目。\n---\n卡。\n",
        encoding="utf-8",
    )
    rows2 = lint_volume(d, 1)
    assert not any("白霜" in r for r in rows2), rows2


# --- cards are read the way the character index reads them ---

_BLANK_NAME_LINES = [
    pytest.param("name:", id="empty"),
    pytest.param("name: null", id="null"),
    pytest.param('name: ""', id="empty-quotes"),
    pytest.param('name: "   "', id="blank"),
    pytest.param("", id="no-name-key"),
]

_VOLUME_MAP_NAMING_THE_STEM = (
    "## 第一卷：测试（第1—6章）\n\n"
    "**金句、母题物象与梗位**: 梗位复用：「班味的内核全球统一」｜金句：x\n\n"
    "  | 第1章 | 开篇 | 双钩 |\n  | 第3章 | 转折 | lao-tuo 客串 |\n\n"
    "## 第二卷：后（第7—20章）\n"
)


def _voice_card(name_line: str) -> str:
    return f"---\n{name_line}\nvoice_profile:\n  catchphrases:\n    - 别烂在肚里。\n---\n卡。\n"


def _damage(path: Path, damage: str) -> None:
    """Put a card that cannot be read at *path*: a directory, or GBK bytes."""
    if damage == "unreadable":
        path.mkdir()
    else:
        path.write_bytes(_voice_card("name: 坏卡").encode("gbk"))


def _warned_paths(logs: Iterable[Mapping[str, Any]]) -> list[str]:
    """Path of every warning that names a file."""
    return sorted(
        str(entry["path"])
        for entry in logs
        if entry.get("log_level") == "warning" and "path" in entry
    )


@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_volume_catchphrase_window_addresses_the_character_by_the_file_stem(
    tmp_path: Path, name_line: str
) -> None:
    """A card whose ``name`` is blank is addressed by its file stem: the node
    rows of the volume map name that stem, so the character is present in the
    volume, and the row names that stem.
    """
    d = _mk_project(tmp_path)
    (d / "characters" / "major" / "lao-tuo.md").write_text(_voice_card(name_line), encoding="utf-8")
    (d / "outline" / "volume_map.md").write_text(_VOLUME_MAP_NAMING_THE_STEM, encoding="utf-8")
    (d / "chapters" / "chapter-1.md").write_text("正文。", encoding="utf-8")

    rows = lint_volume(d, 1)

    assert [r for r in rows if r.startswith("[配角声口]")] == [
        "[配角声口] lao-tuo 卷内登场但口癖 0 次"
    ]


@pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
def test_volume_skips_an_unreadable_card_with_a_warning(tmp_path: Path, damage: str) -> None:
    """A major card that cannot be read is skipped with a warning that names
    it by its path. The other cards are still linted.
    """
    d = _mk_project(tmp_path)
    (d / "characters" / "major" / "lao-tuo.md").write_text(
        _voice_card("name: 老驼"), encoding="utf-8"
    )
    _damage(d / "characters" / "major" / "broken.md", damage)
    (d / "chapters" / "chapter-1.md").write_text("正文。", encoding="utf-8")

    with capture_logs() as logs:
        rows = lint_volume(d, 1)

    assert any("老驼" in r and "口癖 0 次" in r for r in rows), rows
    assert "characters/major/broken.md" in _warned_paths(logs)


def test_volume_relationship_map_is_not_a_character_card(tmp_path: Path) -> None:
    """relationships.md is the relationship map: a catchphrase in its
    frontmatter is not a character's and never exceeds the per-volume cap.
    """
    d = _mk_project(tmp_path)
    (d / "characters" / "major" / "relationships.md").write_text(
        "---\nname: relationships\nvoice_profile:\n  catchphrases:\n    - 班味的内核全球统一\n---\n",
        encoding="utf-8",
    )
    (d / "chapters" / "chapter-1.md").write_text(
        "「班味的内核全球统一」「班味的内核全球统一」「班味的内核全球统一」", encoding="utf-8"
    )

    assert lint_volume(d, 1) == []


def test_chapter_density_skips_an_unreadable_protagonist_card(tmp_path: Path) -> None:
    """A protagonist card that is not UTF-8 contributes no catchphrase and is
    reported by its path; the density row is still produced.
    """
    d = _mk_project(tmp_path)
    (d / "characters" / "protagonist.md").write_bytes("---\nname: 林烽\n---\n".encode("gbk"))
    (d / "chapters" / "chapter-1.md").write_text("他推门。", encoding="utf-8")

    with capture_logs() as logs:
        rows = lint_chapter(d, 1)

    assert rows == ["[声口] ch1(v1) 密度 0/2 缺——WARN 域(v1)"]
    assert "characters/protagonist.md" in _warned_paths(logs)
