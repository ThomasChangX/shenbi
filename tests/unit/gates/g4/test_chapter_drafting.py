"""Bespoke error-path tests for g4_chapter_drafting.

The parametrized harness in test_all_skills_parametrized.py covers the COMMON
contract (empty input, missing file, gate field, etc.). This file covers the
checker-SPECIFIC business rules: content overlap, visual scene, chapter-end
hook, PRE/POST check blocks, transition-word density, and fatigue words.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from shenbi.gates.g4 import chapter_drafting as cd
from shenbi.gates.g4.chapter_drafting import check_hook_fulfillment, g4_chapter_drafting


def _run(fps: list[str], rd: str | None = None) -> dict[str, Any]:
    return json.loads(g4_chapter_drafting(fps, rd))


def _must_fix(result: dict[str, Any]) -> list[str]:
    return result.get("must_fix", [])


# CJK paragraphs long enough (>=50 chars) to be fingerprinted for overlap.
_FP_PARA_A = "他沿着小路慢慢走着看着远方心中想着未来的种种可能不知道该如何是好。" * 2
_FP_PARA_B = "她站在窗前静静望着天空回想着过去发生的种种事情感到十分无奈。" * 2


def test_fails_when_content_overlap_above_40_percent(tmp_path: Path) -> None:
    """Two near-identical chapters (>40% shared paragraphs) -> FAIL.

    The overlap check only runs when a round_dir is supplied and a sibling
    chapter exists under rd/chapters (spec #118 T7 aligned layout).
    """
    rd = tmp_path / "round"
    chapters = (
        rd / "chapters"
    )  # spec #118 T7：比对目录对齐真实布局（原 project-output/chapters 死路径）
    chapters.mkdir(parents=True)
    body = f"{_FP_PARA_A}\n\n{_FP_PARA_B}\n"
    ch1 = chapters / "chapter-001.md"
    ch2 = chapters / "chapter-002.md"
    ch1.write_text(body, encoding="utf-8")
    ch2.write_text(body, encoding="utf-8")

    result = _run([str(ch1)], str(rd))
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.cd.content_overlap" in m for m in mf)


def test_fails_when_no_visual_scene(tmp_path: Path) -> None:
    """No paragraph with >=200 CJK chars of visual narrative -> FAIL."""
    ch = tmp_path / "chapter-001.md"
    ch.write_text("# 章节\n\n抽象的叙述内容。\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.cd.no_visual_scene" in m for m in mf)


def test_fails_when_no_chapter_end_hook(tmp_path: Path) -> None:
    """Last paragraph (>=30 CJK) with no question/tension marker -> FAIL."""
    ch = tmp_path / "chapter-001.md"
    plain_end = "他回到了家中休息吃饭睡觉度过了一个平淡无奇的夜晚时光然后入睡。"
    ch.write_text(f"# 章节\n\n{plain_end}\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.cd.no_hook" in m for m in mf)


def test_fails_when_pre_write_check_missing(tmp_path: Path) -> None:
    """Missing ## PRE_WRITE_CHECK block -> must_fix.

    pins current behavior: the plan labeled this WARN, but the checker appends
    G4.pre_check to must_fix, which makes the whole gate FAIL.
    """
    ch = tmp_path / "chapter-001.md"
    ch.write_text("# 章节\n\n他回到了家中。\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.pre_check" in m for m in mf)


def test_fails_when_post_write_check_missing(tmp_path: Path) -> None:
    """PRE_WRITE_CHECK present but POST_WRITE_SELF_CHECK absent -> must_fix.

    pins current behavior: treated as FAIL (must_fix), not WARN.
    """
    ch = tmp_path / "chapter-001.md"
    ch.write_text("# 章节\n\n## PRE_WRITE_CHECK\n内容。\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.post_check" in m for m in mf)


def test_fails_when_transition_density_too_high(tmp_path: Path) -> None:
    """Transition-word count exceeds the 1-per-3000-words budget -> FAIL."""
    ch = tmp_path / "chapter-001.md"
    ch.write_text("# 章节\n\n" + "此时终于于是" * 3 + "\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.transition" in m for m in mf)


def test_fails_when_fatigue_words_exceeded(tmp_path: Path) -> None:
    """More than 8 fatigue-word hits -> FAIL (threshold relaxed from 3).

    Uses fatigue words that are NOT transition words (猛地/瞬间/一股/恐怖) so
    the failure is attributable to the fatigue check, not transition density.
    """
    ch = tmp_path / "chapter-001.md"
    ch.write_text("# 章节\n\n" + "猛地瞬间一股恐怖" * 3 + "\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert result["status"] == "FAIL"
    assert any("G4.fatigue" in m for m in mf)


# ── Task 6: Protagonist Presence ───────────────────────────────────────────


def test_protagonist_presence_check_detects_absence():
    """G4.cd.protagonist_presence fails when protagonist appears < 3 times."""
    from shenbi.gates.g4.chapter_drafting import _check_protagonist_presence

    text = "参数知道深度在第X层——光在场于第三日"  # No protagonist names
    protagonist_names = ["林烽", "他"]

    issues = _check_protagonist_presence(text, protagonist_names, threshold=3)
    assert len(issues) > 0
    assert "protagonist_absent" in issues[0]


def test_protagonist_presence_check_passes_with_sufficient_mentions():
    """G4 check passes when protagonist appears >= threshold."""
    from shenbi.gates.g4.chapter_drafting import _check_protagonist_presence

    text = "林烽握紧拳头。他看着前方。林烽知道这一战不可避免。他深吸一口气。"
    protagonist_names = ["林烽", "他"]

    issues = _check_protagonist_presence(text, protagonist_names, threshold=3)
    assert len(issues) == 0


# ── Task 11: META Stripping Warning ─────────────────────────────────────────


def test_chapter_drafting_skill_has_meta_warning_block():
    """The chapter-drafting SKILL.md must have a prominent META stripping warning."""
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-chapter-drafting" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")
    assert "WARNING" in content or "IMPORTANT" in content
    assert "META" in content
    assert "strip" in content.lower() or "not prose" in content.lower()


# --- Spec #35 (F443): no project-specific protagonist fallback -------------
def test_no_protagonist_data_returns_empty(tmp_path: Path) -> None:
    from shenbi.gates.g4.chapter_drafting import _load_protagonist_names

    assert _load_protagonist_names(str(tmp_path)) == []


def test_no_hardcoded_fallback_names() -> None:
    import inspect

    from shenbi.gates.g4 import chapter_drafting

    assert "林烽" not in inspect.getsource(chapter_drafting)


def test_absent_protagonist_data_skips_check(tmp_path: Path) -> None:
    from shenbi.gates.g4.chapter_drafting import g4_chapter_drafting

    # no characters/ dir at all → empty names → SKIP record, not FAIL
    fp = tmp_path / "chapter-1.md"
    fp.write_text("正文\n", encoding="utf-8")
    r = json.loads(g4_chapter_drafting([str(fp)], project_dir=str(tmp_path)))
    skip_checks = [c for c in r.get("checks", []) if c.get("id") == "G4.cd.protagonist_presence"]
    assert any(c.get("s") == "SKIP" for c in skip_checks)


_BLANK_NAME_LINES = [
    pytest.param("name:", id="empty"),
    pytest.param("name: null", id="null"),
    pytest.param("name: ~", id="tilde"),
    pytest.param('name: ""', id="empty-quotes"),
    pytest.param('name: "   "', id="blank"),
]


def _blank_protagonist_card(tmp_path: Path, name_line: str) -> None:
    (tmp_path / "characters").mkdir()
    (tmp_path / "characters" / "protagonist.md").write_text(
        f"---\n{name_line}\nrole: protagonist\n---\n", encoding="utf-8"
    )


@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_blank_protagonist_name_falls_back_to_the_file_stem(tmp_path: Path, name_line: str) -> None:
    """A blank ``name`` in protagonist.md puts the file stem ``protagonist`` on
    the roster, the way the character index addresses the card.
    """
    from shenbi.gates.g4.chapter_drafting import _load_protagonist_names

    _blank_protagonist_card(tmp_path, name_line)

    assert _load_protagonist_names(str(tmp_path)) == ["protagonist", "他"]


@pytest.mark.parametrize("name_line", _BLANK_NAME_LINES)
def test_blank_protagonist_name_is_reported_as_absent_from_the_chapter(
    tmp_path: Path, name_line: str
) -> None:
    """The chapter only says 他, never ``protagonist``: the presence check
    reports G4.cd.protagonist_name_absent instead of skipping or passing.
    """
    _blank_protagonist_card(tmp_path, name_line)
    fp = tmp_path / "chapter-1.md"
    fp.write_text("他数着账。他合上册。他睡了。\n", encoding="utf-8")

    r = json.loads(g4_chapter_drafting([str(fp)], project_dir=str(tmp_path)))

    assert any(m.startswith("G4.cd.protagonist_name_absent") for m in _must_fix(r))


# --- characters/protagonist.md present but unreadable: FAIL, not a silent skip ---

_GATE_POWER_PROJECT = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "gate-power"

#: A real chapter that passes G4.cd outright while the project's card is readable.
_CLEAN_CHAPTER = "chapter-3-ending-writing.md"

_UNREADABLE_CARDS = [
    pytest.param("---\nname: [那罕\n---\n".encode(), id="bad-yaml"),
    pytest.param("---\nname: 那罕\n---\n".encode("gbk"), id="not-utf-8"),
]


def _gate_clean_chapter(project: Path) -> dict[str, Any]:
    """Run G4.cd on the clean chapter, with *project* as round dir and project dir."""
    chapter = str(project / _CLEAN_CHAPTER)
    return json.loads(g4_chapter_drafting([chapter], str(project), str(project)))


@pytest.mark.parametrize("card", _UNREADABLE_CARDS)
def test_unreadable_protagonist_card_fails_presence_gate(tmp_path: Path, card: bytes) -> None:
    """characters/protagonist.md is there but cannot be read: a chapter that
    passes with the readable card FAILs, and must_fix names the card. It used
    to skip the presence check (bad YAML) or raise UnicodeDecodeError (not UTF-8).
    """
    shutil.copytree(_GATE_POWER_PROJECT, tmp_path, dirs_exist_ok=True)
    assert _gate_clean_chapter(tmp_path)["status"] == "PASS"
    (tmp_path / "characters" / "protagonist.md").write_bytes(card)

    r = _gate_clean_chapter(tmp_path)

    assert r["status"] == "FAIL"
    assert any(
        m.startswith("G4.cd.protagonist_presence:")
        and "characters/protagonist.md" in m
        and "读不出来" in m
        for m in _must_fix(r)
    ), _must_fix(r)


# --- no genre-config + chapters/ layout: the card root follows the project ---

_READABLE_PROTAGONIST_CARD = b"---\nname: \xe9\x82\xa3\xe7\xbd\x95\n---\n"


def _no_genre_config_chapters_project(tmp_path: Path, card: bytes) -> Path:
    proj = tmp_path / "proj"
    (proj / "chapters").mkdir(parents=True)
    (proj / "characters").mkdir()
    (proj / "characters" / "protagonist.md").write_bytes(card)
    return proj


def test_chapters_layout_without_genre_config_reads_the_protagonist_card(tmp_path: Path) -> None:
    """No genre-config + chapters/: the card root is the project (the same
    base voice_density reads), not the chapters/ directory the genre-config
    walk falls back to. A readable card feeds the presence check instead of
    SKIP.
    """
    proj = _no_genre_config_chapters_project(tmp_path, _READABLE_PROTAGONIST_CARD)
    ch = proj / "chapters" / "chapter-1.md"
    ch.write_text("那罕推开门。那罕坐下。那罕点头。\n", encoding="utf-8")

    r = json.loads(g4_chapter_drafting([str(ch)], str(proj), str(proj)))

    rows = [c for c in r.get("checks", []) if c.get("id") == "G4.cd.protagonist_presence"]
    assert rows and rows[0]["s"] == "PASS", rows


@pytest.mark.parametrize("card", _UNREADABLE_CARDS)
def test_chapters_layout_without_genre_config_bad_card_fails(tmp_path: Path, card: bytes) -> None:
    """Same layout with an unreadable card: fail closed, naming the card."""
    proj = _no_genre_config_chapters_project(tmp_path, card)
    ch = proj / "chapters" / "chapter-1.md"
    ch.write_text("正文\n", encoding="utf-8")

    r = json.loads(g4_chapter_drafting([str(ch)], str(proj), str(proj)))

    assert r["status"] == "FAIL"
    assert any(
        m.startswith("G4.cd.protagonist_presence:")
        and "characters/protagonist.md" in m
        and "读不出来" in m
        for m in _must_fix(r)
    ), _must_fix(r)


@pytest.mark.parametrize("card", _UNREADABLE_CARDS)
def test_unreadable_protagonist_card_fails_without_project_dir(tmp_path: Path, card: bytes) -> None:
    """Caller passes no project_dir (the CLI shape): a bad card still FAILs,
    resolved from the chapter under chapters/ up to the project root.
    """
    proj = _no_genre_config_chapters_project(tmp_path, card)
    ch = proj / "chapters" / "chapter-1.md"
    ch.write_text("正文\n", encoding="utf-8")

    r = json.loads(g4_chapter_drafting([str(ch)]))

    assert r["status"] == "FAIL"
    assert any(
        m.startswith("G4.cd.protagonist_presence:")
        and "characters/protagonist.md" in m
        and "读不出来" in m
        for m in _must_fix(r)
    ), _must_fix(r)


@pytest.mark.parametrize("card", _UNREADABLE_CARDS)
def test_unreadable_protagonist_card_reaches_the_g4_subprocess_caller(
    tmp_path: Path, card: bytes
) -> None:
    """run_gate_g4 hands the parent the same FAIL with the card named, instead
    of an output error or a traceback.
    """
    from shenbi.pipeline.dispatch_helper import run_gate_g4

    shutil.copytree(_GATE_POWER_PROJECT, tmp_path, dirs_exist_ok=True)
    (tmp_path / "characters" / "protagonist.md").write_bytes(card)

    res = run_gate_g4("shenbi-chapter-drafting", [str(tmp_path / _CLEAN_CHAPTER)], tmp_path)

    assert res["status"] == "FAIL"
    assert "error" not in res
    assert any(m.startswith("G4.cd.protagonist_presence:") for m in res["must_fix"])


@pytest.mark.c13_regression
def test_hook_ids_outside_ledger_section_ignored(tmp_path) -> None:
    """F749: hook IDs appearing only outside the Hook Ledger section are not
    requirements (docstring says Section 7 — implementation now matches).
    """
    plan = tmp_path / "plan.md"
    plan.write_text(
        """# 章节计划

## Section 3 场景备注

曾参考 hook MH-999 的历史记录。

## Section 7 Hook Ledger

- 无本章需兑现钩子
""",
        encoding="utf-8",
    )
    chapter = tmp_path / "chapter-001.md"
    chapter.write_text("正文没有出现任何钩子编号。\n", encoding="utf-8")
    issues = check_hook_fulfillment(plan, chapter)
    assert issues == []


@pytest.mark.c13_regression
def test_hook_ids_inside_ledger_section_enforced(tmp_path) -> None:
    """F749 positive control: ledger-declared hooks are still enforced."""
    plan = tmp_path / "plan.md"
    plan.write_text(
        """# 章节计划

## Section 7 Hook Ledger

- MH-003 必须兑现
""",
        encoding="utf-8",
    )
    chapter = tmp_path / "chapter-001.md"
    chapter.write_text("正文没有出现任何钩子编号。\n", encoding="utf-8")
    issues = check_hook_fulfillment(plan, chapter)
    assert any("MH3" in i for i in issues)  # spec #85: canon 归一形展示（原文 MH-003）


# ---------------------------------------------------------------------------
# Windowed visual-scene measure (canary escalation #13): web-novel prose
# uses 50-100 CJK paragraphs — a single-paragraph >=100 measure never fires
# on the style the SKILL itself teaches.
# ---------------------------------------------------------------------------


def test_visual_scene_window_two_short_paragraphs_pass(tmp_path: Path) -> None:
    """Two consecutive short visual paragraphs (99 + 40 CJK) satisfy the
    windowed measure — the exact canary shape (99-CJK rift description
    one char short of the legacy single-paragraph threshold).
    """
    p1 = "不是光。" + "他看见那道白从地面切进空气里。" * 8  # ~99 CJK, vn=True
    p2 = "他往后退了半步，伸手去抓门框，指尖碰到的是湿的木头。" * 1  # vn=True
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{p1}\n\n{p2}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert result["status"] != "FAIL" or not any("no_visual_scene" in m for m in _must_fix(result))


def test_visual_scene_pure_introspection_still_fails(tmp_path: Path) -> None:
    """Long introspective paragraphs without visual verbs or dialogue still
    fail — the window does not hollow out the check.
    """
    p1 = "他想起许多关于过去的细节。" * 10  # >=100 CJK, no vn, no di
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{p1}\n", encoding="utf-8")

    result = _run([str(ch)])
    mf = _must_fix(result)

    assert any("G4.cd.no_visual_scene" in m for m in mf)


# ---------------------------------------------------------------------------
# Probe escalation #4 (novel-xinghuo-probe, 2026-09-28): three 口径 defects —
# transition count included the framework's own PRE_WRITE_CHECK checklist,
# the word floor was CJK-only against a memo layer that plans in total chars,
# and the end-hook window saw only the final (stylistic beat) paragraph.
# ---------------------------------------------------------------------------


def test_transition_words_in_meta_sections_not_counted(tmp_path: Path) -> None:
    """PRE/POST check blocks enumerate transition words themselves — counting
    raw content made the gate count its own checklist (probe ch1: 8 raw,
    2 real). The count must run on the stripped narrative body.
    """
    body = "他沿着矿道走了很久没有说话也没有停下来的意思只是继续往前走去。" * 20
    meta = (
        "## PRE_WRITE_CHECK\n"
        "- 转折词预算: 此时/突然/终于/于是/然 各计一次\n\n"
        "## POST_WRITE_SELF_CHECK\n"
        "- 转折词密度: 0（此时 突然 终于 于是 然 虽然然而当然自然忽然）\n"
    )
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{meta}", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.transition" in m for m in _must_fix(result))


def test_word_floor_passes_on_total_chars_when_cjk_short(tmp_path: Path) -> None:
    """A plan-compliant chapter (~2860 CJK + punctuation ≈ 3400 total) must
    pass the 3000 floor on the total 口径 — CJK-only demanded ≈3565 total and
    no plan-compliant chapter could ever pass (production ch36/37/39/41).
    """
    # ~2940 CJK + 420 full-width punctuation = ~3360 total
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 140
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n## PRE_WRITE_CHECK\n- 预算\n", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.word_count" in m for m in _must_fix(result))


def test_word_floor_still_fails_genuinely_short_chapter(tmp_path: Path) -> None:
    """The total 口径 must not hollow out the floor: a chapter far below 3000
    total chars still fails.
    """
    ch = tmp_path / "chapter-001.md"
    ch.write_text("# 章节\n\n他回到了家中。\n", encoding="utf-8")

    result = _run([str(ch)])

    assert any("G4.word_count" in m for m in _must_fix(result))


def test_end_hook_window_catches_tension_in_closing_beat(tmp_path: Path) -> None:
    """Stylistic web-novel closure: tension lands a few paragraphs before the
    final image paragraph (probe ch1: explicit 不知 at -5, clean image at -1).
    The window of 5 must accept it.
    """
    tension = "他不知道那个数是从哪儿冒出来的，说不清，像有人替他把一本账翻到了底。" * 2
    beats = "\n\n".join(["他张了张嘴。", '"二十四。"他说。', "灯花爆了一下。", "他吹灭了灯。"])
    closing = "黑暗里，那串木牌在腰间轻轻响了一声，又一声，没了动静。"
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 30
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{tension}\n\n{beats}\n\n{closing}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.cd.no_hook" in m for m in _must_fix(result))


def test_end_hook_window_still_fails_flat_ending(tmp_path: Path) -> None:
    """Non-vacuous control: five closing paragraphs with no question or
    tension marker in any of them still fail the windowed hook check.
    """
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 140
    flat = "\n\n".join(
        [
            "他回到了家中坐下来，安安静静地吃了一碗温热的饭食，洗净了手上的尘土。",
            "他躺到草席上面，闭上了眼睛，听着屋顶上面细碎的风声过了一阵。",
            "第二日清晨的钟声敲响之前，他睡得很沉，一个梦也没有做成。",
            "他醒来之后收拾好衣物，跟着众人一道走到矿道入口处排队。",
            "这一天平淡无奇地过去了，同之前的许多个日子一模一样。",
        ]
    )
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{flat}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert any("G4.cd.no_hook" in m for m in _must_fix(result))


def test_end_hook_micro_paragraph_keyword_below_threshold_counts(tmp_path: Path) -> None:
    """probe13 regression (2026-10-02): micro-paragraph closures put the
    tension beats below the old per-paragraph >=30 CJK floor — the keyword
    paragraph (缝还亮着, 29 CJK) and the real hook (name column empty, 24
    CJK) were both skipped while the only checked paragraph was a neutral
    image (pound slips, exactly 30 CJK). The mass threshold must live on
    the merged window — escalation #37 gave the visual-scene check the same
    treatment for this style.
    """
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 30
    neutral = "棚柱上钉着一叠磅单，纸角一层压一层。最上面那张被风掀起来，又落下去。"
    seam = "天暗了。缝还亮着。一道不合的口子，从东边斜到西边，白天漏灰，夜里漏光。"
    namecol = "他记得那一页的最后一栏。写名字的地方空着，只有六个数。"
    tail = "\n\n".join(
        [
            neutral,
            seam,
            namecol,
            "料堆底下那点热一直没断，从石板缝里往上走，走得慢。",
            "他把牌子塞回掌心，合上手。",
        ]
    )
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{tail}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.cd.no_hook" in m for m in _must_fix(result))


def test_end_hook_probe13_real_draft_passes_hook_check(tmp_path: Path) -> None:
    """The real probe13 ch1 draft (tests/fixtures/chapter-1-probe13-draft.md,
    real skill output per G0.9) carries its tension in 24-29 CJK closers —
    its G4.cd.no_hook firing was the false positive that helped trip the
    probe's in-probe breaker.
    """
    src = Path(__file__).parents[3] / "fixtures" / "chapter-1-probe13-draft.md"
    ch = tmp_path / "chapter-1.md"
    ch.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.cd.no_hook" in m for m in _must_fix(result))


def test_no_hook_failure_carries_window_diagnostics(tmp_path: Path) -> None:
    """A genuine no_hook miss must carry window diagnostics in the failure
    string (merged char count + excerpt) — probe13's retry feedback showed
    only the generic fallback, leaving the model nothing to act on across
    3 attempts.
    """
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 140
    flat = "\n\n".join(
        [
            "他回到了家中坐下来，安安静静地吃了一碗温热的饭食，洗净了手上的尘土。",
            "他躺到草席上面，闭上了眼睛，听着屋顶上面细碎的风声过了一阵。",
            "第二日清晨的钟声敲响之前，他睡得很沉，一个梦也没有做成。",
            "他醒来之后收拾好衣物，跟着众人一道走到矿道入口处排队。",
            "这一天平淡无奇地过去了，同之前的许多个日子一模一样。",
        ]
    )
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{flat}\n", encoding="utf-8")

    result = _run([str(ch)])

    no_hook = next(m for m in _must_fix(result) if "G4.cd.no_hook" in m)
    assert "张力词" in no_hook
    assert "窗口" in no_hook
    assert "「" in no_hook  # window excerpt marker


def test_word_floor_reads_genre_config_chapter_word_default(tmp_path: Path) -> None:
    """Probe escalation #9: the floor must come from genre-config
    chapter_word.default — the same number G0.3/G6 use for chapter-count
    math. A 1500-default plan (134 chapters from 200k) structurally cannot
    satisfy the hardcoded 3000 constant: every memo-faithful chapter failed.
    """
    gc = tmp_path / "genre-config.json"
    gc.write_text('{"chapter_word": {"default": 1500}}', encoding="utf-8")
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 80  # ~1920 total
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n## PRE_WRITE_CHECK\n- 预算\n", encoding="utf-8")

    result = _run([str(ch)], str(tmp_path))

    assert not any("G4.word_count" in m for m in _must_fix(result))


def test_word_floor_config_value_is_enforced(tmp_path: Path) -> None:
    """The config floor is a real floor: a chapter below the configured
    default still fails (non-vacuous control for the config read).
    """
    gc = tmp_path / "genre-config.json"
    gc.write_text('{"chapter_word": {"default": 2900}}', encoding="utf-8")
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 80  # ~1920 total < 2900
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n## PRE_WRITE_CHECK\n- 预算\n", encoding="utf-8")

    result = _run([str(ch)], str(tmp_path))

    assert any("G4.word_count" in m for m in _must_fix(result))


def test_visual_scene_micro_paragraph_style_passes(tmp_path: Path) -> None:
    """Probe escalation #37: extreme micro-paragraph prose (~13 CJK/para)
    never reaches 100 CJK inside a 3-paragraph window — the visual-scene
    check structurally could not fire on that style. Windows up to 8 keep
    the mass requirement and scale the density requirement.
    """
    p = "他沿着矿道慢慢走到门边看了很久。"  # 15 CJK, vn=True
    body = "\n\n".join([p] * 12)  # ~180 CJK, ~15/para micro style
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("no_visual_scene" in m for m in _must_fix(result))


def test_end_hook_concealment_tension_counts(tmp_path: Path) -> None:
    """Probe escalation #38: concealment closures ("他没答……") are unresolved
    tension — the regex family lacked the 没答/瞒/藏 markers and the stylistic
    ending (no question marks anywhere) structurally failed the hook check.
    Ticket 05 retired the high-frequency 没说 marker; 没答 keeps this arm pinned.
    """
    tension = "他没答自己先读到了那个数，那一格他也没答，压在盐引底下写得很小。" * 2
    beats = "\n\n".join(
        ["「没怎么。」", "火盆里的炭褪了一层红。", "他抬头看了一眼铜盘。", "袖口的炭条往里按了按。"]
    )
    closing = "那一格，占了。"
    body = "他沿着矿道往前走，看了看手里的名册，又放回怀里。" * 30
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{tension}\n\n{beats}\n\n{closing}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.cd.no_hook" in m for m in _must_fix(result))


def test_hook_ledger_markup_not_prose(tmp_path: Path) -> None:
    """Probe escalation #39: <!--HOOK-BEGIN--> ledger blocks are machine
    markup — left in the prose paragraph list, the markup line became the
    "last paragraph" and short-circuited the end-hook window.
    """
    para = "他沿着矿道往前走，看了看手里的名册，又放回怀里。"
    body = "\n\n".join([para] * 20)  # micro-normal mix, none with tension
    beats = "\n\n".join(["「多少。」", "林渡没答。", "他抬手把指针拨回一格。"])
    ledger = "<!--HOOK-BEGIN-->\nhook_id: MH-005\n章尾钩子: 机器标记\n<!--HOOK-END-->"
    ch = tmp_path / "chapter-001.md"
    ch.write_text(f"# 章节\n\n{body}\n\n{beats}\n\n{ledger}\n", encoding="utf-8")

    result = _run([str(ch)])

    assert not any("G4.cd.no_hook" in m for m in _must_fix(result))


# --- spec #71 T3: prose-excellence WARN predicates (three-state) ---

_PRE_META = (
    "<!--META-BEGIN-->\n## PRE_WRITE_CHECK\n\n"
    "- 本章核心任务: x\n- 本章金句位: 对比｜渡口告别\n- 本章母题物象: 灯 + 风中残焰\n"
    "<!--META-END-->\n\n"
)
_POST_META = (
    "\n\n<!--META-BEGIN-->\n## POST_WRITE_SELF_CHECK\n\n"
    "- [ ] 金句位: 账上得有数。账上得有过磅这一下。（落位后 2 句内收）\n"
    "<!--META-END-->\n"
)
_SURGE = (
    "他把那盏灯从案上端起来又放下，来回三次，直到油芯里的火苗被门缝挤进来的风"
    "压得很低很低，低到几乎要缩进灯座里去。"
)


def _prose_chapter(tmp_path: Path, body: str, pre: str = _PRE_META, post: str = _POST_META) -> Path:
    fp = tmp_path / "chapter-911.md"
    fp.write_text(f"{pre}# 第911章 灯\n\n{body}{post}", encoding="utf-8")
    return fp


def _warn_status(result: dict[str, Any], check_id: str) -> str | None:
    for ch in result.get("checks", []):
        if ch.get("id") == check_id:
            return ch.get("s")
    return None


def _rows(result: dict[str, Any], check_id: str) -> list[dict[str, Any]]:
    """Spec #118 T5 形态钉：取同 id 全行（报告行 r/per_1000 载荷断言面）."""
    return [ch for ch in result.get("checks", []) if ch.get("id") == check_id]


def test_cd_surge_warn_when_below_quota(tmp_path: Path) -> None:
    """0 narrative sentences >=35 chars with quota 1 -> WARN, never must_fix."""
    result = _run([str(_prose_chapter(tmp_path, "短句。又短。再短。" * 3))])
    assert _warn_status(result, "G4.cd.surge") == "WARN"
    # WARN never blocks: no G4.cd.surge item may appear in must_fix even when
    # the chapter fails other (hard) checks.
    assert not any("G4.cd.surge" in m for m in _must_fix(result))


def test_cd_surge_pass_when_quota_met(tmp_path: Path) -> None:
    assert len(_SURGE.replace(" ", "")) >= 35
    result = _run([str(_prose_chapter(tmp_path, _SURGE + "短句。" * 10))])
    assert _warn_status(result, "G4.cd.surge") == "PASS"


def test_cd_surge_dialogue_sentences_excluded(tmp_path: Path) -> None:
    """Quoted sentences (dialogue ratio >=0.5) never count as narrative surge."""
    quoted = "「" + "长" * 40 + "。」"
    result = _run([str(_prose_chapter(tmp_path, quoted))])
    assert _warn_status(result, "G4.cd.surge") == "WARN"


def test_cd_surge_quota_two_boundary(tmp_path: Path) -> None:
    """Spec §6.1 anchor: >=6000-char chapter has quota 2 — 2 pass / 1 warn."""
    filler = "夜色沉下去，他数着更漏，一更一更地挨。" * 320  # 19*320 = 6080 non-ws
    assert len(filler.replace(" ", "")) + len(_SURGE) >= 6000
    two = _run([str(_prose_chapter(tmp_path, _SURGE + "短句。他再想。" + _SURGE + filler))])
    assert _warn_status(two, "G4.cd.surge") == "PASS"
    one = _run([str(_prose_chapter(tmp_path, _SURGE + filler))])
    assert _warn_status(one, "G4.cd.surge") == "WARN"


def test_cd_simile_band_three_states_and_edges(tmp_path: Path) -> None:
    from shenbi.gates.shared import count_similes

    # in-band interior: ~278 non-ws + 1 marker -> ~3.5/1000
    filler = "他往前走，尘土在脚下起落。" * 21
    assert (
        _warn_status(
            _run([str(_prose_chapter(tmp_path, "山像伏兽。" + filler))]), "G4.cd.simile_band"
        )
        == "PASS"
    )
    # low (dry): 0 markers -> 0.0 < 2 -> 报告行（spec #118 T5 裁定 A：s=PASS＋注记，
    # 不进 WARN 通道——56% WARN 失聪面）；形态钉（M-3）：r 在场＋per_1000 载荷
    dry_rows = _rows(_run([str(_prose_chapter(tmp_path, filler))]), "G4.cd.simile_band")
    assert dry_rows and dry_rows[0]["s"] == "PASS" and dry_rows[0].get("r")
    assert dry_rows[0].get("per_1000", 99.0) < 2.0
    # exact lower edge: 500 non-ws + 1 marker -> 2.0 (closed band)
    edge_low = "山像伏兽。" + "他往前走。" * 99
    assert count_similes(edge_low)["per_1000"] == 2.0
    assert (
        _warn_status(_run([str(_prose_chapter(tmp_path, edge_low))]), "G4.cd.simile_band") == "PASS"
    )
    # exact upper edge: 250 non-ws + 1 marker -> 4.0 (closed band)
    edge_high = "山像伏兽。" + "他往前走。" * 49
    assert count_similes(edge_high)["per_1000"] == 4.0
    assert (
        _warn_status(_run([str(_prose_chapter(tmp_path, edge_high))]), "G4.cd.simile_band")
        == "PASS"
    )
    # high (pile-up): 16 markers / ~121 non-ws -> ~132 > 4 -> 报告行（同上改钉＋形态钉）
    piled = "山像伏兽，像伏兽中的伏兽。" * 8 + "他走了。" * 3
    piled_rows = _rows(_run([str(_prose_chapter(tmp_path, piled))]), "G4.cd.simile_band")
    assert piled_rows and piled_rows[0]["s"] == "PASS" and piled_rows[0].get("r")
    assert piled_rows[0].get("per_1000", 0.0) > 4.0


def test_cd_golden_slot_full_states(tmp_path: Path) -> None:
    # complete PRE/POST -> PASS
    assert (
        _warn_status(_run([str(_prose_chapter(tmp_path, "正文。"))]), "G4.cd.golden_slot") == "PASS"
    )
    # PRE value empty ([] after strip) -> WARN
    empty_pre = _PRE_META.replace("- 本章金句位: 对比｜渡口告别", "- 本章金句位: []")
    assert (
        _warn_status(
            _run([str(_prose_chapter(tmp_path, "正文。", pre=empty_pre))]), "G4.cd.golden_slot"
        )
        == "WARN"
    )
    # PRE value literally 无 -> WARN
    none_pre = _PRE_META.replace("- 本章金句位: 对比｜渡口告别", "- 本章金句位: 无")
    assert (
        _warn_status(
            _run([str(_prose_chapter(tmp_path, "正文。", pre=none_pre))]), "G4.cd.golden_slot"
        )
        == "WARN"
    )
    # fullwidth colon tolerated -> PASS
    wide_pre = _PRE_META.replace("- 本章金句位: 对比｜渡口告别", "- 本章金句位：对比｜渡口告别")
    assert (
        _warn_status(
            _run([str(_prose_chapter(tmp_path, "正文。", pre=wide_pre))]), "G4.cd.golden_slot"
        )
        == "PASS"
    )
    # POST excerpt missing -> WARN
    assert (
        _warn_status(_run([str(_prose_chapter(tmp_path, "正文。", post=""))]), "G4.cd.golden_slot")
        == "WARN"
    )


def test_cd_golden_slot_bare_h2_forms(tmp_path: Path) -> None:
    """Bare-H2 form (no META wrappers, real-fixture form) is equally checked."""
    fp = tmp_path / "chapter-912.md"
    fp.write_text(
        "## PRE_WRITE_CHECK\n\n- 本章金句位: 对比｜灯\n\n# 第912章\n\n短句。\n\n"
        "## POST_WRITE_SELF_CHECK\n\n- [ ] 金句位: 白天漏灰，夜里漏光。\n",
        encoding="utf-8",
    )
    result = _run([str(fp)])
    assert _warn_status(result, "G4.cd.golden_slot") == "PASS"


def test_chapter_drafting_skill_states_manual_override_rationale_combo():
    """vol1 probe ch1/ch6 escalation 实证：manual_override+low 组合漏写 rationale
    （7 次/6 章）——SKILL 契约须显式写明该组合陷阱（规则行已有，示例区按
    severity 展开反而误导）。镜像批 #20 chapter-revision 铁律固化模式。
    """
    skill_path = (
        Path(__file__).resolve().parents[4] / "skills" / "shenbi-chapter-drafting" / "SKILL.md"
    )
    content = skill_path.read_text(encoding="utf-8")
    assert "manual_override" in content and "不论 severity" in content, (
        "drafting SKILL.md 须含 manual_override 不论 severity 必带 rationale 的组合陷阱明示"
    )


# --- spec #85 T5 (audit I2): fulfillment symmetric-swap phases ---


def test_c_layer_fulfillment_unhyphenated_now_visible(tmp_path) -> None:
    """S2b: plan declares MH01 (un-hyphenated), chapter cites MH-01 →
    legacy regex was blind on the plan side (false PASS); the symmetric
    canon finder catches it (guard strengthening).
    """
    plan = tmp_path / "plan.md"
    plan.write_text(
        "## 7. Hook Ledger\n| ID | 操作 |\n| --- | --- |\n| MH01 | advance |\n",
        encoding="utf-8",
    )
    ch = tmp_path / "ch.md"
    ch.write_text("正文回收了 MH-01。\n", encoding="utf-8")
    issues = check_hook_fulfillment(plan, ch)
    assert not issues  # MH-01 ≡ MH01 经 canon 双侧一致


def test_c_layer_fulfillment_kr_token_leaves_domain(tmp_path) -> None:
    r"""S3: KR-1 (volume anchor token) leaves the fulfillment domain —
    it was a legacy `[A-Z]{2,4}-\d+` false member.
    """
    plan = tmp_path / "plan.md"
    plan.write_text(
        "## 7. Hook Ledger\n| ID | 操作 |\n| --- | --- |\n| KR-1 | advance |\n",
        encoding="utf-8",
    )
    ch = tmp_path / "ch.md"
    ch.write_text("正文没有提。\n", encoding="utf-8")
    issues = check_hook_fulfillment(plan, ch)
    assert not any("KR-1" in i or "KR1" in i for i in issues)


def test_no_report_private_usage_suppressions() -> None:
    """Spec #89 T5 AC8: no pyright reportPrivateUsage suppressions remain."""
    src = Path(cd.__file__).read_text(encoding="utf-8")
    assert "reportPrivateUsage" not in src
