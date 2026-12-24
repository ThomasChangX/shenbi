from shenbi.safe_write import now_iso
#!/usr/bin/env python3
"""Score a test report against its rubric. Output structured JSON."""

import argparse
import json
import math
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypedDict

from pydantic import ValidationError

from shenbi.cli_utils import emit_json
from shenbi.contracts.enums import ScoredBy
from shenbi.contracts.schemas.deps import load_deps as deps_load
from shenbi.paths import REPO_ROOT
from shenbi.contracts.file_list import join_gate_file_list
from shenbi.contracts.thresholds import CONDITIONAL_MIN, MARGINAL_MIN, TEST_PASS
from shenbi.gates.gate_manifest import marker_filename
from shenbi.logging import configure_logging, get_logger
from shenbi.status import ScoreClassification, ScoringStatus

log = get_logger(__name__)


class Dimension(TypedDict):
    """A single rubric dimension with number, name, and weight percentage."""

    num: int
    name: str
    weight: int


def load_rubric(rubric_path: str) -> tuple[list[Dimension], list[str]]:
    """Parse rubric.md to extract dimensions with weights and kill switches."""
    dimensions: list[Dimension] = []
    kill_switches: list[str] = []
    in_table = False
    in_kill_switch = False
    with open(rubric_path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if stripped.startswith("## Kill Switches") or stripped.startswith("## Kill Switch"):
                in_kill_switch = True
                in_table = False
                continue
            # Only exit kill-switch section on a new ## (h2) heading, not ### (h3) sub-sections.
            # h3 sub-sections like "### Bug-Hunt Kill Switches" contain the actual kill switch items.
            if stripped.startswith("## ") and not stripped.startswith("### ") and in_kill_switch:
                in_kill_switch = False
            if in_kill_switch and (
                "total score = 0" in stripped.lower()
                or "phase = 0" in stripped.lower()
                or "pipeline = 0" in stripped.lower()
                or "detection dimension = 0" in stripped.lower()
            ):
                ks_text = stripped.lstrip("- ").rstrip()
                if ks_text not in kill_switches:
                    kill_switches.append(ks_text)
            if stripped.startswith("| #") or stripped.startswith("|---"):
                in_table = True
                continue
            if in_table and stripped.startswith("|"):
                cells = [c.strip() for c in stripped.split("|")[1:-1]]
                if len(cells) >= 3 and cells[0].isdigit():
                    try:
                        weight = int(cells[2].rstrip("%"))
                    except ValueError:
                        continue
                    dimensions.append(
                        {
                            "num": int(cells[0]),
                            "name": cells[1],
                            "weight": weight,
                        }
                    )
            elif in_table and not stripped.startswith("|"):
                in_table = False
    return dimensions, kill_switches


def load_applicability(rubric_path: str) -> dict[str, dict[str, bool]]:
    """Parse rubric.md to extract dimension applicability by test type.

    Two table shapes are recognized inside `## Dimension Applicability`:
    - legacy scope rows: header `| Dimension scope | <type>... |`, each row a
      scope expression like "dim 2" (No/Yes per type column);
    - per-dim rows (spec #9 R4 / F115): header
      `| # | Dimension | <Type> Standard | ... |`, each row one dimension,
      cells "N/A — ..." mark the dimension exempt for that type.
    """
    applicability: dict[str, dict[str, bool]] = {}
    in_applicability = False
    mode = ""
    header_dims: list[str] = []
    with open(rubric_path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if stripped.startswith("## Dimension Applicability"):
                in_applicability = True
                mode = ""
                header_dims = []
                continue
            if in_applicability and stripped.startswith("## "):
                in_applicability = False
            if in_applicability and stripped.startswith("|"):
                cells = [c.strip() for c in stripped.split("|")[1:-1]]
                if len(cells) >= 4 and cells[0] == "Dimension scope":
                    mode = "legacy"
                    header_dims = cells[1:]
                elif len(cells) >= 3 and cells[0] == "#" and cells[1] == "Dimension":
                    # "Bug-hunt Standard" -> "bug-hunt"
                    mode = "per_dim"
                    header_dims = [c.removesuffix("Standard").strip().lower() for c in cells[2:]]
                elif (
                    mode == "per_dim"
                    and len(cells) >= 3
                    and not cells[0].startswith("---")
                    and cells[0].isdigit()
                ):
                    scope = f"dim {cells[0]}"
                    for i, test_type in enumerate(header_dims):
                        applicability.setdefault(test_type, {})
                        if i + 2 >= len(cells):
                            # F137 (spec #39 T6): missing applicability cell
                            # fails closed (not applicable) + WARN disclosure.
                            log.warning(
                                "applicability_cell_missing", scope=scope, test_type=test_type
                            )
                            applicability[test_type][scope] = False
                            continue
                        cell_val = cells[i + 2]
                        applicability[test_type][scope] = (
                            not cell_val.strip().upper().startswith("N/A")
                        )
                elif mode == "legacy" and len(cells) >= 4 and not cells[0].startswith("---"):
                    dim_scope = cells[0]
                    for i, test_type in enumerate(header_dims):
                        if test_type not in applicability:
                            applicability[test_type] = {}
                        if i + 1 >= len(cells):
                            # F137 (spec #39 T6): legacy rows fail closed too.
                            log.warning(
                                "applicability_cell_missing",
                                scope=dim_scope,
                                test_type=test_type,
                            )
                            applicability[test_type][dim_scope] = False
                            continue
                        cell_val = cells[i + 1]
                        applicability[test_type][dim_scope] = (
                            cell_val.strip().lower().startswith("no") is False
                        )
    return applicability


def filter_dimensions_by_test_type(
    dimensions: list[Dimension], rubric_path: str, test_type: str | None
) -> list[Dimension]:
    """Remove dimensions not applicable to the given test type.

    Strategy: Build an exclusion set of dimension numbers from rows
    where the cell value starts with "No", then filter those dimensions
    out. No explicit weight renormalization: compute_score divides by the
    remaining total weight.
    """
    import re

    if not test_type:
        return dimensions
    applicability = load_applicability(rubric_path)
    if not applicability:
        return dimensions
    type_key = test_type
    if type_key not in applicability:
        type_key = test_type.capitalize()
    if type_key not in applicability:
        type_key = test_type.lower()
    if type_key not in applicability:
        return dimensions
    applicable_scopes = applicability[type_key]
    excluded_nums: set[int] = set()
    for scope, applies in applicable_scopes.items():
        if not applies:
            nums = re.findall(r"dim\s+(\d+)", scope, re.IGNORECASE)
            excluded_nums.update(int(n) for n in nums)
            scope_nums = re.findall(r"#?(\d+)", scope)
            excluded_nums.update(int(n) for n in scope_nums if int(n) <= 20)
    if not excluded_nums:
        return dimensions
    filtered = [d for d in dimensions if d["num"] not in excluded_nums]
    return filtered if filtered else dimensions


_INT_KEY_RE = re.compile(r"(?:-?[1-9]\d*|0)")


def normalize_scores(raw: Mapping[Any, Any]) -> tuple[dict[int, float], list[str]]:
    """Normalize raw score dicts from scoring CLI and codex dispatch (single source).

    Returns ``(normalized, dropped)``: ``normalized`` maps dimension numbers to
    float scores, ``dropped`` names entries discarded by the rules below.
    """
    normalized: dict[int, float] = {}
    dropped: list[str] = []
    for k, v in raw.items():
        dim_num: int | None = None
        if isinstance(k, int) and not isinstance(k, bool):
            # Int keys are valid dimension numbers (codex passes int-keyed dicts;
            # regex fullmatch on an int key would raise TypeError).
            dim_num = k
        elif isinstance(k, str) and _INT_KEY_RE.fullmatch(k):
            # Strict canonical key grammar: int() would also accept "01", " 1",
            # and "+1", silently merging non-canonical keys onto a dimension.
            dim_num = int(k)
        if dim_num is None:
            dropped.append(str(k))
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            # Drop non-numeric and bool values here: bool is an int subclass that
            # downstream numeric checks would read as 0/1; the CLI still rejects
            # the missing dimension through validate_scores.
            dropped.append(str(k))
            continue
        normalized[dim_num] = float(v)
    return normalized, dropped


def parse_scores_dict(raw: Mapping[Any, Any]) -> dict[int, float]:
    """Convert JSON score dicts to int-keyed floats, warning on dropped entries (F151)."""
    scores, dropped = normalize_scores(raw)
    if dropped:
        log.warning("non_numeric_score_keys_dropped", keys=sorted(dropped))
    return scores


def validate_scores(scores: dict[int, Any], dimensions: list[Dimension]) -> tuple[bool, list[str]]:
    """Validate scores against rubric dimensions. Returns (is_valid, errors)."""
    errors: list[str] = []
    if not scores:
        errors.append("REJECT: scores is empty — no dimensions scored")
        return False, errors
    expected_nums = {d["num"] for d in dimensions}
    actual_nums = set(scores.keys())
    missing = expected_nums - actual_nums
    extra = actual_nums - expected_nums
    if missing:
        errors.append(f"REJECT: missing dimension scores: {sorted(missing)}")
    if extra:
        errors.append(f"WARNING: unexpected dimension keys (ignored): {sorted(extra)}")
    for num, score in scores.items():
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            # F132 (spec #39 T6): bool is an int subclass — reject explicitly.
            errors.append(f"REJECT: dimension {num} score is not a number: {score}")
        elif not math.isfinite(score):
            # F132 (spec #39 T6): NaN/inf pass both range comparisons —
            # non-finite values are non-RFC-JSON and must not reach output.
            errors.append(f"REJECT: dimension {num} score is not finite: {score}")
        elif score < 0 or score > 100:
            errors.append(f"REJECT: dimension {num} score {score} out of range 0-100")
    is_valid = not any(e.startswith(ScoringStatus.REJECT.value) for e in errors)
    return is_valid, errors


def compute_score(
    dimensions: list[Dimension], scores: dict[int, Any], kill_switch_triggered: bool = False
) -> float:
    """Compute weighted score from dimension scores. Kill switch overrides to 0."""
    if kill_switch_triggered:
        return 0
    total_weight = sum(d["weight"] for d in dimensions)
    if any(d["weight"] <= 0 for d in dimensions):
        # F133 (spec #39 T6): negative/zero weights inflate final_score past
        # the 0-100 domain (the old 120-point path) — fail instead of WARN.
        bad = {d["num"]: d["weight"] for d in dimensions if d["weight"] <= 0}
        log.error("invalid_weight", weights=bad)
        raise ValueError(f"invalid_weight: non-positive dimension weights {bad}")
    if total_weight == 0:
        return 0
    if total_weight != 100:
        log.warning("weight_mismatch", total_weight=total_weight, expected=100)
    weighted_sum: float = sum(float(scores.get(d["num"], 0)) * d["weight"] for d in dimensions)
    return round(weighted_sum / total_weight, 2)


def classify(score: float | int) -> ScoreClassification:
    if score >= TEST_PASS:
        return ScoreClassification.PASS
    if score >= CONDITIONAL_MIN:
        return ScoreClassification.CONDITIONAL
    if score >= MARGINAL_MIN:
        return ScoreClassification.MARGINAL
    return ScoreClassification.FAIL


def check_gate_markers(rubric_path: str, test_type: str | None, round_dir: str | None) -> list[str]:
    """Verify required gate markers exist. Returns list of missing marker descriptions."""
    if not round_dir:
        return []
    rd = Path(round_dir)
    marker_dir = rd / "gate-markers"
    rubric_p = Path(rubric_path)
    missing: list[str] = []

    if "t1-skill" in rubric_p.parts:
        idx = rubric_p.parts.index("t1-skill")
        skill_name = rubric_p.parts[idx + 1] if idx + 1 < len(rubric_p.parts) else None
        if skill_name:
            marker_file = marker_dir / marker_filename("G4", skill_name, test_type or "")
            if not marker_file.exists():
                missing.append(f"G4-{skill_name}-{test_type}")

    elif "t2-phase" in rubric_p.parts:
        deps_path = REPO_ROOT / "tests" / "tiers" / "deps.json"
        if deps_path.exists():
            try:
                deps = deps_load(deps_path)
            except (OSError, ValidationError) as exc:
                # Fail closed: a corrupt deps registry must not silently pass
                # prerequisite marker verification (gates cannot be skipped).
                log.error("t2_deps_json_corrupt", path=str(deps_path), error=str(exc))
                return [f"t2_deps_json_corrupt:{deps_path.name}"]
            idx = rubric_p.parts.index("t2-phase")
            phase_name = rubric_p.parts[idx + 1] if idx + 1 < len(rubric_p.parts) else None
            if phase_name and phase_name in deps.t2_phases:
                for skill in deps.t2_phases[phase_name].prerequisites:
                    marker_file = marker_dir / marker_filename("G4", skill, "generative")
                    if not marker_file.exists():
                        missing.append(f"G4-{skill}-generative")

    elif "t3-pipeline" in rubric_p.parts:
        idx = rubric_p.parts.index("t3-pipeline")
        pipeline_name = rubric_p.parts[idx + 1] if idx + 1 < len(rubric_p.parts) else None
        if pipeline_name:
            marker_file = marker_dir / marker_filename("G6", pipeline_name, test_type or "")
            if not marker_file.exists():
                missing.append(f"G6-{pipeline_name}-{test_type}")

    return missing


def check_scorer_agreement(
    scores_a: dict[int, Any], scores_b: dict[int, Any], threshold: float = 5.0
) -> dict[str, Any]:
    """Compare two scorers' per-dimension scores (spec §5.5 补丁2).

    Returns dict with:
      - agreed: bool (all dimensions within threshold)
      - max_diff: float (largest per-dimension difference)
      - disputed_dimensions: list[int] (dimensions exceeding threshold)
    """
    disputed: list[int] = []
    max_diff: float = 0.0
    all_dims = set(scores_a.keys()) | set(scores_b.keys())
    for dim in all_dims:
        a = float(scores_a.get(dim, 0))
        b = float(scores_b.get(dim, 0))
        diff = abs(a - b)
        max_diff = max(max_diff, diff)
        if diff > threshold:
            disputed.append(dim)
    return {
        "agreed": len(disputed) == 0,
        "max_diff": round(max_diff, 2),
        "disputed_dimensions": sorted(disputed),
    }


def flag_score_collapse(scores: dict[int, Any]) -> dict[str, Any]:
    """Detect score-collapse signals like all-95 (spec §5.5 补丁3).

    Returns dict with:
      - collapse_suspected: bool
      - signals: list[str] (which collapse pattern was detected)
    """
    signals: list[str] = []
    values = [float(v) for v in scores.values() if isinstance(v, (int, float))]
    if not values:
        return {"collapse_suspected": False, "signals": []}

    # spec #31 T4 (F120): collapse requires >=2 dimensions and a non-all-zero
    # result. Single-dimension rubrics and all-zero kill-switch outcomes are
    # legitimate and exempt from BOTH signals.
    if len(values) < 2 or all(v == 0 for v in values):
        return {"collapse_suspected": False, "signals": []}

    if len(set(values)) == 1:
        signals.append("all_identical")

    from collections import Counter

    counts = Counter(values)
    most_common_val, most_common_n = counts.most_common(1)[0]
    if most_common_n / len(values) > 0.6 and len(values) >= 3:
        signals.append(f"majority_at_single_value({most_common_val})")

    return {
        "collapse_suspected": len(signals) > 0,
        "signals": signals,
    }


def _resolve_scored_by(*, subagent: bool = False, interactive: bool = False) -> ScoredBy:
    """Explicit provenance (spec #31 T3 / F113 residual).

    Codex dispatch passes ``--subagent``, the interactive CLI passes
    ``--interactive``, and a default batch-file invocation is provenance ``file``.
    """
    if subagent:
        return "subagent"
    if interactive:
        return "interactive"
    return "file"


_USAGE = """Usage: shenbi-score <command> [options]
  shenbi-score score <rubric.md> <scores.json> [--kill-switch] [--test-type bug-hunt|clean|generative]
  shenbi-score gate-only [GATE] [--files <f1,f2>] [--type <file-type>]
  Legacy positional form: shenbi-score <rubric.md> <scores.json> [...]
  scores.json format: {"1": 100, "2": 95, "3": 80, ...}
  --kill-switch: force final score to 0 (any kill switch triggered)
  --test-type: filter dimensions by applicability (renormalizes weights)
  Or: shenbi-score score <rubric.md> --interactive"""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shenbi-score",
        description="Score a test report against its rubric, or run a single gate check.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="{score,gate-only}")

    score_parser = subparsers.add_parser(
        "score",
        help="score a rubric against dimension scores",
        description="Score a rubric against dimension scores from a JSON file or stdin.",
    )
    score_parser.add_argument("rubric", help="path to rubric.md")
    score_parser.add_argument(
        "scores_file",
        nargs="?",
        help="path to scores JSON (omit with --interactive)",
    )
    score_parser.add_argument(
        "--kill-switch",
        action="store_true",
        help="force final score to 0 (any kill switch triggered)",
    )
    score_parser.add_argument(
        "--test-type",
        default=None,
        help="filter dimensions by applicability (bug-hunt|clean|generative)",
    )
    score_parser.add_argument("--round-dir", default=None, help="round output directory")
    score_parser.add_argument("--tier", default=None, help="tier for pre-scoring gate checks")
    score_parser.add_argument(
        "--subagent",
        action="store_true",
        help="record provenance scored_by=subagent",
    )
    score_parser.add_argument(
        "--interactive",
        action="store_true",
        help="prompt for per-dimension scores on stdin",
    )

    gate_parser = subparsers.add_parser(
        "gate-only",
        help="run a single gate check without scoring",
        description="Run a single gate check and emit its JSON result.",
    )
    gate_parser.add_argument("gate_type", nargs="?", default="G2", help="gate id (default: G2)")
    gate_parser.add_argument("--files", default=None, help="comma-separated file list")
    gate_parser.add_argument("--type", dest="file_type", default="chapter", help="gate file type")
    return parser


def _normalize_argv(argv: list[str]) -> list[str]:
    """Route the legacy positional form (no subcommand) onto ``score``."""
    if len(argv) <= 1:
        return argv
    if argv[1] in {"score", "gate-only", "-h", "--help"}:
        return argv
    return [argv[0], "score", *argv[1:]]


def main() -> int:
    configure_logging()
    argv = sys.argv
    if len(argv) < 2:
        log.info("usage", message=_USAGE)
        sys.exit(1)

    args = _build_parser().parse_args(_normalize_argv(argv)[1:])

    if args.command == "gate-only":
        # gate-only mode: run gate check, skip scoring entirely
        # T1a (spec #38 F107 subprocess face / F125 residual / F204 re-pin):
        # unified guard — timeout → blocked, bad JSON → FAIL with stderr tail.
        from shenbi.process_guard import run_subprocess_json

        files = args.files.split(",") if args.files is not None else []
        gate_output = run_subprocess_json(
            [
                sys.executable,
                "-m",
                "shenbi.gates.cli",
                args.gate_type,
                join_gate_file_list(files),
                args.file_type,
            ]
        )
        emit_json(gate_output)
        # shenbi.gates.cli always returns exit code 0 for known gates,
        # even on FAIL — derive exit code from JSON status field instead.
        sys.exit(0 if gate_output.get("status") not in ("FAIL", "blocked") else 1)

    rubric_path = args.rubric
    dimensions, kill_switches = load_rubric(rubric_path)

    kill_switch_triggered = args.kill_switch
    test_type = args.test_type
    tier = args.tier
    round_dir = args.round_dir

    # Gate integration: run pre-scoring dependency checks
    if tier:
        if tier == "T1" and test_type:
            # G3: prerequisite check — extract skill_name from rubric path
            rubric_p = Path(rubric_path)
            skill_name = rubric_p.parent.name if rubric_p.parent.parent.name == "t1-skill" else None
            if skill_name:
                if round_dir:
                    # T1a (spec #38): unified guard; no silent `except: pass` —
                    # a blocked or FAIL gate must abort scoring, not be swallowed.
                    from shenbi.process_guard import run_subprocess_json

                    gate_out = run_subprocess_json(
                        [
                            sys.executable,
                            "-m",
                            "shenbi.gates.cli",
                            "G3",
                            skill_name,
                            test_type,
                            round_dir,
                        ]
                    )
                    if gate_out.get("status") in ("FAIL", "blocked"):
                        emit_json(gate_out)
                        sys.exit(1)

    # Gate marker enforcement — MUST pass before scoring can proceed
    # F136 (spec #27): provenance flag carries the REAL verification result,
    # not the vacuous bool(round_dir and test_type).
    markers_ok = False
    if test_type:
        dimensions = filter_dimensions_by_test_type(dimensions, rubric_path, test_type)
        if round_dir:
            missing = check_gate_markers(rubric_path, test_type, round_dir)
            markers_ok = not missing
            if missing:
                err = {
                    "status": ScoringStatus.MARKER_MISSING,
                    "missing_markers": missing,
                    "message": f"Required gate markers not found: {', '.join(missing)}. "
                    f"Run gates (G4/G6) with --round-dir before scoring.",
                }
                emit_json(err)
                sys.exit(3)

    scores: dict[int, int | float]
    if args.interactive:
        scores = {}
        log.info("scoring_start", rubric=rubric_path)
        log.info("dimensions_loaded", count=len(dimensions))
        if kill_switches:
            log.info("kill_switches_count", count=len(kill_switches))
            for ks in kill_switches:
                log.info("kill_switch_item", switch=ks)
            try:
                # Prompt on stderr so stdout carries only the JSON payload (F157).
                sys.stderr.write("Kill switch triggered? (y/n): ")
                sys.stderr.flush()
                ks_input = input().strip().lower()
                if ks_input == "y":
                    kill_switch_triggered = True
            except EOFError:
                # Non-interactive stdin (piped/CI): no kill-switch trigger possible.
                pass
        for d in dimensions:
            while True:
                try:
                    # Prompt on stderr so stdout carries only the JSON payload (F157).
                    sys.stderr.write(f"  {d['num']}. {d['name']} [{d['weight']}%] (0-100): ")
                    sys.stderr.flush()
                    raw_val = input()
                    val = int(raw_val)
                    if 0 <= val <= 100:
                        scores[d["num"]] = val
                        break
                    log.info("invalid_score_range", message="Must be 0-100")
                except ValueError:
                    log.info("invalid_score_type", message="Enter a number")
                except EOFError:
                    log.info("interactive_prompt_ended", action="using_zero_for_remaining")
                    break
        # Fill any missing dimensions with 0
        for d in dimensions:
            if d["num"] not in scores:
                scores[d["num"]] = 0
    else:
        scores_file = args.scores_file
        if scores_file is None:
            if kill_switch_triggered:
                # Legacy `shenbi-score <rubric> --kill-switch` carried no scores file.
                scores = {}
            else:
                log.info("usage", message=_USAGE)
                sys.exit(1)
        elif scores_file == "--kill-switch":
            scores = {}
        else:
            with open(scores_file, encoding="utf-8") as f:
                raw = json.load(f)
            scores = parse_scores_dict(raw)

    # Always validate scores against rubric dimensions before computing
    is_valid, validation_errors = validate_scores(scores, dimensions)
    if not is_valid:
        err_result = {
            "status": ScoringStatus.REJECT,
            "reason": "score validation failed",
            "errors": validation_errors,
            "expected_dimensions": [{"num": d["num"], "name": d["name"]} for d in dimensions],
            "received_keys": sorted(scores.keys()) if scores else [],
        }
        emit_json(err_result)
        sys.exit(2)

    if validation_errors:
        for e in validation_errors:
            log.error("validation_error", error=str(e))

    try:
        final = compute_score(dimensions, scores, kill_switch_triggered)
    except ValueError as e:
        # F133 (spec #39 T6): invalid rubric weights exit via the structured
        # error envelope, matching the validate_scores failure path.
        log.error("invalid_rubric_weights", error=str(e))
        emit_json({"error": str(e)})
        sys.exit(2)
    result: dict[str, Any] = {
        "_provenance": {
            "scored_by": _resolve_scored_by(subagent=args.subagent, interactive=args.interactive),
            "timestamp": now_iso(),
            "gate_markers_verified": markers_ok,
            "round_dir": str(round_dir) if round_dir else None,
            "scoring_tool": "scoring.py",
        },
        "dimensions": [
            {
                "num": d["num"],
                "name": d["name"],
                "weight": d["weight"],
                "score": scores.get(d["num"], 0),
            }
            for d in dimensions
        ],
        "kill_switch_triggered": kill_switch_triggered,
        "kill_switches": kill_switches,
        "final_score": final,
        "classification": classify(final),
    }

    emit_json(result)
    # F976 (spec #38): console scripts do sys.exit(main()) — returning the
    # result dict here made every successful run exit 1.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
