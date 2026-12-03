# Transition Predicate Single-Source Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the G4 transition-density predicate and the review-side transition budget derive from one module with two explicitly related expressions, without changing either side's behavior, and clear every prose copy of the retired absolute threshold.

**Architecture:** `chapter_drafting.py` exports `transition_first_fail_count(wc)` (gate first-failing count, `floor(CAP·wc/1000)+1`, exactly equivalent to today's `density > CAP`) and `transition_review_budget(wc)` (`ceil(CAP·wc/1000)`, today's review budget, conservative by one at exact-thousand wc). The gate consumes the first; the review checklist consumes the second; the cache stores `word_count` and recomputes the budget on load (CAP/formula changes propagate). Tests pin the relation and the exact-cap semantics at check level.

**Tech Stack:** Python 3.11+, pytest, hypothesis, structlog; repo gates via `just check`.

## Global Constraints

Copied verbatim from spec #127 (all are binding on every step):

- **行为零变化是硬约束**：不接受把门侧改为 `ceil` 谓词（会把 `density == CAP` 从 PASS 改 FAIL），也不接受把评审预算改为 `floor+1`（撤销整千保守向）。
- `transition_first_fail_count(wc) = floor(CAP × max(wc, 1) / 1000) + 1`；`transition_review_budget(wc) = ceil(CAP × max(wc, 1) / 1000)`；两者同模块、共用 `TRANSITION_CAP_PER_1000` 与 `max(wc,1)` 护栏。
- 门侧 `_check_transitions` 判定改为 `tc >= transition_first_fail_count(ctx.wc)`；`_density` 仅保留用于 must_fix 报文；**PASS 臂 `density` 字段字符串 `f"{tc}/{ctx.wc}"` 形态不变**；mf 报文形不变。
- 缓存 JSON 增 `word_count` 字段并**移除 `transition_budget`**（加载时派生）；`version` 2→3；v3 缓存缺 `word_count` → fail-closed 重算（禁止默认 0）；加载时用当前函数重算 budget。
- **缓存红线三例**：(a) cold→warm `transition_budget` 相等且 JSON `word_count == word_count_md(ch)`；(b) v3 缓存删 `word_count` → 重算；(c) 污染缓存 `transition_budget` + monkeypatch CAP → warm load 用当前函数纠正。
- **bump 义务**：`_deterministic_precompute` 任一输入产生函数（`word_count_md_text`、`strip_narrative_body` 及其调用链 `split_frontmatter`/`strip_scene_markers`、`count_transition_words`、`segment_paragraphs`）变更 ⇒ bump `version`（在 `_deterministic_precompute` docstring 与 `tests/unit/pipeline/test_review_checklist_precompute.py` 的 version 测试注释登记）。
- **exact-cap 测试须 check 级断言**：wc=3000、tc=3 → `checks` 中 `G4.transition` 行 `s=="PASS"` 且 `must_fix` 无 `G4.transition:` 前缀（整体 gate 因 PRE/POST 缺失仍 FAIL）；tc=4 臂用替换 filler **保持 wc=3000**；测试内断言 `word_count_md(ch) == 3000`。
- **散文分面措辞**：评审面（`shenbi-review-group-craft/SKILL.md:237`）保留「计数 ≥ 预算即 ERROR」；草写面（`shenbi-chapter-drafting/anti-ai-reference.md:22`）**不写「预算由框架注入」、不写退役公式字面**。
- 散文副本六处同批清偿：`SKILL.md:237`、`anti-ai-reference.md:22`、`docs/framework/gates.md:61`（删除 `:931` 行号引用）、`docs/framework/style-directives.md:34`、`docs/framework/gate-calibration-proposals.md:64`、`tests/fixtures/gate-power/README.md:92`；`review_checklist.py:388-390` 注释同步。
- **fixture 豁免**：`tests/fixtures/audits/chapter-1-anti-ai.md:16` 是 2026-10-26 真实审计输出（G0.9 禁改）——不触碰。
- **pin 扩面**：`src/` 内 `(floor|ceil)\(` 行含 `/ ?1000`、或 `max(5,` 与 `// ?1000` 同式 → 仅允许单源模块；已退役注释按 **file+pattern** 白名单；并断言 `_check_transitions` 内出现 `transition_first_fail_count(`。
- 删除 `review_checklist.py:60` 的 `import math`（F401）；`ReviewChecklist.word_count: int = 0` 默认值（`test_review_checklist.py` 6 处手工构造：`:103/:121/:141/:386/:387/:400`）。
- **L3**：本批是谓词重构非门标定，不做 CAP 重标定（#118 裁定面）；G4.transition 真实 firing 0.00 属既有裕度。
- 测试写法：`lint_helper_usage.py:43` 负向后视不含「勿」——用「不要自行计算」；目标词不出现在其后 12 字符内。
- 框架纯度：gate 检查器纯函数无 I/O 副作用；无 `print()`；`pathlib`；commit 只用 conventional 前缀。

