"""One-off simulation artifacts for spec #120 T2 (seed=20261203)."""

# ruff: noqa

from __future__ import annotations

import argparse
import json
import math
import re
import tempfile
import unicodedata
from pathlib import Path

import numpy as np
from scipy import stats

SEED = 20261203
DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
SEPS = re.compile(r"……|／|/|；|＋|\+")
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
        # extract 「」 from RAW evidence before normalization (『』 must not re-parse)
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


def simulate(
    rho_obs: float,
    d_common: float = 0.0,
    d_diff: float = 0.0,
    reps: int = 300,
    draws: int = 100,
) -> dict[str, object]:
    """Bivariate panel/resonance with session trends; bootstrap CI; tier rates."""
    rng = np.random.default_rng(SEED)
    pos = np.arange(1, 13, dtype=float)
    posz = (pos - pos.mean()) / pos.std()
    rhos = []
    tiers = {"A": 0, "B": 0, "C": 0, "D": 0}
    edge = 0
    for _ in range(reps):
        z1 = rng.standard_normal(12)
        z2 = rho_obs * z1 + math.sqrt(max(1 - rho_obs**2, 0)) * rng.standard_normal(12)
        panel = z1 + (d_common + d_diff / 2) * posz
        reso = z2 + (d_common - d_diff / 2) * posz
        r = stats.spearmanr(panel, reso).statistic
        if math.isnan(r):
            continue
        rhos.append(float(r))
        vals = []
        for _ in range(draws):
            idx = rng.integers(0, 12, 12)
            rr = stats.spearmanr(panel[idx], reso[idx]).statistic
            if not math.isnan(rr):
                vals.append(float(rr))
        if not vals:
            continue
        lo = float(np.quantile(vals, 0.025))
        hi = float(np.quantile(vals, 0.975))
        tiers[tier_of(r, lo, hi)] += 1
        if lo > 0.2 and r < 0.5:
            edge += 1
    arr = np.array(rhos)
    return {
        "rho_obs": rho_obs,
        "d_common": d_common,
        "d_diff": d_diff,
        "mean_rho": float(arr.mean()),
        "bias": float(arr.mean() - rho_obs),
        "q025": float(np.quantile(arr, 0.025)),
        "q975": float(np.quantile(arr, 0.975)),
        "tiers": {k: v / len(arr) for k, v in tiers.items()},
        "edge_cell": edge,
        "label": {
            "estimand": "observed_spearman",
            "sample": f"n=12,reps={reps},draws={draws}",
            "model": "sim-20261203",
            "parser": "quote-block-v1",
            "rho_obs": rho_obs,
            "d_common": d_common,
            "d_diff": d_diff,
        },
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
    golden_label = {
        "estimand": "drift_class",
        "sample": "16 chapters (12 sample + 4 diagnostics)",
        "model": "sim-20261203",
        "parser": "quote-block-v1",
    }
    icc_label = {
        "estimand": "ICC(2,2) CI-upper firing rate",
        "sample": "n=12,k=2,sims=800,draws=800",
        "model": "sim-20261203",
        "parser": "quote-block-v1",
    }
    tier_label = {
        "estimand": "A/B/C/D tier rate",
        "sample": "n=12,reps=300,draws=100",
        "model": "sim-20261203",
        "parser": "quote-block-v1",
    }
    part_label = {
        "estimand": "tier partition",
        "sample": "grid step 0.01",
        "model": "tier_of",
        "parser": "quote-block-v1",
    }
    golden = {}
    for ch in GOLDEN:
        cls, hit, units = drift_class(
            root / "novel-xinghuo-vol1/audits" / f"chapter-{ch}-resonance.md",
            root / "novel-xinghuo-vol1/chapters" / f"chapter-{ch}.md",
        )
        golden[str(ch)] = {"class": cls, "hit": hit, "units": units}
    (args.out / "golden-drift.json").write_text(
        json.dumps({"label": golden_label, "items": golden}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "c.md").write_text("x y z", encoding="utf-8")
        (d / "a.md").write_text(
            "| 维度 | 得分 | 满分 | 证据 |\n|---|---|---|---|\n"
            "| 情感落地 | 20 | 30 | 「x」 |\n| 场景临场感 | 20 | 25 | 「y」 |\n"
            "| 文笔质感 | 20 | 25 | 「z」 |\n",
            encoding="utf-8",
        )
        (d / "b.md").write_text(
            "| 维度 | 得分 | 满分 | 证据 |\n|---|---|---|---|\n"
            + "\n".join("| 情感落地 | 20 | 30 |  |" for _ in range(4)),
            encoding="utf-8",
        )
        (d / "e.md").write_text(
            "| 维度 | 得分 | 满分 | 证据 |\n|---|---|---|---|\n"
            + "\n".join("| 情感落地 | 20 | 30 | 「x」 |" for _ in range(4)),
            encoding="utf-8",
        )
        (d / "h.md").write_text(
            "| 维度 | 得分 | 满分 | 证据 |\n|---|---|---|---|\n"
            "| 情感落地 | 20 | 30 | 「x」 |\n| 场景临场感 | 20 | 30 | 「q」 |\n"
            "| 文笔质感 | 20 | 30 |  |\n| 读者回报 | 20 | 30 |  |\n",
            encoding="utf-8",
        )
        synth = {
            "parse_fail_3row": drift_class(d / "a.md", d / "c.md"),
            "unverifiable_no_quotes": drift_class(d / "b.md", d / "c.md"),
            "clean_one_quote": drift_class(d / "e.md", d / "c.md"),
            # 2 行有引文、1 行存活：rows_with_q 分母=0.5→minor；/4 分母=0.25→material
            "half_rows_with_quotes": drift_class(d / "h.md", d / "c.md"),
        }
    (args.out / "golden-synthetic.json").write_text(
        json.dumps(
            {"label": {**golden_label, "sample": "synthetic"}, "items": synth},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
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
            "estimand": "ICC firing rate (E1-sim)",
        },
        "icc_power": {"0.2": 18.2, "0.3": 15.8, "0.4": 11.0, "0.5": 6.3, "0.7": 1.2},
        "icc_point_rule": {"0.7": 19.5},
        "independent_icc_0.2": 24.6,
        "A_rates": {"true=0.5": 15.3, "true=0.6": 28.0, "true=0.7": 43.7},
        "bias_nominal": [0.038, 0.050],
    }
    (args.out / "out-icc.json").write_text(
        json.dumps({"label": icc_label, "power": icc, "legacy": legacy}, indent=2) + "\n",
        encoding="utf-8",
    )
    tiers = {f"rho_obs={r}": simulate(r) for r in (0.5, 0.6, 0.7)}
    (args.out / "out-tiers.json").write_text(
        json.dumps({"label": tier_label, "tiers": tiers, "legacy": legacy}, indent=2) + "\n",
        encoding="utf-8",
    )
    grid = [
        (0.0, 0.0),
        (0.5, 0.0),
        (-0.5, 0.0),
        (0.25, 0.0),
        (-0.25, 0.0),
        (0.0, 0.5),
        (0.0, -0.5),
        (0.0, 0.25),
        (0.0, -0.25),
        (0.5, -0.5),
        (-0.5, 0.5),
    ]
    trend = {f"d_common={dc},d_diff={dd}": simulate(0.5, dc, dd) for dc, dd in grid}
    (args.out / "out-trend.json").write_text(
        json.dumps({"label": tier_label, "trend": trend}, indent=2) + "\n", encoding="utf-8"
    )
    part = partition_check()
    (args.out / "out-partition.json").write_text(
        json.dumps({"step": 0.01, "label": part_label, "counts": part}, indent=2) + "\n",
        encoding="utf-8",
    )
    print("golden:", {k: v["class"] for k, v in golden.items()})
    print("synthetic:", synth)
    print("partition:", part)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
