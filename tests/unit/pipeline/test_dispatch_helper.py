"""Tests for dispatch helper (route selection, G3/G4 gate calls, output writing).

The route table pinned here is the one documented in
``docs/framework/dispatcher.md``.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import shenbi.pipeline.dispatch_helper as dh
from shenbi.pipeline.dispatch_helper import (
    DispatchResult,
    _validate_json_output,
    dispatch_skill,
    requires_independent,
    run_gate_g3,
    run_gate_g4,
)

PATCH = "shenbi.pipeline.dispatch_helper.subprocess.run"


@pytest.fixture(autouse=True)
def _strip_api_key(monkeypatch: pytest.MonkeyPatch):
    """Keep ``dispatch_skill`` off the live API route.

    ``just`` recipes auto-load ``.env``, so ``SHENBI_LLM_API_KEY`` can be in
    the environment for every local run. With it set, ``dispatch_skill``
    takes the API route, which bypasses the mocked ``subprocess.run``
    entirely AND issues real paid LLM calls from inside unit tests. Deleting
    the key restores hermetic behavior regardless of the shell/env state.
    """
    monkeypatch.delenv("SHENBI_LLM_API_KEY", raising=False)


@pytest.fixture
def no_backend(ide_cli_permitted: None, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """No API key, no codex or zcode on PATH: ``dispatch_skill``'s terminal branch.

    ``shutil.which`` answers None for every name, so the outcome does not
    depend on which CLIs the host has installed. Returns the commands handed
    to ``subprocess.run``. A spawned child process would land there. The
    session guard is asked to let the lookup run (``ide_cli_permitted``), so
    the None here is the stub's answer and the route choice is really tested;
    under the guard alone these tests would pass with the lookup never reached.
    """
    spawned: list[list[str]] = []

    def spy_run(cmd: list[str], *args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        spawned.append(cmd)
        return subprocess.CompletedProcess(cmd, 1, "", "child failed")

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(subprocess, "run", spy_run)
    return spawned


def _spy_route(monkeypatch: pytest.MonkeyPatch, name: str) -> list[str]:
    """Replace an in-process route body with a spy that records each call."""
    calls: list[str] = []

    def spy(*args: Any, **kwargs: Any) -> DispatchResult:
        calls.append(name)
        return DispatchResult(True, 0, "", "")

    monkeypatch.setattr(dh, name, spy)
    return calls


class TestDispatchSkillRouting:
    """``dispatch_skill`` picks a route by asking, in order: API key? IDE CLI?

    Both cases stub ``shutil.which`` to make an IDE CLI "available", so each
    test asks the session guard to let that lookup run (``ide_cli_permitted``).
    """

    def test_api_key_wins_over_an_available_ide_cli(self, ide_cli_permitted, monkeypatch, tmp_path):
        monkeypatch.setenv("SHENBI_LLM_API_KEY", "test-key")
        monkeypatch.setattr(shutil, "which", lambda name: f"/fake/bin/{name}")
        api_calls = _spy_route(monkeypatch, "dispatch_via_api")
        ide_calls = _spy_route(monkeypatch, "_dispatch_via_ide")

        result = dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world")

        assert result.success is True
        assert api_calls == ["dispatch_via_api"]
        assert ide_calls == []

    def test_ide_cli_runs_when_there_is_no_api_key(self, ide_cli_permitted, monkeypatch, tmp_path):
        monkeypatch.setattr(shutil, "which", lambda name: f"/fake/bin/{name}")
        api_calls = _spy_route(monkeypatch, "dispatch_via_api")
        ide_calls = _spy_route(monkeypatch, "_dispatch_via_ide")

        result = dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world")

        assert result.success is True
        assert api_calls == []
        assert ide_calls == ["_dispatch_via_ide"]


class TestDispatchSkillNoBackend:
    """No API key and neither codex nor zcode on PATH: the terminal branch."""

    def test_no_backend_fails_in_place(self, no_backend, tmp_path):
        """No child process is spawned; the result is a failure naming both ways out."""
        result = dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world")

        assert no_backend == []
        assert result.success is False
        assert result.returncode != 0
        assert "SHENBI_LLM_API_KEY" in result.stderr  # way out 1: the API route
        assert "codex" in result.stderr  # way out 2: the IDE route
        assert "zcode" in result.stderr

    def test_no_backend_meters_and_audits_nothing(self, no_backend, tmp_path):
        """Nothing ran: no estimated usage row, no write-audit row."""
        dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world")

        assert not (tmp_path / "cost" / "token-ledger.jsonl").exists()
        assert not (tmp_path / "write-audit.jsonl").exists()

    @pytest.mark.parametrize("legacy_kwarg", ["test_type", "skip_reads"])
    def test_subprocess_route_parameters_are_gone(self, legacy_kwarg, no_backend, tmp_path):
        kwargs: dict[str, Any] = {legacy_kwarg: "x"}
        with pytest.raises(TypeError):
            dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world", **kwargs)


def _fake_zcode_on_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Put a real ``zcode`` shim first on PATH; the lookup itself stays unstubbed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    shim = bin_dir / "zcode"
    shim.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    shim.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))


class TestIdeCliSessionGuard:
    """The test session hides ``codex`` / ``zcode`` from ``_find_ide_cli``.

    ``tests/conftest.py`` stands between ``dispatch_skill`` and the lookup for
    the whole session, so an unpatched dispatch on a machine that has an IDE
    CLI installed fails with "no backend" instead of spawning it. A test that
    exercises the IDE route on purpose requests ``ide_cli_permitted``.
    """

    def test_zcode_on_path_is_invisible_without_permission(self, monkeypatch, tmp_path):
        _fake_zcode_on_path(monkeypatch, tmp_path)

        assert shutil.which("zcode") is not None  # control: the shim is on PATH
        assert dh._find_ide_cli() is None

    def test_zcode_on_path_is_found_with_permission(self, ide_cli_permitted, monkeypatch, tmp_path):
        _fake_zcode_on_path(monkeypatch, tmp_path)

        argv = dh._find_ide_cli()

        assert argv is not None
        assert argv[0] == "zcode"

    def test_dispatch_skill_fails_in_place_without_permission(self, monkeypatch, tmp_path):
        """No API key and a ``zcode`` on PATH: the terminal branch, no child process."""
        _fake_zcode_on_path(monkeypatch, tmp_path)
        spawned: list[list[str]] = []
        monkeypatch.setattr(subprocess, "run", lambda cmd, *args, **kwargs: spawned.append(cmd))

        result = dispatch_skill("shenbi-worldbuilding", tmp_path, "Build world")

        assert spawned == []
        assert result.success is False
        assert "neither codex nor zcode is on PATH" in result.stderr


class TestRequiresIndependent:
    def test_resonance_is_independent(self):
        assert requires_independent("shenbi-review-resonance") is True

    def test_worldbuilding_not_independent(self):
        assert requires_independent("shenbi-worldbuilding") is False

    def test_unknown_skill_returns_false(self):
        assert requires_independent("shenbi-does-not-exist-xyz") is False


class TestRunGateG4:
    @patch(PATCH)
    def test_parses_json_output(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            returncode=0, stdout=json.dumps({"status": "PASS"}), stderr=""
        )
        result = run_gate_g4("shenbi-worldbuilding", ["world/story_bible.md"], tmp_path)
        assert result == {"status": "PASS"}

    @patch(PATCH)
    def test_invalid_json_returns_fail(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(returncode=0, stdout="not json", stderr="e")
        result = run_gate_g4("shenbi-worldbuilding", ["world/story_bible.md"], tmp_path)
        assert result["status"] == "FAIL"

    @patch(PATCH)
    def test_builds_comma_separated_file_arg(self, mock_run, tmp_path):
        mock_run.return_value = MagicMock(
            returncode=0, stdout=json.dumps({"status": "PASS"}), stderr=""
        )
        run_gate_g4(
            "shenbi-worldbuilding",
            ["world/story_bible.md", "world/rules.md"],
            tmp_path,
        )
        cmd = mock_run.call_args[0][0]
        assert "world/story_bible.md,world/rules.md" in cmd


class TestRunGateG3:
    """F408: these tests pre-create progress.json — missing progress is
    fail-closed (see test_run_gate_g3_failclosed.py), not the subprocess path.
    """

    @staticmethod
    def _with_progress(tmp_path):
        (tmp_path / "progress.json").write_text("{}", encoding="utf-8")

    @patch(PATCH)
    def test_parses_json_output(self, mock_run, tmp_path):
        self._with_progress(tmp_path)
        mock_run.return_value = MagicMock(
            returncode=0, stdout=json.dumps({"status": "PASS"}), stderr=""
        )
        result = run_gate_g3("shenbi-review-resonance", tmp_path)
        assert result == {"status": "PASS"}

    @patch(PATCH)
    def test_invalid_json_returns_fail(self, mock_run, tmp_path):
        self._with_progress(tmp_path)
        mock_run.return_value = MagicMock(returncode=0, stdout="not json", stderr="e")
        result = run_gate_g3("shenbi-review-resonance", tmp_path)
        assert result["status"] == "FAIL"

    @patch(PATCH)
    def test_timeout_returns_fail(self, mock_run, tmp_path):
        self._with_progress(tmp_path)
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=[], timeout=1)
        result = run_gate_g3("shenbi-review-resonance", tmp_path)
        assert result["status"] == "FAIL"

    @patch(PATCH)
    def test_passes_generative_test_type(self, mock_run, tmp_path):
        self._with_progress(tmp_path)
        mock_run.return_value = MagicMock(
            returncode=0, stdout=json.dumps({"status": "PASS"}), stderr=""
        )
        run_gate_g3("shenbi-review-resonance", tmp_path)
        cmd = mock_run.call_args[0][0]
        assert "generative" in cmd


class TestOptionalReads:
    """Tests for the OPTIONAL_READS dict."""

    def test_optional_reads_has_context_composing(self):
        from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

        assert "shenbi-context-composing" in OPTIONAL_READS

    def test_optional_reads_has_drift_guidance(self):
        from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

        assert "shenbi-drift-guidance" in OPTIONAL_READS

    def test_optional_reads_globs(self):
        from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

        patterns = OPTIONAL_READS["shenbi-context-composing"]
        assert "arc-*.md" in patterns  # glob pattern, not literal filename
        assert "volume_summaries.md" in patterns


class TestMultiFileOutputFormat:
    """M6: when contract has multiple writes, prompt reminds about schema."""

    def test_multi_file_prompt_includes_schema_reminder(self, tmp_path, monkeypatch):
        from shenbi.contracts import OutputKind
        from shenbi.pipeline.dispatch_helper import build_skill_prompt

        # Mock contract with 2 writes (chapter.md + decisions.json)
        mock_contract = {
            "kind": OutputKind.ARTIFACT,
            "reads": [],
            "writes": ["chapters/chapter-1.md", "chapters/chapter-1-decisions.json"],
            "updates": [],
            "read_fields": {},
        }
        # load_contract is imported locally inside build_skill_prompt from
        # shenbi.contracts.loader, so patch it there.
        monkeypatch.setattr(
            "shenbi.contracts.loader.load_contract",
            lambda s: mock_contract,
        )

        system_prompt, user_prompt, output_paths, _, _ = build_skill_prompt(
            "shenbi-chapter-drafting", tmp_path, "draft chapter 1", 1
        )

        assert len(output_paths) == 2
        assert "shenbi-decisions-v1" in user_prompt
        assert "decisions-schema.md" in user_prompt

    def test_single_file_prompt_omits_schema_reminder(self, tmp_path, monkeypatch):
        """Single-write contracts should NOT include the schema reminder."""
        from shenbi.contracts import OutputKind
        from shenbi.pipeline.dispatch_helper import build_skill_prompt

        mock_contract = {
            "kind": OutputKind.ARTIFACT,
            "reads": [],
            "writes": ["chapters/chapter-1.md"],
            "updates": [],
            "read_fields": {},
        }
        monkeypatch.setattr(
            "shenbi.contracts.loader.load_contract",
            lambda s: mock_contract,
        )

        system_prompt, user_prompt, output_paths, _, _ = build_skill_prompt(
            "shenbi-chapter-drafting", tmp_path, "draft chapter 1", 1
        )

        assert len(output_paths) == 1
        assert "shenbi-decisions-v1" not in user_prompt


class TestTruthTemplates:
    """D21: truth templates derive H2 headings from consumer-declared fields."""

    def test_seeds_all_four_files(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import init_truth_templates

        init_truth_templates(tmp_path)
        truth = tmp_path / "truth"
        for name in (
            "current_state.md",
            "character_matrix.md",
            "emotional_arcs.md",
            "chapter_summaries.md",
        ):
            assert (truth / name).exists()

    def test_current_state_no_h2_stubs_table_file(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import init_truth_templates

        init_truth_templates(tmp_path)
        body = (tmp_path / "truth" / "current_state.md").read_text(encoding="utf-8")
        # P0 读面失配批: chapter-planning/review-continuity switched to the
        # recent_increments extractor (phase3 trace: the 系统演化阶段 field set
        # matched reality 0/158 — the writer produces a chapter-keyed table).
        # Same no-stub semantics as character_matrix.md.
        assert "## " not in body
        assert "# Current State" in body

    def test_character_matrix_template_created(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import init_truth_templates

        init_truth_templates(tmp_path)
        body = (tmp_path / "truth" / "character_matrix.md").read_text(encoding="utf-8")
        # The template is created with frontmatter and H1; no H2 stubs are
        # seeded since no consumer skill declares fields for this file
        # (character_matrix.md is a slug-based table, not section-based).
        assert "update_mode: replace" in body
        assert "# Character Matrix" in body

    def test_chapter_summaries_no_h2_stubs_table_file(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import init_truth_templates

        init_truth_templates(tmp_path)
        body = (tmp_path / "truth" / "chapter_summaries.md").read_text(encoding="utf-8")
        # P0 读面失配批: consumers ride recent_increments (table form); no
        # consumer declares fields on this file anymore.
        assert "## " not in body

    def test_yaml_frontmatter_present(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import init_truth_templates

        init_truth_templates(tmp_path)
        body = (tmp_path / "truth" / "current_state.md").read_text(encoding="utf-8")
        assert body.startswith("---\n")
        assert "update_mode: replace" in body

    def test_does_not_overwrite_existing_file(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import init_truth_templates

        truth = tmp_path / "truth"
        truth.mkdir(parents=True)
        pre_existing = "PRESERVED CONTENT"
        (truth / "current_state.md").write_text(pre_existing, encoding="utf-8")
        init_truth_templates(tmp_path)
        assert (truth / "current_state.md").read_text(encoding="utf-8") == pre_existing


class TestValidateJsonOutput:
    """Tests for _validate_json_output (pre-write JSON validation with recovery).

    The dominant corruption pattern (verified by filesystem audit) is a valid
    JSON object followed by trailing markdown — NOT multi-JSON concatenation.
    """

    def test_validate_json_passes_clean_json(self):
        """Clean JSON passes validation unchanged."""
        content = json.dumps({"key": "value", "number": 42}, ensure_ascii=False)
        result = _validate_json_output(content, Path("test.json"))
        assert json.loads(result) == {"key": "value", "number": 42}

    def test_validate_json_truncates_trailing_markdown(self):
        """Dominant pattern: valid JSON + trailing markdown -> truncate to first object."""
        content = '{"key": "value"}\n\n---\n**G4 failure summary:**\n- Fixed X\n'
        result = _validate_json_output(content, Path("test.json"))
        parsed = json.loads(result)
        assert parsed == {"key": "value"}
        assert "G4 failure summary" not in result

    def test_validate_json_recovers_decisions_with_complete_schema(self):
        """A shenbi-decisions-v1 object + trailing markdown passes schema + recovers."""
        valid_decisions = {
            "$schema": "shenbi-decisions-v1",
            "skill": "shenbi-chapter-drafting",
            "chapter": 5,
            "selections": [],
            "adjustments": [],
            "produced_at": "2026-07-19T00:00:00+00:00",
        }
        content = json.dumps(valid_decisions, ensure_ascii=False) + (
            "\n\n---\n\n**两项 G4 失败修复摘要：**\n1. 修正转折词。\n"
        )
        result = _validate_json_output(content, Path("chapter-5-decisions.json"))
        parsed = json.loads(result)
        assert parsed["$schema"] == "shenbi-decisions-v1"
        assert parsed["chapter"] == 5
        assert "G4 失败修复摘要" not in result

    def test_validate_json_recovers_revision_decisions_adjustments(self):
        """A revision decisions object with non-empty adjustments recovers."""
        valid_rev = {
            "$schema": "shenbi-decisions-v1",
            "skill": "shenbi-chapter-revision",
            "chapter": 5,
            "selections": [],
            "adjustments": [
                {
                    "issue_id": "resonance.sentiment",
                    "severity": "high",
                    "handling": "explicit_callout",
                    "rationale": "Dialogue lacked emotional grounding in scene.",
                }
            ],
            "produced_at": "2026-07-19T00:00:00+00:00",
        }
        content = json.dumps(valid_rev, ensure_ascii=False) + "\n\nSummary text."
        result = _validate_json_output(content, Path("chapter-5-revision-decisions.json"))
        parsed = json.loads(result)
        assert parsed["adjustments"][0]["issue_id"] == "resonance.sentiment"

    def test_validate_json_raises_when_recovered_object_missing_required_fields(self):
        """Recovery tightened: if the recovered object fails DecisionsDoc schema
        (missing required fields), raise rather than persisting an incomplete file.
        """
        # Object with trailing markdown but MISSING required fields (no skill/chapter/...)
        incomplete = {"$schema": "shenbi-decisions-v1", "note": "partial"}
        content = json.dumps(incomplete) + "\n\n---\ntail markdown"
        with pytest.raises(ValueError, match=r"schema|incomplete|unrecoverable"):
            _validate_json_output(content, Path("chapter-5-decisions.json"))

    def test_validate_json_handles_multiple_concatenated_json_defensively(self):
        """Defensive (not the dominant pattern): multiple concatenated JSON objects
        extracts only the first, then validates it against schema. If the first
        object is not a decisions doc, the non-decisions branch returns it as-is.
        """
        content = '{"a":1}\n{"b":2}\n{"c":3}'
        result = _validate_json_output(content, Path("test.json"))
        parsed = json.loads(result)
        assert parsed == {"a": 1}
        assert "b" not in result

    def test_validate_json_raises_on_unrecoverable(self):
        """Completely invalid JSON (no recoverable object) raises ValueError."""
        content = "not json at all"
        with pytest.raises(ValueError, match="unrecoverable"):
            _validate_json_output(content, Path("test.json"))

    def test_validate_json_skips_non_json_files(self):
        """Non-JSON files are returned unchanged."""
        content = "# Chapter 5\n\n## Section 1\nProse content here."
        result = _validate_json_output(content, Path("chapter-5.md"))
        assert result == content


# ---------------------------------------------------------------------------
# Control character sanitization tests (Plan 02 Task 2)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Wildcard path resolution tests (Plan 10 Task 5)
# ---------------------------------------------------------------------------


class TestResolveWildcardPath:
    """Tests for resolve_wildcard_path wildcard-to-concrete matching."""

    def test_resolve_wildcard_creates_directory_for_concrete_path(self, tmp_path: Path):
        """When a contract declares characters/major/*.md and LLM outputs
        characters/major/chen-weimin.md, auto-create the major/ directory.
        """
        from shenbi.pipeline.dispatch_helper import resolve_wildcard_path

        contract_pattern = "characters/major/*.md"
        concrete_path = tmp_path / "characters" / "major" / "chen-weimin.md"
        assert not concrete_path.parent.exists()

        resolve_wildcard_path(contract_pattern, str(concrete_path), base_dir=tmp_path)

        assert concrete_path.parent.exists()

    def test_resolve_wildcard_matches_pattern(self, tmp_path: Path):
        """Wildcard pattern should match concrete paths."""
        from shenbi.pipeline.dispatch_helper import resolve_wildcard_path

        assert (
            resolve_wildcard_path(
                "characters/major/*.md",
                str(tmp_path / "characters" / "major" / "chen-weimin.md"),
                base_dir=tmp_path,
            )
            is True
        )

    def test_resolve_wildcard_rejects_non_matching_path(self, tmp_path: Path):
        """Concrete path must match the wildcard pattern."""
        from shenbi.pipeline.dispatch_helper import resolve_wildcard_path

        assert (
            resolve_wildcard_path(
                "characters/major/*.md",
                str(tmp_path / "characters" / "protagonist.md"),
                base_dir=tmp_path,
            )
            is False
        )

    def test_resolve_wildcard_with_minor_characters(self, tmp_path: Path):
        """Test with minor character wildcard."""
        from shenbi.pipeline.dispatch_helper import resolve_wildcard_path

        contract_pattern = "characters/minor/*.md"
        concrete_path = tmp_path / "characters" / "minor" / "zhao-tiezhu.md"
        assert not concrete_path.parent.exists()

        resolve_wildcard_path(contract_pattern, str(concrete_path), base_dir=tmp_path)
        assert concrete_path.parent.exists()

    def test_resolve_wildcard_creates_dir_for_truth_wildcard(self, tmp_path: Path):
        """truth/*.md wildcard should match truth/current_state.md."""
        from shenbi.pipeline.dispatch_helper import resolve_wildcard_path

        concrete_path = tmp_path / "truth" / "current_state.md"
        assert not concrete_path.parent.exists()

        result = resolve_wildcard_path("truth/*.md", str(concrete_path), base_dir=tmp_path)
        assert result is True
        assert concrete_path.parent.exists()

    def test_resolve_wildcard_rejects_deeply_nested_path(self, tmp_path: Path):
        """Wildcard * should not match across directory boundaries."""
        from shenbi.pipeline.dispatch_helper import resolve_wildcard_path

        assert (
            resolve_wildcard_path(
                "characters/major/*.md",
                str(tmp_path / "characters" / "major" / "subdir" / "chen-weimin.md"),
                base_dir=tmp_path,
            )
            is False
        )


class TestWildcardToRegex:
    """Tests for _wildcard_to_regex pattern conversion."""

    def test_wildcard_pattern_to_regex(self):
        """Internal: pattern conversion."""
        from shenbi.pipeline.dispatch_helper import _wildcard_to_regex

        pattern = _wildcard_to_regex("characters/major/*.md")
        regex = re.compile(pattern)
        assert regex.match("characters/major/chen-weimin.md")
        assert not regex.match("characters/major/subdir/chen-weimin.md")
        assert not regex.match("characters/protagonist.md")

    def test_wildcard_to_regex_escapes_dots(self):
        """Dots in pattern should be escaped to match literal dots."""
        from shenbi.pipeline.dispatch_helper import _wildcard_to_regex

        pattern = _wildcard_to_regex("truth/*.md")
        regex = re.compile(pattern)
        assert regex.match("truth/current_state.md")
        assert not regex.match("truth/current_state_Xmd")  # dot must be literal

    def test_wildcard_to_regex_anchors_both_ends(self):
        """Pattern should be anchored at both start and end."""
        from shenbi.pipeline.dispatch_helper import _wildcard_to_regex

        pattern = _wildcard_to_regex("import/analysis/*.md")
        regex = re.compile(pattern)
        # Should match full path
        assert regex.match("import/analysis/01_plot.md")
        # Should NOT partial-match
        assert not regex.match("prefix_import/analysis/01_plot.md")
        assert not regex.match("import/analysis/01_plot.md_suffix")


class TestResolveAllWildcards:
    """Tests for resolve_all_wildcards batch matching."""

    def test_resolve_all_matches_single_pattern(self, tmp_path: Path):
        from shenbi.pipeline.dispatch_helper import resolve_all_wildcards

        contract_writes = ["characters/major/*.md", "characters/minor/*.md"]
        concrete = str(tmp_path / "characters" / "major" / "chen-weimin.md")

        matching = resolve_all_wildcards(contract_writes, concrete, base_dir=tmp_path)
        assert matching == ["characters/major/*.md"]

    def test_resolve_all_creates_directories(self, tmp_path: Path):
        from shenbi.pipeline.dispatch_helper import resolve_all_wildcards

        contract_writes = ["characters/major/*.md"]
        concrete = str(tmp_path / "characters" / "major" / "li-xiaoyao.md")

        assert not (tmp_path / "characters" / "major").exists()
        resolve_all_wildcards(contract_writes, concrete, base_dir=tmp_path)
        assert (tmp_path / "characters" / "major").exists()

    def test_resolve_all_returns_empty_for_no_match(self, tmp_path: Path):
        from shenbi.pipeline.dispatch_helper import resolve_all_wildcards

        contract_writes = ["characters/major/*.md"]
        concrete = str(tmp_path / "other" / "file.md")

        matching = resolve_all_wildcards(contract_writes, concrete, base_dir=tmp_path)
        assert matching == []

    def test_resolve_all_handles_literal_fallback(self, tmp_path: Path):
        """Literal patterns (no wildcards) should also match via substring heuristic."""
        from shenbi.pipeline.dispatch_helper import resolve_all_wildcards

        contract_writes = ["chapters/chapter-1.md"]
        concrete = str(tmp_path / "chapters" / "chapter-1.md")

        matching = resolve_all_wildcards(contract_writes, concrete, base_dir=tmp_path)
        assert "chapters/chapter-1.md" in matching


class TestWriteParsedOutputsWithWildcards:
    """Integration tests for write_parsed_outputs with wildcard contract patterns."""

    def test_writes_concrete_path_matching_wildcard(self, tmp_path: Path):
        """When LLM outputs characters/major/chen-weimin.md and contract has
        characters/major/*.md, the file should be written.
        """
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        response = "### FILE: characters/major/chen-weimin.md\n# 陈伟民\n\n主角的好友，性格沉稳。\n"
        output_paths = [
            "characters/protagonist.md",
            "characters/major/*.md",
            "characters/minor/*.md",
        ]
        write_parsed_outputs(response, output_paths, tmp_path)

        written_file = tmp_path / "characters" / "major" / "chen-weimin.md"
        assert written_file.exists()
        content = written_file.read_text(encoding="utf-8")
        assert "陈伟民" in content

    def test_writes_multiple_wildcard_matches(self, tmp_path: Path):
        """Multiple wildcard-matching files should all be written."""
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        response = (
            "### FILE: characters/major/li-xiaoyao.md\n"
            "# 李逍遥\n\n主角。\n"
            "### FILE: characters/major/zhao-ling-er.md\n"
            "# 赵灵儿\n\n女主角。\n"
        )
        output_paths = ["characters/major/*.md"]
        write_parsed_outputs(response, output_paths, tmp_path)

        assert (tmp_path / "characters" / "major" / "li-xiaoyao.md").exists()
        assert (tmp_path / "characters" / "major" / "zhao-ling-er.md").exists()

    def test_wildcard_and_literal_paths_together(self, tmp_path: Path):
        """Literal and wildcard writes should coexist."""
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        response = (
            "### FILE: characters/protagonist.md\n"
            "# 主角\n\n林烽。\n"
            "### FILE: characters/major/chen-weimin.md\n"
            "# 陈伟民\n\n好友。\n"
        )
        output_paths = [
            "characters/protagonist.md",
            "characters/major/*.md",
        ]
        write_parsed_outputs(response, output_paths, tmp_path)

        assert (tmp_path / "characters" / "protagonist.md").exists()
        assert (tmp_path / "characters" / "major" / "chen-weimin.md").exists()

    def test_non_matching_parsed_output_is_skipped(self, tmp_path: Path):
        """A parsed output that matches neither literal nor wildcard should be skipped."""
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        response = "### FILE: unrelated/extra_file.md\n# Extra\n\nShould not be written.\n"
        output_paths = ["characters/major/*.md"]
        written = write_parsed_outputs(response, output_paths, tmp_path)

        assert not (tmp_path / "unrelated" / "extra_file.md").exists()
        assert written == []


# ---------------------------------------------------------------------------
# Plan skeleton injection tests (Plan 10 Task 13)
# ---------------------------------------------------------------------------


class TestPlanSkeletonInjection:
    """Task 13: build_skill_prompt injects plan skeleton for chapter planning."""

    def test_chapter_planning_prompt_includes_skeleton(self, tmp_path: Path, monkeypatch):
        """When dispatching shenbi-chapter-planning, the REAL build_skill_prompt
        must include a plan skeleton when volume_map.md exists.

        This does NOT mock build_skill_prompt (that would make the test a no-op).
        Instead it exercises the real function and asserts the skeleton-derived
        content appears in the returned prompt, proving the Task 13 wiring works.
        """
        from shenbi.contracts import OutputKind
        from shenbi.pipeline.dispatch_helper import (
            build_skill_prompt,
        )

        # ---- Arrange: set up project structure ----
        outline_dir = tmp_path / "outline"
        outline_dir.mkdir()
        # CN row shape (2026-08-15, spec #6 R6 Step 3b migration)
        (outline_dir / "volume_map.md").write_text(
            """# Volume Map
## 第一卷（第1-15章）

**章节范围**: 第1章 - 第15章

### 章节节点
| Ch | Role | Content |
|----|------|---------|
| 第1章 | opening | Test content |
""",
            encoding="utf-8",
        )

        # build_skill_prompt reads SKILL.md from _PROJECT_ROOT / "skills" / skill.
        # Redirect _PROJECT_ROOT to tmp_path so it finds our test SKILL.md.
        skill_dir = tmp_path / "skills" / "shenbi-chapter-planning"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            "---\nname: shenbi-chapter-planning\n"
            "description: Use when planning\n"
            "contract: {kind: artifact}\n"
            "---\n# Chapter Planning Skill body\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "shenbi.pipeline.dispatch_helper._PROJECT_ROOT",
            tmp_path,
        )

        # Mock load_contract to return a minimal valid contract
        mock_contract = {
            "kind": OutputKind.ARTIFACT,
            "reads": [],
            "writes": ["plans/chapter-1-plan.md"],
            "updates": [],
            "read_fields": {},
        }
        monkeypatch.setattr(
            "shenbi.contracts.loader.load_contract",
            lambda s: mock_contract,
        )

        # ---- Act: call the REAL build_skill_prompt ----
        system_prompt, user_prompt, output_paths, _, _ = build_skill_prompt(
            skill="shenbi-chapter-planning",
            project_dir=tmp_path,
            prompt="plan chapter 1",
            chapter=1,
        )

        # ---- Assert: skeleton-derived content proves Task 13 wiring ----
        assert "Plan Skeleton" in user_prompt or "plan skeleton" in user_prompt.lower()
        assert "Test content" in user_prompt
        assert "opening" in user_prompt.lower()


class TestSanitizeJsonContent:
    """Tests for sanitize_json_content (illegal control character removal)."""

    def test_sanitize_strips_illegal_control_characters(self):
        r"""Removes control characters except \\n, \\r, \\t."""
        from shenbi.pipeline.dispatch_helper import sanitize_json_content

        content = '{"key": "val\x00\x01\x02\x08\x0b\x0c\x0e\x1fue"}'
        result = sanitize_json_content(content)
        assert "\x00" not in result
        assert "\x01" not in result
        assert "\x08" not in result
        assert "value" in result

    def test_sanitize_preserves_legal_control_characters(self):
        r"""Preserves \\n, \\r, \\t which are valid in JSON strings."""
        from shenbi.pipeline.dispatch_helper import sanitize_json_content

        content = '{"text": "line1\\nline2\\r\\n\\tindented"}'
        result = sanitize_json_content(content)
        assert "\\n" in result
        assert "\\r" in result
        assert "\\t" in result

    def test_sanitize_handles_clean_input(self):
        """Clean input is returned unchanged."""
        from shenbi.pipeline.dispatch_helper import sanitize_json_content

        content = '{"key": "value"}'
        result = sanitize_json_content(content)
        assert result == content

    def test_sanitize_handles_chinese_characters(self):
        """Chinese characters are preserved."""
        from shenbi.pipeline.dispatch_helper import sanitize_json_content

        content = '{"name": "林烽", "status": "在场"}'
        result = sanitize_json_content(content)
        assert "林烽" in result
        assert "在场" in result


# ---------------------------------------------------------------------------
# LLM-output integrity choke point tests (Plan 16 Task 3)
# ---------------------------------------------------------------------------


class TestWriteParsedOutputsIntegrity:
    """Integration tests for the LLM-output integrity choke point."""

    def test_write_failure_raises_before_write(self, tmp_path):
        from shenbi.exceptions import DispatchWriteFailureError
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        response = (
            "### FILE: chapters/chapter-1.md\n由于沙箱限制，我无法直接写文件。请使用现有内容。\n"
        )
        with pytest.raises(DispatchWriteFailureError):
            write_parsed_outputs(response, ["chapters/chapter-1.md"], tmp_path)
        # The file must NOT have been written.
        assert not (tmp_path / "chapters" / "chapter-1.md").exists()

    def test_prose_leakage_logged_not_raised(self, tmp_path, caplog):
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        response = (
            f"### FILE: chapters/chapter-56.md\n正文……\nNow the decisions JSON:\n{'段落' * 200}\n"
        )
        written = write_parsed_outputs(response, ["chapters/chapter-56.md"], tmp_path)
        # The write succeeds; leakage is a post-write warning.
        assert written == ["chapters/chapter-56.md"]
        assert (tmp_path / "chapters" / "chapter-56.md").exists()

    def test_audit_completeness_check_runs(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        aborted = "所有输入文件已确认。现在执行完整的伏笔审计……"
        response = f"### FILE: audits/chapter-32-foreshadowing.md\n{aborted}\n"
        # Aborted stub writes (it is not a write-failure) but is flagged.
        written = write_parsed_outputs(response, ["audits/chapter-32-foreshadowing.md"], tmp_path)
        assert written == ["audits/chapter-32-foreshadowing.md"]

    def test_clean_output_passes_through(self, tmp_path):
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        clean_prose = "林烽推开门，走进教室。" * 200
        response = f"### FILE: chapters/chapter-1.md\n{clean_prose}\n"
        written = write_parsed_outputs(response, ["chapters/chapter-1.md"], tmp_path)
        assert written == ["chapters/chapter-1.md"]


# ---------------------------------------------------------------------------
# Retry write-confirmation tests (Plan 16 Task 4)
# ---------------------------------------------------------------------------


class TestRetryWriteConfirmation:
    def test_retry_prompt_includes_signature(self):
        from shenbi.exceptions import DispatchWriteFailureError
        from shenbi.pipeline.dispatch_helper import build_retry_feedback

        err = DispatchWriteFailureError("write failed", signature="由于沙箱限制，我无法直接写文件")
        feedback = build_retry_feedback(err)
        assert "CRITICAL" in feedback
        assert "write access" in feedback
        assert "由于沙箱限制，我无法直接写文件" in feedback

    def test_non_dispatch_write_error_returns_generic(self):
        """Non-DispatchWriteFailureError should return a generic retry message."""
        from shenbi.pipeline.dispatch_helper import build_retry_feedback

        err = ValueError("something else broke")
        feedback = build_retry_feedback(err)
        assert "Previous attempt failed" in feedback
        assert "something else broke" in feedback
        assert "CRITICAL" not in feedback

    def test_empty_signature_still_produces_critical(self):
        """Even with an empty signature, the critical confirmation is included."""
        from shenbi.exceptions import DispatchWriteFailureError
        from shenbi.pipeline.dispatch_helper import build_retry_feedback

        err = DispatchWriteFailureError("write failed", signature="")
        feedback = build_retry_feedback(err)
        assert "CRITICAL" in feedback
        assert "write access" in feedback


# --- z11 R1a: chapter-contract header normalization (SDD #20, F1301) ---


def test_ensure_chapter_header_inserts_when_missing() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "第一段正文。\n第二段。"
    out = ensure_chapter_header(body, 7)
    assert out == "# Chapter 7:\n\n第一段正文。\n第二段。"


def test_ensure_chapter_header_idempotent_when_present() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "# Chapter 7: 标题\n\n正文。"
    assert ensure_chapter_header(body, 7) == body


# --- spec #84 §0: chapter_header_style 参数化（two_line_zh 形态） ---


def test_chapter_header_style_default_english_on_missing_config(tmp_path: Path) -> None:
    from shenbi.pipeline.dispatch_helper import chapter_header_style

    assert chapter_header_style(tmp_path) == "english"


def test_chapter_header_style_invalid_utf8_fails_closed(tmp_path: Path) -> None:
    """PR #275 Copilot: invalid-encoding genre-config must fail closed (not crash)."""
    from shenbi.pipeline.dispatch_helper import chapter_header_style

    (tmp_path / "genre-config.json").write_bytes(b'{"chapter_word": \xff\xfe}')
    assert chapter_header_style(tmp_path) == "english"


def test_chapter_header_style_two_line_zh(tmp_path: Path) -> None:
    from shenbi.pipeline.dispatch_helper import chapter_header_style

    (tmp_path / "genre-config.json").write_text(
        '{"chapter_word": {"chapter_header_style": "two_line_zh"}}', encoding="utf-8"
    )
    assert chapter_header_style(tmp_path) == "two_line_zh"


def test_chapter_header_style_invalid_value_falls_back(tmp_path: Path) -> None:
    from shenbi.pipeline.dispatch_helper import chapter_header_style

    (tmp_path / "genre-config.json").write_text(
        '{"chapter_word": {"chapter_header_style": "bogus"}}', encoding="utf-8"
    )
    assert chapter_header_style(tmp_path) == "english"


def test_ensure_chapter_header_zh_meta_first_insert() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    content = (
        "<!--META-BEGIN-->\n## PRE_WRITE_CHECK\n\n- x\n<!--META-END-->\n\n旧残头行\n\n正文首句。"
    )
    out = ensure_chapter_header(content, 37, style="two_line_zh")
    assert "# 第37章\n" in out
    assert out.index("<!--META-END-->") < out.index("# 第37章") < out.index("旧残头行")


def test_ensure_chapter_header_zh_zero_action_header_after_end() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    content = "<!--META-BEGIN-->\n- x\n<!--META-END-->\n\n# 第1章\n\n# 雪夜账房\n\n正文。"
    assert ensure_chapter_header(content, 1, style="two_line_zh") == content


def test_ensure_chapter_header_zh_bare_end_with_tail_paired_block_zero_action() -> None:
    """ch17/18 form: bare END at head (no paired BEGIN) + tail paired POST block.

    Criterion must use the FIRST literal META-END (spec #84 r7): a paired
    META_BLOCK_RE would resolve the region to the tail block and insert a
    duplicate chapter line after it.
    """
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    content = (
        "\n<!--META-END-->\n\n# 第17章\n\n# 章题\n\n正文。\n\n"
        "<!--META-BEGIN-->\n- post\n<!--META-END-->\n"
    )
    assert ensure_chapter_header(content, 17, style="two_line_zh") == content


def test_ensure_chapter_header_zh_no_marker_inserts_at_head() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    content = "\n# 第11章\n\n正文。"  # 章头已在：零动作
    assert ensure_chapter_header(content, 11, style="two_line_zh") == content
    out = ensure_chapter_header("正文无头。", 11, style="two_line_zh")
    assert out == "# 第11章\n\n正文无头。"


def test_ensure_chapter_header_zh_marker_at_eof_without_newline() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    content = "<!--META-BEGIN-->\n- x\n<!--META-END-->"
    out = ensure_chapter_header(content, 3, style="two_line_zh")
    assert out == "<!--META-BEGIN-->\n- x\n<!--META-END-->\n# 第3章\n"


def test_ensure_chapter_header_zh_idempotent() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    once = ensure_chapter_header(
        "<!--META-BEGIN-->\n- x\n<!--META-END-->\n\n正文。", 5, style="two_line_zh"
    )
    assert ensure_chapter_header(once, 5, style="two_line_zh") == once


def test_ensure_chapter_header_english_default_unchanged() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    # F1301 回归：无 style 参数行为与旧版逐字一致
    assert ensure_chapter_header("正文。", 5) == "# Chapter 5:\n\n正文。"
    assert ensure_chapter_header("# Chapter 5:\n正文。", 5) == "# Chapter 5:\n正文。"


# --- spec #84 T0-14: CJK-numeral / English-residue normalization (I-3/M-6) ---


def test_insert_zh_header_normalizes_cjk_numeral_in_place() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "<!--META-END-->\n\n# 第四十一章\n\n# 勾名\n\n正文。"
    out = ensure_chapter_header(body, 41, style="two_line_zh")
    assert "# 第41章" in out
    assert "第四十一章" not in out
    assert "# 勾名" in out  # 章题不动


def test_insert_zh_header_strips_cjk_line_when_arabic_present() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "<!--META-END-->\n\n# 第41章\n\n# 第四十一章\n\n# 勾名\n\n正文。"
    out = ensure_chapter_header(body, 41, style="two_line_zh")
    assert out.count("# 第41章") == 1
    assert "第四十一章" not in out


def test_insert_zh_header_strips_english_header_residue() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "<!--META-END-->\n\n# Chapter 41:\n\n# 第41章\n\n# 勾名\n\n正文。"
    out = ensure_chapter_header(body, 41, style="two_line_zh")
    assert "Chapter 41" not in out
    assert out.count("# 第41章") == 1


def test_insert_zh_header_replaces_english_line_when_no_zh() -> None:
    import re as _re

    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "# Chapter 41: 旧题\n\n# 勾名\n\n正文。"
    out = ensure_chapter_header(body, 41, style="two_line_zh")
    # Full-line assertion: the canonical line must be line-anchored complete —
    # a substring assert would pass even with the old title glued on (C1).
    assert _re.search(r"^# 第41章$", out, _re.MULTILINE)
    assert "Chapter 41" not in out
    assert "旧题" not in out
    assert "# 勾名" in out


def test_insert_zh_header_arabic_present_pure_is_byte_identical() -> None:
    from shenbi.pipeline.dispatch_helper import ensure_chapter_header

    body = "<!--META-END-->\n\n# 第41章\n\n# 勾名\n\n正文。"
    assert ensure_chapter_header(body, 41, style="two_line_zh") == body


@pytest.mark.parametrize(
    "body",
    [
        "<!--META-END-->\n\n# 第四十一章\n\n# 勾名\n\n正文。",
        "<!--META-END-->\n\n# 第41章\n\n# 第四十一章\n\n# 勾名\n\n正文。",
        "# Chapter 41: 旧题\n\n# 勾名\n\n正文。",
        "<!--META-END-->\n\n# Chapter 41:\n\n# 第41章\n\n# 勾名\n\n正文。",
    ],
)
def test_normalize_chapter_header_converges_idempotent(body: str, tmp_path: Path) -> None:
    """Convergence pin: normalizing twice equals once, for every dirty form."""
    from shenbi.pipeline.dispatch_helper import normalize_chapter_header

    (tmp_path / "genre-config.json").write_text(
        '{"chapter_word": {"chapter_header_style": "two_line_zh"}}', encoding="utf-8"
    )
    once = normalize_chapter_header(body, 41, tmp_path)
    assert normalize_chapter_header(once, 41, tmp_path) == once
    assert once.count("# 第41章") == 1
    assert "第四十一章" not in once and "Chapter" not in once


def test_normalize_chapter_header_wrapper_resolves_style(tmp_path: Path) -> None:
    from shenbi.pipeline.dispatch_helper import normalize_chapter_header

    (tmp_path / "genre-config.json").write_text(
        '{"chapter_word": {"chapter_header_style": "two_line_zh"}}', encoding="utf-8"
    )
    body = "# 第四十二章\n\n# 过站\n\n正文。"
    out = normalize_chapter_header(body, 42, tmp_path)
    assert "# 第42章" in out and "第四十二章" not in out


def test_normalize_chapter_header_wrapper_english_default(tmp_path: Path) -> None:
    """No genre-config -> english default keeps F1301 semantics (I-1)."""
    from shenbi.pipeline.dispatch_helper import normalize_chapter_header

    out = normalize_chapter_header("正文。", 5, tmp_path)
    assert out == "# Chapter 5:\n\n正文。"


def test_write_parsed_outputs_normalizes_chapter_header(tmp_path: Path) -> None:
    """Walk the real write_parsed_outputs write path; headerless chapter-3.md gets normalized."""
    from shenbi.pipeline import dispatch_helper as dh

    resp = "### FILE: chapters/chapter-3.md\n正文，无头。\n"
    paths = ["chapters/chapter-3.md"]
    dh.write_parsed_outputs(resp, paths, tmp_path, skill="shenbi-chapter-drafting")
    text = (tmp_path / "chapters" / "chapter-3.md").read_text(encoding="utf-8")
    assert text.startswith("# Chapter 3:")


def test_wildcard_write_rejects_quote_filename(tmp_path):
    """T12-01 (spec #22 R1b): `"` in a wildcard-written filename must be
    rejected with DispatchWriteFailureError before any mkdir/write.
    """
    from shenbi.exceptions import DispatchWriteFailureError
    from shenbi.pipeline.dispatch_helper import write_parsed_outputs

    parsed = {'import/canon/x" auto="1.md': "evil"}
    with pytest.raises(DispatchWriteFailureError):
        write_parsed_outputs(
            response="",
            output_paths=["import/canon/*.md"],
            project_dir=tmp_path,
            parsed=parsed,
        )
    assert not (tmp_path / "import").exists()


def test_wildcard_write_accepts_normal_filename(tmp_path):
    from shenbi.pipeline.dispatch_helper import write_parsed_outputs

    parsed = {"import/canon/alice.md": "ok"}
    written = write_parsed_outputs(
        response="",
        output_paths=["import/canon/*.md"],
        project_dir=tmp_path,
        parsed=parsed,
    )
    assert written == ["import/canon/alice.md"]
    assert (tmp_path / "import/canon/alice.md").read_text(encoding="utf-8") == "ok"


def test_chapter_header_not_injected_into_json_sidecars(tmp_path: Path) -> None:
    """Probe session (chronic, 3+ recurrences): _CHAPTER_NUM_RE matched the
    STEM of chapter-N-decisions.json too, so the markdown contract header
    '# Chapter N:' was prepended to JSON sidecars — every sidecar then
    needed the raw_decode recovery branch and strict parsers failed. The
    header is a chapter-PROSE contract (G2.13); it belongs to .md only.
    """
    from shenbi.pipeline.dispatch_helper import write_parsed_outputs

    sidecar = "chapters/chapter-8-decisions.json"
    payload = '{"$schema": "shenbi-decisions-v1", "skill": "x", "chapter": 8}'
    written = write_parsed_outputs(
        response=f"### FILE: {sidecar}\n{payload}\n",
        output_paths=[sidecar],
        project_dir=tmp_path,
        skill="shenbi-state-settling",
    )
    assert sidecar in written
    text = (tmp_path / sidecar).read_text(encoding="utf-8")
    assert text.lstrip().startswith("{"), "sidecar must stay pure JSON"
    assert "# Chapter" not in text

    # control: the .md main artifact still gets the contract header
    main = "chapters/chapter-8.md"
    write_parsed_outputs(
        response=f"### FILE: {main}\n正文\n",
        output_paths=[main],
        project_dir=tmp_path,
        skill="shenbi-chapter-drafting",
    )
    assert (tmp_path / main).read_text(encoding="utf-8").startswith("# Chapter 8:")


def test_glob_read_expansion_matches_top_level_files(tmp_path: Path) -> None:
    """Probe recurrence (3 sites): 'characters/**/*.md' ran through glob()
    WITHOUT recursive=True, where '**' degrades to '*' — nested major/minor
    files matched but the TOP-LEVEL protagonist.md and relationships.md
    were invisible (foundation-review assessed majors it never saw the
    protagonist; chapter-planning contradicted relationship anchors).
    """
    from shenbi.pipeline.dispatch_helper import _resolve_read_path

    for rel in (
        "characters/protagonist.md",
        "characters/relationships.md",
        "characters/major/severin-kail.md",
        "characters/minor/a-duo.md",
    ):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x", encoding="utf-8")

    resolved = _resolve_read_path(tmp_path, "characters/**/*.md")
    names = {p.name for p in resolved}
    assert {"protagonist.md", "relationships.md", "severin-kail.md", "a-duo.md"} <= names


def test_write_audit_discloses_zero_change_vacuous_pass():
    """Probe defect (write-audit 空真通过): a dispatch whose watched files did
    not change at all still recorded AUDIT_PASS with zero signal — the dead
    settle dispatch was invisible. The audit result must disclose which files
    actually CHANGED, and a zero-change audit must warn.
    """
    import inspect

    from shenbi.audit import write_audit

    src = inspect.getsource(write_audit.audit_writes)
    assert "changed_files" in src, "audit result must carry changed_files"
    assert "write_audit_no_changes" in src, "zero-change audit must warn loudly"


def test_persist_failed_write_dump_carries_forensic_header(tmp_path: Path) -> None:
    """Fixcheck forensics gap: the genre-config failure dump carried ONLY
    '<!-- write-phase failure: no_files_parsed -->' with an empty body —
    no skill, no capture time, no note that the output was empty, leaving
    the failure undiagnosable from the project dir.
    """
    from shenbi.pipeline.dispatch_helper import _persist_failed_write_output

    _persist_failed_write_output(tmp_path, "shenbi-genre-config", "", "no_files_parsed")
    dumps = list((tmp_path / "diagnostics").glob("failed-write-shenbi-genre-config-*.md"))
    assert len(dumps) == 1
    text = dumps[0].read_text(encoding="utf-8")
    assert "skill: shenbi-genre-config" in text
    assert "output_chars: 0" in text
    assert "empty output" in text


class TestGenesisQuarantineValidationSet:
    """probe9 (2026-10-02): genesis quarantined 6x for ``declared literal
    paths not in parsed output`` — the missing-paths validation ran against
    the FULL contract write set (user-mode relics like novel.json /
    truth/bridge_tracker.md that genesis mode legitimately never produces),
    while stage-8 r1 had already narrowed the PROMPT to the GenesisStep's
    declared outputs. The validation set must follow the override; the
    PERSISTENCE set stays full-contract (stage-8 r2).
    """

    def test_override_narrows_quarantine_not_persistence(self, tmp_path: Path) -> None:
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        resp = "### FILE: world/story_bible.md\n\nbible\n"
        write_parsed_outputs(
            resp,
            # persistence set: full contract writes (chapter-mode file present)
            ["world/story_bible.md", "truth/bridge_tracker.md"],
            tmp_path,
            skill="shenbi-foreshadowing-lifecycle",
            # genesis validation set: the step's declared output only
            required_paths=["world/story_bible.md"],
        )
        assert (tmp_path / "world" / "story_bible.md").exists()
        assert not (tmp_path / "_quarantine").exists() or not list(
            (tmp_path / "_quarantine").glob("*")
        )

    def test_missing_required_path_still_quarantines(self, tmp_path: Path) -> None:
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        resp = "### FILE: world/story_bible.md\n\nbible\n"
        write_parsed_outputs(
            resp,
            ["world/story_bible.md", "truth/bridge_tracker.md"],
            tmp_path,
            skill="shenbi-foreshadowing-lifecycle",
            required_paths=["world/story_bible.md", "truth/bridge_tracker.md"],
        )
        quarantine = tmp_path / "_quarantine"
        assert quarantine.exists() and list(quarantine.glob("*"))

    def test_without_override_full_set_still_validated(self, tmp_path: Path) -> None:
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        resp = "### FILE: world/story_bible.md\n\nbible\n"
        write_parsed_outputs(
            resp,
            ["world/story_bible.md", "truth/bridge_tracker.md"],
            tmp_path,
            skill="shenbi-foreshadowing-lifecycle",
        )
        quarantine = tmp_path / "_quarantine"
        assert quarantine.exists() and list(quarantine.glob("*"))


class TestFrameworkOwnedWriteGuard:
    """probe10 (2026-10-02, P0): worldbuilding's USER-mode contract still
    declares create_or_overwrite on novel.json/genre-config.json; its
    pipeline output block clobbered init's seed-parsed novel.json (title/
    total_chapters wiped mid-genesis). LLM parsed outputs must never
    overwrite framework-owned artifacts.
    """

    def test_novel_json_block_is_blocked_not_written(self, tmp_path: Path) -> None:
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        resp = (
            "### FILE: novel.json\n"
            '{"title": "LLM-invented"}\n'
            "### FILE: world/story_bible.md\n\nbible\n"
        )
        write_parsed_outputs(resp, ["novel.json", "world/story_bible.md"], tmp_path)
        assert not (tmp_path / "novel.json").exists()
        assert (tmp_path / "world" / "story_bible.md").exists()

    def test_genre_config_writable_only_by_owner_skill(self, tmp_path: Path) -> None:
        from shenbi.pipeline.dispatch_helper import write_parsed_outputs

        resp = '### FILE: genre-config.json\n{"version": "1.0"}\n'
        write_parsed_outputs(resp, ["genre-config.json"], tmp_path, skill="shenbi-worldbuilding")
        assert not (tmp_path / "genre-config.json").exists()

        write_parsed_outputs(
            resp,
            ["genre-config.json"],
            tmp_path,
            skill="shenbi-genre-config",
        )
        assert (tmp_path / "genre-config.json").exists()


def test_chapter_header_not_injected_into_plans(tmp_path: Path) -> None:
    """probe17 adjudication #005 (#28): the injector's stem-prefix predicate
    matched plans/chapter-N-plan.md, prepending '# Chapter N:' to chapter
    memos on EVERY generation since 2026-08-30 — the skill's ban on that
    line was unenforceable (write-path idempotent normalizer re-added it
    after every compliant model output; probe2/3/4/6/13/14/15/17 artifacts
    all carry the injected signature). The header is a chapter-PROSE
    contract: scope to chapters/chapter-N.md exactly.
    """
    from shenbi.pipeline.dispatch_helper import write_parsed_outputs

    plan = "plans/chapter-1-plan.md"
    write_parsed_outputs(
        response=f"### FILE: {plan}\n# 第1章 章节备忘\n\n## 1. 当前任务\n",
        output_paths=[plan],
        project_dir=tmp_path,
        skill="shenbi-chapter-planning",
    )
    text = (tmp_path / plan).read_text(encoding="utf-8")
    assert text.startswith("# 第1章 章节备忘"), text[:60]
    assert "# Chapter" not in text


def test_chapter_header_still_injected_into_prose(tmp_path: Path) -> None:
    """Control for #28: the prose normalization itself stays (G2.13 contract)."""
    from shenbi.pipeline.dispatch_helper import write_parsed_outputs

    main = "chapters/chapter-2.md"
    write_parsed_outputs(
        response=f"### FILE: {main}\n正文，无头。\n",
        output_paths=[main],
        project_dir=tmp_path,
        skill="shenbi-chapter-drafting",
    )
    assert (tmp_path / main).read_text(encoding="utf-8").startswith("# Chapter 2:")


