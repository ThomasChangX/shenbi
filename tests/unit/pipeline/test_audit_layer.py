"""Tests for the audit sub-orchestrator: genre circle + boundary circle.

Wave 3 Task 4 — spec section 6.2 three-circle audit layer. This module covers
the genre circle (gate-driven activation from genre-config.json) and the
boundary circle (deterministic chapter-number triggers). The core circle
runs as regular chapter_loop steps 9-14 before run_audit_layer is called.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from shenbi.gates.gate_manifest import get_gate_result
from shenbi.pipeline.audit_layer import (
    AUDIT_DIR,
    BOUNDARY_TRIGGERS,
    GENRE_ACTIVATION_MATRIX,
    AuditResult,
    audit_relative_path,
    chapter_output_paths,
    get_active_boundary_audits,
    get_active_genre_audits,
    run_audit_layer,
)
from shenbi.pipeline.dispatch_helper import DispatchResult, run_gate_g4
from shenbi.status import gate_passed

PATCH_DISPATCH = "shenbi.pipeline.audit_layer.dispatch_skill"
PATCH_G4 = "shenbi.pipeline.audit_layer.run_gate_g4"
PATTERN = "shenbi-chapter-pattern"
PATTERN_MILESTONE = 12
#: A chapter-pattern report the real G4 passes.
PATTERN_CLEAN_REPORT = "# 章节模式分析\n\n" + "近十章模式分布健康，无连续超限。" * 4
#: A report whose verdict line says the audit ran without its inputs.
PATTERN_STARVED_REPORT = "**判定**: 待补（正文未提供）\n"


# ---------------------------------------------------------------------------
# Genre-circle activation matrix (spec section 6.2)
# ---------------------------------------------------------------------------
class TestActivationMatrix:
    def test_era_maps_to_review_era(self):
        assert GENRE_ACTIVATION_MATRIX["era"] == "shenbi-review-era"

    def test_all_3_conditional_dims_mapped(self):
        """Spec #59 T6: six dims exited to _CORE_CIRCLE_KEYS (group fixed steps)."""
        assert len(GENRE_ACTIVATION_MATRIX) == 3

    def test_all_values_are_shenbi_review(self):
        for v in GENRE_ACTIVATION_MATRIX.values():
            assert v.startswith("shenbi-review-")

    def test_highpoint_key(self):
        assert GENRE_ACTIVATION_MATRIX["highpoint"] == "shenbi-review-highpoint"


# ---------------------------------------------------------------------------
# Boundary-circle triggers (spec section 6.2)
# ---------------------------------------------------------------------------
class TestBoundaryTriggers:
    def test_long_span_24(self):
        assert BOUNDARY_TRIGGERS["shenbi-review-long-span"](24) is True

    def test_long_span_48(self):
        assert BOUNDARY_TRIGGERS["shenbi-review-long-span"](48) is True

    def test_long_span_23(self):
        assert BOUNDARY_TRIGGERS["shenbi-review-long-span"](23) is False

    def test_chapter_pattern_6(self):
        assert BOUNDARY_TRIGGERS["shenbi-chapter-pattern"](6) is True

    def test_chapter_pattern_12(self):
        assert BOUNDARY_TRIGGERS["shenbi-chapter-pattern"](12) is True

    def test_chapter_pattern_5(self):
        assert BOUNDARY_TRIGGERS["shenbi-chapter-pattern"](5) is False

    def test_arc_payoff_disabled_by_default(self):
        assert BOUNDARY_TRIGGERS["shenbi-review-arc-payoff"](100) is False

    def test_spinoff_disabled_by_default(self):
        assert BOUNDARY_TRIGGERS["shenbi-review-spinoff"](100) is False

    def test_all_4_boundary_skills(self):
        assert len(BOUNDARY_TRIGGERS) == 4


