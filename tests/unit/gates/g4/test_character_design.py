"""Bespoke error-path tests for g4_character_design.

character_design inspects each fp; files with "protagonist" in their path
and a .md suffix trigger the frontmatter checks. project_dir (used for the
characters/major/ scan) is fps[0].parent.parent.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from shenbi.gates.g4.character_design import g4_character_design


def _result(s: str) -> dict[str, Any]:
    return json.loads(s)


def _project(tmp_path: Path) -> tuple[Path, Path]:
    project_dir = tmp_path / "project"
    chars = project_dir / "characters" / "protagonist"
    chars.mkdir(parents=True)
    # fps[0].parent.parent must == project_dir; protagonist file sits two deep.
    protag = chars / "protagonist-01.md"
    return project_dir, protag


def _protagonist_md(overrides: dict[str, object] | None = None) -> str:
    """Full valid protagonist frontmatter; callers strip fields via overrides."""
    fm: dict[str, object] = {
        "name": "主角",
        "role": "protagonist",
        "personality_tags": ["勇敢"],
        "core_value": "正义",
        "goal_surface": "变强",
        "goal_deep": "复仇",
        "fear": "失败",
        "arc_type": "成长",
        "arc_starting": "弱小",
        "arc_turning": "觉醒",
        "arc_ending": "强大",
        "voice_profile": {
            "speech_patterns": ["直接", "简短"],
            "catchphrases": ["绝不会"],
            "avoid_patterns": ["啰嗦"],
        },
    }
    if overrides:
        fm.update(overrides)
    # Emit YAML-ish frontmatter (delimited by ---) that yload can parse.
    import yaml

    return "---\n" + yaml.safe_dump(fm, allow_unicode=True) + "---\n\n# 主角\n"


def test_fails_when_protagonist_missing_required_field(tmp_path: Path) -> None:
    """protagonist.md missing a required field (core_value) -> FAIL with G4.protag.missing_core_value."""
    project_dir, protag = _project(tmp_path)
    # Remove core_value by overriding to empty string (triggers the falsy guard).
    body = _protagonist_md({"core_value": ""})
    protag.write_text(body, encoding="utf-8")

    result = _result(g4_character_design([str(protag)], rd=str(project_dir)))
    assert result["status"] == "FAIL"
    assert any("G4.protag.missing_core_value" in mf for mf in result["must_fix"])


@pytest.mark.parametrize(
    "name_line",
    [
        pytest.param("name:", id="empty"),
        pytest.param("name: null", id="null"),
        pytest.param("name: ~", id="tilde"),
    ],
)
def test_fails_when_protagonist_name_is_null(tmp_path: Path, name_line: str) -> None:
    """protagonist.md with a null name -> FAIL with G4.protag.missing_name.

    YAML reads an empty ``name:``, ``null`` and ``~`` as None. The required-field
    check counted that None as a present name.
    """
    project_dir, protag = _project(tmp_path)
    protag.write_text(
        _protagonist_md().replace("name: 主角\n", f"{name_line}\n", 1), encoding="utf-8"
    )

    result = _result(g4_character_design([str(protag)], rd=str(project_dir)))
    assert result["status"] == "FAIL"
    assert any(mf.startswith("G4.protag.missing_name") for mf in result["must_fix"])
    assert not any(c.get("id") == "G4.protag.name" for c in result["checks"])


def test_fails_when_protagonist_frontmatter_is_invalid_yaml(tmp_path: Path) -> None:
    """protagonist.md with unparseable frontmatter -> FAIL with G4.protag.yaml_error."""
    project_dir, protag = _project(tmp_path)
    protag.write_text(
        "---\nname: 主角\n  bad: : : indent\n---\n\n# 主角\n",
        encoding="utf-8",
    )

    result = _result(g4_character_design([str(protag)], rd=str(project_dir)))
    assert result["status"] == "FAIL"
    assert any("G4.protag.yaml_error" in mf for mf in result["must_fix"])


def test_fails_when_voice_profile_array_below_minimum(tmp_path: Path) -> None:
    """voice_profile.speech_patterns with 1 entry (< 2) -> FAIL with G4.voice.speech_patterns."""
    project_dir, protag = _project(tmp_path)
    body = _protagonist_md(
        {
            "voice_profile": {
                "speech_patterns": ["only one"],
                "catchphrases": ["x"],
                "avoid_patterns": ["y"],
            }
        }
    )
    protag.write_text(body, encoding="utf-8")

    result = _result(g4_character_design([str(protag)], rd=str(project_dir)))
    assert result["status"] == "FAIL"
    assert any("G4.voice.speech_patterns:need_2_got_1" in mf for mf in result["must_fix"])


def _protag_at_depth_two(tmp_path: Path) -> Path:
    """Protagonist file at <project>/<sub>/protagonist-01.md so that
    fps[0].parent.parent == project_dir (needed for the major_chars scan).
    """
    sub = tmp_path / "project" / "out"
    sub.mkdir(parents=True)
    return sub / "protagonist-01.md"


def test_fails_when_major_chars_dir_has_fewer_than_three(tmp_path: Path) -> None:
    """characters/major/ with < 3 files -> FAIL with G4.cd.major_chars."""
    protag = _protag_at_depth_two(tmp_path)
    protag.write_text(_protagonist_md(), encoding="utf-8")
    project_dir = protag.parent.parent
    major = project_dir / "characters" / "major"
    major.mkdir(parents=True)
    (major / "only.md").write_text("# x\n", encoding="utf-8")

    result = _result(g4_character_design([str(protag)], rd=str(project_dir)))
    assert result["status"] == "FAIL"
    assert any("G4.cd.major_chars" in mf for mf in result["must_fix"])


def test_fails_when_major_chars_dir_missing(tmp_path: Path) -> None:
    """No characters/major/ dir -> FAIL with G4.cd.major_chars:directory_missing."""
    protag = _protag_at_depth_two(tmp_path)
    protag.write_text(_protagonist_md(), encoding="utf-8")
    project_dir = protag.parent.parent

    result = _result(g4_character_design([str(protag)], rd=str(project_dir)))
    assert result["status"] == "FAIL"
    assert any("G4.cd.major_chars:directory_missing" in mf for mf in result["must_fix"])


def test_passes_when_relationships_has_three_pairs_and_major_chars(tmp_path: Path) -> None:
    """relationships.md with >=3 '## 关系对' and >=3 major chars -> both PASS.

    Covers g4 lines 82-88 (relationships check) and major_chars PASS (threshold >=3).
    """
    project_dir = tmp_path / "project"
    sub = project_dir / "skill-output"
    sub.mkdir(parents=True)
    rel = sub / "relationships.md"
    rel.write_text(
        "# R\n\n## 关系对\n主角-反派\n\n## 关系对\n主角-导师\n\n## 关系对\n导师-反派\n",
        encoding="utf-8",
    )
    major = project_dir / "characters" / "major"
    major.mkdir(parents=True)
    (major / "hero.md").write_text("# Hero\n", encoding="utf-8")
    (major / "villain.md").write_text("# Villain\n", encoding="utf-8")
    (major / "mentor.md").write_text("# Mentor\n", encoding="utf-8")
    result = _result(g4_character_design([str(rel)], rd=str(project_dir)))
    assert any(c.get("id") == "G4.rel.pairs" and c.get("s") == "PASS" for c in result["checks"])
    assert any(
        c.get("id") == "G4.cd.major_chars" and c.get("s") == "PASS" for c in result["checks"]
    )


# ── SKILL.md content tests (Task 6: 4-phase restructuring) ──────────────────


def test_skill_md_has_four_explicit_phases():
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-character-design" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")
    assert (
        "Phase 1:" in content or "阶段一" in content or "第一阶段" in content
    )  # Chinese or English
    assert "Phase 2:" in content
    assert "Phase 3:" in content
    assert "Phase 4:" in content


def test_skill_md_has_iron_law_for_named_characters():
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-character-design" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")
    assert "every character" in content.lower() or "iron law" in content.lower()
    assert "chapter_outline" in content or "three_act" in content


def test_skill_md_declares_major_and_minor_writes():
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-character-design" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")
    assert "characters/major/" in content
    assert "characters/minor/" in content


def test_skill_md_includes_archetype_sources_requirement():
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-character-design" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")
    assert "archetype_sources" in content
    assert "historical" in content.lower() or "archetype" in content.lower()


# ── Task 7: Raise G4.cd.major_chars threshold and add G4.cd.minor_chars ──────


@pytest.fixture
def project_with_characters(tmp_path: Path) -> Path:
    """Create a project directory with character archives."""
    major_dir = tmp_path / "characters" / "major"
    minor_dir = tmp_path / "characters" / "minor"
    major_dir.mkdir(parents=True)
    minor_dir.mkdir(parents=True)

    # Create protagonist
    protag = tmp_path / "characters" / "protagonist.md"
    protag.write_text("""---