**测试层级**：T1（unit）。**fixture 真实性**：既有 `tests/fixtures/chapter-2-draft.md` 由 `_project` 复用；exact-cap/wc=0 等为结构构造输入（G0.9 允许结构输入内联，非伪造技能产物）。

---

### Task 1: 双同源谓词＋门消费＋缓存 v3＋散文清偿（infra）

**Files:**
- Modify: `src/shenbi/gates/g4/chapter_drafting.py`（顶部加 `import math`；常量后新增两函数；`_check_transitions` 改谓词）
- Modify: `src/shenbi/pipeline/review_checklist.py`（删 `import math`；dataclass `word_count`；`_deterministic_precompute` 消费函数＋返回 `word_count`；`_build_checklist` 传 `word_count`；cache load/write；`:388-390` 注释）
- Modify: `tests/unit/gates/g4/test_transition_cap_single_source.py`（关系/边界/exact-cap/源码 pin）
- Modify: `tests/unit/pipeline/test_review_checklist_precompute.py`（version 断言、wc=0、hypothesis、缓存三例）
- Modify: `skills/shenbi-review-group-craft/SKILL.md:237`、`skills/shenbi-chapter-drafting/anti-ai-reference.md:22`、`docs/framework/gates.md:61`、`docs/framework/style-directives.md:34`、`docs/framework/gate-calibration-proposals.md:64`、`tests/fixtures/gate-power/README.md:92`

**Interfaces:**
- Consumes: `TRANSITION_CAP_PER_1000 = 1.0`（chapter_drafting.py:970）、`word_count_md_text`（gates/shared.py:476）、`count_transition_words`（gates/shared.py:927）
- Produces:
  - `transition_first_fail_count(wc: int) -> int`
  - `transition_review_budget(wc: int) -> int`
  - cache v3 schema：`word_count: int` 落盘、`transition_budget` 移除（加载派生）

**复杂度**: infra ｜ **test_kind**: regression_guard（行为保持重构；无红相的恒真性质已按 spec 自认）

- [ ] **Step 1: 写门侧失败测试（红）**

在 `tests/unit/gates/g4/test_transition_cap_single_source.py` 追加测试函数；**新 import 必须合并进文件顶部既有 import**（扩展 `:9` 的 `from shenbi.gates.g4.chapter_drafting import TRANSITION_CAP_PER_1000` 为多行并追加 `g4_chapter_drafting`/`transition_first_fail_count`/`transition_review_budget`；顶部补 `word_count_md`、`json`、`subprocess`、`Path` 若缺），**不得在函数后追加 import**（E402/F811 会红 `just check`）：

```python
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
```

（`test_no_literal_formula_copies_outside_single_source` 不在此步——它要求 `src/` 已无 review 侧公式副本，必须等 Step 7 完成后加入，见 Step 7(c)。）

- [ ] **Step 2: 跑测试确认红**

Run: `uv run pytest tests/unit/gates/g4/test_transition_cap_single_source.py -v`
Expected: FAIL with `ImportError: cannot import name 'transition_first_fail_count'`

- [ ] **Step 3: 实现门侧（绿的最小实现）**

`src/shenbi/gates/g4/chapter_drafting.py` 顶部 import 区加：

```python
import math
```

在 `TRANSITION_CAP_PER_1000 = 1.0`（:970）之后加：

```python
def transition_first_fail_count(wc: int) -> int:
    """First transition-word count that fails the G4 density cap.

    Exact first-failing count for ``density > TRANSITION_CAP_PER_1000``:
    ``count > CAP * max(wc, 1) / 1000`` iff ``count >= floor(...) + 1``.
    Spec #127: single source with ``transition_review_budget``.
    """
    return math.floor(TRANSITION_CAP_PER_1000 * max(wc, 1) / 1000) + 1


def transition_review_budget(wc: int) -> int:
    """Review-side transition budget (first-failing count, #119 conservative margin).

    ``ceil(CAP * max(wc, 1) / 1000)`` — equals the gate first-fail count except
    at exact-thousand wc for CAP=1.0, where it is one smaller (spec #119 T2
    conservative-by-one adjudication). Spec #127: single source with
    ``transition_first_fail_count``.
    """
    return math.ceil(TRANSITION_CAP_PER_1000 * max(wc, 1) / 1000)
```

