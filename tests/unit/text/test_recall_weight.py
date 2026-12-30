"""Spec #78 T1 tests: recall registry seeding + weight checks."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from shenbi.text.recall_weight import (
    RecallEntry,
    cold_run,
    detect_recall,
    emotion_band_warnings,
    escalation_action,
    load_recall_registry,
    recall_warnings,
    seed_recall_registry,
)


def test_seeding_deng_alias_expansion(tmp_path: Path) -> None:
    (tmp_path / "characters" / "major").mkdir(parents=True)
    (tmp_path / "outline").mkdir()
    (tmp_path / "characters" / "major" / "deng.md").write_text(
        "---\nname: 灯\nrole: 情感主轴\ncurrent_state: 已故\n"
        "aliases_note: 卷一为染坊学徒萤\n---\n卡。\n",
        encoding="utf-8",
    )
    (tmp_path / "outline" / "volume_map.md").write_text(
        "## 第一卷：x（第1—10章）\n\n  | 第3章 | 转折 | 双死拍——萤死在怀里 |\n",
        encoding="utf-8",
    )
    target = seed_recall_registry(tmp_path)
    entries = load_recall_registry(target)
    # 卡面死亡 + 死亡章从提到化名的节点取证 + 化名进别名（weight 高=情感主轴）
    assert any(e.death_chapter == 3 and "萤" in e.aliases and e.weight == "高" for e in entries)


def test_seeding_alive_card_is_not_registered_by_an_unrelated_death_node(tmp_path: Path) -> None:
    """An alive card stays out of the registry even when the volume map has a
    death node at chapter 3 for another character.
    """
    (tmp_path / "characters" / "major").mkdir(parents=True)
    (tmp_path / "outline").mkdir()
    (tmp_path / "characters" / "major" / "bai-shuang.md").write_text(
        "---\nname: 白霜\nrole: 配角\ncurrent_state: active（档案馆员）\n---\n卡。\n",
        encoding="utf-8",
    )
    (tmp_path / "outline" / "volume_map.md").write_text(
        "| 第3章 | 收官 | 老塾师拒用旌名而死 |\n", encoding="utf-8"
    )

    entries = load_recall_registry(seed_recall_registry(tmp_path))

    assert entries == []


def test_seeding_death_chapter_uses_a_node_naming_the_card(tmp_path: Path) -> None:
    """Death chapter comes from a death node that names the card or an alias;
    an unrelated death node is ignored and no matching node parks the row at 0.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (tmp_path / "outline").mkdir()
    (major / "lao-tuo.md").write_text(
        "---\nname: 老驼\nrole: 配角\ncurrent_state: deceased（城破之夜战死）\n---\n卡。\n",
        encoding="utf-8",
    )
    (major / "fan-guang.md").write_text(
        "---\nname: 梵光\nrole: 配角\ncurrent_state: 已消散（只余残卷）\n---\n卡。\n",
        encoding="utf-8",
    )
    (tmp_path / "outline" / "volume_map.md").write_text(
        "| 第3章 | 收官 | 老塾师拒用旌名而死 |\n| 第8章 | 转折 | 城破之夜，老驼战死在街上 |\n",
        encoding="utf-8",
    )

    entries = {e.name: e for e in load_recall_registry(seed_recall_registry(tmp_path))}

    assert entries["老驼"].death_chapter == 8
    assert entries["梵光"].death_chapter == 0


def test_seeding_registers_a_deceased_state_without_a_matching_node(tmp_path: Path) -> None:
    """A card whose state is deceased is registered even when no death node
    names it; its death chapter is parked at 0.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "tie-mu-ge.md").write_text(
        "---\nname: 帖木哥\nrole: 配角\ncurrent_state: deceased（大雪封驿之年以身抵役）\n"
        "---\n卡。\n",
        encoding="utf-8",
    )

    entries = load_recall_registry(seed_recall_registry(tmp_path))

    assert [(e.name, e.death_chapter) for e in entries] == [("帖木哥", 0)]


def test_seeding_living_card_mentioning_death_words_in_prose(tmp_path: Path) -> None:
    """A card whose current_state is active stays alive even when the prose
    mentions 已故 or 已消散 elsewhere on the card.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "deng.md").write_text(
        "---\nname: 灯\nrole: 配角\ncurrent_state: active\n---\n她想起已故的师父与已消散的旧梦。\n",
        encoding="utf-8",
    )

    entries = load_recall_registry(seed_recall_registry(tmp_path))

    assert entries == []