name: Lin Feng
role: protagonist
personality_tags: [brave, curious, loyal, determined, compassionate]
core_value: Freedom
goal_surface: Become strongest cultivator
goal_deep: Protect those he loves
fear: Powerlessness
arc_type: hero's journey
arc_starting: naive villager
arc_turning: loss of mentor
arc_ending: enlightened protector
voice_profile:
  speech_patterns: [short sentences, asks questions]
  catchphrases: ["This is my path"]
  avoid_patterns: [self-pity]
archetype_sources:
  - name: Liu Bang
    period: Han Dynasty founding
    traits_borrowed: [commoner-to-king, pragmatic, delegator, people-first]
    traits_discarded: [ruthlessness, paranoia in later years]
    adaptation_rationale: Liu Bang's rise from peasant to emperor mirrors the cultivation journey from mortal to immortal, adapted by discarding historical ruthlessness in favor of a more compassionate leadership style.
---""")

    # Create 3 major characters with valid archetypes
    for i, name in enumerate(["Chen Weimin", "Zhao Tiezhu", "Chu Yunlan"]):
        slug = name.lower().replace(" ", "-")
        (major_dir / f"{slug}.md").write_text(f"""---
name: {name}
archetype_sources:
  - name: Zhou Enlai 1930s Shanghai
    period: 1930s Republic China
    traits_borrowed: [diplomatic, patient, strategic, loyal]
    traits_discarded: [political ideology, party loyalty]
    adaptation_rationale: Adapted Zhou's underground negotiation skills to the cultivation world's sect diplomacy, replacing political maneuvering with spiritual power dynamics. The character retains Zhou's legendary patience and ability to find common ground.
