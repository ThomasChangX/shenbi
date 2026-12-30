"""compute_drift.py — smoothing + chapter/volume drift triggers (spec §8.3).

Deterministic helpers powering the per-chapter positive-quality scorer's
cross-chapter and cross-volume drift detection. Supports the drift-guidance
gate: a non-zero finding set blocks tier advancement until the decline is
addressed. All computation is deterministic.

Usage (CLI):
  python -m shenbi.skill_utils.drift_detection \
      --resonance truth/resonance_trend.md \
      --arc-payoff truth/arc_payoff_trend.md
  python -m shenbi.skill_utils.drift_detection ... --write-audit-drift
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
from typing import Any
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

# --- trend-file column schemas (contract: SKILL.md writers <-> drift CLI) ---

RESONANCE_DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报", "overall"]
ARC_PAYOFF_DIMS = [
    "弧情感交付",
    "伏笔兑现质量",
    "线索收束",
    "期待债务结算",
    "角色弧推进",
    "overall",
]

# accepted header names for the human-override flag column
OVERRIDE_HEADERS: tuple[str, ...] = ("human_overridden", "human_override", "overridden")
_OVERRIDE_HEADERS = OVERRIDE_HEADERS


class DriftKind(StrEnum):
    MONOTONIC_DECLINE = "monotonic_decline"
    BELOW_MEAN_2SIGMA = "below_mean_2sigma"
    VOLUME_DECLINE = "volume_decline"


#: Only the trailing DRIFT_WINDOW chapters are inspected for chapter drift so
#: a resolved old decline stops blocking forever.
DRIFT_WINDOW = 20

#: Minimum overall drop between consecutive volumes that constitutes a
#: volume_decline (points on the 0-100 overall scale).
VOLUME_DECLINE_MIN_DELTA = 3.0


@dataclass(frozen=True)
class DriftFinding:
    kind: DriftKind
    dim: str
    detail: str


def smooth(scores: list[float]) -> list[float]:
    """3-point moving average; 2-point at boundaries."""
    n = len(scores)
    if n == 0:
        return []
    if n == 1:
        return [scores[0]]
    out = [(scores[0] + scores[1]) / 2]
    for i in range(1, n - 1):
        out.append((scores[i - 1] + scores[i] + scores[i + 1]) / 3)
    out.append((scores[n - 2] + scores[n - 1]) / 2)
    return out


def detect_chapter_drift(
    raw: list[float],
    dim: str,
    min_samples_sigma: int = 6,
    exclude_indices: set[int] | None = None,
) -> list[DriftFinding]:
    """Spec §8.3 drift triggers for a single chapter-level dimension.

    exclude_indices = chapters flagged human_overridden (excluded from trigger
    stats so overrides do not poison detection). The trailing DRIFT_WINDOW
    chapters are split into contiguous non-excluded segments and each segment
    is smoothed independently (an excluded chapter never pollutes its
    neighbours). Two triggers:
      (a) monotonic decline >= 3 consecutive non-excluded chapters with a
          cumulative smoothed drop >= 3 points.
      (b) smoothed score below mean - 2σ for >= 2 consecutive non-excluded
          chapters (requires >= max(min_samples_sigma, 2) non-excluded
          samples; uses the sample standard deviation statistics.stdev).
    Chapter numbers in finding details stay original 1-based numbers.
    """
    excl = exclude_indices or set()
    window_start = max(0, len(raw) - DRIFT_WINDOW)
    segments: list[list[tuple[int, float]]] = []
    current_indices: list[int] = []
    for i in range(window_start, len(raw)):
        if i in excl:
            if current_indices:
                segments.append(
                    [
                        (orig_i, value)
                        for orig_i, value in zip(
                            current_indices, smooth([raw[j] for j in current_indices]), strict=True
                        )
                    ]
                )
                current_indices = []
            continue
        current_indices.append(i)
    if current_indices:
        segments.append(
            [
                (orig_i, value)
                for orig_i, value in zip(
                    current_indices, smooth([raw[j] for j in current_indices]), strict=True
                )
            ]
        )

    findings: list[DriftFinding] = []

    # (a) monotonic decline >= 3 consecutive non-excluded, cumulative >= 3
    for seg in segments:
        run = 0
        start_pos = 0
        prev: float | None = None
        for pos, (orig_i, v) in enumerate(seg):
            if prev is not None and v < prev:
                run += 1
            else:
                run, start_pos = 1, pos
            prev = v
            if run >= 3 and (seg[start_pos][1] - v) >= 3:
                start_i = seg[start_pos][0]
                findings.append(
                    DriftFinding(
                        DriftKind.MONOTONIC_DECLINE,
                        dim,
                        f"{dim} declined {seg[start_pos][1]:.1f}->{v:.1f} "
                        f"over chapters {start_i + 1}-{orig_i + 1}",
                    )
                )
                break
        if any(f.kind is DriftKind.MONOTONIC_DECLINE for f in findings):
            break

    # (b) below mean - 2σ over non-excluded, >= 2 consecutive non-excluded
    kept = [v for seg in segments for _, v in seg]
    if len(kept) >= max(min_samples_sigma, 2):
        mean = statistics.mean(kept)
        sd = statistics.stdev(kept)
        if sd > 0:
            threshold = mean - 2 * sd
            for seg in segments:
                below_run = 0
                run_start = 0
                for pos, (orig_i, v) in enumerate(seg):
                    if v < threshold:
                        below_run += 1
                        if below_run == 1:
                            run_start = pos
                        if below_run >= 2:
                            start_i = seg[run_start][0]
                            findings.append(
                                DriftFinding(
                                    DriftKind.BELOW_MEAN_2SIGMA,
                                    dim,
                                    f"{dim} < mean-2σ ({threshold:.1f}) "
                                    f"over chapters {start_i + 1}-{orig_i + 1}",
                                )
                            )
                            break
                    else:
                        below_run = 0
                if any(f.kind is DriftKind.BELOW_MEAN_2SIGMA for f in findings):
                    break
    return findings


def detect_volume_drift(volume_scores: list[float]) -> list[DriftFinding]:
    """Spec §8.3: consecutive 2-volume decline in overall >= named delta."""
    if len(volume_scores) >= 2:
        delta = volume_scores[-2] - volume_scores[-1]
        if delta >= VOLUME_DECLINE_MIN_DELTA:
            return [
                DriftFinding(
                    DriftKind.VOLUME_DECLINE,
                    "overall",
                    f"volume overall declined {volume_scores[-2]}->{volume_scores[-1]} "
                    f"(delta {delta:.1f})",
                )
            ]
    return []


def check_linguistic_drift_trigger(linguistic_result: Any) -> bool:
    """4th trigger: linguistic alarm metrics exceed thresholds.

    Independent of resonance scores (which are contaminated by the degraded
    LLM context). Fires on HARD/ESCALATE linguistic drift only.
    """
    if linguistic_result is None:
        return False
    # R3 (F612): severity alone drives intervention — ESCALATE/HARD can occur
    # with is_drift=False (polluted baseline, absolute threshold breach).
    return linguistic_result.severity in ("HARD", "ESCALATE")


def parse_trend(path: str | Path, dims: list[str]) -> dict[str, list[tuple[float, bool]]]:
    """Parse a markdown trend table into per-dimension ``(score, excluded)`` lists.

    Maps header -> column index, then walks data rows. For each requested dim,
    collects ``(score, human_overridden)``. Rows whose dim cell is non-numeric
    (e.g. ``pending`` from a failed dispatch) are skipped for that dim — not
    coerced, not counted toward sample N. The ``human_overridden`` flag (truthy
    ``true``) marks excluded entries per spec §8.3.
    """
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    # locate the header row: first table line containing a requested dim
    header_idx = -1
    header_cells: list[str] = []
    for idx, line in enumerate(lines):
        if "|" not in line:
            continue
        cells = _split_row(line)
        if any(d in cells for d in dims):
            header_idx = idx
            header_cells = cells
            break
    if header_idx < 0:
        return {d: [] for d in dims}

    col = {name: i for i, name in enumerate(header_cells)}
    override_col = next((col[h] for h in _OVERRIDE_HEADERS if h in col), None)

    result: dict[str, list[tuple[float, bool]]] = {d: [] for d in dims}
    for line in lines[header_idx + 1 :]:
        if "|" not in line:
            continue
        cells = _split_row(line)
        if not cells:
            continue
        # skip markdown separator rows like | --- | :---: |
        if all(c.replace("-", "").replace(":", "").strip() == "" for c in cells):
            continue
        excluded = False
        if override_col is not None and override_col < len(cells):
            excluded = cells[override_col].strip().lower() == "true"
        for d in dims:
            ci = col.get(d)
            if ci is None or ci >= len(cells):
                continue
            score = _try_float(cells[ci].strip())
            if score is None:
                continue  # non-numeric (e.g. pending) — skip for this dim
            result[d].append((score, excluded))
    return result


def _split_row(line: str) -> list[str]:
    """Split a markdown table row into stripped cell values."""
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _try_float(text: str) -> float | None:
    """Return ``float(text)``, or None if not a finite numeric value."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    # F646 (spec #32): "nan"/"inf"/"-inf" parse but are not finite scores.
    return value if math.isfinite(value) else None


