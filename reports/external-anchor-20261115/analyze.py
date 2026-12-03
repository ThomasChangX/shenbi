"""External-anchor panel analysis r3 (spec #120 T2).

Reads scores-snapshot.csv (four dims), roles.csv, rater-bundle/ratings-raterN.csv,
key.csv, items-sha256.json; writes analysis.json + analysis.md. Deterministic.
"""

# ruff: noqa

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import unicodedata
from pathlib import Path

import numpy as np
from scipy import stats

HERE = Path(__file__).resolve().parent
ITEMS = ["q1_continue", "q2_emotion", "q3_memory", "q4_immersion", "q5_recommend"]
DIMS = ["情感落地", "场景临场感", "文笔质感", "读者回报"]
SEED = 20261115


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def normalize_text(text: str) -> str:
    """Whitespace+punctuation-free form for SHA/void comparison.

    Must match gen_reader_bundle.normalize (SHA 口径手工对齐；#128 落地后抽公共 helper).
    """
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def read_snapshot(path: Path) -> dict[int, dict[str, object]]:
    out: dict[int, dict[str, object]] = {}
    for row in read_csv(path):
        out[int(row["chapter"])] = {
            "overall": float(row["overall"]),
            **{d: float(row[d]) for d in DIMS},
            "confidence": row.get("confidence", ""),
            "human_overridden": row.get("human_overridden", "").strip().lower() == "true",
            "snapshot_at": row.get("snapshot_at", ""),
        }
    return out


def read_roles(path: Path) -> dict[str, str]:
    return {row["rater_id"]: row["role"] for row in read_csv(path)}


def read_ratings(bundle: Path, roles: dict[str, str]) -> dict[str, dict[str, dict[str, float]]]:
    out: dict[str, dict[str, dict[str, float]]] = {}
    for rater_id, role in roles.items():
        if role not in {"main_rater", "third_rater"}:
            continue
        p = bundle / f"ratings-{rater_id}.csv"
        if not p.exists():
            raise SystemExit(f"missing {p}")
        table = {}
        for row in read_csv(p):
            table[row["item_id"]] = {q: float(row[q]) for q in ITEMS}
            for q in ITEMS:
                if not 1 <= table[row["item_id"]][q] <= 7:
                    raise SystemExit(f"rating out of 1-7: {p} {row}")
        out[rater_id] = table
    if len(out) < 2:
        raise SystemExit("need >=2 main raters")
    return out


def rater_item_z(
    table: dict[str, dict[str, float]], items: list[str], qs: list[str] | None = None
) -> np.ndarray:
    """Per-rater panel item score: z each question across items, then mean z."""
    qs = qs or ITEMS
    mat = np.array([[table[i][q] for q in qs] for i in items], float)
    mu = mat.mean(axis=0)
    sd = mat.std(axis=0, ddof=0)
    sd[sd == 0] = 1.0
    return ((mat - mu) / sd).mean(axis=1)


def raw_composite(table: dict[str, dict[str, float]], items: list[str]) -> np.ndarray:
    """Per-rater 5-item raw mean (ICC matrix input)."""
    return np.array([float(np.mean([table[i][q] for q in ITEMS])) for i in items], float)