---
""")

    # Create 2 minor characters
    for name in ["Koen Whiteman", "Gangshan Tieya"]:
        slug = name.lower().replace(" ", "-")
        (minor_dir / f"{slug}.md").write_text(f"# {name}\n\nMinor character profile.")

    # Create relationships
    rel = tmp_path / "characters" / "relationships.md"
    rel.write_text("""| Character A | Character B | Type |
|---|---|---|
| Lin Feng | Chen Weimin | mentor-student |
| Lin Feng | Zhao Tiezhu | partnership |
| Lin Feng | Chu Yunlan | alliance |
""")

    return tmp_path


def test_g4_character_design_major_count_pass(project_with_characters: Path):
    fps = [
        str(project_with_characters / "characters" / "protagonist.md"),
        str(project_with_characters / "characters" / "relationships.md"),
    ]
    result = g4_character_design(fps, rd=str(project_with_characters))

    data = json.loads(result)
    assert data["status"] == "PASS"

    # Verify G4.cd.major_chars check exists (threshold raised to >= 3) and passes
    major_check = None
    for c in data.get("checks", []):
        if c.get("id", "") == "G4.cd.major_chars":
            major_check = c
            break
    assert major_check is not None, "G4.cd.major_chars check missing"
    assert major_check["s"] == "PASS", f"Expected PASS, got {major_check['s']}"
    assert major_check.get("count", 0) >= 3


def test_g4_character_design_minor_count_pass(project_with_characters: Path):
    fps = [
        str(project_with_characters / "characters" / "protagonist.md"),
        str(project_with_characters / "characters" / "relationships.md"),
    ]
    result = g4_character_design(fps, rd=str(project_with_characters))

    data = json.loads(result)

    # Verify G4.cd.minor_chars check exists (NEW, threshold >= 2) and passes
    minor_check = None
    for c in data.get("checks", []):
        if c.get("id", "") == "G4.cd.minor_chars":
            minor_check = c
            break
    assert minor_check is not None, "G4.cd.minor_chars check missing"
    assert minor_check["s"] == "PASS", f"Expected PASS, got {minor_check['s']}"
    assert minor_check.get("count", 0) >= 2


def test_g4_character_design_fails_when_too_few_major(tmp_path: Path):
    major_dir = tmp_path / "characters" / "major"
    major_dir.mkdir(parents=True)
    (tmp_path / "characters" / "minor").mkdir()
    (major_dir / "only-one.md").write_text("# Only One")

    # No protagonist or relationships needed in fps for this check
    fps: list[str] = []
    result = g4_character_design(fps, rd=str(tmp_path))

    data = json.loads(result)
    assert data["status"] == "FAIL"
    assert any("G4.cd.major_chars" in f for f in data.get("must_fix", []))


# ── Task 8: Archetype validation tests ────────────────────────────────────


def test_archetype_validation_passes_with_valid_archetype(tmp_path: Path):
    major_dir = tmp_path / "characters" / "major"
    minor_dir = tmp_path / "characters" / "minor"
    major_dir.mkdir(parents=True)
    minor_dir.mkdir(parents=True)

    # Create 3 major and 2 minor with valid archetypes
    for i, name in enumerate(["Chen Weimin", "Zhao Tiezhu", "Chu Yunlan"]):
        slug = name.lower().replace(" ", "-")
        (major_dir / f"{slug}.md").write_text(f"""---
