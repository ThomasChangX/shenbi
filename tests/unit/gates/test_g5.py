"""Unit tests for G5: T2 phase check."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, cast

import pytest
from structlog.testing import capture_logs

from shenbi.gates.g5 import gate_G5


def _result_dict(result: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(result))


class TestG5PhaseCheck:
    def test_emits_valid_json_for_valid_args(self, tmp_path: Path) -> None:
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        result_str = gate_G5("design", str(round_dir), str(tmp_path))
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_handles_none_arguments(self) -> None:
        result_str = gate_G5(None, None, None)
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_handles_missing_round_dir(self, tmp_path: Path) -> None:
        result_str = gate_G5("design", str(tmp_path / "nope"), None)
        parsed = json.loads(result_str)
        assert "status" in parsed

    def test_returns_str_for_any_phase_name(self, tmp_path: Path) -> None:
        """Even unknown phases return a parseable result."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        result_str = gate_G5("nonexistent-phase", str(round_dir), None)
        assert isinstance(result_str, str)
        assert json.loads(result_str)


class TestG5ErrorPaths:
    """Error-path coverage for G5 phase boundary checks (PR-52 Step 5).

    Gate reads tests/tiers/deps.json for t2-phases definitions and
    tests/tiers/acceptance.json for the t2 score threshold. Phase names
    like "genesis"/"architecture"/"planning"/"drafting" have real
    prerequisite skill lists. All assertions check behavior (FAIL/PASS
    status + must_fix reasons), never structure.
    """

    def test_g5_unknown_phase_fails(self, tmp_path: Path) -> None:
        """An unknown phase name -> FAIL with 'unknown phase' reason."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        result = _result_dict(gate_G5("not-a-real-phase", str(round_dir), None))
        assert result["status"] == "FAIL"
        assert any("unknown phase" in mf for mf in result["must_fix"])

    def test_g5_prereq_score_below_threshold_fails(self, tmp_path: Path) -> None:
        """A prerequisite with score < 94 threshold -> G5.1:score=... in must_fix."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        # genesis's first prereq is shenbi-worldbuilding; report it below threshold.
        (round_dir / "t1-reports").mkdir()
        (round_dir / "t1-reports" / "shenbi-worldbuilding-generative-scores.json").write_text(
            json.dumps({"final_score": 80}), encoding="utf-8"
        )
        result = _result_dict(gate_G5("genesis", str(round_dir), None))
        assert result["status"] == "FAIL"
        assert any(mf.startswith("G5.1:") and "score=" in mf for mf in result["must_fix"])

    def test_g5_missing_prereq_report_fails(self, tmp_path: Path) -> None:
        """A prerequisite with no report and no summary entry -> G5.1:no_report."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        result = _result_dict(gate_G5("genesis", str(round_dir), None))
        assert result["status"] == "FAIL"
        assert any(
            mf.startswith("G5.1:") and mf.endswith(":no_report") for mf in result["must_fix"]
        )

    def test_g5_handoff_mismatch_detected(self, tmp_path: Path) -> None:
        """If a downstream skill Reads something the upstream never Writes,
        G5.2 reports a non-blocking WARN (not FAIL). Matching is glob-aware:
        paths fold to a dag_key, so a parametric read (chapters/chapter-N.md)
        joins a declared glob (truth/*.md) under one key. We exercise the
        SKILL.md parsing path against the REAL skills/ dir for the planning
        phase. The structural contract: G5.2 entries are well-formed WARN
        checks in `checks` (never in `must_fix`), and the missing list holds
        dag_key-folded paths.
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        project_dir.mkdir()
        result = _result_dict(gate_G5("planning", str(round_dir), str(project_dir)))
        # G5.2 is a non-blocking WARN: entries live in `checks`, never in
        # `must_fix` (the full closure check is Layer C / Task 18).
        assert not any(m.startswith("G5.2:") for m in result.get("must_fix", []))
        g52 = [chk for chk in result.get("checks", []) if chk.get("id") == "G5.2"]
        assert g52, "G5.2 WARN entries should be emitted"
        for chk in g52:
            assert chk["s"] == "WARN"
            assert "->" in chk["pair"]
            assert chk["missing"], "missing list must be non-empty"
            # dag_key folds parametric/literal paths to declared globs
            # (e.g. truth/*.md), never to a bare parametric literal.
            assert all("->" not in m for m in chk["missing"])
        assert result["gate"] == "G5"

    def test_g5_cross_skill_char_role_conflict_detected(self, tmp_path: Path) -> None:
        """Two character cards whose frontmatter declares the same name but
        different roles -> G5.3:char_role_conflict in must_fix.
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        char_dir = project_dir / "characters"
        char_dir.mkdir(parents=True)
        (char_dir / "a.md").write_text("---\nname: 林青\nrole: 剑客\n---\n", encoding="utf-8")
        (char_dir / "b.md").write_text("---\nname: 林青\nrole: 法师\n---\n", encoding="utf-8")
        result = _result_dict(gate_G5("genesis", str(round_dir), str(project_dir)))
        assert result["status"] == "FAIL"
        assert any("G5.3:char_role_conflict:林青" in mf for mf in result["must_fix"])

    @pytest.mark.c13_regression
    def test_g5_numeric_inconsistency_detected(self, tmp_path: Path) -> None:
        r"""F708 fixed: unit group is now a capture group.

        The source num_pat regex is `(\d+)\s*(个|种|人|...)` — the unit is
        capture group 2, so `m.group(2)` is valid and the numeric registry
        populates. Same concept + unit with different values across files
        MUST flag G5.3:numeric (was pinned inert while group(2) raised
        IndexError swallowed by the per-file except).
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        world_dir = project_dir / "world"
        world_dir.mkdir(parents=True)
        # Same CJK context words + same unit, different value -> conflict.
        # The gate regex matches Arabic digits only, not Chinese numerals.
        (world_dir / "factions.md").write_text("成员人数30000人。\n", encoding="utf-8")
        (world_dir / "history.md").write_text("成员人数50000人。\n", encoding="utf-8")
        result = _result_dict(gate_G5("genesis", str(round_dir), str(project_dir)))
        assert any(mf.startswith("G5.3:numeric") for mf in result.get("must_fix", []))

    def test_g5_terminology_drift_detected(self, tmp_path: Path) -> None:
        """Mixed use of paired term variants (灵能 vs 灵力, etc.) ->
        G5.3:term_mix in must_fix.
        """
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        char_dir = project_dir / "characters"
        char_dir.mkdir(parents=True)
        # Use 灵能/灵力 heavily so c1+c2 > 3.
        body = "灵能灵能灵力灵力灵能灵力\n" * 1
        (char_dir / "hero.md").write_text("name: 主角\nrole: 剑客\n" + body, encoding="utf-8")
        result = _result_dict(gate_G5("genesis", str(round_dir), str(project_dir)))
        assert result["status"] == "FAIL"
        assert any(mf.startswith("G5.3:term_mix") for mf in result["must_fix"])

    def test_g5_conflict_detection_skips_without_project_dir(self, tmp_path: Path) -> None:
        """G5.3 SKIPs when project_dir is None -> PASS with SKIP check."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        # genesis phase with report meeting threshold
        (round_dir / "t1-reports").mkdir()
        (round_dir / "t1-reports" / "shenbi-worldbuilding-generative-scores.json").write_text(
            json.dumps({"final_score": 100}), encoding="utf-8"
        )
        result = _result_dict(gate_G5("genesis", str(round_dir), None))
        g53 = next((c for c in result["checks"] if c.get("id") == "G5.3"), None)
        assert g53 is not None
        assert g53["s"] == "SKIP"

    def test_g5_glob_pattern_matching_passes(self, tmp_path: Path) -> None:
        """G5.4 glob pattern finding existing files -> PASS."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        project_dir = tmp_path / "project"
        (project_dir / "outline").mkdir(parents=True)
        (project_dir / "outline" / "volume_map.md").write_text("# Volume\n", encoding="utf-8")
        (project_dir / "outline" / "story_frame.md").write_text("# Frame\n", encoding="utf-8")
        result = _result_dict(gate_G5("architecture", str(round_dir), str(project_dir)))
        g54 = [c for c in result["checks"] if c.get("id") == "G5.4"]
        assert g54, "G5.4 checks should exist"
        assert any(c["s"] == "PASS" for c in g54)

    def test_g5_none_round_dir_with_valid_phase(self) -> None:
        """round_dir=None with valid phase -> no crash; gate runs with no summary."""
        result = _result_dict(gate_G5("genesis", None, None))
        assert "gate" in result
        assert result["gate"] == "G5"

    def test_g5_corrupt_summary_json_falls_through(self, tmp_path: Path) -> None:
        """Corrupt summary.json -> silently ignored, prereqs fall through."""
        round_dir = tmp_path / "round"
        round_dir.mkdir()
        (round_dir / "summary.json").write_text("{invalid json", encoding="utf-8")
        result = _result_dict(gate_G5("genesis", str(round_dir), None))
        # Invalid summary.json: the gate still runs every declared check and
        # deterministically FAILs on the missing reports/products (pinned —
        # the old ("PASS", "FAIL") dual-accept hid a broken gate).
        assert result["status"] == "FAIL"
        assert any(str(m).startswith("G5.1:") for m in result["must_fix"])


def test_g5_returns_fail_not_crash_when_deps_json_malformed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Malformed deps.json -> G5 returns FAIL JSON, never raises."""

    def boom(_p: object) -> dict[str, object]:
        raise json.JSONDecodeError("bad", "doc", 0)

    monkeypatch.setattr("shenbi.gates.g5.jload", boom)
    round_dir = tmp_path / "round"
    round_dir.mkdir()
    result = json.loads(gate_G5("some-phase", str(round_dir), str(tmp_path)))
    assert result["status"] == "FAIL"


GENESIS_CTX_TARGET_PAIRS = {
    ("shenbi-power-system", "shenbi-faction-builder"),
    ("shenbi-location-builder", "shenbi-character-design"),
    ("shenbi-relationship-map", "shenbi-story-architecture"),
    ("shenbi-story-architecture", "shenbi-volume-outlining"),
}


class TestGenesisContextDelta:
    """Spec #69 3.2: G5.2 delta pinned -- new missing keys are exactly
    genesis-context/*.md, on exactly four genesis-phase adjacent pairs plus
    one architecture-phase spillover pair. Pair source = deps.json
    prerequisites (NOT GENESIS_STEPS execution order).
    """

    @pytest.mark.parametrize(
        "phase,target_pairs",
        [
            ("genesis", GENESIS_CTX_TARGET_PAIRS),
            ("architecture", {("shenbi-story-architecture", "shenbi-volume-outlining")}),
        ],
    )
    def test_delta_is_exactly_target_pairs(self, tmp_path, phase, target_pairs):
        result = _result_dict(gate_G5(phase_name=phase, round_dir=None, project_dir=tmp_path))
        g52 = [c for c in result["checks"] if c.get("id") == "G5.2"]
        hit = {
            tuple(c["pair"].split("->"))
            for c in g52
            if "genesis-context/*.md" in c.get("missing", [])
        }
        assert hit == target_pairs


# --- G5.3 reads character cards the way the character index does ---

_BLANK_NAME_LINES = [
    pytest.param("name:", id="empty"),
    pytest.param("name: null", id="null"),
    pytest.param('name: ""', id="empty-quotes"),
    pytest.param('name: "   "', id="blank"),
    pytest.param("", id="no-name-key"),
]


def _card_project(tmp_path: Path, cards: dict[str, str]) -> Path:
    """A project whose characters/ holds *cards* (file name -> text)."""
    project_dir = tmp_path / "project"
    char_dir = project_dir / "characters"
    char_dir.mkdir(parents=True)
    for filename, text in cards.items():
        (char_dir / filename).write_text(text, encoding="utf-8")
    return project_dir


def _damage(path: Path, damage: str) -> None:
    """Put a card that cannot be read at *path*: a directory, or GBK bytes."""
    if damage == "unreadable":
        path.mkdir()
    else:
        path.write_bytes("---\nname: 坏卡\nrole: 路人\n---\n".encode("gbk"))


def _g53_char_conflicts(project_dir: Path) -> list[str]:
    """Every ``char_role_conflict`` entry G5.3 puts in must_fix."""
    round_dir = project_dir / "round"
    round_dir.mkdir()
    result = _result_dict(gate_G5("genesis", str(round_dir), str(project_dir)))
    return [mf for mf in result["must_fix"] if mf.startswith("G5.3:char_role_conflict:")]


def _warned_paths(logs: Iterable[Mapping[str, Any]]) -> list[str]:
    """Path of every warning that names a file."""
    return sorted(
        str(entry["path"])
        for entry in logs
        if entry.get("log_level") == "warning" and "path" in entry
    )


@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_g53_blank_card_name_addresses_the_character_by_the_file_stem(
    tmp_path: Path, name_line: str
) -> None:
    """A card whose ``name`` is blank is addressed by its file stem, the way
    the character index addresses it: it conflicts with another card that
    declares that stem as its name.
    """
    project_dir = _card_project(
        tmp_path,
        {
            "wu_ming.md": f"---\n{name_line}\nrole: 剑客\n---\n",
            "copy.md": "---\nname: wu_ming\nrole: 法师\n---\n",
        },
    )

    conflicts = _g53_char_conflicts(project_dir)

    assert len(conflicts) == 1
    assert conflicts[0].startswith("G5.3:char_role_conflict:wu_ming:")


@pytest.mark.parametrize(
    "name_line", _BLANK_NAME_LINES[:4], ids=["empty", "null", "empty-quotes", "blank"]
)
def test_g53_two_blank_name_cards_do_not_conflict_under_one_dirty_key(
    tmp_path: Path, name_line: str
) -> None:
    """Two blank-name cards with different roles are two characters, each
    addressed by its own stem. They used to collide under one key read off the
    ``name:`` line (``role:``, ``null``, the quotes), which raised a role
    conflict that does not exist.
    """
    project_dir = _card_project(
        tmp_path,
        {
            "jia.md": f"---\n{name_line}\nrole: 剑客\n---\n",
            "yi.md": f"---\n{name_line}\nrole: 法师\n---\n",
        },
    )

    assert _g53_char_conflicts(project_dir) == []


@pytest.mark.parametrize("damage", ["unreadable", "not-utf8"])
def test_g53_unreadable_card_is_skipped_with_a_warning(tmp_path: Path, damage: str) -> None:
    """A card that cannot be read is skipped with a warning that names it by
    its path relative to the project directory. The other cards are still
    checked.
    """
    project_dir = _card_project(
        tmp_path,
        {
            "a.md": "---\nname: 林青\nrole: 剑客\n---\n",
            "b.md": "---\nname: 林青\nrole: 法师\n---\n",
        },
    )
    _damage(project_dir / "characters" / "broken.md", damage)

    with capture_logs() as logs:
        conflicts = _g53_char_conflicts(project_dir)

    assert len(conflicts) == 1
    assert conflicts[0].startswith("G5.3:char_role_conflict:林青:")
    assert "characters/broken.md" in _warned_paths(logs)


def test_g53_relationship_map_is_not_a_character_card(tmp_path: Path) -> None:
    """characters/relationships.md is the relationship map. Its ``name`` and
    ``role`` lines are not a character's, so a card that declares the same
    name does not conflict with it.
    """
    project_dir = _card_project(
        tmp_path,
        {
            "relationships.md": "---\nname: relationships\nrole: 图谱\n---\n",
            "copy.md": "---\nname: relationships\nrole: 剑客\n---\n",
        },
    )

    assert _g53_char_conflicts(project_dir) == []


def _g53(project_dir: Path) -> tuple[dict[str, Any], list[str]]:
    """The G5.3 check row and every ``G5.3`` entry of must_fix."""
    round_dir = project_dir / "round"
    round_dir.mkdir()
    result = _result_dict(gate_G5("genesis", str(round_dir), str(project_dir)))
    row = next(c for c in result["checks"] if c.get("id") == "G5.3")
    return row, [mf for mf in result["must_fix"] if mf.startswith("G5.3:")]


def test_g53_sampling_disclosure_does_not_count_the_relationship_map(tmp_path: Path) -> None:
    """G5.3 samples the text of at most six character files for term variants.
    The relationship map is not one of them: six cards next to it are the
    whole set, nothing is left out of the sample, and the check row carries
    no ``files_sampled``.
    """
    project_dir = _card_project(
        tmp_path,
        {f"card{i}.md": f"---\nname: 角色{i}\nrole: 配角\n---\n" for i in range(6)}
        | {"relationships.md": "---\nname: relationships\n---\n"},
    )

    row, _must_fix = _g53(project_dir)

    assert "files_sampled" not in row


def test_g53_terminology_scan_does_not_read_the_relationship_map(tmp_path: Path) -> None:
    """Term variants mixed only in the relationship map are not a conflict
    between character files.
    """
    project_dir = _card_project(
        tmp_path,
        {
            "hero.md": "---\nname: 主角\nrole: 剑客\n---\n他推门。\n",
            "relationships.md": "---\nname: relationships\n---\n灵能灵能灵力灵力灵能灵力\n",
        },
    )

    row, must_fix = _g53(project_dir)

    assert row["s"] == "PASS"
    assert must_fix == []