`_check_transitions` 内把：

```python
    _density = tc / max(ctx.wc, 1) * 1000
    if _density > TRANSITION_CAP_PER_1000:
```

改为：

```python
    _density = tc / max(ctx.wc, 1) * 1000
    if tc >= transition_first_fail_count(ctx.wc):
```

（`_density` 保留给 must_fix 报文 `:1001`；PASS 臂 `"density": f"{tc}/{ctx.wc}"` 不动。）

- [ ] **Step 4: 跑测试确认绿**

Run: `uv run pytest tests/unit/gates/g4/test_transition_cap_single_source.py -v`
Expected: PASS（含既有 `test_cap_constant_pinned` / `test_no_bare_copies_outside_single_source` / `test_density_caliber_recaptured`）

- [ ] **Step 5: 写评审侧失败测试（红）**

`tests/unit/pipeline/test_review_checklist_precompute.py`：

(a) 三处 `version == 2` 改 `3`（`:43`、`:61`、`:63` 的断言；`:43`/`:61` 注释改为 `# spec #127 v3 bump`）。

(b) 追加测试函数；**新 import 合并进文件顶部既有 import**（`json`/`os`/`Path`/`pytest` 保持现状——`os` 继续在测试内局部导入；`hypothesis`、`transition_first_fail_count`/`transition_review_budget` 加到顶部，**`word_count_md` 在 `:9` 已有则复用、不得重复（F811）**；不得在函数后追加 import）：

```python
def test_wc_zero_budget_is_one(tmp_path: Path) -> None:
    chapters = tmp_path / "chapters"
    chapters.mkdir()
    (chapters / "chapter-1.md").write_text("---\n---\n\n", encoding="utf-8")
    cl = generate_review_checklist(tmp_path, 1)
    assert cl.transition_budget == 1
    assert transition_review_budget(0) == 1
    assert transition_first_fail_count(0) == 1


@given(st.integers(min_value=0, max_value=30000))
def test_review_budget_never_exceeds_gate_first_fail(wc: int) -> None:
    assert transition_review_budget(wc) <= transition_first_fail_count(wc)


def test_warm_cache_recomputes_budget_from_word_count(tmp_path: Path) -> None:
    _project(tmp_path)
    cold = generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    assert data["word_count"] == word_count_md(tmp_path / "chapters" / "chapter-2.md")
    assert "transition_budget" not in data
    mtime_before = cache.stat().st_mtime
    warm = generate_review_checklist(tmp_path, 2)
    assert warm.transition_budget == cold.transition_budget
    assert cache.stat().st_mtime == mtime_before  # warm load 不重写缓存


def test_v3_cache_missing_word_count_regenerates(tmp_path: Path) -> None:
    _project(tmp_path)
    generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    del data["word_count"]
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    import os

    src = tmp_path / "chapters" / "chapter-2.md"
    older = src.stat().st_mtime - 100
    os.utime(src, (older, older))
    cl = generate_review_checklist(tmp_path, 2)
    on_disk = json.loads(cache.read_text(encoding="utf-8"))
    assert "word_count" in on_disk
    assert "transition_budget" not in on_disk
    assert cl.transition_budget > 0


def test_warm_cache_recomputes_budget_with_current_cap(tmp_path: Path, monkeypatch) -> None:
    _project(tmp_path)
    generate_review_checklist(tmp_path, 2)
    cache = tmp_path / "context" / "review-checklist-2.json"
    data = json.loads(cache.read_text(encoding="utf-8"))
    data["transition_budget"] = 999  # 污染：warm path 若直读缓存即暴露
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    import os

    src = tmp_path / "chapters" / "chapter-2.md"
    older = src.stat().st_mtime - 100
    os.utime(src, (older, older))
    import shenbi.gates.g4.chapter_drafting as cd

    monkeypatch.setattr(cd, "TRANSITION_CAP_PER_1000", 2.0)
    cl = generate_review_checklist(tmp_path, 2)
    wc = word_count_md(src)
    assert cl.transition_budget == cd.transition_review_budget(wc)
    assert cl.transition_budget != 999
```

- [ ] **Step 6: 跑测试确认红**