name: {name}
archetype_sources:
  - name: Zhou Enlai 1930s Shanghai
    period: 1930s Republic China
    traits_borrowed: [diplomatic, patient, strategic, loyal]
    traits_discarded: [political ideology, party loyalty]
    adaptation_rationale: Adapted Zhou's underground negotiation skills to the cultivation world's sect diplomacy,
      replacing political maneuvering with spiritual power dynamics. The character retains Zhou's legendary patience
      and ability to find common ground.
---
""")

    for name in ["Koen Whiteman", "Gangshan Tieya"]:
        slug = name.lower().replace(" ", "-")
        (minor_dir / f"{slug}.md").write_text(f"""---
name: {name}
archetype_sources:
  - name: T.E. Lawrence
    period: WWI Middle East
    traits_borrowed: [charismatic, unconventional, adaptive, bridge-builder]
    traits_discarded: [British imperialism, self-loathing]
    adaptation_rationale: Lawrence's cross-cultural bridge-building adapted to this character's role as intermediary
      between cultivation sects and foreign powers, discarding the colonial context while preserving the outsider-who-understands dynamic.
---
""")

    (tmp_path / "characters" / "protagonist.md").write_text("""---
name: Lin Feng
role: protagonist
personality_tags: [brave, curious, loyal, determined, compassionate]
core_value: Freedom
goal_surface: Power
goal_deep: Protection
fear: Powerlessness
arc_type: hero's journey
arc_starting: villager
arc_turning: loss
arc_ending: protector
voice_profile:
  speech_patterns: [short, questions]
  catchphrases: [path]
  avoid_patterns: [self-pity]
archetype_sources:
  - name: Liu Bang
    period: Han Dynasty founding
    traits_borrowed: [commoner-to-king, pragmatic, delegator, people-first]
    traits_discarded: [ruthlessness, paranoia in later years]
    adaptation_rationale: Liu Bang's rise from peasant to emperor mirrors the cultivation journey from mortal to immortal,
      adapted by discarding historical ruthlessness in favor of a more compassionate leadership style suited to the novel's themes.
---
""")

    (tmp_path / "characters" / "relationships.md").write_text("""| A | B | Type |