class TestOptionalReadsAnchors:
    """spec #71 T4: anchors.md absence is the norm (first re-measure at ch12)."""

    def test_optional_reads_includes_anchors(self) -> None:
        from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

        assert "style/anchors.md" in OPTIONAL_READS["shenbi-chapter-drafting"]


class TestOptionalReadsFacts:
    """spec #80 T9 (audit-T9 I-1): facts 三维是 P1 新读面——既有项目
    (seed_empty 只在全新 init 跑) 无 truth/facts/ 时按缺读降级, 不硬败 G1。
    """

    def test_optional_reads_includes_facts_dims(self) -> None:
        from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

        patterns = OPTIONAL_READS["shenbi-chapter-planning"]
        for dim in ("props", "counters", "identity"):
            assert f"truth/facts/{dim}.json" in patterns

    def test_executor_prefilter_drops_absent_facts_reads(self, tmp_path) -> None:
        # executor 的 pre-G1 过滤（SHENBI_G1_SKIP_READS 里带上 OPTIONAL_READS 的样式时）
        # 复现：在途项目无 truth/facts/ ⇒ 三维读被丢弃，G1 不见它们
        from shenbi.dispatcher.executor import derive_input_files
        from shenbi.gates.shared import optional_read_hit
        from shenbi.pipeline.dispatch_helper import OPTIONAL_READS

        (tmp_path / "truth").mkdir()
        (tmp_path / "truth" / "current_state.md").write_text("x", encoding="utf-8")
        inputs = derive_input_files("shenbi-chapter-planning", 25, tmp_path)
        patterns = OPTIONAL_READS["shenbi-chapter-planning"]
        kept = [f for f in inputs if not (optional_read_hit(f, patterns) and not Path(f).exists())]
        assert not [f for f in kept if "truth/facts/" in f]  # 缺席 ⇒ pre-G1 丢弃
        assert kept  # 其余读面照常进入
