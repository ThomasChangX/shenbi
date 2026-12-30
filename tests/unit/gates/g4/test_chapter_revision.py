"""Tests for G4 chapter_revision checker.

Revision decisions conform to RevisionDecisionsDoc: selections + adjustments arrays
(NOT a changes array). The checker validates adjustment content semantics
within that schema and returns a JSON result string for make_composite_checker.
"""

import json
import tempfile
from pathlib import Path
from typing import Any

from shenbi.gates.g4.chapter_revision import g4_chapter_revision


def _write_json(tmpdir: Path, filename: str, data: dict[str, Any]) -> Path:
    path = tmpdir / filename
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return path


def _parse_result(result: str) -> dict[str, Any]:
    """The checker returns a JSON result string — parse it for assertions."""
    return json.loads(result)


def test_valid_spot_fix_revision_passes():
    """Spot-fix with non-empty adjustments (each rationale >= 20 chars) passes."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = _write_json(
            d,
            "chapter-5-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 5,
                "selections": [],
                "adjustments": [
                    {
                        "issue_id": "resonance.sentiment",
                        "severity": "high",
                        "handling": "explicit_callout",
                        "rationale": "Replace parameterized prose with human sensory scene.",
                    },
                    {
                        "issue_id": "resonance.immersion",
                        "severity": "medium",
                        "handling": "explicit_callout",
                        "rationale": "Remove system-term enumeration, add dialogue setup.",
                    },
                ],
                "produced_at": "2026-07-19T00:00:00+00:00",
            },
        )

        result = g4_chapter_revision([str(path)])
        parsed = _parse_result(result)
        assert parsed["status"] == "PASS"
        assert parsed["must_fix"] == []


def test_valid_no_op_revision_passes():
    """No-op with empty adjustments but a documented skip in selections passes."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = _write_json(
            d,
            "chapter-5-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 5,
                "selections": [
                    {
                        "target": "no_revision_needed",
                        "selected": [],
                        "basis": "arc_relevance",
                        "severity": "low",
                        "omitted": [],
                    }
                ],
                "adjustments": [],
                "produced_at": "2026-07-19T00:00:00+00:00",
            },
        )

        result = g4_chapter_revision([str(path)])
        parsed = _parse_result(result)
        assert parsed["status"] == "PASS"


def test_empty_adjustments_without_skip_documentation_fails():
    """Empty adjustments with no skip selection in selections is HARD FAIL."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = _write_json(
            d,
            "chapter-5-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 5,
                "selections": [],
                "adjustments": [],
                "produced_at": "2026-07-19T00:00:00+00:00",
            },
        )

        result = g4_chapter_revision([str(path)])
        parsed = _parse_result(result)
        assert parsed["status"] == "FAIL"
        assert any("empty_adjustments" in m for m in parsed["must_fix"])


def test_adjustment_with_thin_rationale_fails():
    """An adjustment whose rationale is < 20 chars is a HARD FAIL."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = _write_json(
            d,
            "chapter-5-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 5,
                "selections": [],
                "adjustments": [
                    {
                        "issue_id": "x",
                        "severity": "high",
                        "handling": "compensate_via_pacing",
                        "rationale": "too short",
                    },
                ],
                "produced_at": "2026-07-19T00:00:00+00:00",
            },
        )

        result = g4_chapter_revision([str(path)])
        parsed = _parse_result(result)
        assert parsed["status"] == "FAIL"
        assert any("thin_rationale" in m for m in parsed["must_fix"])


def test_adjustment_missing_rationale_field_fails():
    """Adjustment with NO rationale field at all is a HARD FAIL (P2.5 spec #30 §rationale).

    probe26 #011 / probe27 #005: LLM skipped rationale for low-severity
    adjustments twice. Hard contract = every adjustments[] entry must have a
    rationale string ≥20 chars regardless of severity.
    """
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = _write_json(
            d,
            "chapter-5-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 5,
                "selections": [],
                "adjustments": [
                    {
                        "issue_id": "defer_x",
                        "severity": "low",
                        "handling": "defer_to_later_chapter",
                        # rationale field entirely absent
                    },
                ],
                "produced_at": "2026-07-19T00:00:00+00:00",
            },
        )

        result = g4_chapter_revision([str(path)])
        parsed = _parse_result(result)
        assert parsed["status"] == "FAIL"
        assert any("thin_rationale" in m for m in parsed["must_fix"])


def test_skill_md_declares_all_adjustments_need_rationale():
    """The chapter-revision SKILL.md must explicitly state the hard constraint
    that every adjustments[] entry requires rationale (≥20 chars, ≤100 chars).

    probe27 systematic-debugging: the SKILL.md wording "routine+low 禁附"
    is ambiguous and was read by the LLM as "no rationale for low" — twice
    reproduced a P1. The contract must be unambiguous.
    """
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-chapter-revision" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")

    # Must contain an explicit declaration: every adjustment requires rationale
    assert "adjustments" in content.lower()
    # Phrase patterns that unambiguously assert the hard constraint:
    expected_patterns = [
        "all adjustments",
        "every adjustment",
        "adjustments[",
    ]
    found = [p for p in expected_patterns if p.lower() in content.lower()]
    assert found, (
        "SKILL.md must explicitly state that all adjustments require a rationale. "
        "Found none of the unambiguous patterns: "
        f"{expected_patterns}"
    )

    # Must state the rationale length bounds (>=20, <=100 chars)
    import re as _re

    has_min = bool(_re.search(r"≥\s*20|>=?\s*20|minimum\s*20|至少\s*20", content))
    has_max = bool(_re.search(r"≤\s*100|<=?\s*100|maximum\s*100|至多\s*100", content))
    assert has_min, "SKILL.md must state rationale minimum length (≥20 chars)"
    assert has_max, "SKILL.md must state rationale maximum length (≤100 chars)"


