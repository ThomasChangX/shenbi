"""spec #75 T4: prop owner chain + card attribute consistency."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from shenbi.gates.g4.cross_chapter import (
    CrossChapterContext,
    check_cross_chapter,
    load_card_attributes,
    load_known_orgs,
)

FIX = Path(__file__).resolve().parents[4] / "tests/fixtures/cross-chapter-regression"


@pytest.mark.integration
def test_wound4_prop_chain_fixture() -> None:
    """Wound true-positive over regression fixture."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "chapter-1.md").write_text("他把红纸包收进袖子。", encoding="utf-8")
        (d / "chapter-2.md").write_text("他把红纸包塞给了老妇。", encoding="utf-8")
        (d / "truth").mkdir()
        (d / "truth" / "prop_registry.md").write_text(
            "| 实体 | owner |\n| 红纸包 | 小满→我(ch1) |\n", encoding="utf-8"
        )
        memo = d / "chapter-2-plan.md"
        memo.write_text(
            "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n",
            encoding="utf-8",
        )
        issues = check_cross_chapter(
            d / "chapter-2.md",
            d / "chapter-1.md",
            memo,
            CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
        )
        assert any("红纸包" in det and "经手" in det for _cid, det in issues)


@pytest.mark.integration
def test_wound5_card_gender_org_fixture() -> None:
    """Wound true-positive over regression fixture."""
    issues = check_cross_chapter(
        FIX / "chapters" / "chapter-1.md",
        None,  # card check runs on the first chapter too
        None,
        CrossChapterContext(project_dir=FIX),
    )
    assert any("小满" in det for _cid, det in issues), issues
    assert any("机构" in det or "星象局" in det for _cid, det in issues), issues


def test_card_attributes_parsed() -> None:
    cards = load_card_attributes(FIX / "characters" / "major", FIX)
    # keyed by the card's name: frontmatter (the prose name), not the stem
    assert "小满" in cards
    assert cards["小满"]["性别代词"] == "他"
    assert cards["小满"]["机构"] == "星象局"


_BLANK_NAME_LINES = [
    pytest.param("name:", id="empty"),
    pytest.param("name: null", id="null"),
    pytest.param("name: ~", id="tilde"),
    pytest.param('name: ""', id="empty-quotes"),
    pytest.param('name: "   "', id="blank"),
]


@pytest.mark.parametrize(
    ("filename", "stem"), [("wu_ming.md", "wu_ming"), ("protagonist.md", "protagonist")]
)
@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_blank_card_name_addresses_the_character_by_the_file_stem(
    tmp_path: Path, filename: str, stem: str, name_line: str
) -> None:
    """A card whose ``name`` is blank is keyed by its file stem, the way the
    character index addresses it.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / filename).write_text(f"---\n{name_line}\n性别: 男\n---\n", encoding="utf-8")

    assert list(load_card_attributes(major)) == [stem]


@pytest.mark.parametrize(
    ("card_name", "prose_name", "expected_name"),
    [
        ("灯（未出场·末世女主）", "灯", "灯"),
        ("小满", "小满", "小满"),
    ],
    ids=["parenthetical", "normal"],
)
def test_card_attributes_check_uses_the_net_name(
    tmp_path: Path, card_name: str, prose_name: str, expected_name: str
) -> None:
    """A card whose ``name`` ends with a parenthetical note is checked under
    its net name, the name the prose uses; a normal name is unchanged.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "card.md").write_text(f"---\nname: {card_name}\n性别: 男\n---\n", encoding="utf-8")
    chapter = tmp_path / "chapter-1.md"
    chapter.write_text(f"{prose_name}回到了屋里。她关上门。\n", encoding="utf-8")

    issues = check_cross_chapter(chapter, None, None, CrossChapterContext(project_dir=tmp_path))

    assert list(load_card_attributes(major, tmp_path)) == [expected_name]
    assert any(
        cid == "pronoun_mismatch" and f"角色「{expected_name}」" in det for cid, det in issues
    ), issues


