"""One-off simulation artifacts for spec #120 T2 (seed=20261203)."""

# ruff: noqa

from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

import numpy as np
from scipy import stats

SEED = 20261203
DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
SEPS = re.compile(r"……|／|/|；|\+")
GOLDEN = [1, 2, 3, 9, 12, 15, 16, 17, 19, 21, 29, 31, 39, 41, 45, 49]
LABEL = {
    "estimand": "rho",
    "sample": "replaced-12",
    "model": "sim-20261203",
    "parser": "quote-block-v1",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def drift_class(audit: Path, chapter: Path) -> tuple[str, int, int]:
    if not audit.exists():
        return "unverifiable", 0, 0
    text = normalize(chapter.read_text(encoding="utf-8"))
    units = hit = rows = rows_with_q = row_ok = 0
    dim_idx = ev_idx = None
    for line in audit.read_text(encoding="utf-8").splitlines():
        if "|" not in line:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if "维度" in cells:  # header row: bind or reset (anchor subtable lacks 满分)
            if "满分" in cells and "证据" in cells:
                dim_idx, ev_idx = cells.index("维度"), cells.index("证据")
            else:
                dim_idx = ev_idx = None
            continue
        if dim_idx is None or ev_idx is None or len(cells) <= max(dim_idx, ev_idx):
            continue
        if cells[dim_idx] not in DIMS:
            continue
        rows += 1
        ev = cells[ev_idx]
        quotes = re.findall(r"「([^」]+)」", ev)
        if not quotes:
            continue
        rows_with_q += 1
        units += len(quotes)
        ok = 0
        for q in quotes:
            frags = [f for f in SEPS.split(q) if f.strip()] or [q]
            if all(normalize(f) in text for f in frags):
                ok += 1
        hit += ok
        if ok == len(quotes):
            row_ok += 1
    if rows < 4:
        return "parse_fail", hit, units
    if units == 0:
        return "unverifiable", 0, 0
    evidence_ratio = row_ok / rows_with_q if rows_with_q else 0.0
    audit_ratio = hit / units
    if evidence_ratio < 0.5:
        return "drift_material", hit, units
    return ("drift_minor" if audit_ratio < 1 else "clean"), hit, units


def icc_2k(mat: np.ndarray) -> float:
    n, k = mat.shape
    grand = mat.mean()
    sst = float(((mat - grand) ** 2).sum())
    ssr = float(k * ((mat.mean(axis=1) - grand) ** 2).sum())
    ssc = float(n * ((mat.mean(axis=0) - grand) ** 2).sum())
    mse = (sst - ssr - ssc) / ((n - 1) * (k - 1))
    msr, msc = ssr / (n - 1), ssc / (k - 1)
    den = msr + (msc - mse) / n
    return (msr - mse) / den if den else float("nan")


def icc_power(target: float, model: str, sims: int = 800, draws: int = 800) -> float:
    rng = np.random.default_rng(SEED)
    sa2 = target / (2 - target)
    se2 = 1 - sa2
    shift = 0.5 if model == "rater-shift" else 0.0
    fire = 0
    for _ in range(sims):
        a = rng.normal(0, math.sqrt(sa2), 12)
        mat = np.column_stack([a + shift * j + rng.normal(0, math.sqrt(se2), 12) for j in range(2)])
        vals = [icc_2k(mat[rng.integers(0, 12, 12)]) for _ in range(draws)]
        vals = [v for v in vals if not math.isnan(v)]
        if vals and np.quantile(vals, 0.975) < 0.5:
            fire += 1
    return fire / sims


def tier_of(rho: float, lo: float, hi: float) -> str:
    if any(math.isnan(v) for v in (rho, lo, hi)):
        return "VOID"
    if lo > 0.2 and rho >= 0.5:
        return "A"
    if lo > 0:
        return "B"
    if lo <= 0 and hi >= 0:
        return "C"
    return "D"


def simulate(true_rho: float, pos_rho: float, d: float, reps: int = 3000) -> dict[str, object]:
    """Simulate position-trended panel vs resonance; report rho_hat bias and tiers."""
    rng = np.random.default_rng(SEED)
    pos = np.arange(1, 13, dtype=float)
    posz = (pos - pos.mean()) / pos.std()
    lat = true_rho / math.sqrt(1 - pos_rho**2)
    rhos = []
    tiers = {"A": 0, "B": 0, "C": 0, "D": 0}
    edge = 0
    for _ in range(reps):
        u = lat * posz + rng.standard_normal(12)
        panel = pos_rho * posz + math.sqrt(max(1 - pos_rho**2, 0)) * u + d * posz
        reso = pos_rho * posz + math.sqrt(max(1 - pos_rho**2, 0)) * (
            true_rho * posz + rng.standard_normal(12)
        )
        r = stats.spearmanr(panel, reso).statistic
        if math.isnan(r):
            continue
        rhos.append(float(r))
        z = math.atanh(max(min(r, 0.999), -0.999))
        half = 1.96 * 1.06 / math.sqrt(9)
        lo, hi = math.tanh(z - half), math.tanh(z + half)
        tiers[tier_of(r, lo, hi)] += 1
        if lo > 0.2 and r < 0.5:
            edge += 1
    arr = np.array(rhos)
    return {
        "mean_rho": float(arr.mean()),
        "bias": float(arr.mean() - true_rho),
        "q025": float(np.quantile(arr, 0.025)),
        "q975": float(np.quantile(arr, 0.975)),
        "tiers": {k: v / len(arr) for k, v in tiers.items()},
        "edge_cell": edge,
        "label": {**LABEL, "true_rho": true_rho, "position_spearman": pos_rho, "d": d},
    }


def partition_check(step: float = 0.01) -> dict[str, int]:
    grid = np.arange(-1, 1 + step / 2, step)
    counts = {"A": 0, "B": 0, "C": 0, "D": 0, "none": 0}
    for rho in grid:
        for lo in grid:
            for hi in grid:
                if lo > hi:
                    continue
                t = tier_of(float(rho), float(lo), float(hi))
                counts[t if t in counts else "none"] += 1
    return counts


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3]
    golden = {}
    for ch in GOLDEN:
        cls, hit, units = drift_class(
            root / "novel-xinghuo-vol1/audits" / f"chapter-{ch}-resonance.md",
            root / "novel-xinghuo-vol1/chapters" / f"chapter-{ch}.md",
        )
        golden[str(ch)] = {"class": cls, "hit": hit, "units": units}
    (args.out / "golden-drift.json").write_text(
        json.dumps({"label": LABEL, "items": golden}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    icc = {
        m: {str(t): icc_power(t, m) for t in (0.2, 0.3, 0.4, 0.5, 0.7)}
        for m in ("plain", "rater-shift")
    }
    legacy = {
        "label": {
            "sample": "replaced-12",
            "model": "E1-sim",
            "parser": "quote-block-v1",
            "estimand": "rho",
        },
        "icc_power": {"0.2": 18.2, "0.3": 15.8, "0.4": 11.0, "0.5": 6.3, "0.7": 1.2},
        "A_rates": {"true=0.5": 15.3, "true=0.6": 28.0, "true=0.7": 43.7},
        "bias_nominal": [0.038, 0.050],
    }
    (args.out / "out-icc.json").write_text(
        json.dumps({"label": LABEL, "power": icc, "legacy": legacy}, indent=2),
        encoding="utf-8",
    )
    tiers = {}
    for pos_rho in (0.575, 0.565):
        for true_rho in (0.5, 0.6, 0.7):
            tiers[f"pos={pos_rho},true={true_rho}"] = simulate(true_rho, pos_rho, 0.0)
    (args.out / "out-tiers.json").write_text(
        json.dumps({"label": LABEL, "tiers": tiers, "legacy": legacy}, indent=2),
        encoding="utf-8",
    )
    trend = {f"d={d}": simulate(0.5, 0.565, d) for d in (-0.5, -0.25, 0.0, 0.25, 0.5)}
    (args.out / "out-trend.json").write_text(
        json.dumps({"label": LABEL, "trend": trend}, indent=2), encoding="utf-8"
    )
    part = partition_check()
    (args.out / "out-partition.json").write_text(
        json.dumps({"step": 0.01, "label": LABEL, "counts": part}, indent=2),
        encoding="utf-8",
    )
    print("golden:", {k: v["class"] for k, v in golden.items()})
    print("partition:", part)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
