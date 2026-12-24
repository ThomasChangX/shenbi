"""Tests for shared review checklist generation and caching."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from shenbi.gates.g4.chapter_drafting import transition_review_budget
from shenbi.pipeline.review_checklist import (
    ReviewChecklist,
    generate_review_checklist,
    inject_checklist_into_prompt,
)
from shenbi.pipeline.truth_index import build_index


def _write_card(project: Path, filename: str, frontmatter: str) -> None:
    """Write ``characters/<filename>`` with *frontmatter* between the fences."""
    path = project / "characters" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{frontmatter}---\n", encoding="utf-8")


def _project_with_one_card(
    tmp_path: Path, frontmatter: str, chapter_text: str = "陈烬走在路上。\n"
) -> Path:
    """A project with chapter 1 holding *chapter_text* and one card,
    ``characters/chenjin.md``.
    """
    (tmp_path / "characters").mkdir()
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "chapter-1.md").write_text(chapter_text, encoding="utf-8")
    _write_card(tmp_path, "chenjin.md", frontmatter)
    return tmp_path


def _warnings(logs: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [entry for entry in logs if entry.get("log_level") == "warning"]


class TestReviewChecklistGeneration:
    def test_generates_from_project_files(self, tmp_path: Path):
        (tmp_path / "genre-config.json").write_text(
            json.dumps(
                {
                    "fatigue_words": {
                        "forbidden": ["突然", "猛地"],
                    },
                    "povMode": "third-limited",
                    "sensitivityFlags": ["violence"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (tmp_path / "truth").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-5.md").write_text(
            "# Chapter 5\n\n陈烬走在矿道中。", encoding="utf-8"
        )

        checklist = generate_review_checklist(tmp_path, chapter=5)
        assert checklist.chapter == 5
        assert checklist.pov_mode == "third-limited"
        assert "突然" in checklist.ai_blacklist
        assert "violence" in checklist.sensitivity_flags

    def test_cache_mtime_freshness(self, tmp_path: Path):
        (tmp_path / "genre-config.json").write_text("{}", encoding="utf-8")
        (tmp_path / "context").mkdir()
        (tmp_path / "truth").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-3.md").write_text("text", encoding="utf-8")

        # First call generates and caches
        _ = generate_review_checklist(tmp_path, chapter=3)
        cache_path = tmp_path / "context" / "review-checklist-3.json"
        assert cache_path.exists()

        # Second call should return cached (same mtime)
        c2 = generate_review_checklist(tmp_path, chapter=3)
        assert c2.chapter == 3

        # Modify genre-config → cache invalidated
        import time

        time.sleep(0.01)
        (tmp_path / "genre-config.json").write_text('{"povMode": "first-person"}', encoding="utf-8")
        c3 = generate_review_checklist(tmp_path, chapter=3)
        assert c3.pov_mode == "first-person"

    def test_graceful_degradation_missing_files(self, tmp_path: Path):
        """Should not crash when source files are missing."""
        # No genre-config, no truth, no chapters
        checklist = generate_review_checklist(tmp_path, chapter=1)
        assert checklist.chapter == 1
        # Should have sensible defaults
        assert isinstance(checklist.ai_blacklist, list)
        assert isinstance(checklist.sensitivity_flags, list)

    def test_extracts_fatigue_words_from_genre_config(self, tmp_path: Path):
        (tmp_path / "genre-config.json").write_text(
            json.dumps(
                {
                    "fatigue_words": {
                        "forbidden": ["心中暗道", "不由得想到", "突然"],
                        "caution": ["但见", "不禁"],
                        "replacements": {"心中暗道": ["暗想", "心道"]},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (tmp_path / "truth").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-1.md").write_text("test", encoding="utf-8")

        checklist = generate_review_checklist(tmp_path, chapter=1)
        assert "心中暗道" in checklist.ai_blacklist
        assert "不由得想到" in checklist.ai_blacklist
        assert "突然" in checklist.ai_blacklist
        # fatigue_warnings should include the full structure
        assert "forbidden" in checklist.fatigue_warnings or checklist.fatigue_warnings == {}


class TestChecklistInjection:
    def test_injects_json_block_into_prompt(self):
        checklist = ReviewChecklist(
            chapter=5,
            transition_budget=6,
            ai_blacklist=["让人感悟"],
            fatigue_warnings={},
            voice_constraints={},
            pov_mode="third-limited",
            hook_deliverables=[],
            ending_constraints=[],
            world_rules_brief="",
            sensitivity_flags=[],
        )
        result = inject_checklist_into_prompt("Execute review.", checklist)
        assert "审查参考数据" in result
        assert "transition_budget" in result
        assert "让人感悟" in result

    def test_injection_preserves_original_prompt(self):
        checklist = ReviewChecklist(
            chapter=2,
            transition_budget=4,
            ai_blacklist=[],
            fatigue_warnings={},
            voice_constraints={},
            pov_mode="",
            hook_deliverables=[],
            ending_constraints=[],
            world_rules_brief="",
            sensitivity_flags=[],
        )
        original = "## Task\nReview chapter 2.\n\n## Input Files\nSome content."
        result = inject_checklist_into_prompt(original, checklist)
        assert "## Task" in result
        assert "Review chapter 2" in result
        assert "## Input Files" in result
        assert "审查参考数据" in result

    def test_empty_checklist_still_injects_block(self):
        checklist = ReviewChecklist(
            chapter=1,
            transition_budget=0,
            ai_blacklist=[],
            fatigue_warnings={},
            voice_constraints={},
            pov_mode="",
            hook_deliverables=[],
            ending_constraints=[],
            world_rules_brief="",
            sensitivity_flags=[],
        )
        result = inject_checklist_into_prompt("Do review.", checklist)
        assert "审查参考数据" in result


class TestExtractVoiceConstraints:
    def test_extracts_voice_profile_for_present_characters(self, tmp_path: Path):
        """A character present in the chapter contributes its ``voice_profile``:
        the three items, one line each, entries joined by a full-width
        semicolon.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        (tmp_path / "characters").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-1.md").write_text("陈烬走在路上。\n", encoding="utf-8")

        profile = tmp_path / "characters" / "chenjin.md"
        profile.write_text(
            "---\nname: 陈烬\nvoice_profile:\n"
            "  speech_patterns: [账房腔, 越惨越贫]\n"
            "  catchphrases: [这笔我先记下。]\n"
            "  avoid_patterns: [不背口号]\n---\n# Profile\n",
            encoding="utf-8",
        )
        result = _extract_voice_constraints(tmp_path, 1)
        assert result == {
            "陈烬": "speech_patterns: 账房腔；越惨越贫\ncatchphrases: 这笔我先记下。\navoid_patterns: 不背口号"
        }

    def test_returns_empty_when_no_voice_match(self, tmp_path: Path):
        """Characters without a voice_profile field are skipped."""
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        (tmp_path / "characters").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-1.md").write_text("陈烬\n", encoding="utf-8")
        (tmp_path / "characters" / "chenjin.md").write_text(
            "---\nname: 陈烬\n---\n# Profile\n", encoding="utf-8"
        )
        result = _extract_voice_constraints(tmp_path, 1)
        assert result == {}

    def test_returns_empty_when_chapter_missing(self, tmp_path: Path):
        """Missing chapter file returns empty dict."""
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        result = _extract_voice_constraints(tmp_path, 999)
        assert result == {}