def test_only_parenthetical_card_name_keeps_the_original_name(tmp_path: Path) -> None:
    """Dropping the note would leave nothing, so the name stays as written and
    the card checks still address it by that text.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "card.md").write_text("---\nname: （未出场）\n性别: 男\n---\n", encoding="utf-8")
    chapter = tmp_path / "chapter-1.md"
    chapter.write_text("（未出场）回到了屋里。她关上门。\n", encoding="utf-8")

    issues = check_cross_chapter(chapter, None, None, CrossChapterContext(project_dir=tmp_path))

    assert list(load_card_attributes(major, tmp_path)) == ["（未出场）"]
    assert any(cid == "pronoun_mismatch" and "角色「（未出场）」" in det for cid, det in issues), (
        issues
    )


@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_blank_card_name_does_not_skip_the_card_checks(tmp_path: Path, name_line: str) -> None:
    """The prose names the character ``wu_ming`` and then says 她, the card
    says 男: pronoun_mismatch is reported. A blank name used to key the card
    as ``null`` or ``性别:``, which never occurs in prose, so all three card
    checks were skipped.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "wu_ming.md").write_text(f"---\n{name_line}\n性别: 男\n---\n", encoding="utf-8")
    chapter = tmp_path / "chapter-1.md"
    chapter.write_text("wu_ming回到了屋里。她关上门。\n", encoding="utf-8")

    issues = check_cross_chapter(chapter, None, None, CrossChapterContext(project_dir=tmp_path))

    assert any(cid == "pronoun_mismatch" and "wu_ming" in det for cid, det in issues), issues


def _damage(path: Path, damage: str) -> None:
    """Put a card that cannot be read at *path*: a directory, or GBK bytes."""
    if damage == "unreadable":
        path.mkdir()
    else:
        path.write_bytes("---\nname: 坏卡\n性别: 男\n机构: 坏机构\n---\n".encode("gbk"))


def _warned_paths(logs: Iterable[Mapping[str, Any]]) -> list[str]:
    """Path of every warning that names a file."""
    return sorted(
        str(entry["path"])
        for entry in logs
        if entry.get("log_level") == "warning" and "path" in entry
    )


@pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
def test_unreadable_major_card_is_skipped_with_a_warning(tmp_path: Path, damage: str) -> None:
    """One major card that cannot be read no longer stops the cross-chapter
    check. The card is skipped with a warning that names it by its path
    relative to the project directory, and the other cards are checked as
    usual.
    """
    major = tmp_path / "characters" / "major"
    major.mkdir(parents=True)
    (major / "xiaoman.md").write_text(
        "---\nname: 小满\n性别: 男\n机构: 渡鸦局\n---\n", encoding="utf-8"
    )
    _damage(major / "broken.md", damage)
    chapter = tmp_path / "chapter-1.md"
    chapter.write_text("小满回到了屋里。她关上门。\n", encoding="utf-8")

    with capture_logs() as logs:
        issues = check_cross_chapter(chapter, None, None, CrossChapterContext(project_dir=tmp_path))

    assert issues == [
        ("pronoun_mismatch", "角色「小满」正文用「她」而卡为男性代词（修复者: 卡修/settling）")
    ]
    assert set(_warned_paths(logs)) == {"characters/major/broken.md"}

    orgs = load_known_orgs(major)
    assert "渡鸦局" in orgs
    assert "坏机构" not in orgs
    assert list(load_card_attributes(major, tmp_path)) == ["小满"]


def test_handled_prop_passes() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "chapter-1.md").write_text("他把红纸包收进袖子。", encoding="utf-8")
        (d / "chapter-2.md").write_text("红纸包在怀里焐着。", encoding="utf-8")
        memo = d / "chapter-2-plan.md"
        memo.write_text(
            "- 物象: 红纸包|小满→我\n- 时间锚: 腊月十五\n- 余额: 12文\n- POV: 他\n"
            "- 场景1: 1900字｜独立型｜收束钩：x\n",
            encoding="utf-8",
        )
        (d / "truth").mkdir()
        (d / "truth" / "prop_registry.md").write_text(
            "| 实体 | owner |\n| 红纸包 | 小满→我(ch1) |\n", encoding="utf-8"
        )
        issues = check_cross_chapter(
            d / "chapter-2.md",
            d / "chapter-1.md",
            memo,
            CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
        )
        assert not any("经手" in det for _cid, det in issues)


