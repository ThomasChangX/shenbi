"""Tests for Route A truth entity index (wave2 task1).

Spec: docs/superpowers/specs/archive/2026-07-01-novel-pipeline-design.md Section 7.1.
Route A extracts named entities deterministically from truth files.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from shenbi.pipeline import truth_index
from shenbi.pipeline.truth_index import (
    IndexEntry,
    TruthIndex,
    build_index,
    extract_entities_from_plan,
    query_index,
    read_character_card,
)


def _write_card(project: Path, filename: str, frontmatter: str) -> None:
    """Write ``characters/<filename>`` with *frontmatter* between the fences."""
    path = project / "characters" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter}---\n", encoding="utf-8")


def _warnings(logs: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [entry for entry in logs if entry.get("log_level") == "warning"]


@pytest.fixture
def project_with_truth(tmp_path: Path) -> Path:
    """Project with one character, one hook, and two rules."""
    p = tmp_path / "project"
    (p / "truth").mkdir(parents=True)
    (p / "truth" / "pending_hooks.md").write_text(
        "---\nhooks:\n  - id: H01\n    content: Magic sword hidden in cave\n"
        "    state: PLANTED\n    last_reinforced: 3\n    max_distance: 25\n"
        "    characters: [Hero]\n    planted_chapter: 3\n---\n# Hooks\n",
        encoding="utf-8",
    )
    (p / "characters").mkdir()
    (p / "characters" / "protagonist.md").write_text(
        "---\nname: Hero\nrole: protagonist\n---\n# Hero\nBrave warrior.",
        encoding="utf-8",
    )
    (p / "world").mkdir()
    (p / "world" / "rules.md").write_text("## R1: Magic exists\n## R2: Dragons\n", encoding="utf-8")
    return p


class TestBuildIndex:
    def test_characters_indexed(self, project_with_truth):
        idx = build_index(project_with_truth)
        assert "Hero" in idx.characters
        assert idx.characters["Hero"].category == "character"

    def test_character_uses_frontmatter_name(self, project_with_truth):
        idx = build_index(project_with_truth)
        # File basename is "protagonist.md" but the indexed key is "Hero".
        assert Path(idx.characters["Hero"].file).as_posix() == "characters/protagonist.md"

    def test_character_falls_back_to_stem_when_no_frontmatter(self, tmp_path: Path):
        p = tmp_path / "project"
        (p / "characters").mkdir(parents=True)
        (p / "characters" / "nameless.md").write_text("# No frontmatter here.", encoding="utf-8")
        idx = build_index(p)
        assert "nameless" in idx.characters

    def test_hooks_indexed(self, project_with_truth):
        idx = build_index(project_with_truth)
        assert "H01" in idx.hooks
        assert idx.hooks["H01"].extra["state"] == "PLANTED"
        assert idx.hooks["H01"].extra["last_reinforced"] == 3
        assert idx.hooks["H01"].extra["max_distance"] == 25
        assert idx.hooks["H01"].extra["content_keywords"] == "Magic sword hidden in cave"

    def test_rules_indexed(self, project_with_truth):
        idx = build_index(project_with_truth)
        assert "R1" in idx.rules
        assert idx.rules["R1"].extra["content"] == "Magic exists"
        assert "R2" in idx.rules
        assert idx.rules["R2"].extra["content"] == "Dragons"

    def test_empty_project_returns_empty_index(self, tmp_path: Path):
        idx = build_index(tmp_path / "empty")
        assert idx.characters == {}
        assert idx.hooks == {}
        assert idx.rules == {}


class TestCharacterCardReading:
    """Character cards are read here the same way the review checklist reads
    them for its voice constraints (``review_checklist``).
    """

    @pytest.mark.parametrize(
        "name_line",
        ["name:", "name: null", "name: ~", 'name: ""', 'name: "   "'],
        ids=["empty", "null", "tilde", "empty-quotes", "blank"],
    )
    def test_empty_name_falls_back_to_the_file_stem(self, tmp_path: Path, name_line: str):
        p = tmp_path / "project"
        _write_card(p, "wu_ming.md", f"{name_line}\nrole: protagonist\n")
        assert list(build_index(p).characters) == ["wu_ming"]

    @pytest.mark.parametrize(
        ("frontmatter", "expected"),
        [("role: protagonist\n", "wu_ming"), ("name: 123\n", "123")],
        ids=["no-name-key", "non-string-name"],
    )
    def test_other_cards_keep_their_name(self, tmp_path: Path, frontmatter: str, expected: str):
        p = tmp_path / "project"
        _write_card(p, "wu_ming.md", frontmatter)
        assert list(build_index(p).characters) == [expected]

    @pytest.mark.parametrize(
        ("name_line", "expected"),
        [
            ("name: 灯（未出场·末世女主）", "灯"),
            ("name: 陈烬", "陈烬"),
            ("name: （未出场·末世女主）", "（未出场·末世女主）"),
        ],
        ids=["parenthetical", "normal", "parenthetical-only"],
    )
    def test_trailing_note_is_not_part_of_the_name(
        self, tmp_path: Path, name_line: str, expected: str
    ):
        """A trailing parenthetical note is dropped from the addressable name;
        a name that is only a note keeps its original text.
        """
        p = tmp_path / "project"
        _write_card(p, "deng.md", f"{name_line}\nrole: major\n")
        assert list(build_index(p).characters) == [expected]
        card = read_character_card(p, p / "characters" / "deng.md")
        assert card is not None
        assert card.name == expected

    def test_unparseable_card_is_skipped_with_a_warning(self, tmp_path: Path):
        """A card whose frontmatter is not valid YAML is left out of the index
        with one warning naming the card relative to the project directory.
        The other cards are still indexed.
        """
        p = tmp_path / "project"
        _write_card(p, "broken.md", "name: 角: 色\nrole: protagonist\n")
        _write_card(p, "chenjin.md", "name: 陈烬\nrole: protagonist\n")
        with capture_logs() as logs:
            idx = build_index(p)
        assert list(idx.characters) == ["陈烬"]
        warnings = _warnings(logs)
        assert len(warnings) == 1
        assert "characters/broken.md" in warnings[0].values()

    @pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
    def test_unreadable_card_is_skipped_with_a_warning(self, tmp_path: Path, damage: str):
        """A card that cannot be read, or that is not UTF-8, is left out of the
        index with one warning naming the card relative to the project
        directory. The other cards are still indexed. ``unreadable`` puts a
        directory where the card should be, so reading it raises OSError;
        ``not-utf8`` writes GBK bytes.
        """
        p = tmp_path / "project"
        broken = p / "characters" / "broken.md"
        broken.parent.mkdir(parents=True)
        if damage == "unreadable":
            broken.mkdir()
        else:
            broken.write_bytes("---\nname: 坏卡\nrole: protagonist\n---\n".encode("gbk"))
        _write_card(p, "chenjin.md", "name: 陈烬\nrole: protagonist\n")
        with capture_logs() as logs:
            idx = build_index(p)
        assert list(idx.characters) == ["陈烬"]
        warnings = _warnings(logs)
        assert len(warnings) == 1
        assert "characters/broken.md" in warnings[0].values()


class TestWhichFilesAreCharacterCards:
    """characters/relationships.md is the relationship map. It is left out of
    every character-card reading, and it is not read at all.
    """

    def test_relationship_map_is_left_out_of_the_index(self, tmp_path: Path):
        p = tmp_path / "project"
        _write_card(p, "relationships.md", "name: relationships\n")
        _write_card(p, "chenjin.md", "name: 陈烬\n")
        assert list(build_index(p).characters) == ["陈烬"]

    def test_relationship_map_is_not_read(self, tmp_path: Path):
        """A relationship map that is not UTF-8 raises no card warning: the
        file is skipped before it is read.
        """
        p = tmp_path / "project"
        (p / "characters").mkdir(parents=True)
        (p / "characters" / "relationships.md").write_bytes("关系图谱".encode("gbk"))
        _write_card(p, "chenjin.md", "name: 陈烬\n")
        with capture_logs() as logs:
            names = list(build_index(p).characters)
        assert names == ["陈烬"]
        assert _warnings(logs) == []

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            ("characters/protagonist.md", True),
            ("characters/major/lao-tuo.md", True),
            ("characters/nameless.md", True),
            ("characters/relationships.md", False),
            ("characters/major/relationships.md", False),
            ("characters/protagonist.txt", False),
            ("characters/relationships.json", False),
        ],
    )
    def test_is_character_card(self, path: str, expected: bool):
        """A character card is a ``.md`` file whose stem is not
        ``relationships``.
        """
        from shenbi.pipeline.truth_index import is_character_card

        assert is_character_card(Path(path)) is expected


class TestQueryIndex:
    def test_query_known_character(self, project_with_truth):
        idx = build_index(project_with_truth)
        results = query_index(idx, characters=["Hero"])
        assert any(e.entity_id == "Hero" for e in results)

    def test_query_unknown_character_empty(self, project_with_truth):
        idx = build_index(project_with_truth)
        assert query_index(idx, characters=["Ghost"]) == []

    def test_query_known_hook(self, project_with_truth):
        idx = build_index(project_with_truth)
        results = query_index(idx, hooks=["H01"])
        assert len(results) == 1
        assert results[0].entity_id == "H01"

    def test_query_known_rule(self, project_with_truth):
        idx = build_index(project_with_truth)
        results = query_index(idx, rules=["R1", "R2"])
        assert {e.entity_id for e in results} == {"R1", "R2"}

    def test_query_mixed_and_filters_unknown(self, project_with_truth):
        idx = build_index(project_with_truth)
        results = query_index(idx, characters=["Hero", "Ghost"], hooks=["H01", "H99"])
        assert {e.entity_id for e in results} == {"Hero", "H01"}

    def test_query_with_no_kwargs_returns_empty(self, project_with_truth):
        idx = build_index(project_with_truth)
        assert query_index(idx) == []


class TestExtractEntitiesFromPlan:
    def test_extracts_characters_by_known_name(self, project_with_truth):
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "Hero enters the dark cave.")
        assert found["characters"] == ["Hero"]

    def test_does_not_match_unknown_name(self, project_with_truth):
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "A stranger arrives.")
        assert found["characters"] == []

    def test_extracts_hook_ids(self, project_with_truth):
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "Resolve H01 in this chapter.")
        assert found["hooks"] == ["H01"]

    def test_hook_regex_ignores_non_id_letter_prefixes(self, project_with_truth):
        # "Hero" starts with H but is not followed by digits -> not a hook id.
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "Hero walks home.")
        assert found["hooks"] == []

    def test_extracts_rules(self, project_with_truth):
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "This scene uses R1 and R2.")
        assert set(found["rules"]) == {"R1", "R2"}

    def test_empty_plan_returns_all_empty(self, project_with_truth):
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "")
        assert found == {"characters": [], "hooks": [], "rules": []}

    def test_duplicate_hook_ids_are_deduped(self, project_with_truth):
        idx = build_index(project_with_truth)
        found = extract_entities_from_plan(idx, "Resolve H01 then pay off H01 again.")
        assert found["hooks"] == ["H01"]


class TestCJKEntityExtraction:
    """CJK text is this module's primary domain; exercise non-ASCII names.

    ``shenbi.text.find_terms`` does exact substring matching where every CJK
    character position is a valid boundary, so Chinese character names must
    round-trip cleanly through indexing and plan extraction.
    """

    @pytest.fixture
    def cjk_project(self, tmp_path: Path) -> Path:
        """A project with Chinese-named characters and a CJK hook body."""
        p = tmp_path / "project"
        (p / "truth").mkdir(parents=True)
        (p / "truth" / "pending_hooks.md").write_text(
            "---\nhooks:\n"
            "  - id: H01\n"
            "    content: 林晚晴在山洞中发现古剑\n"
            "    state: PLANTED\n    last_reinforced: 3\n"
            "    max_distance: 25\n---\n# 钩子\n",
            encoding="utf-8",
        )
        (p / "characters").mkdir()
        (p / "characters" / "lin_wanqing.md").write_text(
            "---\nname: 林晚晴\nrole: 主角\n---\n# 林晚晴\n勇敢的战士。",
            encoding="utf-8",
        )
        (p / "characters" / "yingxiong.md").write_text(
            "---\nname: 英雄\nrole: 配角\n---\n# 英雄\n忠诚的伙伴。",
            encoding="utf-8",
        )
        (p / "world").mkdir()
        (p / "world" / "rules.md").write_text("## R1: 魔法存在\n## R2: 龙族\n", encoding="utf-8")
        return p

    def test_cjk_character_indexed_by_chinese_name(self, cjk_project: Path):
        idx = build_index(cjk_project)
        assert "林晚晴" in idx.characters
        assert Path(idx.characters["林晚晴"].file).as_posix() == "characters/lin_wanqing.md"

    def test_cjk_character_extracted_from_plan(self, cjk_project: Path):
        idx = build_index(cjk_project)
        found = extract_entities_from_plan(idx, "林晚晴走进幽暗的山洞。")
        assert "林晚晴" in found["characters"]

    def test_multiple_cjk_characters_extracted(self, cjk_project: Path):
        idx = build_index(cjk_project)
        found = extract_entities_from_plan(idx, "林晚晴与英雄并肩作战。")
        assert set(found["characters"]) == {"林晚晴", "英雄"}

    def test_cjk_hook_content_stored_and_id_extracted(self, cjk_project: Path):
        idx = build_index(cjk_project)
        assert idx.hooks["H01"].extra["content_keywords"] == "林晚晴在山洞中发现古剑"
        found = extract_entities_from_plan(idx, "本章解决H01。")
        assert found["hooks"] == ["H01"]


class TestTruthIndexSerialization:
    def test_all_known_names(self, project_with_truth):
        idx = build_index(project_with_truth)
        assert idx.all_known_names == {"Hero", "H01", "R1", "R2"}

    def test_to_json_round_trip(self, project_with_truth):
        idx = build_index(project_with_truth)
        data = json.loads(idx.to_json())
        assert "Hero" in data["characters"]
        hero = data["characters"]["Hero"]
        assert hero["category"] == "character"
        assert Path(hero["file"]).as_posix() == "characters/protagonist.md"
        assert "H01" in data["hooks"]
        assert data["hooks"]["H01"]["extra"]["state"] == "PLANTED"
        assert set(data["rules"]) == {"R1", "R2"}

    def test_to_json_empty_index_is_valid_json(self, tmp_path: Path):
        idx = build_index(tmp_path / "empty")
        data = json.loads(idx.to_json())
        assert data == {"characters": {}, "hooks": {}, "rules": {}}

    def test_entry_is_dataclass(self):
        entry = IndexEntry(category="character", entity_id="X", file="f.md", ref="f.md#X")
        assert entry.extra == {}


# --- spec #85 T2: M1/M2 red tests (hook-id dialect swap) ---


def test_m1_mh01_key_not_mangled() -> None:
    r"""M1: the legacy ``(?:[HM]\d+|P\d*-\d+)`` pattern keyed ``MH01`` as
    ``H01`` (unbounded alternation matches from the second character). The
    single-source HOOK_ID_RE must keep the full token as the key.
    """
    from shenbi.pipeline.truth_index import _HOOK_ID_RE  # pyright: ignore[reportPrivateImportUsage]

    body = "MH01 与 CP-004 提及"
    ids = [m.group(0) for m in _HOOK_ID_RE.finditer(body)]
    assert ids == ["MH01", "CP-004"]


def test_m2_cp_key_not_mangled() -> None:
    """M2: ``CP-001`` must not be keyed as ``P-001``."""
    from shenbi.pipeline.truth_index import _HOOK_ID_RE  # pyright: ignore[reportPrivateImportUsage]

    ids = [m.group(0) for m in _HOOK_ID_RE.finditer("CP-001")]
    assert ids == ["CP-001"]


# --- spec #85 T2: consumer-level key assertions (audit-T2 I1) ---


def test_m1_index_keys_full_form_via_build_index(tmp_path: Path) -> None:
    """M1 at the consumer level: frontmatter id MH01 + body mention MH01
    dedupe into ONE full-form key -- no phantom H01 entry from the legacy
    second-character match.
    """
    p = tmp_path / "proj"
    (p / "truth").mkdir(parents=True)
    (p / "truth" / "pending_hooks.md").write_text(
        "---\nhooks:\n  - id: MH01\n    content: 正文提及 MH01\n"
        "    state: PLANTED\n    last_reinforced: 3\n    max_distance: 25\n---\n# Hooks\n",
        encoding="utf-8",
    )
    idx = build_index(p)
    assert set(idx.hooks) == {"MH01"}


def test_m2_plan_reference_filter_full_form(tmp_path: Path) -> None:
    """M2 at the consumer level: plan reference CP-004 resolves against the
    registered CP key (legacy pattern keyed it P-004 -> empty result).
    """
    p = tmp_path / "proj"
    (p / "truth").mkdir(parents=True)
    (p / "truth" / "pending_hooks.md").write_text(
        "---\nhooks:\n  - id: CP-004\n    content: 钩\n    state: PLANTED\n"
        "    last_reinforced: 3\n    max_distance: 25\n---\n# Hooks\n",
        encoding="utf-8",
    )
    idx = build_index(p)
    result = extract_entities_from_plan(idx, "回收 CP-004")
    assert result["hooks"] == ["CP-004"]


def _bump_mtime(path: Path) -> None:
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


_CACHED_BUILDER = "build_index_cached"


def _build_index_cached(project_dir: Path) -> TruthIndex:
    """The cached builder, fetched by name so this file also type-checks before it exists."""
    return getattr(truth_index, _CACHED_BUILDER)(project_dir)


class TestBuildIndexCached:
    """build_index_cached hands back the built index until an input file changes."""

    def test_unchanged_inputs_reuse_the_index_object(self, project_with_truth: Path) -> None:
        first = _build_index_cached(project_with_truth)
        assert _build_index_cached(project_with_truth) is first
        assert _build_index_cached(project_with_truth) is first

    def test_changed_input_file_rebuilds(self, project_with_truth: Path) -> None:
        first = _build_index_cached(project_with_truth)
        hooks = project_with_truth / "truth" / "pending_hooks.md"
        hooks.write_text(
            "---\nhooks:\n  - id: H01\n    content: sword\n"
            "  - id: H02\n    content: dragon\n---\n# Hooks\n",
            encoding="utf-8",
        )
        _bump_mtime(hooks)
        second = _build_index_cached(project_with_truth)
        assert second is not first
        assert set(second.hooks) == {"H01", "H02"}

    def test_added_character_card_rebuilds(self, project_with_truth: Path) -> None:
        first = _build_index_cached(project_with_truth)
        _write_card(project_with_truth, "villain.md", "name: Villain\n")
        second = _build_index_cached(project_with_truth)
        assert second is not first
        assert "Villain" in second.characters

    def test_another_project_is_never_served_the_cached_index(
        self, project_with_truth: Path, tmp_path: Path
    ) -> None:
        assert _build_index_cached(project_with_truth).characters
        empty = tmp_path / "empty"
        empty.mkdir()
        assert _build_index_cached(empty).characters == {}