def test_seeding_minor_heuristic(tmp_path: Path) -> None:
    (tmp_path / "characters" / "minor").mkdir(parents=True)
    (tmp_path / "outline").mkdir()
    (tmp_path / "characters" / "minor" / "lao-shu-shi.md").write_text(
        "---\nname: 老塾师\n---\n他拒用旌名而死。\n", encoding="utf-8"
    )
    (tmp_path / "outline" / "volume_map.md").write_text(
        "  | 第6章 | 承接 | 老塾师拒用旌名而死 |\n", encoding="utf-8"
    )
    entries = load_recall_registry(seed_recall_registry(tmp_path))
    assert any(e.name == "老塾师" for e in entries)


def test_detect_recall_three_lexicons(tmp_path: Path) -> None:
    e = RecallEntry(name="萤", death_chapter=3, aliases=("那珂",))
    assert detect_recall("他把红纸包收好。", e, ["红纸包"])
    assert detect_recall("「那珂，水凉。」", e, [])
    assert not detect_recall("他推门，落座，研墨。", e, [])


def test_recall_window_warn_and_half_window(tmp_path: Path) -> None:
    (tmp_path / "truth").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "truth" / "recall_registry.md").write_text(
        "| 死者名 | 死亡章 | 权重 | 化名 | 末触章 |\n|---|---|---|---|---|\n| 萤 | 2 | 高 | — | 2 |\n",
        encoding="utf-8",
    )
    for n in range(3, 11):
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text(
            "他推门，落座，研墨。", encoding="utf-8"
        )
    # 高权重半窗 4：ch10 距 ch2 = 8 > 4 → WARN
    rows = recall_warnings(tmp_path, 10, recall_window=8)
    assert any("萤" in r and "超窗8章" in r and "窗4" in r for r in rows), rows
    # 中权重全窗 8：8 > 8 不成立 → 无 WARN
    (tmp_path / "truth" / "recall_registry.md").write_text(
        "| 死者名 | 死亡章 | 权重 | 化名 | 末触章 |\n|---|---|---|---|---|\n| 萤 | 2 | 中 | — | 2 |\n",
        encoding="utf-8",
    )
    assert recall_warnings(tmp_path, 10, recall_window=8) == []
    # 触点重置
    (tmp_path / "chapters" / "chapter-8.md").write_text("半张红纸从怀里滑出。", encoding="utf-8")
    assert recall_warnings(tmp_path, 10, recall_window=8, extra_lexicons=("红纸",)) == []


def test_cold_run_and_escalation(tmp_path: Path) -> None:
    (tmp_path / "plans").mkdir(parents=True)
    (tmp_path / "outline").mkdir()
    for n, tone in ((6, "悲"), (7, "惧"), (8, "平")):
        (tmp_path / "plans" / f"chapter-{n}-plan.md").write_text(
            f"emotion_tone: {tone}\n", encoding="utf-8"
        )
    (tmp_path / "outline" / "volume_map.md").write_text(
        "  | 第12章 | 转折 | 灰烬反扑 |\n", encoding="utf-8"
    )
    assert cold_run(tmp_path, 8) == 3
    assert "第12章" in (escalation_action(tmp_path, 8) or "")
    assert escalation_action(tmp_path, 8) != "CHECKPOINT"
    # 5 连 → CHECKPOINT
    for n in (4, 5):
        (tmp_path / "plans" / f"chapter-{n}-plan.md").write_text(
            "emotion_tone: 悲\n", encoding="utf-8"
        )
    assert escalation_action(tmp_path, 8) == "CHECKPOINT"
    # 卷末降级（3 连取用降级；5 连熔断不受卷末影响——先验证 5 连仍 CHECKPOINT）
    assert escalation_action(tmp_path, 8) == "CHECKPOINT"
    (tmp_path / "outline" / "volume_map.md").write_text(
        "  | 第2章 | 转折 | 已过 |\n", encoding="utf-8"
    )
    # 回到 3 连（删两章 memo）→ 卷末无后续节点 → None（降级 WARN 语义）
    (tmp_path / "plans" / "chapter-4-plan.md").unlink()
    (tmp_path / "plans" / "chapter-5-plan.md").unlink()
    assert cold_run(tmp_path, 8) == 3
    assert escalation_action(tmp_path, 8) is None
    # emotion-band 行
    rows = emotion_band_warnings(tmp_path, 8)
    assert any("[emotion-band]" in r and "冷章" in r for r in rows)