# ---------------------------------------------------------------------------
# Genre-circle activation logic
# ---------------------------------------------------------------------------
class TestGetActiveGenreAudits:
    def test_empty_config_nothing_active(self):
        # Spec #59 T6: texture left the critical set with the matrix exit —
        # its criticality is structurally guaranteed by the group-craft step.
        assert get_active_genre_audits({}) == []

    def test_no_audit_dimensions_key_nothing_active(self):
        assert get_active_genre_audits({"other": 1}) == []

    def test_all_active(self):
        gc = {"audit_dimensions": dict.fromkeys(GENRE_ACTIVATION_MATRIX, True)}
        result = get_active_genre_audits(gc)
        assert len(result) == 3
        assert "shenbi-review-era" in result

    def test_subset_active(self):
        gc = {"audit_dimensions": {"era": True, "sensitivity": True, "dialogue": False}}
        result = get_active_genre_audits(gc)
        # sensitivity/dialogue are core dims (spec #59 T6): filtered here,
        # carried by grouped fixed steps — only matrix-routed era dispatches
        assert result == ["shenbi-review-era"]

    def test_false_values_excluded(self):
        gc = {"audit_dimensions": {"era": False}}
        assert get_active_genre_audits(gc) == []

    def test_non_dict_audit_dimensions(self):
        assert get_active_genre_audits({"audit_dimensions": "not-a-dict"}) == []


# ---------------------------------------------------------------------------
# Boundary-circle activation logic
# ---------------------------------------------------------------------------
class TestGetActiveBoundaryAudits:
    def test_chapter_1_nothing(self):
        assert get_active_boundary_audits(1) == []

    def test_chapter_5_nothing(self):
        assert get_active_boundary_audits(5) == []

    def test_chapter_6_pattern(self):
        result = get_active_boundary_audits(6)
        assert "shenbi-chapter-pattern" in result
        assert "shenbi-review-long-span" not in result

    def test_chapter_23_nothing(self):
        assert get_active_boundary_audits(23) == []

    def test_chapter_24_both(self):
        result = get_active_boundary_audits(24)
        assert "shenbi-review-long-span" in result
        assert "shenbi-chapter-pattern" in result

    def test_chapter_48_both(self):
        result = get_active_boundary_audits(48)
        assert "shenbi-review-long-span" in result
        assert "shenbi-chapter-pattern" in result


# ---------------------------------------------------------------------------
# Audit file path helper
# ---------------------------------------------------------------------------
class TestAuditRelativePath:
    def test_review_skill_strips_prefix(self):
        assert audit_relative_path(5, "shenbi-review-era") == "audits/chapter-5-era.md"

    def test_chapter_pattern_skill(self):
        assert (
            audit_relative_path(6, "shenbi-chapter-pattern")
            == "audits/chapter-6-chapter-pattern.md"
        )

    def test_review_long_span(self):
        assert (
            audit_relative_path(24, "shenbi-review-long-span") == "audits/chapter-24-long-span.md"
        )


# ---------------------------------------------------------------------------
# run_audit_layer end-to-end (dispatch + G4 + severity scan)
# ---------------------------------------------------------------------------
class TestRunAuditLayerNoActive:
    def test_no_active_audits_clean(self, tmp_project: Path):
        # spec #59 T6: texture is a core dim — inert here, nothing activates
        result = run_audit_layer(tmp_project, 1, {"audit_dimensions": {"texture": False}})
        assert result.blocking_found is False
        assert result.critical_found is False
        assert result.audit_reports == []
        assert result.issues == []


