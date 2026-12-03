"""Spec #118 T4/I-2 pin + Spec #127: dual single-source predicates, exact-cap check-level, formula-copy pin."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from shenbi.gates.g4.chapter_drafting import (
    TRANSITION_CAP_PER_1000,
    g4_chapter_drafting,
    transition_first_fail_count,
    transition_review_budget,
)
from shenbi.gates.shared import word_count_md

# 本文件在 tests/unit/gates/g4/ 下——parents[3]=tests/，repo 根须取 parents[4]
# （plan 审查 I-2 修正：parents[3] 会 cwd 到 tests/ 使 grep 空输出断言虚设）。
REPO = Path(__file__).resolve().parents[4]


def test_cap_constant_pinned() -> None:
    assert TRANSITION_CAP_PER_1000 == 1.0


def test_no_bare_copies_outside_single_source() -> None:
    proc = subprocess.run(
        ["grep", "-rn", "-E", "TRANSITION_CAP_PER_1000\\s*=\\s*[0-9.]+", "src/", "tools/"],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    assert proc.returncode in (0, 1), proc.stderr
    single = "src/shenbi/gates/g4/chapter_drafting.py:"
    out = proc.stdout.strip().splitlines()
    assert all(ln.startswith(single) for ln in out), out


def test_density_caliber_recaptured(tmp_path: Path) -> None:
    """Recalibration red test (I-5): old-band-inside/new-cap-outside chapter.

    tc=4, wc~2008: old max(5,2)=5 PASSes vs new density 1.99>1.0 FAILs
    (constructed structural input, G0.9-allowed).
    """
    d = tmp_path
    ch = d / "chapter-1.md"
    # wc (word_count_md narrative CJK) ~2000: 50 CJK x 40 paras; tc=4: four
    # paragraph-leading transition words (count_transition_words face).
    paras = [f"第{i}段" + "字" * 48 + "。" for i in range(40)]
    paras[3] = "不过，" + paras[3]
    paras[11] = "此时，" + paras[11]
    paras[19] = "突然，" + paras[19]
    paras[27] = "终于，" + paras[27]
    ch.write_text("---\n---\n\n" + "\n\n".join(paras) + "\n", encoding="utf-8")
    res = json.loads(g4_chapter_drafting([str(ch)], str(d), str(d), repo_root=None))
    mf = res.get("must_fix", [])
    assert any(m.startswith("G4.transition:") for m in mf), mf[:3]  # 新封顶下 1.99>1.0 FAIL


def test_first_fail_and_budget_relation() -> None:
    for wc in range(30001):
        assert transition_review_budget(wc) <= transition_first_fail_count(wc)


def test_exact_thousand_boundaries() -> None:
    assert (transition_review_budget(1000), transition_first_fail_count(1000)) == (1, 2)
    assert (transition_review_budget(3000), transition_first_fail_count(3000)) == (3, 4)
    assert (transition_review_budget(6000), transition_first_fail_count(6000)) == (6, 7)


def test_exact_cap_passes_at_check_level(tmp_path: Path) -> None:
    d = tmp_path
    ch = d / "chapter-1.md"
    ch.write_text(
        "---\n---\n\n" + "不过" + "字" * 2990 + "此时" + "字" * 4 + "终于",
        encoding="utf-8",
    )
    assert word_count_md(ch) == 3000
    res = json.loads(g4_chapter_drafting([str(ch)], str(d), str(d), repo_root=None))
    rows = [c for c in res.get("checks", []) if c.get("id") == "G4.transition"]
    assert rows and rows[0]["s"] == "PASS"
    assert not any(m.startswith("G4.transition:") for m in res.get("must_fix", []))


def test_exact_cap_plus_one_fails(tmp_path: Path) -> None:
    d = tmp_path
    ch = d / "chapter-1.md"
    ch.write_text(
        "---\n---\n\n" + "不过" + "字" * 2988 + "此时" + "字" * 4 + "终于" + "于是",
        encoding="utf-8",
    )
    assert word_count_md(ch) == 3000
    res = json.loads(g4_chapter_drafting([str(ch)], str(d), str(d), repo_root=None))
    assert any(m.startswith("G4.transition:") for m in res.get("must_fix", []))


def test_gate_consumes_single_source() -> None:
    src = (REPO / "src/shenbi/gates/g4/chapter_drafting.py").read_text(encoding="utf-8")
    fn = src[src.index("def _check_transitions") : src.index("def _fatigue_word_list")]
    assert "tc >= transition_first_fail_count(ctx.wc)" in fn


def test_no_literal_formula_copies_outside_single_source() -> None:
    proc = subprocess.run(
        [
            "grep",
            "-rn",
            "--include=*.py",
            "-E",
            r"(floor|ceil)\(.*/ ?1000|max\(5,.*// ?1000",
            "src/",
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    assert proc.returncode in (0, 1), proc.stderr
    out = proc.stdout.strip().splitlines()
    # 白名单 = (chapter_drafting.py, 退役注记 pattern)；其他文件任何命中即红。
    single = "src/shenbi/gates/g4/chapter_drafting.py:"
    allowed_retired = "绝对阈 max(5, wc//1000) 退役"
    for ln in out:
        assert ln.startswith(single), ln
        if "max(5," in ln:
            assert allowed_retired in ln, ln