class TestExtractHookDeliverables:
    def test_extracts_planted_hooks(self, tmp_path: Path):
        """PLANTED hooks from truth/pending_hooks.md are extracted."""
        from shenbi.pipeline.review_checklist import _extract_hook_deliverables

        (tmp_path / "truth").mkdir()
        hooks_file = tmp_path / "truth" / "pending_hooks.md"
        hooks_file.write_text(
            "---\nhooks:\n  - id: H001\n    content: 伏笔一\n    state: PLANTED\n    due_chapter: 5\n  - id: H002\n    content: 伏笔二\n    state: RESOLVED\n    due_chapter: 3\n---\n# Hooks\n",
            encoding="utf-8",
        )
        result = _extract_hook_deliverables(tmp_path, 4)
        # Only H001 (PLANTED); H002 (RESOLVED) is filtered out. H001 has no
        # last_reinforced/plant_chapter -> silence sentinel 999 -> URGENT
        # (999 > max_distance 20 * 0.7).
        assert result == [
            {
                "id": "H001",
                "content": "伏笔一",
                "state": "PLANTED",
                "silence": 999,
                "urgency": "URGENT",
            }
        ]

    def test_returns_empty_when_no_hooks_file(self, tmp_path: Path):
        from shenbi.pipeline.review_checklist import _extract_hook_deliverables

        result = _extract_hook_deliverables(tmp_path, 1)
        assert result == []