class TestRunAuditLayer:
    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_genre_audit_pass(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        result = run_audit_layer(tmp_project, 1, gc)
        assert result.blocking_found is False
        assert len(result.audit_reports) == 1
        assert "chapter-1-era" in result.audit_reports[0]
        assert result.issues == []

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_blocking_in_content_sets_flag(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        audit_dir = tmp_project / AUDIT_DIR
        audit_dir.mkdir()
        (audit_dir / "chapter-1-era.md").write_text(
            "# Era Review\n\n**BLOCKING**: anachronism detected.\n"
        )
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        result = run_audit_layer(tmp_project, 1, gc)
        assert result.blocking_found is True
        assert len(result.issues) == 1
        assert result.issues[0]["severity"] == "BLOCKING"
        assert result.issues[0]["skill"] == "shenbi-review-era"

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_critical_in_content_sets_flag(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        # chapter-pattern's contract writes its report to outline/, not audits/
        (tmp_project / "outline").mkdir()
        (tmp_project / "outline" / "chapter_patterns.md").write_text(
            "# Pattern Review\n\n**CRITICAL**: repetitive chapter type.\n"
        )
        result = run_audit_layer(tmp_project, 6, {})
        assert result.critical_found is True
        assert result.blocking_found is False
        assert len(result.issues) == 1
        assert result.issues[0]["severity"] == "CRITICAL"
        assert result.issues[0]["file"] == "outline/chapter_patterns.md"

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_error_bracket_label_sets_blocking(self, mock_disp, mock_g4, tmp_project: Path):
        """Fixcheck ch1: legacy template '- [ERROR]' findings are the hard
        tier — audit_layer must route them into blocking_found like literal
        BLOCKING (the sensing chain previously matched only the enums
        vocabulary, so drifted [ERROR] audits never triggered revision).
        """
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        audit_dir = tmp_project / AUDIT_DIR
        audit_dir.mkdir()
        (audit_dir / "chapter-2-era.md").write_text(
            "# Era\n\n### 建议修复\n- [ERROR] L155 时代错位：改称谓。\n",
            encoding="utf-8",
        )
        gc = {"audit_dimensions": {"era": True}}
        result = run_audit_layer(tmp_project, 2, gc)
        assert result.blocking_found is True
        assert result.issues[0]["severity"] == "BLOCKING"

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_dispatch_failure_records_blocking(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(False, 1, "", "dispatch error")
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        result = run_audit_layer(tmp_project, 1, gc)
        assert result.blocking_found is True
        assert len(result.issues) == 1
        assert result.issues[0]["source"] == "dispatch"
        mock_g4.assert_not_called()

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_g4_failure_records_blocking(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "FAIL", "error": "structure"}
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        result = run_audit_layer(tmp_project, 1, gc)
        assert result.blocking_found is True
        assert len(result.issues) == 1
        assert result.issues[0]["source"] == "g4"

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_genre_and_boundary_combined(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        result = run_audit_layer(tmp_project, 24, gc)
        assert mock_disp.call_count == 3  # era + long-span + chapter-pattern
        assert len(result.audit_reports) == 3

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_boundary_only_no_genre_config(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        result = run_audit_layer(tmp_project, 12, {"audit_dimensions": {"texture": False}})
        assert mock_disp.call_count == 1  # chapter-pattern only
        assert result.audit_reports == ["outline/chapter_patterns.md"]

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_passes_correct_prompt(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        run_audit_layer(tmp_project, 7, gc)
        prompt = mock_disp.call_args[0][2]
        assert "shenbi-review-era" in prompt
        assert "7" in prompt

    @patch(PATCH_G4)
    @patch(PATCH_DISPATCH)
    def test_missing_audit_file_no_crash(self, mock_disp, mock_g4, tmp_project: Path):
        mock_disp.return_value = DispatchResult(True, 0, "ok", "")
        mock_g4.return_value = {"status": "PASS"}
        gc = {"audit_dimensions": {"era": True, "texture": False}}
        # No audit file created — should not crash, no severity flags.
        result = run_audit_layer(tmp_project, 1, gc)
        assert result.blocking_found is False
        assert result.critical_found is False


class TestAuditLayerReportPaths:
    """The audit layer gates and scans what each skill's contract says it
    writes. chapter-pattern declares outline/chapter_patterns.md and a
    context JSON — the convention audits/chapter-N-chapter-pattern.md is a
    path no skill writes, so gating it failed every milestone chapter and
    left the real report unchecked. The follower (``{N+1}``) form is left
    out: a boundary dispatch covers one chapter.
    """

    @pytest.mark.parametrize(
        ("chapter", "skill", "genre_config", "expected"),
        [
            (
                6,
                "shenbi-chapter-pattern",
                {},
                ["outline/chapter_patterns.md", "context/chapter-pattern-input-6.json"],
            ),
            (24, "shenbi-review-long-span", {}, ["audits/chapter-24-long-span.md"]),
            (
                7,
                "shenbi-review-era",
                {"audit_dimensions": {"era": True}},
                ["audits/chapter-7-era.md"],
            ),
        ],
    )
    def test_g4_runs_on_the_contract_products(
        self, tmp_project: Path, chapter, skill, genre_config, expected
    ):
        with (
            patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")),
            patch(PATCH_G4, return_value={"status": "PASS"}) as g4,
        ):
            run_audit_layer(tmp_project, chapter, genre_config)
        gated = [c for c in g4.call_args_list if c.args[0] == skill]
        assert len(gated) == 1, skill
        assert gated[0].args[1] == expected
        # chapter + phase are what record the verdict in the gate manifest
        assert gated[0].kwargs == {"chapter": chapter, "phase": "chapter_loop"}


class TestBoundaryCircleCompletion:
    """A boundary skill that owes the chapter nothing is not dispatched again.

    Owed products are the contract writes ``chapter_output_paths`` names; they
    are complete when every one is on disk and valid, judged the way the audit
    wave's completion filter judges a task. A complete skill skips the
    dispatch only: its products still go through G4 and the content scan.
    """

    @staticmethod
    def _land_pattern_products(project: Path, report: str = PATTERN_CLEAN_REPORT) -> None:
        (project / "outline").mkdir(exist_ok=True)
        (project / "outline" / "chapter_patterns.md").write_text(report, encoding="utf-8")
        (project / "context").mkdir(exist_ok=True)
        (project / "context" / f"chapter-pattern-input-{PATTERN_MILESTONE}.json").write_text(
            '[{"num": 12, "pattern": "决战"}]', encoding="utf-8"
        )

    def test_complete_products_are_not_dispatched_again(self, tmp_project: Path):
        self._land_pattern_products(tmp_project)
        with patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched:
            result = run_audit_layer(tmp_project, PATTERN_MILESTONE, {})
        dispatched.assert_not_called()
        assert result.audit_reports == ["outline/chapter_patterns.md"]
        assert result.blocking_found is False
        assert result.issues == []

    @pytest.mark.parametrize("gap", ["missing-report", "missing-input", "starved-report"])
    def test_an_owed_product_still_dispatches(self, tmp_project: Path, gap: str):
        """One product missing, or a report on disk whose verdict is starved."""
        self._land_pattern_products(
            tmp_project,
            report=PATTERN_STARVED_REPORT if gap == "starved-report" else PATTERN_CLEAN_REPORT,
        )
        if gap == "missing-report":
            (tmp_project / "outline" / "chapter_patterns.md").unlink()
        elif gap == "missing-input":
            (tmp_project / "context" / f"chapter-pattern-input-{PATTERN_MILESTONE}.json").unlink()
        with (
            patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched,
            patch(PATCH_G4, return_value={"status": "PASS"}),
        ):
            run_audit_layer(tmp_project, PATTERN_MILESTONE, {})
        assert dispatched.call_count == 1

    def test_a_product_that_cannot_be_read_is_still_dispatched(self, tmp_project: Path):
        """An input JSON cut off inside a multi-byte character (a crash during
        the write) is not a valid product: the skill is owed its dispatch.
        """
        self._land_pattern_products(tmp_project)
        (tmp_project / "context" / f"chapter-pattern-input-{PATTERN_MILESTONE}.json").write_bytes(
            b'[{"num": 12, "pattern": "\xe5\x86'
        )
        with (
            patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched,
            patch(PATCH_G4, return_value={"status": "PASS"}),
        ):
            run_audit_layer(tmp_project, PATTERN_MILESTONE, {})
        assert dispatched.call_count == 1

    def test_skipped_entry_gates_the_same_products_and_records_the_verdict(self, tmp_project: Path):
        """Real gate: the entry that dispatches and the entry that skips hand
        G4 the same arguments, and the skipped entry's verdict lands in the
        gate manifest too.
        """

        def _dispatch(skill, project_dir, prompt, **_kw):
            self._land_pattern_products(tmp_project)
            return DispatchResult(True, 0, "ok", "")

        with (
            patch(PATCH_DISPATCH, side_effect=_dispatch) as dispatched,
            patch(PATCH_G4, wraps=run_gate_g4) as g4,
        ):
            run_audit_layer(tmp_project, PATTERN_MILESTONE, {})  # owes: dispatched
            run_audit_layer(tmp_project, PATTERN_MILESTONE, {})  # complete: skipped

        assert dispatched.call_count == 1
        assert g4.call_count == 2
        owed = chapter_output_paths(PATTERN_MILESTONE, PATTERN)
        for call in g4.call_args_list:
            assert call.args == (PATTERN, owed, tmp_project)
            assert call.kwargs == {"chapter": PATTERN_MILESTONE, "phase": "chapter_loop"}
        recorded = get_gate_result(tmp_project, "chapter_loop", PATTERN_MILESTONE, PATTERN, "G4")
        assert recorded is not None, "the skipped entry's G4 verdict never reached the manifest"
        assert gate_passed(recorded), recorded

    def test_skipped_entry_still_senses_a_blocking_report(self, tmp_project: Path):
        self._land_pattern_products(
            tmp_project,
            report=(
                "# 章节模式分析\n\n- [BLOCKING] 第 3、9 章同为决战型，连用超限。\n"
                "建议下一章改用揭示型，打破连用。\n"
            ),
        )
        with (
            patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched,
            patch(PATCH_G4, return_value={"status": "PASS"}),
        ):
            result = run_audit_layer(tmp_project, PATTERN_MILESTONE, {})
        dispatched.assert_not_called()
        assert result.blocking_found is True
        assert result.issues == [
            {
                "skill": PATTERN,
                "chapter": PATTERN_MILESTONE,
                "severity": "BLOCKING",
                "source": "content",
                "file": "outline/chapter_patterns.md",
            }
        ]

    def test_skipped_entry_still_accumulates_the_pattern_input(self, tmp_project: Path):
        """The classification row is keyed by chapter, so a dispatch that
        wrote its products and was interrupted before the accumulation is
        completed by the entry that skips.
        """
        self._land_pattern_products(tmp_project)
        with patch(PATCH_DISPATCH, return_value=DispatchResult(True, 0, "ok", "")) as dispatched:
            run_audit_layer(tmp_project, PATTERN_MILESTONE, {})
        dispatched.assert_not_called()
        rows = (tmp_project / "truth" / "chapter_patterns.md").read_text(encoding="utf-8")
        assert f"| {PATTERN_MILESTONE} | 决战 |" in rows


class TestAuditResultDefaults:
    def test_defaults(self):
        r = AuditResult()
        assert r.blocking_found is False
        assert r.critical_found is False
        assert r.audit_reports == []
        assert r.issues == []


# ---------------------------------------------------------------------------
# CamelCase fixture compatibility (A3 fix)
# ---------------------------------------------------------------------------
class TestGenreActivationCamelCase:
    """Tests that GENRE_ACTIVATION_MATRIX matches real genre-config.json format."""

    def test_real_fixture_routes_only_matrix_dims(self):
        """Real fixture uses audit_dimensions (camelCase) top-level key; its
        dimension keys are all core/exited post spec #59 T6, so nothing
        matrix-dispatches (era/fanfic/highpoint are the only live rows).
        """
        fixture_path = Path("tests/fixtures/genre-config-example.json")
        if not fixture_path.exists():
            pytest.skip("fixture not available")
        gc = json.loads(fixture_path.read_text(encoding="utf-8"))
        assert get_active_genre_audits(gc) == []

    def test_camelcase_audit_dimensions_read(self):
        """AuditDimensions (camelCase) is the real fixture format."""
        gc: dict[str, object] = {"audit_dimensions": {"era": True, "highpoint": True}}
        result = get_active_genre_audits(gc)
        assert "shenbi-review-era" in result
        assert "shenbi-review-highpoint" in result

    def test_exited_dims_camelcase_filtered(self):
        """Spec #59 T6: sensitivity/worldRules/motivation/dialogue are valid
        config vocabulary but filtered here (group fixed steps carry them).
        """
        gc: dict[str, object] = {
            "audit_dimensions": {
                "sensitivity": True,
                "worldRules": True,
                "motivation": True,
                "dialogue": True,
            }
        }
        assert get_active_genre_audits(gc) == []

    def test_core_circle_keys_not_in_genre_circle(self):
        """antiAi, character, pacing, continuity, foreshadowing are core circle — not genre."""
        gc: dict[str, object] = {
            "audit_dimensions": {
                "antiAi": True,
                "character": True,
                "pacing": True,
                "continuity": True,
                "foreshadowing": True,
                # spec #59 T6: texture/worldRules/motivation/dialogue are core
                # keys now — valid vocabulary, filtered from genre dispatch.
                "texture": False,
            }
        }
        result = get_active_genre_audits(gc)
        assert len(result) == 0, f"Core circle keys should not activate genre audits: {result}"

    def test_snake_case_fallback_works(self):
        """Backward compat: audit_dimensions (snake_case) still readable."""
        gc: dict[str, object] = {"audit_dimensions": {"era": True}}
        result = get_active_genre_audits(gc)
        assert "shenbi-review-era" in result

    def test_missing_key_nothing_activates(self):
        """No audit_dimensions key → nothing activates (critical set emptied by
        the texture matrix exit, spec #59 T6).
        """
        assert get_active_genre_audits({}) == []

    def test_non_dict_audit_dims_returns_empty(self):
        """AuditDimensions is not a dict → empty list."""
        assert get_active_genre_audits({"audit_dimensions": "invalid"}) == []


class TestCriticalitySplitActivation:
    def test_snake_case_still_honored(self):
        # Derived from the real fixture's audit_dimensions shape (G0.9).
        active = get_active_genre_audits({"audit_dimensions": {"era": True}})
        assert "shenbi-review-era" in active

    def test_truthy_one_does_not_activate_live_dim(self):
        """Liveness is ``value is True`` (strict): truthy-one on a LIVE matrix
        dim (era) must not dispatch.
        """
        active = get_active_genre_audits({"audit_dimensions": {"era": 1}})
        assert active == []

    def test_truthy_one_exited_dim_does_not_activate(self):
        """Spec #59 T6: exited dims stay filtered even under truthy-True form."""
        active = get_active_genre_audits({"audit_dimensions": {"dialogue": True}})
        assert "shenbi-review-dialogue" not in active


class TestRoutingDeprecationExit:
    """Spec #59 T6 (F905): matrix exits DEPRECATED dims + sensitivity; the six
    dims move to _CORE_CIRCLE_KEYS and are carried by grouped fixed steps.
    """

    def test_matrix_routes_no_deprecated_and_no_fixed_step_dup(self):
        from pathlib import Path

        from shenbi.pipeline.audit_layer import _CORE_CIRCLE_KEYS, GENRE_ACTIVATION_MATRIX
        from shenbi.skill_utils.deprecated import deprecated_skill_names

        dead = deprecated_skill_names(Path(__file__).resolve().parents[3] / "skills")
        assert not [v for v in GENRE_ACTIVATION_MATRIX.values() if v in dead]
        for dim in ("sensitivity", "worldRules", "motivation", "dialogue", "texture", "readerPull"):
            assert dim in _CORE_CIRCLE_KEYS, dim

    def test_genre_audits_filters_core_dims(self):
        gc = {"audit_dimensions": {"worldRules": True, "texture": True, "era": True}}
        active = get_active_genre_audits(gc)
        assert "shenbi-review-era" in active
        # core dims: filtered, carried by group fixed steps (CHAPTER_STEPS 9-14)
        assert "shenbi-review-world-rules" not in active
        assert "shenbi-review-sensitivity" not in active  # F905: fixed step 14 is the sole source


def test_audit_report_paths_derived_from_contract_writes():
    """Fixcheck ch2: grouped audit skills declare their real outputs in the
    contract (shenbi-review-group-character writes character/dialogue/
    motivation/pov), but the wave tracked the convention phantom
    audits/chapter-2-group-character.md — a path no skill ever writes. It
    was recorded into audit_reports unvalidated while the character
    dimension failed with zero coverage on disk.
    """
    from shenbi.pipeline.audit_layer import audit_report_paths

    paths = audit_report_paths(2, "shenbi-review-group-character")
    # spec #72 T9: {N+1} brace writes double each dim with the follower form
    assert paths == [
        "audits/chapter-2-character.md",
        "audits/chapter-3-character.md",
        "audits/chapter-2-dialogue.md",
        "audits/chapter-3-dialogue.md",
        "audits/chapter-2-motivation.md",
        "audits/chapter-3-motivation.md",
        "audits/chapter-2-pov.md",
        "audits/chapter-3-pov.md",
    ], paths


def test_audit_report_paths_falls_back_to_convention():
    from shenbi.pipeline.audit_layer import audit_relative_path, audit_report_paths

    # single-file reviewer: convention path unchanged
    assert audit_report_paths(3, "shenbi-review-anti-ai") == [
        audit_relative_path(3, "shenbi-review-anti-ai")
    ]