|---|---|---|
| Lin Feng | Chen Weimin | mentor |
| Lin Feng | Zhao Tiezhu | partner |
| Lin Feng | Chu Yunlan | ally |
""")

    from shenbi.gates.g4.character_design import g4_character_design

    fps = [
        str(tmp_path / "characters" / "protagonist.md"),
        str(tmp_path / "characters" / "relationships.md"),
    ]
    result = g4_character_design(fps, rd=str(tmp_path))

    data = json.loads(result)

    archetype_checks = [c for c in data.get("checks", []) if "archetype" in c.get("id", "").lower()]
    assert len(archetype_checks) > 0, "No archetype checks found"
    for ac in archetype_checks:
        assert ac["s"] == "PASS", f"Archetype check failed: {ac}"


def test_archetype_two_char_cjk_name_is_not_too_short(tmp_path: Path):
    """两字中文历史人名（苏武/甘英/冯道）是合法原型名——name 长度地板针对拉丁口径。

    卷一探针 escalation #1 实弹：genesis step 3 三连败全由两字中文名触发
    （对照周恩来/司马迁三字恰好过闸）。CJK 人名常态即两字，地板降为 >=2。
    """
    from shenbi.gates.g4.character_design import _validate_archetype

    f = tmp_path / "lao-tuo.md"
    f.write_text(
        """---
name: 老驼
archetype_sources:
  - name: 苏武
    period: 西汉
    traits_borrowed: [守节, 苦行, 信义, 孤持]
    traits_discarded: [政治使节身份, 朝廷封赏]
    adaptation_rationale: 苏武牧羊十九年的守节与不抵达，化为老驼在雪夜里把名录递到下一双手里的执念；
      丢弃汉朝使节的政治使命与朝廷封赏，只留民间传递的分寸感，让持灯人成为一种传递术而非远征术，
      他的忠诚不献给朝廷，献给下一双手。
---
"""
    )
    checks: list[dict[str, Any]] = []
    failures = _validate_archetype(f, checks)
    assert failures == [], f"两字中文名不应判 too_short: {failures}"
    # 一字中文名仍拦（真中文名 >=2 字）
    f2 = tmp_path / "sage.md"
    f2.write_text(
        """---
name: 智者
archetype_sources:
  - name: 禹
    period: 上古
    traits_borrowed: [治水, 忍耐, 公而忘私]
    traits_discarded: [君权神授]
    adaptation_rationale: 大禹三过家门而不入的公而忘私，化为角色在灾年中舍私情的执念，丢弃上古王权的神话色彩，只留凡人肩挑江河的重量感与担当。
---
"""
    )
    checks2: list[dict[str, Any]] = []
    failures2 = _validate_archetype(f2, checks2)
    assert any("too_short_or_missing" in x for x in failures2), "一字中文名应仍拦"
    # 两字拉丁名仍拦（地板对拉丁口径不变）
    f3 = tmp_path / "west.md"
    f3.write_text(
        """---
name: 西人
archetype_sources:
  - name: Al
    period: 1920s
    traits_borrowed: [charisma, nerve, luck, vision]
    traits_discarded: [recklessness]
    adaptation_rationale: A bootlegger's charisma and nerve adapted to the character's rise through the harbor underworld,
      discarding the recklessness while keeping the talent for reading people and the luck of surviving four betrayals.
---
"""
    )
    checks3: list[dict[str, Any]] = []
    failures3 = _validate_archetype(f3, checks3)
    assert any("too_short_or_missing" in x for x in failures3), "两字拉丁名应仍拦"


def test_archetype_validation_fails_when_traits_borrowed_insufficient(tmp_path: Path):
    major_dir = tmp_path / "characters" / "major"
    minor_dir = tmp_path / "characters" / "minor"
    major_dir.mkdir(parents=True)
    minor_dir.mkdir(parents=True)

    (major_dir / "chen-weimin.md").write_text("""---
name: Chen Weimin
archetype_sources:
  - name: Zhou Enlai
    period: 1930s
    traits_borrowed: [diplomatic]  # Only 1, need >= 3
    traits_discarded: [political]
    adaptation_rationale: Short.  # < 100 chars
---
""")
    (major_dir / "zhao-tiezhu.md").write_text("""---