class TestExtractEndingConstraints:
    def test_returns_recent_ending_types(self, tmp_path: Path):
        """Recent chapter endings are classified and returned (10-window)."""
        from shenbi.pipeline.review_checklist import _get_recent_ending_types

        (tmp_path / "chapters").mkdir()
        for ch in range(1, 11):
            (tmp_path / "chapters" / f"chapter-{ch}.md").write_text(
                f"# Chapter {ch}\n\nContent here.\n\n突然，门开了。\n",
                encoding="utf-8",
            )
        result = _get_recent_ending_types(tmp_path, 11)
        assert len(result) == 10, result
        assert all(t in {"cliffhanger", "hook", "resolution", "other"} for t in result)


class TestSummarizeWorldRules:
    def test_summarizes_rules_from_truth_files(self, tmp_path: Path):
        """World rules from truth/ dir are summarized."""
        from shenbi.pipeline.review_checklist import _summarize_world_rules

        (tmp_path / "truth").mkdir()
        (tmp_path / "truth" / "magic_system.md").write_text(
            "# Magic System\n\n灵气只能从矿脉中提取。\n", encoding="utf-8"
        )
        result = _summarize_world_rules(tmp_path)
        assert isinstance(result, str)


class TestGenreConfigLoader:
    def test_returns_empty_dict_on_missing_file(self, tmp_path: Path):
        from shenbi.pipeline.review_checklist import _load_genre_config

        result = _load_genre_config(tmp_path)
        assert result == {}

    def test_returns_empty_dict_on_invalid_json(self, tmp_path: Path):
        from shenbi.pipeline.review_checklist import _load_genre_config

        (tmp_path / "genre-config.json").write_text("not json", encoding="utf-8")
        result = _load_genre_config(tmp_path)
        assert result == {}


class TestCacheInvalidation:
    def test_stale_cache_regenerates(self, tmp_path: Path):
        """When source is newer than cache, regenerate."""
        import time

        (tmp_path / "genre-config.json").write_text("{}", encoding="utf-8")
        (tmp_path / "truth").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-2.md").write_text("text", encoding="utf-8")

        generate_review_checklist(tmp_path, chapter=2)

        time.sleep(0.02)
        (tmp_path / "genre-config.json").write_text('{"povMode": "first-person"}', encoding="utf-8")
        c2 = generate_review_checklist(tmp_path, chapter=2)
        assert c2.pov_mode == "first-person"

    def test_missing_truth_dir_handled(self, tmp_path: Path):
        """No truth/ directory should produce empty world_rules_brief."""
        (tmp_path / "genre-config.json").write_text("{}", encoding="utf-8")
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-1.md").write_text("text", encoding="utf-8")

        checklist = generate_review_checklist(tmp_path, chapter=1)
        assert checklist.world_rules_brief == ""