def test_plain_mention_with_registry_is_legal(tmp_path: Path) -> None:
    """Round-2 review: unchanged-owner mention (no hand-off) is LEGAL per
    spec invariant 4's 或-rule — the deterministic re-dispatch loop the
    reviewer demonstrated (every recurring-prop chapter failing from batch
    2 onward) must not exist.
    """
    d = tmp_path
    (d / "chapter-1.md").write_text("他把红纸包收进袖子。", encoding="utf-8")
    (d / "chapter-2.md").write_text("红纸包在怀里焐着。", encoding="utf-8")
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n", encoding="utf-8"
    )
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], issues


@pytest.mark.parametrize(
    "body",
    [
        "红纸包还在怀里焐着。",
        "红纸包还在桌上。",
        "他怀里还有红纸包。",
        "骨哨还没响，红纸包收着。",
        "怀表还走着，红纸包完好。",
    ],
)
def test_adverb_hai_plain_mentions_legal(tmp_path: Path, body: str) -> None:
    """Round-3 review: the adverb 还 (still) is not the verb 还 (return) —
    «X还在/还有X» is top-frequency carrying prose, never a hand-off.
    """
    d = tmp_path
    (d / "chapter-1.md").write_text("他收下红纸包。", encoding="utf-8")
    (d / "chapter-2.md").write_text(body, encoding="utf-8")
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n", encoding="utf-8"
    )
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], issues


def test_declaration_origin_cross_checked(tmp_path: Path) -> None:
    """Round-3 review: a declaration is not free text — its stated hand-off
    origin must sit inside the registry's recorded owner cell.
    """
    d = tmp_path
    (d / "chapter-1.md").write_text("他收下红纸包。", encoding="utf-8")
    (d / "chapter-2.md").write_text("红纸包在怀里。", encoding="utf-8")
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n", encoding="utf-8"
    )
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n"
        "- 物象: 红纸包|萤→老妇\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert any("经手起点" in det and "期望 owner" in det for _cid, det in issues), issues


def test_transfer_declaration_exempts(tmp_path: Path) -> None:
    d = tmp_path
    (d / "chapter-1.md").write_text("他把红纸包收进袖子。", encoding="utf-8")
    (d / "chapter-2.md").write_text("他把红纸包塞给了老妇。", encoding="utf-8")
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n", encoding="utf-8"
    )
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n"
        "- 物象: 红纸包|我→老妇\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], issues


def test_legacy_memo_exempts_prop_check(tmp_path: Path) -> None:
    """Legacy memo (no scene-budget block): declaration cross-check exempt —
    G4.cp already WARNs on the legacy shape.
    """
    d = tmp_path
    (d / "chapter-1.md").write_text("他把红纸包收进袖子。", encoding="utf-8")
    (d / "chapter-2.md").write_text("他把红纸包塞给了老妇。", encoding="utf-8")
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n", encoding="utf-8"
    )
    memo = d / "chapter-2-plan.md"
    memo.write_text("# 旧式备忘\n", encoding="utf-8")
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], issues


def test_bundle_follower_chain_advance(tmp_path: Path) -> None:
    """Round-4 review: the follower's check runs BEFORE the leader settles —
    the leader's on-disk memo hop must advance the expected origin.
    """
    d = tmp_path
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 小满 |\n", encoding="utf-8"
    )
    (d / "plans").mkdir()
    (d / "chapter-1.md").write_text("他收下红纸包。", encoding="utf-8")
    (d / "chapter-2.md").write_text("红纸包在老妇手里。", encoding="utf-8")
    (d / "plans" / "chapter-1-plan.md").write_text(
        "### 场景预算\n- 时间锚: 腊月初十\n- 物象: 红纸包|小满→萤\n", encoding="utf-8"
    )
    memo = d / "plans" / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n"
        "- 物象: 红纸包|萤→老妇\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], issues