def test_genre_recall_window_domain(tmp_path: Path) -> None:
    import json

    from shenbi.contracts.skills.genre_config import GenreConfig

    gc = (
        Path(__file__).resolve().parents[3]
        / "tests"
        / "fixtures"
        / "genre-config-xinghuo-probe17.json"
    )
    base = json.loads(gc.read_text(encoding="utf-8"))
    base.setdefault(
        "market_params",
        {"payoff_density": {"window": 3, "min": 1}, "hook_grading": {"max_consecutive_micro": 2}},
    )
    base["market_params"]["recall_window"] = {"window": 8}
    GenreConfig.model_validate(base)
    base["market_params"]["recall_window"] = {"window": 99}
    with pytest.raises(ValueError, match="recall_window"):
        GenreConfig.model_validate(base)


def test_injection_block_and_checkpoint(tmp_path: Path) -> None:
    """T3 接线面：dispatch 注入块（escalation/回触）+ 5 连熔断 set_checkpoint."""
    (tmp_path / "plans").mkdir(parents=True)
    (tmp_path / "chapters").mkdir()
    (tmp_path / "outline").mkdir()
    for n in (6, 7, 8):
        (tmp_path / "plans" / f"chapter-{n}-plan.md").write_text(
            "emotion_tone: 悲\n", encoding="utf-8"
        )
    (tmp_path / "outline" / "volume_map.md").write_text(
        "  | 第12章 | 转折 | 灰烬反扑 |\n", encoding="utf-8"
    )
    (tmp_path / "truth").mkdir()
    (tmp_path / "truth" / "recall_registry.md").write_text(
        "| 死者名 | 死亡章 | 权重 | 化名 | 末触章 |\n|---|---|---|---|---|\n| 萤 | 2 | 高 | — | 2 |\n",
        encoding="utf-8",
    )
    for n in (6, 7, 8):
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text("他推门。", encoding="utf-8")
    # 注入块内容函数（dispatch_helper 的注入分支以这两个函数为内容源——
    # 分支装配由 suppress/checkpoint 单测与集成面覆盖）
    from shenbi.text.recall_weight import escalation_action, recall_warnings

    act = escalation_action(tmp_path, 8)
    assert act and "第12章" in act
    rw = recall_warnings(tmp_path, 8, recall_window=8)
    assert any("萤" in r for r in rw)


def test_suppression_gate() -> None:
    """跨族共发抑制：3 连冷时 genre-config 触发让位。"""
    import tempfile

    from shenbi.pipeline.triggers import _emotion_injection_active

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "plans").mkdir(parents=True)
        for n in (6, 7, 8):
            (d / "plans" / f"chapter-{n}-plan.md").write_text(
                "emotion_tone: 悲\n", encoding="utf-8"
            )
        assert _emotion_injection_active(d, 8)
        (d / "plans" / "chapter-7-plan.md").unlink()
        assert not _emotion_injection_active(d, 8)


def test_row_schema_structural_exclusion() -> None:
    from shenbi.pipeline.triggers import count_drift_alerts

    text = "- [recall] ch8 萤 超窗6章（窗4）\n- [emotion-band] ch8 冷章（悲；连续3）\n"
    assert count_drift_alerts(text) == 0


# --- cards are read the way the character index reads them ---

_BLANK_NAME_LINES = [
    pytest.param("name:", id="empty"),
    pytest.param("name: null", id="null"),
    pytest.param('name: ""', id="empty-quotes"),
    pytest.param('name: "   "', id="blank"),
    pytest.param("", id="no-name-key"),
]


def _dead_card(name_line: str) -> str:
    """A card the seeder registers as dead: its ``current_state`` says 已故."""
    return f"---\n{name_line}\nrole: 配角\ncurrent_state: 已故\n---\n他拒用旌名而死。\n"


def _damage(path: Path, damage: str) -> None:
    """Put a card that cannot be read at *path*: a directory, or GBK bytes."""
    if damage == "unreadable":
        path.mkdir()
    else:
        path.write_bytes(_dead_card("name: 坏卡").encode("gbk"))


def _warned_paths(logs: Iterable[Mapping[str, Any]]) -> list[str]:
    """Path of every warning that names a file."""
    return sorted(
        str(entry["path"])
        for entry in logs
        if entry.get("log_level") == "warning" and "path" in entry
    )


@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_seeding_blank_card_name_registers_the_file_stem(tmp_path: Path, name_line: str) -> None:
    """A dead character whose card ``name`` is blank is registered under the
    card's file stem, never under ``null``, the quotes or the next key.
    """
    (tmp_path / "characters" / "major").mkdir(parents=True)
    (tmp_path / "characters" / "major" / "lao-shu-shi.md").write_text(
        _dead_card(name_line), encoding="utf-8"
    )

    entries = load_recall_registry(seed_recall_registry(tmp_path))

    assert [e.name for e in entries] == ["lao-shu-shi"]


@pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
def test_seeding_skips_an_unreadable_card_with_a_warning(tmp_path: Path, damage: str) -> None:
    """A major card that cannot be read is skipped with a warning that names
    it by its path. The other dead cards are still registered.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "lao-shu-shi.md").write_text(_dead_card("name: 老塾师"), encoding="utf-8")
    _damage(major / "broken.md", damage)

    with capture_logs() as logs:
        entries = load_recall_registry(seed_recall_registry(tmp_path))

    assert [e.name for e in entries] == ["老塾师"]
    assert "characters/major/broken.md" in _warned_paths(logs)


def _project_with_a_dead_character(tmp_path: Path) -> Path:
    """萤 died in chapter 2 with weight 高: chapter 10 lies 8 chapters later,
    past the half window of 4, unless a chapter in between touches her.
    """
    (tmp_path / "truth").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "characters").mkdir()
    (tmp_path / "truth" / "recall_registry.md").write_text(
        "| 死者名 | 死亡章 | 权重 | 化名 | 末触章 |\n|---|---|---|---|---|\n| 萤 | 2 | 高 | — | 2 |\n",
        encoding="utf-8",
    )
    for n in range(3, 11):
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text(
            "他推门，落座，研墨。", encoding="utf-8"
        )
    return tmp_path


@pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
def test_recall_lexicons_skip_an_unreadable_card_with_a_warning(
    tmp_path: Path, damage: str
) -> None:
    """A card that cannot be read contributes nothing to the recall lexicons
    and is reported by its path; the catchphrases of the other cards still
    count as a touch.
    """
    project = _project_with_a_dead_character(tmp_path)
    (project / "chapters" / "chapter-8.md").write_text("「这笔我先记下。」他说。", encoding="utf-8")
    major = project / "characters" / "major"
    major.mkdir()
    (major / "zhujue.md").write_text(
        "---\nname: 主角\nvoice_profile:\n  catchphrases:\n    - 这笔我先记下\n---\n",
        encoding="utf-8",
    )
    _damage(major / "broken.md", damage)

    with capture_logs() as logs:
        rows = recall_warnings(project, 10, recall_window=8)

    assert rows == []
    assert "characters/major/broken.md" in _warned_paths(logs)


def test_recall_lexicons_do_not_read_the_relationship_map(tmp_path: Path) -> None:
    """characters/relationships.md is the relationship map: a catchphrase in
    its frontmatter is not a character's and does not count as a touch.
    """
    project = _project_with_a_dead_character(tmp_path)
    (project / "characters" / "relationships.md").write_text(
        "---\nname: relationships\nvoice_profile:\n  catchphrases:\n    - 关系暗号\n---\n",
        encoding="utf-8",
    )
    (project / "chapters" / "chapter-8.md").write_text("关系暗号响了一声。", encoding="utf-8")

    assert recall_warnings(project, 10, recall_window=8) == ["[recall] ch10 萤 超窗8章（窗4）"]


def test_recall_lexicons_only_read_registered_name_rows(tmp_path: Path) -> None:
    """Ticket 05: 代词白名单 and 禁用名 cells must not enter the recall lexicon."""
    project = _project_with_a_dead_character(tmp_path)
    (project / "truth" / "name_registry.md").write_text(
        "| 类别 | 名 | 备注 |\n|---|---|---|\n"
        "| 登记名 | 临 | 正字 |\n"
        "| 代词白名单 | 他 | 叙述代词 |\n"
        "| 禁用名 | 灯 | 保留 |\n",
        encoding="utf-8",
    )
    (project / "chapters" / "chapter-8.md").write_text("他 推门。灯 亮着。", encoding="utf-8")

    assert recall_warnings(project, 10, recall_window=8) == ["[recall] ch10 萤 超窗8章（窗4）"]


def test_recall_lexicons_trim_registered_name_cell(tmp_path: Path) -> None:
    """Ticket 05: the 登记名 value is trimmed so padding does not defeat the match."""
    project = _project_with_a_dead_character(tmp_path)
    (project / "truth" / "name_registry.md").write_text(
        "| 类别 | 名 | 备注 |\n|---|---|---|\n| 登记名 | 临 | 正字 |\n",
        encoding="utf-8",
    )
    (project / "chapters" / "chapter-8.md").write_text("临推门。", encoding="utf-8")

    assert recall_warnings(project, 10, recall_window=8) == []