name: Zhao Tiezhu
archetype_sources:
  - name: Guan Yu
    period: Three Kingdoms
    traits_borrowed: [loyal, strong, honorable]
    traits_discarded: [arrogance, rigidity]
    adaptation_rationale: A very long and detailed adaptation rationale that exceeds one hundred characters minimum requirement for this field.
---
""")
    (major_dir / "chu-yunlan.md").write_text("""---
name: Chu Yunlan
archetype_sources:
  - name: Wu Zetian
    period: Tang Dynasty
    traits_borrowed: [ambitious, strategic, charismatic, resilient]
    traits_discarded: [ruthlessness, paranoia]
    adaptation_rationale: Wu Zetian's unprecedented rise as a female ruler adapted to a cultivation world where gender barriers exist but can be overcome through power.
---
""")
    for name in ["Koen Whiteman", "Gangshan Tieya"]:
        slug = name.lower().replace(" ", "-")
        (minor_dir / f"{slug}.md").write_text(f"""---
name: {name}
archetype_sources:
  - name: T.E. Lawrence
    period: WWI
    traits_borrowed: [charismatic, unconventional, adaptive]
    traits_discarded: [imperialism, self-loathing]
    adaptation_rationale: Lawrence's cross-cultural role adapted to this character's position as intermediary between cultivation sects and outsiders.
---
""")

    (tmp_path / "characters" / "protagonist.md").write_text("""---
name: Lin Feng
role: protagonist
personality_tags: [brave, curious, loyal, determined, compassionate]
core_value: Freedom
goal_surface: Power
goal_deep: Protection
fear: Powerlessness
arc_type: hero's journey
arc_starting: villager
arc_turning: loss
arc_ending: protector
voice_profile:
  speech_patterns: [short, questions]
  catchphrases: [path]
  avoid_patterns: [self-pity]
---
""")
    (tmp_path / "characters" / "relationships.md").write_text("""| A | B | Type |
|---|---|---|
| Lin Feng | Chen Weimin | mentor |
| Lin Feng | Zhao Tiezhu | partner |
| Lin Feng | Chu Yunlan | ally |
""")

    from shenbi.gates.g4.character_design import g4_character_design

    fps = [
        str(tmp_path / "characters" / "protagonist.md"),
        str(tmp_path / "characters" / "relationships.md"),
    ]
    result = g4_character_design(fps, rd=str(tmp_path))

    data = json.loads(result)
    assert data["status"] == "FAIL"
    failures = data.get("must_fix", [])
    assert any("archetype" in f.lower() for f in failures), (
        f"No archetype failure found in {failures}"
    )


@pytest.mark.c13_regression
def test_archetype_no_contradictory_pass_and_fail(tmp_path) -> None:
    """F421: a character with one valid + one invalid archetype source must
    NOT emit both a PASS check and a must_fix for the same character.
    """
    from shenbi.gates.g4.character_design import _validate_archetype

    f = tmp_path / "protagonist.md"
    good = "x" * 100
    f.write_text(
        f"""---
archetype_sources:
  - name: 诸葛亮
    traits_borrowed: [a, b, c]
    traits_discarded: [d, e]
    adaptation_rationale: "{good}"
  - name: ab
    traits_borrowed: [a]
    traits_discarded: []
    adaptation_rationale: short
---
正文
""",
        encoding="utf-8",
    )
    checks: list[dict[str, object]] = []
    failures = _validate_archetype(f, checks)
    assert failures  # the bad source fails
    # F421: no PASS check may coexist with a failure for this character
    assert checks == []


def test_relationships_notes_is_not_treated_as_relationship_map(
    project_with_characters: Path,
) -> None:
    notes = project_with_characters / "characters" / "relationships_notes.md"
    notes.write_text("# 关系笔记\n\n不是关系对表。\n", encoding="utf-8")
    fps = [
        str(project_with_characters / "characters" / "protagonist.md"),
        str(notes),
    ]
    data = _result(g4_character_design(fps, rd=str(project_with_characters)))
    assert data["status"] == "PASS", data.get("must_fix")
    assert not any(c.get("id") == "G4.rel.pairs" for c in data.get("checks", []))