Run: `uv run pytest tests/unit/pipeline/test_review_checklist_precompute.py -v`
Expected: FAIL（`version` 断言仍 2、缓存无 `word_count`、warm path 直读旧 budget）

- [ ] **Step 7: 实现评审侧＋缓存 v3**

`src/shenbi/pipeline/review_checklist.py`：

- 删除顶部 `import math`（:60）。
- `ReviewChecklist` 字段加：`word_count: int = 0`（放在 `transition_count` 之后）。
- **`version: int = 2` 改为 `version: int = 3`**（:105；同步 `:102-104` 字段注释：「v3 (spec #127): cache stores word_count and recomputes transition_budget on load; counting-caliber changes require a version bump」）。
- **bump 登记**：`_deterministic_precompute` docstring（:356-361）末尾加一句：「计数口径函数（word_count_md_text / strip_narrative_body 调用链 / count_transition_words / segment_paragraphs）变更须 bump version（spec #127）。」
- `_deterministic_precompute`（:362）把：

```python
    from shenbi.gates.g4.chapter_drafting import TRANSITION_CAP_PER_1000
```

改为：

```python
    from shenbi.gates.g4.chapter_drafting import transition_review_budget
```

并把：

```python
    transition_budget = math.ceil(TRANSITION_CAP_PER_1000 * max(wc, 1) / 1000)
```

改为：

```python
    transition_budget = transition_review_budget(wc)
```

返回 dict（:407-412）加键：

```python
        "word_count": wc,
```

- `_build_checklist`（:289）构造加（**在 `return ReviewChecklist(...)` 实参表内**）：

```python
    return ReviewChecklist(
        chapter=chapter,
        word_count=precompute["word_count"],
        # ... 其余字段保持原样
    )
```

- cache write（:177-192）：把 `"transition_budget": checklist.transition_budget,` 替换为 `"word_count": checklist.word_count,`。
- cache load（:155-157）改为：

```python
data = json.loads(cache_path.read_text(encoding="utf-8"))
if data.get("version") == ReviewChecklist(chapter=chapter).version:
    if "word_count" in data:
        from shenbi.gates.g4.chapter_drafting import transition_review_budget

        data["transition_budget"] = transition_review_budget(data["word_count"])
        return ReviewChecklist(**data)
    log.info("review_checklist_cache_word_count_missing", chapter=chapter)
else:
    log.info(
        "review_checklist_cache_version_stale",
        chapter=chapter,
        cached_version=data.get("version"),
    )
```

- `:388-390` 注释改为：

```python
    # spec #127: 预算=评审侧首个失败计数，与门侧首个失败计数同源
    # （transition_review_budget / transition_first_fail_count 同模块；整千
    # wc 处预算小 1=#119 保守向）。max(wc,1) 护栏在单源函数内——wc=0
    # 退化态不产「零转折也 ERROR」假阳。
```

**(c) 加 pin 测试（在 Step 7 完成后；此时 `src/` 公式副本已清零）**——在 `tests/unit/gates/g4/test_transition_cap_single_source.py` 追加（`subprocess` 已在 `:6`、`REPO` 已在 `:13`，无需新增）：

```python
def test_no_literal_formula_copies_outside_single_source() -> None:
    out = (
        subprocess.run(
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
        .stdout.strip()
        .splitlines()
    )
    # 白名单 = (chapter_drafting.py, 退役注记 pattern)；其他文件任何命中即红。
    allowed_retired = "绝对阈 max(5, wc//1000) 退役"
    for ln in out:
        assert "chapter_drafting.py" in ln, ln
        if "max(5," in ln:
            assert allowed_retired in ln, ln
```

Run: `uv run pytest tests/unit/gates/g4/test_transition_cap_single_source.py -v`
Expected: PASS（含新 pin 测试）

- [ ] **Step 8: 跑评审侧测试确认绿**

Run: `uv run pytest tests/unit/pipeline/test_review_checklist_precompute.py tests/unit/pipeline/test_review_checklist.py -v`
Expected: PASS（含既有 6 处手工构造与 mtime 测试）

- [ ] **Step 9: 散文/文档六处清偿**

- `skills/shenbi-review-group-craft/SKILL.md:237` 第 4 条改为：

```
4. 转折词密度 — 读注入 `transition_count`，**计数 ≥ 预算即 ERROR**；预算为评审侧首个失败计数，且 ≤ 门侧首个失败计数（可能小 1，保守向），以注入值为准，不要自行计算
```

- `skills/shenbi-chapter-drafting/anti-ai-reference.md:22` 改为：

```
转折词预算与 G4 同源（spec #127 密度口径）：`TRANSITION_CAP_PER_1000` 由 G4 单源导出；以下词合计 ≥ 预算即 ERROR（预算=评审侧首个失败计数）；起草侧不要自行计算，旧绝对阈口径已退役。
```

- `docs/framework/gates.md:61` 的「门限 1/1000（chapter_drafting.py `max(5, wc//1000)`，:931 注释自认 relaxed for automated gen）」改为「门限 1/1000（`chapter_drafting.py` 的 `TRANSITION_CAP_PER_1000` 定义处；阈值单源见 spec #127）」。
- `docs/framework/style-directives.md:34` 的「然/不过/此时/突然/终于/于是 ≤ `max(5, 章字数//1000)`」改为「然/不过/此时/突然/终于/于是 ≤ `TRANSITION_CAP_PER_1000` 密度口径（见 `docs/framework/gates.md`）」。
- `docs/framework/gate-calibration-proposals.md:64` 的「中位 0 vs 阈值 max(5, wc//1000)=5」改为「中位 0 vs 当时绝对阈=5（已退役；现为 `TRANSITION_CAP_PER_1000` 密度口径）」。
- `tests/fixtures/gate-power/README.md:92` 的「转折词全章计数 > max(5, wc//1000)」改为「转折词全章密度 > `TRANSITION_CAP_PER_1000`」。

- [ ] **Step 10: 暂存改动（先于门禁）**

`just check` 的生成物 diff 检查（`git diff --exit-code -- docs/framework/ skills/` 等）要求改动已暂存——先 `git add` 全部路径（#126 先例：先暂存/提交再跑门禁）：

```bash
git add src/shenbi/gates/g4/chapter_drafting.py src/shenbi/pipeline/review_checklist.py \
  tests/unit/gates/g4/test_transition_cap_single_source.py \
  tests/unit/pipeline/test_review_checklist_precompute.py \
  skills/shenbi-review-group-craft/SKILL.md skills/shenbi-chapter-drafting/anti-ai-reference.md \
  docs/framework/gates.md docs/framework/style-directives.md \
  docs/framework/gate-calibration-proposals.md tests/fixtures/gate-power/README.md
```

- [ ] **Step 11: 全量门禁＋spec 判据 grep**

Run: `just check`
Expected: EXIT=0（lint/type/生成物/两段 pytest 全绿）

Run: `git grep -n "TRANSITION_CAP_PER_1000" src/`
Expected: 仅 `chapter_drafting.py`（定义＋两函数＋门消费）；`review_checklist.py` 已改为 import 函数、不再命中常量

Run: `git grep -rn "max(5," src/ docs/framework/ skills/ tests/fixtures/gate-power/README.md`
Expected: 仅 `chapter_drafting.py` 的退役注记（白名单）；无其他文件命中

- [ ] **Step 12: Commit**

```bash
git commit -m "fix: spec #127 转折谓词单源（双同源表达式＋缓存 wc 传导＋散文副本清偿）"
```

---

## AC 覆盖表

| AC（spec §2） | Task | 测试/证据 |
|---|---|---|
| AC1 T1 判据全绿 | Task 1 Step 4/8/11 | 门/评审测试＋`just check`＋两条 spec 判据 grep |
| AC2 行为差分＝零 | Task 1 Step 1/3 | `test_first_fail_and_budget_relation`、`test_exact_thousand_boundaries`、`test_wc_zero_budget_is_one`、exact-cap 两臂、既有边界表 |
| AC2 缓存重算/缺字段传导 | Task 1 Step 5/7 | 缓存红线三例（含 schema-removal 与 warm-path 钉） |
| AC3 `just check` 全绿 | Task 1 Step 11 | 命令输出 |

## Self-Review

- **Spec coverage**：spec §1 T1 的 8 个 bullet 均映射到 Task 1 Step 3/7/9/11；§2 三条 AC 全在覆盖表；§4 ④①-⑥ 对应 Step 1（exact-cap/relation）、Step 7(c)（pin）、Step 5（缓存）、Step 9（散文）；无遗漏。
- **Placeholder scan**：无 TBD/「类似 Task N」；每步含真实代码/命令/期望输出。
- **Type consistency**：`transition_first_fail_count(wc: int) -> int`、`transition_review_budget(wc: int) -> int` 在 Task 1 Step 1/3/5/7 一致；缓存键 `word_count` 在写/读/断言一致。