def _append_audit(findings: list[DriftFinding], audit_path: Path) -> None:
    """Append drift findings to the audit-trail markdown file."""
    lines = ["\n## drift findings\n\n"]
    for f in findings:
        lines.append(f"- [{f.kind.value}] {f.dim}: {f.detail}\n")
    lines.append("\n")
    from shenbi.pipeline.truth_io import truth_file_flock
    from shenbi.safe_write import locked_transact

    # spec #37 T709: this runs as a CLI subprocess; taking the same per-path
    # lockfile as in-process truth RMW sections closes the cross-process
    # bypass (directory flock alone would not exclude them).
    with truth_file_flock(audit_path):
        locked_transact(audit_path, lambda raw: (raw or "") + "".join(lines))


def _derive_project_dir(args: argparse.Namespace) -> Path:
    """Project root for truth/ writes: explicit --project-dir wins; else the
    parent of the truth/ dir containing the --resonance input (spec #48 C34).
    """
    if args.project_dir:
        return Path(args.project_dir)
    p = Path(args.resonance)
    for anc in (p, *p.parents):
        if anc.name == "truth":
            return anc.parent
        if (anc / "truth").is_dir():
            return anc
    return Path.cwd()


def main(argv: list[str] | None = None) -> None:
    """CLI: read trend files, print DriftFindings, optionally audit + gate."""
    parser = argparse.ArgumentParser(
        prog="compute_drift",
        description="Detect cross-chapter and cross-volume resonance drift (spec §8.3).",
    )
    parser.add_argument(
        "--resonance",
        default="truth/resonance_trend.md",
        help="Path to resonance_trend.md (chapter-level scores).",
    )
    parser.add_argument(
        "--arc-payoff",
        default="truth/arc_payoff_trend.md",
        help="Path to arc_payoff_trend.md (volume-level scores).",
    )
    parser.add_argument(
        "--write-audit-drift",
        action="store_true",
        help="Append findings to truth/audit_drift.md.",
    )
    parser.add_argument(
        "--project-dir",
        default=None,
        help="Project root anchoring truth/ writes (spec #48 C34/F628). "
        "Defaults to the parent of the truth/ dir containing --resonance.",
    )
    args = parser.parse_args(argv)

    findings: list[DriftFinding] = []

    # spec #48 C34 (F628 follow-up): trend READ defaults anchor at the
    # project root too — CWD-relative defaults silently no-op'd the whole
    # drift check when CWD != project_dir.
    anchor_root = _derive_project_dir(args)
    resonance_arg = (
        args.resonance if Path(args.resonance).is_absolute() else str(anchor_root / args.resonance)
    )
    arc_arg = (
        args.arc_payoff
        if Path(args.arc_payoff).is_absolute()
        else str(anchor_root / args.arc_payoff)
    )

    resonance_path = Path(resonance_arg)
    if resonance_path.exists():
        parsed = parse_trend(resonance_path, RESONANCE_DIMS)
        for dim in RESONANCE_DIMS:
            series = parsed.get(dim, [])
            if len(series) < 2:
                continue
            raw = [score for score, _ in series]
            excl = {i for i, (_, e) in enumerate(series) if e}
            findings.extend(detect_chapter_drift(raw, dim=dim, exclude_indices=excl))

    arc_path = Path(arc_arg)
    if arc_path.exists():
        parsed = parse_trend(arc_path, ARC_PAYOFF_DIMS)
        overall_series = parsed.get("overall", [])
        if len(overall_series) >= 2:
            # Volume drift is evaluated over non-excluded chapters only —
            # the former comprehension discarded the human_overridden flag
            # and fed excluded chapters into the detector (F657).
            volume_scores = [score for score, overridden in overall_series if not overridden]
            findings.extend(detect_volume_drift(volume_scores))

    for f in findings:
        sys.stdout.write(f"- [{f.kind.value}] {f.dim}: {f.detail}\n")

    if args.write_audit_drift and findings:
        # spec #48 C34 (F628): anchor at project_dir/truth regardless of CWD —
        # consistent with downstream readers (pipeline/triggers.py
        # AUDIT_DRIFT_PATH, chapter_loop route-C).
        project_dir = _derive_project_dir(args)
        _append_audit(findings, project_dir / "truth" / "audit_drift.md")

    sys.exit(1 if findings else 0)


if __name__ == "__main__":
    main()