def test_invalid_json_fails():
    """JSON syntax error in revision output is reported (g4_decisions also catches it)."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = d / "chapter-5-revision-decisions.json"
        path.write_text("{invalid json")

        result = g4_chapter_revision([str(path)])
        parsed = _parse_result(result)
        assert parsed["status"] == "FAIL"
        assert any("invalid_json" in m for m in parsed["must_fix"])


def test_result_is_json_string_compatible_with_composite_checker():
    """Return value is a JSON string parseable into {status, checks, must_fix}."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        path = _write_json(
            d,
            "chapter-5-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 5,
                "selections": [],
                "adjustments": [],
                "produced_at": "2026-07-19T00:00:00+00:00",
            },
        )
        result = g4_chapter_revision([str(path)])
        # make_composite_checker (decisions_validator.py:87) does json.loads(existing_result)
        parsed = json.loads(result)
        assert set(parsed.keys()) >= {"status", "checks", "must_fix"}
        assert parsed["status"] in ("PASS", "FAIL")


class TestValueDomains:
    """spec #34 T903/T910: severity/mode/status value-domain checks."""

    def _run(self, payload: dict[str, object]) -> dict[str, Any]:
        import json as _json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "chapter-1-revision-decisions.json"
            fp.write_text(_json.dumps(payload), encoding="utf-8")
            from shenbi.gates.g4.chapter_revision import g4_chapter_revision

            return _json.loads(g4_chapter_revision([str(fp)]))

    def test_canonical_values_pass(self) -> None:
        r: dict[str, Any] = self._run(
            {"severity": "high", "mode": "spot-fix", "status": "preserved"}
        )
        assert not [m for m in r["must_fix"] if "out_of_vocab" in m or "legacy" in m]

    def test_severity_out_of_vocab_fails(self) -> None:
        r: dict[str, Any] = self._run({"severity": "catastrophic"})  # vocab-ok: negative test
        assert any("severity_out_of_vocab" in m for m in r["must_fix"])

    def test_severity_legacy_reported(self) -> None:
        r: dict[str, Any] = self._run({"severity": "critical"})
        assert any("severity_legacy_value" in m for m in r["must_fix"])

    def test_mode_alias_reported_and_unknown_fails(self) -> None:
        r: dict[str, Any] = self._run({"mode": "no_op"})
        assert any("mode_legacy_value" in m for m in r["must_fix"])
        r2: dict[str, Any] = self._run({"mode": "rewrite-everything"})  # vocab-ok: negative test
        assert any("mode_out_of_vocab" in m for m in r2["must_fix"])

    def test_entry_level_severity_checked(self) -> None:
        # production severity lives in selections/adjustments entries
        r: dict[str, Any] = self._run({"selections": [{"target": "t", "severity": "catastrophic"}]})
        assert any("severity_out_of_vocab" in m and "selections[0]" in m for m in r["must_fix"])
        r2: dict[str, Any] = self._run({"adjustments": [{"issue_id": "i", "severity": "critical"}]})
        assert any("severity_legacy_value" in m and "adjustments[0]" in m for m in r2["must_fix"])

    def test_status_out_of_vocab_fails(self) -> None:
        r: dict[str, Any] = self._run({"status": "half-done"})  # vocab-ok: negative test
        assert any("status_out_of_vocab" in m for m in r["must_fix"])


def test_g2_validates_revision_decisions_v1_strictly() -> None:
    """G2 accepts canonical shenbi-revision-decisions-v1 and rejects drift/extra keys."""
    from shenbi.gates.g2 import gate_G2

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        valid = _write_json(
            d,
            "chapter-7-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 7,
                "produced_at": "2026-12-24T00:00:00+00:00",
                "severity": "high",
                "mode": "spot-fix",
                "status": "preserved",
                "selections": [],
                "adjustments": [
                    {
                        "issue_id": "rev_7_1",
                        "severity": "high",
                        "handling": "explicit_callout",
                        "rationale": "Replace abstract phrasing with concrete sensory detail.",
                    }
                ],
                "preservation_check": {"passed": True, "notes": []},
                "acceptance": {"blocking_after": 0},
            },
        )
        res_ok = json.loads(gate_G2([str(valid)], "decisions", round_dir=str(d)))
        assert res_ok["status"] == "PASS", res_ok

        bad = _write_json(
            d,
            "chapter-8-revision-decisions.json",
            {
                "$schema": "shenbi-revision-decisions-v1",
                "skill": "shenbi-chapter-revision",
                "chapter": 8,
                "produced_at": "2026-12-24T00:00:00+00:00",
                "mode": "rewrite",  # invalid — not in RevisionMode
                "unknown_extra_key": True,
            },
        )
        res_bad = json.loads(gate_G2([str(bad)], "decisions", round_dir=str(d)))
        assert res_bad["status"] == "FAIL", res_bad