def test_same_memo_two_lines_chain(tmp_path: Path) -> None:
    """Two declaration lines for one prop chain in order (round-4 fix — the
    old dict() collapsed them and failed the survivor).
    """
    d = tmp_path
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 小满→萤 |\n", encoding="utf-8"
    )
    (d / "chapter-1.md").write_text("他收下红纸包。", encoding="utf-8")
    (d / "chapter-2.md").write_text("红纸包几经手。", encoding="utf-8")
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n"
        "- 物象: 红纸包|萤→甲\n- 物象: 红纸包|甲→老妇\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], issues


@pytest.mark.parametrize(
    ("body", "label"),
    [
        ("红纸包给了她一点底气。", "metaphor bestowal (quantity)"),
        ("红纸包给了她底气。", "metaphor bestowal (bare)"),
        ("骨哨给了他安全感。", "metaphor bestowal (safety)"),
        ("怀表给了她温暖。", "metaphor bestowal (warmth)"),
        ("红纸包给了他勇气。", "metaphor bestowal (courage)"),
        ("怀表换了根新表链，红纸包收好。", "accessory replacement"),
        ("红纸包换了层油纸。", "re-wrap"),
        ("红纸包换了两斗米。", "barter residual FN (documented)"),
    ],
)
def test_metaphor_and_replacement_not_transfers(tmp_path: Path, body: str, label: str) -> None:
    d = tmp_path
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n| 怀表 | 我 |\n", encoding="utf-8"
    )
    (d / "chapter-1.md").write_text("他收下红纸包。", encoding="utf-8")
    (d / "chapter-2.md").write_text(body, encoding="utf-8")
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert issues == [], f"{label}: {issues}"


def test_comma_hijack_variant_clean() -> None:
    """Round-4 pin: the comma-joined inanimate clause (lamp goes out, she
    does not move) does not make the lamp a present character.
    """
    from shenbi.gates.g4.cross_chapter import reserved_name_hijack_hits

    assert reserved_name_hijack_hits("灯灭了，她没动。\n\n灯灭了，她没动。", ("灯",)) == []


def test_object_position_inner_verb_clean() -> None:
    """Round-4 pin: «他在心里记了灯的位置» — the reserved name is the inner
    verb's OBJECT, not the bound narrator.
    """
    from shenbi.gates.g4.cross_chapter import protagonist_binding_hits

    assert protagonist_binding_hits("他在心里记了灯的位置。", "灯", ("临", "他")) == []


@pytest.mark.parametrize(
    ("body", "label"),
    [
        ("红纸包给了张三。", "surname recipient"),
        ("红纸包递给支书。", "title recipient"),
        ("他把红纸包交到张寡妇手里。", "branch-1 title recipient"),
        ("送了张婶红纸包。", "branch-2 surname recipient"),
        ("他塞给他个暖炉。", "colloquial 个 before prop"),
    ],
)
def test_real_recipient_handoffs_fire(tmp_path: Path, body: str, label: str) -> None:
    """Round-5 review: the reject window must not sit over the recipient —
    张三/支书/张寡妇/张婶-class walk-on recipients are real hand-offs.
    """
    d = tmp_path
    (d / "truth").mkdir()
    (d / "truth" / "prop_registry.md").write_text(
        "| 实体 | owner |\n| 红纸包 | 我 |\n| 暖炉 | 我 |\n", encoding="utf-8"
    )
    (d / "chapter-1.md").write_text("他收下红纸包。", encoding="utf-8")
    (d / "chapter-2.md").write_text(body, encoding="utf-8")
    memo = d / "chapter-2-plan.md"
    memo.write_text(
        "### 场景预算与收束钩\n- 时间锚: 腊月初十\n- 余额: 十文\n- POV: 他\n",
        encoding="utf-8",
    )
    issues = check_cross_chapter(
        d / "chapter-2.md",
        d / "chapter-1.md",
        memo,
        CrossChapterContext(project_dir=d, registry_dir=d / "truth"),
    )
    assert any("经手" in det for _cid, det in issues), f"{label}: {issues}"