class TestFullChecklistPipeline:
    """Integration-style tests exercising the full _build_checklist pipeline."""

    def test_builds_checklist_with_all_extractors(self, tmp_path: Path):
        """Full checklist generation with genre-config, chapters, truth, characters."""
        (tmp_path / "genre-config.json").write_text(
            json.dumps(
                {
                    "fatigue_words": {"forbidden": ["突然"], "caution": ["或许"]},
                    "povMode": "third-limited",
                    "sensitivityFlags": ["violence"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (tmp_path / "truth").mkdir()
        (tmp_path / "truth" / "magic_system.md").write_text(
            "# 灵气系统\n\n灵气来自矿脉。\n", encoding="utf-8"
        )
        (tmp_path / "truth" / "pending_hooks.md").write_text(
            "---\nhooks:\n  - id: H001\n    content: 伏笔\n    state: PLANTED\n    due_chapter: 5\n---\n",
            encoding="utf-8",
        )
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-3.md").write_text(
            "# Chapter 3\n\n陈烬走在矿道中。突然，一声巨响。\n" + "x" * 5000,
            encoding="utf-8",
        )
        (tmp_path / "characters").mkdir()
        (tmp_path / "characters" / "chenjin.md").write_text(
            "---\nname: 陈烬\nvoice_profile:\n"
            "  speech_patterns: [账房腔, 越惨越贫]\n"
            "  catchphrases: [这笔我先记下。]\n"
            "  avoid_patterns: [不背口号]\n---\n",
            encoding="utf-8",
        )

        checklist = generate_review_checklist(tmp_path, chapter=3)
        assert checklist.chapter == 3
        assert checklist.pov_mode == "third-limited"
        assert "突然" in checklist.ai_blacklist
        assert "violence" in checklist.sensitivity_flags
        assert checklist.transition_budget > 0  # from chapter char count
        assert isinstance(checklist.ending_constraints, list)
        assert isinstance(checklist.world_rules_brief, str)
        assert checklist.voice_constraints == {
            "陈烬": "speech_patterns: 账房腔；越惨越贫\ncatchphrases: 这笔我先记下。\navoid_patterns: 不背口号"
        }


class TestEndingWindowTen:
    """Spec #105 T4c: the injection window is 10 (SKILL.md:166 tells the truth)."""

    def _seed(self, tmp_path: Path, upto: int) -> None:
        (tmp_path / "chapters").mkdir(exist_ok=True)
        for ch in range(1, upto + 1):
            (tmp_path / "chapters" / f"chapter-{ch}.md").write_text(
                f"# Chapter {ch}\n\nContent.\n\n突然，门开了。\n",
                encoding="utf-8",
            )

    def test_chapter_11_returns_ten_entries(self, tmp_path: Path) -> None:
        from shenbi.pipeline.review_checklist import _get_recent_ending_types

        self._seed(tmp_path, 10)
        result = _get_recent_ending_types(tmp_path, 11)
        assert len(result) == 10, result
        assert "missing" not in result

    def test_chapter_10_returns_empty(self, tmp_path: Path) -> None:
        from shenbi.pipeline.review_checklist import _get_recent_ending_types

        self._seed(tmp_path, 9)
        assert _get_recent_ending_types(tmp_path, 10) == []

    def test_chapter_11_missing_chapter_counts_as_missing(self, tmp_path: Path) -> None:
        from shenbi.pipeline.review_checklist import _get_recent_ending_types

        self._seed(tmp_path, 10)
        (tmp_path / "chapters" / "chapter-3.md").unlink()
        result = _get_recent_ending_types(tmp_path, 11)
        assert len(result) == 10
        assert result.count("missing") == 1


def test_inject_checklist_two_blocks() -> None:
    """Spec #109 T2: bundle injection carries one block per chapter."""
    from shenbi.pipeline.review_checklist import (
        ReviewChecklist,
        inject_checklist_into_prompt,
    )

    c25 = ReviewChecklist(chapter=25)
    c26 = ReviewChecklist(chapter=26)
    out = inject_checklist_into_prompt("## Input Files\n- x", [c25, c26])
    assert out.count("## 审查参考数据") == 2
    assert '"chapter": 25' in out and '"chapter": 26' in out


def test_inject_checklist_single_object_compat() -> None:
    """Single-object form still works (non-bundle callers unchanged)."""
    from shenbi.pipeline.review_checklist import (
        ReviewChecklist,
        inject_checklist_into_prompt,
    )

    out = inject_checklist_into_prompt("## Input Files\n- x", ReviewChecklist(chapter=3))
    assert out.count("## 审查参考数据") == 1


class TestVoiceConstraintsFromFrontmatter:
    """Display name and voice profile come from the card's frontmatter only. A
    ``name:`` or ``voice_profile:`` line in the body is prose.
    """

    @staticmethod
    def _project(tmp_path: Path, chapter_text: str) -> Path:
        (tmp_path / "characters").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-1.md").write_text(chapter_text, encoding="utf-8")
        return tmp_path

    @staticmethod
    def _card(project: Path, filename: str, text: str) -> None:
        path = project / "characters" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_body_prose_line_does_not_supply_a_voice_profile(self, tmp_path: Path) -> None:
        """The card has no frontmatter voice_profile, so it is skipped even
        though its body carries a ``voice_profile:`` line.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = self._project(tmp_path, "陈烬走在路上。\n")
        self._card(
            proj,
            "chenjin.md",
            "---\nname: 陈烬\n---\n# 陈烬\n\nvoice_profile: 低沉沙哑，常用短句\n",
        )
        assert _extract_voice_constraints(proj, 1) == {}

    def test_body_prose_line_does_not_supply_a_name(self, tmp_path: Path) -> None:
        """Without a frontmatter name the card is addressed by its file stem.
        The chapter never mentions the stem, so the card is skipped.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = self._project(tmp_path, "林烽推门进来。\n")
        self._card(
            proj,
            "linfeng.md",
            "---\nrole: 配角\n---\n# 林烽\n\nname: 林烽\nvoice_profile: 清亮\n",
        )
        assert _extract_voice_constraints(proj, 1) == {}

    def test_display_name_key_is_not_the_name_field(self, tmp_path: Path) -> None:
        """``display_name:`` in the frontmatter is not ``name``: the card falls
        back to its file stem, the way the character index addresses it.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = self._project(tmp_path, "陈烬走在路上。\n")
        self._card(proj, "chenjin.md", "---\ndisplay_name: 陈烬\nvoice_profile: 低沉\n---\n")
        assert _extract_voice_constraints(proj, 1) == {}

    def test_display_names_match_the_character_index(self, tmp_path: Path) -> None:
        """Cards are addressed exactly as truth_index addresses them: the
        frontmatter name when present, the file stem otherwise.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = self._project(tmp_path, "陈烬、linfeng、王五、123 都在场。\n")
        self._card(proj, "chenjin.md", "---\nname: 陈烬\nvoice_profile: 低沉\n---\n")
        self._card(proj, "linfeng.md", "---\nrole: 配角\nvoice_profile: 清亮\n---\n")
        self._card(proj, "nested/wangwu.md", "---\nname: 王五\nvoice_profile: 粗哑\n---\n")
        self._card(proj, "unit07.md", "---\nname: 123\nvoice_profile: 机械\n---\n")
        voices = _extract_voice_constraints(proj, 1)
        assert voices == {"陈烬": "低沉", "linfeng": "清亮", "王五": "粗哑", "123": "机械"}
        assert set(voices) == set(build_index(proj).characters)

    def test_unparseable_frontmatter_card_is_skipped(self, tmp_path: Path) -> None:
        """A card whose frontmatter is not valid YAML is skipped. The other
        cards are still read and nothing is raised.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = self._project(tmp_path, "陈烬走在路上。\n")
        self._card(proj, "chenjin.md", "---\nname: 陈烬\nvoice_profile: 低沉\n---\n")
        self._card(proj, "broken.md", "---\nname: [未闭合\nvoice_profile: 沙哑\n---\n")
        assert _extract_voice_constraints(proj, 1) == {"陈烬": "低沉"}

    def test_relationship_map_is_not_a_card(self, tmp_path: Path) -> None:
        """characters/relationships.md is the relationship map: the ``name``
        and ``voice_profile`` in its frontmatter are not a character's.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = self._project(tmp_path, "relationships 一词出现在正文里。\n")
        self._card(proj, "relationships.md", "---\nname: relationships\nvoice_profile: 低沉\n---\n")
        assert _extract_voice_constraints(proj, 1) == {}


#: A ``voice_profile`` that is in the card but empty as a whole.
_BLANK_VOICE_PROFILES = [
    pytest.param('voice_profile: ""\n', id="empty-string"),
    pytest.param("voice_profile: {}\n", id="empty-mapping"),
    pytest.param(
        "voice_profile:\n  speech_patterns:\n  catchphrases:\n  avoid_patterns:\n",
        id="three-missing",
    ),
    pytest.param(
        'voice_profile:\n  speech_patterns: ["", "  "]\n'
        '  catchphrases: [""]\n  avoid_patterns: ["   "]\n',
        id="three-blank",
    ),
]


class TestVoiceProfileText:
    """``voice_profile`` is read in the shape the character-design skill
    prescribes: ``speech_patterns``, ``catchphrases`` and ``avoid_patterns``,
    one line each, the entries of an item joined by a full-width semicolon.
    """

    @staticmethod
    def _voices(tmp_path: Path, voice_profile_yaml: str) -> dict[str, str]:
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = _project_with_one_card(tmp_path, f"name: 陈烬\n{voice_profile_yaml}")
        return _extract_voice_constraints(proj, 1)

    @pytest.mark.parametrize(
        ("profile", "expected"),
        [
            (
                "voice_profile:\n"
                "  speech_patterns: [账房腔, 越惨越贫]\n"
                "  catchphrases: [这笔我先记下。]\n"
                "  avoid_patterns: [不背口号, 不当章自怜]\n",
                "speech_patterns: 账房腔；越惨越贫\n"
                "catchphrases: 这笔我先记下。\n"
                "avoid_patterns: 不背口号；不当章自怜",
            ),
            (
                "voice_profile:\n  catchphrases: [这笔我先记下。]\n  avoid_patterns: [不背口号]\n",
                "catchphrases: 这笔我先记下。\navoid_patterns: 不背口号",
            ),
            (
                "voice_profile:\n  speech_patterns: [账房腔]\n  avoid_patterns: [不背口号]\n",
                "speech_patterns: 账房腔\navoid_patterns: 不背口号",
            ),
            (
                "voice_profile:\n  speech_patterns: [账房腔]\n  catchphrases: [这笔我先记下。]\n",
                "speech_patterns: 账房腔\ncatchphrases: 这笔我先记下。",
            ),
            (
                "voice_profile:\n"
                "  speech_patterns: []\n"
                "  catchphrases: [这笔我先记下。]\n"
                "  avoid_patterns: []\n",
                "catchphrases: 这笔我先记下。",
            ),
            ("voice_profile: 低沉沙哑，常用短句\n", "低沉沙哑，常用短句"),
        ],
        ids=[
            "three-items",
            "missing-first",
            "missing-middle",
            "missing-last",
            "empty-items",
            "string",
        ],
    )
    def test_profile_text(self, tmp_path: Path, profile: str, expected: str) -> None:
        """Every form of a missing or empty item leaves no line, and a
        ``voice_profile`` that is one string is used as it is.
        """
        assert self._voices(tmp_path, profile) == {"陈烬": expected}

    @pytest.mark.parametrize("profile", _BLANK_VOICE_PROFILES)
    def test_blank_profile_leaves_no_entry(self, tmp_path: Path, profile: str) -> None:
        """A ``voice_profile`` that is present but empty in every item leaves
        no entry for the character.
        """
        assert self._voices(tmp_path, profile) == {}

    @pytest.mark.parametrize("profile", _BLANK_VOICE_PROFILES)
    def test_blank_profile_stays_out_of_the_cache_and_the_prompt(
        self, tmp_path: Path, profile: str
    ) -> None:
        """The cached JSON and the injected prompt both carry an empty
        ``voice_constraints`` for a card whose ``voice_profile`` is blank.
        """
        proj = _project_with_one_card(tmp_path, f"name: 陈烬\n{profile}")

        checklist = generate_review_checklist(proj, chapter=1)
        cached = json.loads(
            (proj / "context" / "review-checklist-1.json").read_text(encoding="utf-8")
        )
        prompt = inject_checklist_into_prompt("", checklist)

        assert cached["voice_constraints"] == {}
        assert '"voice_constraints": {}' in prompt

    @pytest.mark.parametrize(
        "profile",
        ["voice_profile: [账房腔, 越惨越贫]\n", "voice_profile: 3\n", "voice_profile:\n"],
        ids=["list", "number", "null"],
    )
    def test_wrong_shape_skips_the_card_with_a_warning(self, tmp_path: Path, profile: str) -> None:
        """A ``voice_profile`` that is neither a mapping nor a string leaves
        no entry, and one warning names the card relative to the project
        directory.
        """
        with capture_logs() as logs:
            assert self._voices(tmp_path, profile) == {}
        warnings = _warnings(logs)
        assert len(warnings) == 1
        assert "characters/chenjin.md" in warnings[0].values()

    def test_retired_voice_fingerprint_key_is_not_read(self, tmp_path: Path) -> None:
        """A card that carries only the retired ``voice_fingerprint`` key
        contributes nothing.
        """
        assert self._voices(tmp_path, "voice_fingerprint: 低沉沙哑\n") == {}


class TestCharacterCardReading:
    """Cards are addressed and skipped exactly as ``build_index`` addresses and
    skips them.
    """

    @pytest.mark.parametrize(
        "name_line",
        ["name:", "name: null", "name: ~", 'name: "   "'],
        ids=["empty", "null", "tilde", "blank"],
    )
    def test_empty_name_falls_back_to_the_file_stem(self, tmp_path: Path, name_line: str) -> None:
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = _project_with_one_card(
            tmp_path, f"{name_line}\nvoice_profile: 低沉\n", "chenjin 走在路上。\n"
        )
        assert _extract_voice_constraints(proj, 1) == {"chenjin": "低沉"}

    def test_names_match_the_character_index(self, tmp_path: Path) -> None:
        """Every form of an empty ``name`` resolves to the file stem in the
        voice constraints and in the index alike.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        (tmp_path / "characters").mkdir()
        (tmp_path / "chapters").mkdir()
        (tmp_path / "chapters" / "chapter-1.md").write_text(
            "wu_ming、kongbai、blank、陈烬 都在场。\n", encoding="utf-8"
        )
        _write_card(tmp_path, "wu_ming.md", "name:\nvoice_profile: 低沉\n")
        _write_card(tmp_path, "kongbai.md", "name: null\nvoice_profile: 清亮\n")
        _write_card(tmp_path, "blank.md", 'name: "   "\nvoice_profile: 沙哑\n')
        _write_card(tmp_path, "chenjin.md", "name: 陈烬\nvoice_profile: 粗哑\n")

        voices = _extract_voice_constraints(tmp_path, 1)

        assert voices == {"wu_ming": "低沉", "kongbai": "清亮", "blank": "沙哑", "陈烬": "粗哑"}
        assert set(voices) == set(build_index(tmp_path).characters)

    def test_unparseable_card_is_skipped_with_a_warning(self, tmp_path: Path) -> None:
        """A card whose frontmatter is not valid YAML is skipped with one
        warning naming the card relative to the project directory. The other
        cards are still read.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = _project_with_one_card(tmp_path, "name: 陈烬\nvoice_profile: 低沉\n")
        _write_card(proj, "broken.md", "name: 角: 色\nvoice_profile: 沙哑\n")

        with capture_logs() as logs:
            voices = _extract_voice_constraints(proj, 1)

        warnings = _warnings(logs)
        assert len(warnings) == 1
        assert "characters/broken.md" in warnings[0].values()
        assert voices == {"陈烬": "低沉"}

    @pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
    def test_unreadable_card_is_skipped_with_a_warning(self, tmp_path: Path, damage: str) -> None:
        """A card that cannot be read, or that is not UTF-8, is skipped with
        one warning naming the card relative to the project directory, and the
        character index skips it with the same warning. The other cards are
        still read. ``unreadable`` puts a directory where the card should be,
        so reading it raises OSError; ``not-utf8`` writes GBK bytes.
        """
        from shenbi.pipeline.review_checklist import _extract_voice_constraints

        proj = _project_with_one_card(tmp_path, "name: 陈烬\nvoice_profile: 低沉\n")
        broken = proj / "characters" / "broken.md"
        if damage == "unreadable":
            broken.mkdir()
        else:
            broken.write_bytes("---\nname: 坏卡\nvoice_profile: 沙哑\n---\n".encode("gbk"))

        with capture_logs() as voice_logs:
            voices = _extract_voice_constraints(proj, 1)
        with capture_logs() as index_logs:
            indexed = list(build_index(proj).characters)

        voice_warnings = _warnings(voice_logs)
        assert len(voice_warnings) == 1
        assert "characters/broken.md" in voice_warnings[0].values()
        assert voices == {"陈烬": "低沉"}
        assert indexed == ["陈烬"]
        assert [(e.get("event"), e.get("path")) for e in _warnings(index_logs)] == [
            (e.get("event"), e.get("path")) for e in voice_warnings
        ]


# ---------------------------------------------------------------------------
# Serialization single source: both outputs derive from dataclasses.asdict.
# The literals below were recorded from the two hand-copied dicts before that
# change. They pin both outputs: key set, key order and bytes.
# ---------------------------------------------------------------------------

_FULL_CHECKLIST = ReviewChecklist(
    chapter=7,
    transition_budget=6,
    transition_count=2,
    word_count=4321,
    ai_marker_hits={"突然": 1, "猛地": 2},
    paragraph_cv=0.4812,
    version=3,
    ai_blacklist=["突然", "猛地"],
    fatigue_warnings={"forbidden": ["突然"], "caution": ["或许"]},
    voice_constraints={"陈烬": "低沉沙哑，常用短句"},
    pov_mode="third-limited",
    hook_deliverables=[
        {"id": "H001", "content": "伏笔一", "state": "PLANTED", "silence": 999, "urgency": "URGENT"}
    ],
    ending_constraints=["cliffhanger", "hook"],
    world_rules_brief="灵气只能从矿脉中提取。",
    sensitivity_flags=["violence"],
)

_RECORDED_PROMPT_BLOCK = (
    "\n## 审查参考数据\n```json\n"
    '{"chapter": 7, "version": 3, "transition_budget": 6, '
    '"transition_count": 2, "ai_marker_hits": {"突然": 1, '
    '"猛地": 2}, "ai_blacklist": ["突然", "猛地"], '
    '"paragraph_cv": 0.4812, "fatigue_warnings": {"forbidden": ["突然"], '
    '"caution": ["或许"]}, "voice_constraints": {"陈烬": "低沉沙哑，常用短句"}, '
    '"pov_mode": "third-limited", '
    '"hook_deliverables": [{"id": "H001", "content": "伏笔一", '
    '"state": "PLANTED", "silence": 999, "urgency": "URGENT"}], '
    '"ending_constraints": ["cliffhanger", "hook"], '
    '"world_rules_brief": "灵气只能从矿脉中提取。", '
    '"sensitivity_flags": ["violence"]}'
    "\n```\n"
)

_RECORDED_CACHE_KEY_ORDER = [
    "chapter",
    "version",
    "word_count",
    "transition_count",
    "ai_marker_hits",
    "paragraph_cv",
    "ai_blacklist",
    "fatigue_warnings",
    "voice_constraints",
    "pov_mode",
    "hook_deliverables",
    "ending_constraints",
    "world_rules_brief",
    "sensitivity_flags",
]

#: context/review-checklist-2.json as the pre-change code wrote it.
_LEGACY_CACHE_TEXT = r"""{
  "chapter": 2,
  "version": 3,
  "word_count": 21,
  "transition_count": 1,
  "ai_marker_hits": {
    "突然": 1
  },
  "paragraph_cv": 0.6057,
  "ai_blacklist": [
    "突然",
    "猛地",
    "或许"
  ],
  "fatigue_warnings": {
    "forbidden": [
      "突然",
      "猛地"
    ],
    "caution": [
      "或许"
    ],
    "replacements": {
      "突然": "蓦地"
    }
  },
  "voice_constraints": {
    "陈烬": "低沉沙哑，常用短句"
  },
  "pov_mode": "third-limited",
  "hook_deliverables": [
    {
      "id": "H001",
      "content": "伏笔一",
      "state": "PLANTED",
      "silence": 999,
      "urgency": "URGENT"
    }
  ],
  "ending_constraints": [],
  "world_rules_brief": "# 规则\n\n灵气只能从矿脉中提取。\n",
  "sensitivity_flags": [
    "violence"
  ]
}"""


def _prompt_json(block: str) -> dict[str, object]:
    return json.loads(block.split("```json\n", 1)[1].rsplit("\n```", 1)[0])


class TestSerializationSingleSource:
    """Both outputs come from one serialization of the dataclass."""

    def test_injected_block_matches_the_recorded_bytes(self) -> None:
        assert inject_checklist_into_prompt("", _FULL_CHECKLIST) == _RECORDED_PROMPT_BLOCK

    def test_no_field_is_dropped_from_both_outputs(self) -> None:
        """Every dataclass field reaches the cache or the prompt. Only
        transition_budget stays out of the cache and only word_count stays
        out of the prompt.
        """
        field_names = {f.name for f in dataclasses.fields(ReviewChecklist)}
        assert set(_prompt_json(_RECORDED_PROMPT_BLOCK)) == field_names - {"word_count"}
        assert set(_RECORDED_CACHE_KEY_ORDER) == field_names - {"transition_budget"}

    def test_cached_json_keeps_the_recorded_key_order(self, tmp_path: Path) -> None:
        generate_review_checklist(tmp_path, 2)
        on_disk = (tmp_path / "context" / "review-checklist-2.json").read_text(encoding="utf-8")
        assert list(json.loads(on_disk)) == _RECORDED_CACHE_KEY_ORDER

    def test_legacy_cache_still_loads_and_recomputes_the_budget(self, tmp_path: Path) -> None:
        """A cache written before the change still loads, and transition_budget
        is recomputed from the cached word_count instead of being read.
        """
        cache = tmp_path / "context" / "review-checklist-2.json"
        cache.parent.mkdir()
        cache.write_text(_LEGACY_CACHE_TEXT, encoding="utf-8")

        checklist = generate_review_checklist(tmp_path, 2)

        legacy = json.loads(_LEGACY_CACHE_TEXT)
        assert "transition_budget" not in legacy
        # Loaded, not regenerated: the project has no source files, so a
        # rebuild would produce empty voice_constraints and ai_blacklist.
        for name, value in legacy.items():
            assert getattr(checklist, name) == value, name
        assert checklist.transition_budget == transition_review_budget(legacy["word_count"])
        assert cache.read_text(encoding="utf-8") == _LEGACY_CACHE_TEXT