def bootstrap_rho(
    tables: dict[str, dict[str, dict[str, float]]],
    items: list[str],
    y: np.ndarray,
    mode: str = "chapter",
) -> tuple[float, float]:
    """Bootstrap CI with per-resample re-z (prereg panel definition)."""
    rng = random.Random(SEED)
    n, raters = len(items), list(tables)
    vals: list[float] = []
    for _ in range(5000):
        rows = [rng.randrange(n) for _ in range(n)]
        sub = [items[i] for i in rows]
        use = (
            [raters[rng.randrange(len(raters))] for _ in range(len(raters))]
            if mode == "double"
            else raters
        )
        panel = np.column_stack([rater_item_z(tables[r], sub) for r in use]).mean(axis=1)
        ys = y[rows]
        if np.std(panel) == 0 or np.std(ys) == 0:
            continue
        r = stats.spearmanr(panel, ys).statistic
        if not np.isnan(r):
            vals.append(float(r))
    if not vals:
        return float("nan"), float("nan")
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def icc_2k(mat: np.ndarray) -> float:
    n, k = mat.shape
    grand = mat.mean()
    ss_total = float(((mat - grand) ** 2).sum())
    ss_rows = float(k * ((mat.mean(axis=1) - grand) ** 2).sum())
    ss_cols = float(n * ((mat.mean(axis=0) - grand) ** 2).sum())
    ss_err = ss_total - ss_rows - ss_cols
    ms_rows, ms_cols = ss_rows / (n - 1), ss_cols / (k - 1)
    ms_err = ss_err / ((n - 1) * (k - 1))
    denom = ms_rows + (ms_cols - ms_err) / n
    return (ms_rows - ms_err) / denom if denom else float("nan")


def icc_3k(mat: np.ndarray) -> float:
    """ICC(3,k): two-way consistency, average raters = (MS_rows-MSE)/MS_rows."""
    n, k = mat.shape
    grand = mat.mean()
    ss_total = float(((mat - grand) ** 2).sum())
    ss_rows = float(k * ((mat.mean(axis=1) - grand) ** 2).sum())
    ss_cols = float(n * ((mat.mean(axis=0) - grand) ** 2).sum())
    ss_err = ss_total - ss_rows - ss_cols
    ms_rows = ss_rows / (n - 1)
    ms_err = ss_err / ((n - 1) * (k - 1))
    return (ms_rows - ms_err) / ms_rows if ms_rows else float("nan")


def icc_ci_subject(mat: np.ndarray, draws: int = 5000) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    n = mat.shape[0]
    vals = [icc_2k(mat[rng.integers(0, n, n)]) for _ in range(draws)]
    vals = [v for v in vals if not math.isnan(v)]
    if not vals:
        return float("nan"), float("nan")
    vals.sort()
    return vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]


def classify(
    rho: float, ci_low: float, ci_high: float, icc_point: float, icc_ci_upper: float
) -> str:
    if any(not math.isfinite(v) for v in (rho, ci_low, ci_high, icc_point, icc_ci_upper)):
        return "VOID"
    if icc_ci_upper < 0.5:
        return "VOID"
    if ci_low > 0.2 and rho >= 0.5:
        return "A"
    if ci_low > 0:
        return "B"
    if ci_low <= 0 and ci_high >= 0:
        return "C"
    return "D"


def verify_bundle_sha(bundle: Path, manifest: Path, expected: set[str] | None = None) -> list[str]:
    """Return chapters whose normalized bundle SHA differs from the manifest (void).

    Fail closed when the manifest is missing, malformed, or does not cover all
    expected item files (empty/partial manifests must not bypass the check).
    """
    if not manifest.exists():
        raise SystemExit(f"missing SHA manifest: {manifest}")
    recorded = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(recorded, dict):
        raise SystemExit(f"manifest is not an object: {manifest}")
    items = recorded.get("items", recorded)
    if not isinstance(items, dict) or not items:
        raise SystemExit(f"manifest has no items: {manifest}")
    if expected is not None and not expected <= set(items):
        missing = sorted(expected - set(items))
        raise SystemExit(f"manifest missing items: {missing}")
    bad = []
    for name, expected in items.items():
        p = bundle / "chapters" / name
        if not p.exists():
            bad.append(name)
            continue
        actual = hashlib.sha256(normalize_text(p.read_text(encoding="utf-8")).encode()).hexdigest()
        if actual != expected:
            bad.append(name)
    return bad


