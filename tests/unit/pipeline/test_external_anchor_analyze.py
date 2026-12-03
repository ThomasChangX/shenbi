from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pytest


def load_module():
    path = Path(__file__).resolve().parents[3] / "reports/external-anchor-20261115/analyze.py"
    spec = importlib.util.spec_from_file_location("ea_analyze", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    ("rho", "lo", "hi", "expected"),
    [
        (0.60, 0.25, 0.85, "A"),
        (0.40, 0.25, 0.80, "B"),
        (0.50, 0.05, 0.80, "B"),
        (0.10, -0.10, 0.30, "C"),
        (-0.50, -0.80, -0.20, "D"),
        (float("nan"), 0.0, 1.0, "VOID"),
        (0.60, 0.25, 0.85, "VOID"),  # icc_ci_upper 非有限
    ],
)
def test_classify_partition(rho, lo, hi, expected):
    m = load_module()
    icc_ci_upper = float("nan") if expected == "VOID" else 0.9
    assert m.classify(rho, lo, hi, 0.7, icc_ci_upper) == expected


def test_classify_icc_invalid_and_low():
    m = load_module()
    assert m.classify(0.6, 0.25, 0.85, 0.7, 0.4) == "VOID"
    assert m.classify(0.6, 0.25, 0.85, 0.4, 0.9) == "A"


def test_icc_2k_and_3k_consistent_matrix():
    m = load_module()
    mat = np.array([[1, 2], [2, 3], [3, 4], [4, 5], [5, 6]], float)
    assert m.icc_2k(mat) > 0.90
    assert m.icc_3k(mat) > 0.90
    assert math.isnan(m.icc_2k(np.ones((6, 2))))


def test_bootstrap_rho_deterministic():
    m = load_module()
    items = [f"item-{i:02d}" for i in range(1, 13)]
    tables = {
        r: {it: {q: 1.0 + ((i + j + len(q)) % 5) for q in m.ITEMS} for i, it in enumerate(items)}
        for j, r in enumerate(("r1", "r2"))
    }
    y = np.arange(1, 13, dtype=float)
    a = m.bootstrap_rho(tables, items, y, mode="chapter")
    b = m.bootstrap_rho(tables, items, y, mode="chapter")
    assert a == b
    assert a[0] <= a[1]


def _make_package(tmp: Path, constant: bool = False) -> Path:
    pkg = tmp / "pkg"
    (pkg / "rater-bundle").mkdir(parents=True)
    chs = list(range(1, 13))
    lines = [
        "chapter,overall,情感落地,场景临场感,文笔质感,读者回报,confidence,human_overridden,snapshot_at"
    ]
    for i, ch in enumerate(chs, 1):
        lines.append(f"{ch},{70 + i},20,20,20,15,mid,,2026-12-04T00:00:00+08:00")
    (pkg / "scores-snapshot.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (pkg / "key.csv").write_text(
        "item_id,chapter\n" + "".join(f"item-{i:02d},{ch}\n" for i, ch in enumerate(chs, 1)),
        encoding="utf-8",
    )
    (pkg / "roles.csv").write_text(
        "rater_id,role\nrater1,main_rater\nrater2,main_rater\n", encoding="utf-8"
    )
    for r in ("rater1", "rater2"):
        rows = ["item_id,q1_continue,q2_emotion,q3_memory,q4_immersion,q5_recommend"]
        for i, ch in enumerate(chs, 1):
            base = 1 if constant else (i % 7) + 1
            rows.append(f"item-{i:02d},{base},{base},{base},{base},{base}")
        (pkg / "rater-bundle" / f"ratings-{r}.csv").write_text(
            "\n".join(rows) + "\n", encoding="utf-8"
        )
    (pkg / "items-sha256.json").write_text("{}", encoding="utf-8")
    return pkg


def test_main_writes_analysis_json(tmp_path):
    m = load_module()
    pkg = _make_package(tmp_path)
    assert m.main(["--package", str(pkg), "--ratings", str(pkg / "rater-bundle")]) == 0
    report = json.loads((pkg / "analysis.json").read_text(encoding="utf-8"))
    for key in (
        "tier",
        "void",
        "rho_point",
        "icc_point",
        "icc_32_point",
        "labels",
        "four_dim",
        "q1_sensitivity",
    ):
        assert key in report
    assert report["labels"]["rho_point"]["parser"] == "quote-block-v1"


def test_main_void_on_constant_panel(tmp_path):
    m = load_module()
    pkg = _make_package(tmp_path, constant=True)
    assert m.main(["--package", str(pkg), "--ratings", str(pkg / "rater-bundle")]) == 0
    report = json.loads((pkg / "analysis.json").read_text(encoding="utf-8"))
    assert report["void"] is True
    assert report["tier"] == "VOID"


def test_author_file_excluded(tmp_path):
    m = load_module()
    pkg = _make_package(tmp_path)
    (pkg / "roles.csv").write_text(
        "rater_id,role\nrater1,main_rater\nrater2,main_rater\nauthor,author\n", encoding="utf-8"
    )
    (pkg / "rater-bundle" / "ratings-author.csv").write_text(
        (pkg / "rater-bundle" / "ratings-rater1.csv").read_text(encoding="utf-8"), encoding="utf-8"
    )
    assert m.main(["--package", str(pkg), "--ratings", str(pkg / "rater-bundle")]) == 0
    report = json.loads((pkg / "analysis.json").read_text(encoding="utf-8"))
    assert report["n_raters"] == 2


def test_sha_mismatch_voids_one_chapter(tmp_path):
    m = load_module()
    pkg = _make_package(tmp_path)
    (pkg / "items-sha256.json").write_text(
        json.dumps({"items": {"item-01.md": "deadbeef"}}), encoding="utf-8"
    )
    assert m.main(["--package", str(pkg), "--ratings", str(pkg / "rater-bundle")]) == 0
    report = json.loads((pkg / "analysis.json").read_text(encoding="utf-8"))
    assert report["n_items"] == 11
    assert report["void"] is False