def main(argv: list[str] | None = None) -> int:  # noqa: PLR0912, PLR0915
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", type=Path, default=HERE)
    ap.add_argument("--ratings", type=Path, default=HERE / "rater-bundle")
    args = ap.parse_args(argv)
    key = {r["item_id"]: int(r["chapter"]) for r in read_csv(args.package / "key.csv")}
    snap = read_snapshot(args.package / "scores-snapshot.csv")
    roles = read_roles(args.package / "roles.csv")
    ratings = read_ratings(args.ratings, roles)
    items = sorted(key)
    all_items = [f"{i}.md" for i in items]
    bad = verify_bundle_sha(
        args.ratings, args.package / "items-sha256.json", expected=set(all_items)
    )
    if len(bad) >= 3:
        raise SystemExit(f"void >=3 chapters ({bad}); study paused (r3)")
    bad_items = {name.removesuffix(".md") for name in bad}
    items = [i for i in items if i not in bad_items]
    y = np.array([snap[key[i]]["overall"] for i in items], float)
    void = len(items) < 10
    zmat = np.column_stack([rater_item_z(ratings[r], items) for r in ratings])
    raw = np.column_stack([raw_composite(ratings[r], items) for r in ratings])
    panel = zmat.mean(axis=1)
    rho = float(stats.spearmanr(panel, y).statistic)
    lo, hi = bootstrap_rho(ratings, items, y, mode="double")
    icc_point = float(icc_2k(raw))
    _, icc_hi = icc_ci_subject(raw)
    icc32 = float(icc_3k(raw))
    tier = "VOID" if void else classify(rho, lo, hi, icc_point, icc_hi)
    four = {}
    for d in DIMS:
        v = np.array([snap[key[i]][d] for i in items], float)
        lo_d, hi_d = bootstrap_rho(ratings, items, v, mode="double")
        four[d] = {
            "rho": float(stats.spearmanr(panel, v).statistic),
            "ci_low": lo_d,
            "ci_high": hi_d,
        }
    q1x = np.column_stack([rater_item_z(ratings[r], items, ITEMS[1:]) for r in ratings])
    q1o = np.column_stack([rater_item_z(ratings[r], items, [ITEMS[0]]) for r in ratings])
    q1 = {
        "q1_excluded": {"rho": float(stats.spearmanr(q1x.mean(axis=1), y).statistic)},
        "q1_only": {
            "rho": float(stats.spearmanr(q1o.mean(axis=1), y).statistic),
            "descriptive_only": True,
        },
    }
    bands = {"low": [], "mid": [], "high": []}
    for i in items:
        v = snap[key[i]]["overall"]
        (bands["low"] if v <= 76 else bands["mid"] if v <= 80 else bands["high"]).append(key[i])
    per_rater = {
        r: {"mean": float(raw[:, j].mean()), "sd": float(raw[:, j].std(ddof=0))}
        for j, r in enumerate(ratings)
    }
    # observed per-rater position slopes (d_common / d_diff); sim grid is separate
    order: dict[str, dict[str, int]] = {}
    for r in ratings:
        op = args.ratings / f"order-{r}.csv"
        if op.exists():
            order[r] = {row["item_id"]: int(row["position"]) for row in read_csv(op)}
    slopes = {}
    for r in ratings:
        if r not in order:
            continue
        pos = np.array([order[r][i] for i in items], float)
        score = rater_item_z(ratings[r], items)
        if np.std(pos) > 0 and np.std(score) > 0:
            slopes[r] = float(np.polyfit(pos, score, 1)[0])
    d_observed = None
    if len(slopes) >= 2:
        (s1, s2) = list(slopes.values())[:2]
        d_observed = {"slopes": slopes, "d_common": (s1 + s2) / 2, "d_diff": (s1 - s2) / 2}
    d_diff = {"observed": d_observed, "sim_grid": "sim/out-trend.json"}
    base = {"sample": f"panel-{len(items)}", "model": "analyze.py-r3", "parser": "quote-block-v1"}
    labels = {
        k: {"estimand": v, **base}
        for k, v in {
            "rho_point": "spearman(panel_z, overall)",
            "rho_ci_low": "bootstrap CI low",
            "rho_ci_high": "bootstrap CI high",
            "icc_point": f"ICC(2,{len(ratings)})",
            "icc_ci_upper": f"ICC(2,{len(ratings)}) CI upper",
            "icc_32_point": f"ICC(3,{len(ratings)})",
            "four_dim": "spearman(panel_z, dim)",
            "q1_sensitivity": "q1-excluded/q1-only rho",
            "bands": "band chapter ids",
            "per_rater": "rater raw composite mean/sd",
            "d_diff": "observed per-rater position slopes + sim grid",
        }.items()
    }

    def finite(v: float) -> float | None:
        return float(v) if math.isfinite(v) else None

    def fobj(v):
        if isinstance(v, dict):
            return {k: fobj(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fobj(x) for x in v]
        return (
            float(v)
            if isinstance(v, float) and math.isfinite(v)
            else (None if isinstance(v, float) else v)
        )

    report = {
        "tier": tier,
        "void": tier == "VOID",
        "rho_point": finite(rho),
        "rho_ci_low": finite(lo),
        "rho_ci_high": finite(hi),
        "icc_point": finite(icc_point),
        "icc_ci_upper": finite(icc_hi),
        "icc_32_point": finite(icc32),
        "icc_ci_upper_method": "subject-percentile-bootstrap-5000",
        "low_icc_reliability": bool(math.isfinite(icc_point) and icc_point < 0.5),
        "four_dim": four,
        "q1_sensitivity": q1,
        "bands": bands,
        "per_rater": per_rater,
        "d_diff": d_diff,
        "void_reason": (
            "n<10" if len(items) < 10 else ("nan-or-icc-ci-upper" if tier == "VOID" else "")
        ),
        "excluded_chapters": sorted(
            key[name.removesuffix(".md")] for name in bad if name.removesuffix(".md") in key
        ),
        "snapshot_at": snap[key[items[0]]]["snapshot_at"] if items else "",
        "bias_reference": {
            "nominal": {"0.5": 0.081, "0.6": 0.076, "0.7": 0.066},
            "realized_32": {"0.5": 0.119, "0.6": 0.120, "0.7": 0.115},
            "label": {"sample": "replaced-12", "model": "E1-sim", "estimand": "rho bias"},
        },
        "labels": labels,
        "n_items": len(items),
        "n_raters": len(ratings),
    }
    (args.package / "analysis.json").write_text(
        json.dumps(fobj(report), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        f"# External anchor analysis (tier={tier})",
        "",
        f"- rho={rho:.3f} CI [{lo:.3f}, {hi:.3f}]",
        f"- ICC(2,{len(ratings)})={icc_point:.3f} CI upper={icc_hi:.3f}; ICC(3,{len(ratings)})={icc32:.3f}",
        f"- low_icc_reliability={report['low_icc_reliability']}; void={report['void']}",
        "",
        "## four-dim",
        *[f"- {d}: rho={v['rho']:.3f}" for d, v in four.items()],
        "",
        "## q1 sensitivity",
        f"- q1_excluded rho={q1['q1_excluded']['rho']:.3f}",
        f"- q1_only rho={q1['q1_only']['rho']:.3f} (descriptive only)",
        "",
        "## per-rater",
        *[f"- {r}: mean={v['mean']:.2f} sd={v['sd']:.2f}" for r, v in per_rater.items()],
        "",
        "## bands",
        *[f"- {b}: n={len(chs)} chapters={chs}" for b, chs in bands.items()],
        "",
        "## d_observed / sim grid",
        f"- observed={d_observed}; sim grid=sim/out-trend.json",
        "",
        "## void",
        f"- void={report['void']}; reason={report['void_reason']}; excluded={report['excluded_chapters']}",
        "",
        "## +-d sensitivity",
        "- see sim/out-trend.json (model=sim-20261203)",
    ]
    (args.package / "analysis.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:6]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
