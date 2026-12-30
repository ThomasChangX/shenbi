# Spec #126 · `_complete_chapter` 检查点槽守卫 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 默认配置下，章节完成时若槽内已有待决检查点（同轮内升起的 resonance_pending ESCALATION），`_complete_chapter` 保留该检查点而不是用 PER_CHAPTER 盲覆写。

**Architecture:** 在 `_complete_chapter` 的 `per_chapter_review_enabled` 支内、`set_checkpoint(PER_CHAPTER)` 之前加一行槽守卫：`is_at_checkpoint(state)` 为真则 `log.warning("per_chapter_deferred_by_checkpoint", chapter=…, checkpoint=…)` 并 `return True`（游标已推进，章完成语义不变；人审裁决既有检查点后 resume 继续）。复用既有 `is_at_checkpoint` 谓词与 #125 规则 4 的「待决则扣住、log、返回 True」惯用法，无新建机制。`per_chapter_review_enabled=False` 支不变（仍 `return False`）。

**Tech Stack:** Python 3.11 · structlog · pytest（`monkeypatch` 钉日志事件）· `just check`（仓库门禁）。

## Global Constraints

- 守卫位置**承重**：必须在 `state.chapter_loop.current_chapter`/`step_index` 游标推进（`chapter_loop.py:2540-2542`）**之后**、`set_checkpoint(PER_CHAPTER)`（`:2545`）**之前**，且在 `if state.chapter_loop.per_chapter_review_enabled:`（`:2544`）**支内**——放游标前会 livelock（`run_chapter_step` 在 `step_index >= len(CHAPTER_STEPS)` 时直接 `return True` 不推进，`:4102-4103`）；放支外会改 `--auto` 语义。
- **不做多槽、不做检查点排队**（用户裁定，spec §0）。
- `per_chapter_review_enabled=False` 支必须保持 `return False` 且不清除既有待决。
- 测试**直调** `cl._complete_chapter`（模块属性访问，不新增 `from … import _complete_chapter`，避免 `tests/private_imports_baseline.txt` 增量）；经 `run_chapter_step` 进入时 `step_index >= len` 直接 `return True`、与修复同态，不构成 HEAD 红。
- 测试显式钉 `state.chapter_loop.per_chapter_review_enabled is True`（判别力前提；`PipelineState.default` 缺省 True，`state.py:218`）。
- 无 `print()`；日志走 structlog（`log.warning`）。禁 `git add -A` / `git add .`——commit 显式列路径。
- fixture 纪律：本 task 为**结构性单测**（tmp_path 构造输入 + 既有 `PENDING_REPORT` 常量），符合 AGENTS.md Testing 末段（G0.9 禁的是伪装真实产物，不禁止结构性输入）。
- 测试层级：**T1**（pipeline 单元级，非 T2/T3 链路）。
- 判据：`just check` 全绿（阶段 7 统一跑全量；task 内先跑聚焦命令）。

---

### Task 1: `_complete_chapter` 槽守卫（infra）

**复杂度:** infra（`src/shenbi/pipeline/` 在 §Profile·infra 清单——协调者亲自实现，不分派）
**test_kind:** tdd_red_green（主用例 HEAD 红→修复绿）；两条回归钉为 characterization（行为保持：HEAD 即绿、修复后必须保持绿；不适用阶段 7 的 `regression_guard` 撤修复回撤义务——撤掉槽守卫它们仍绿）

**Files:**
- Modify: `src/shenbi/pipeline/chapter_loop.py:69`（machine import 追加 `is_at_checkpoint`）
- Modify: `src/shenbi/pipeline/chapter_loop.py:2469-2473`（docstring 返回值契约）
- Modify: `src/shenbi/pipeline/chapter_loop.py:2544-2554`（`per_chapter_review_enabled` 支内加槽守卫）
- Modify: `tests/pipeline/test_routing_semantics_guards.py:13-20`（import 区追加 `import pytest`）
- Test: `tests/pipeline/test_routing_semantics_guards.py:58-75`（扩展既有用例）＋同文件新增两条回归钉

**Interfaces:**
- Consumes:
  - `is_at_checkpoint(state: PipelineState) -> bool` — `src/shenbi/pipeline/machine.py:155-157`（`state.pending_checkpoint.type != CheckpointType.NONE`）。
  - `set_checkpoint(state, checkpoint_type: CheckpointType, chapter: int | None = None, artifact: str | None = None, context: str | None = None, options: list[str] | None = None) -> None` — `machine.py:69-87`。
  - `state.chapter_loop.per_chapter_review_enabled: bool` — `state.py:218`（缺省 `True`）。
  - `CheckpointType.ESCALATION` / `CheckpointType.PER_CHAPTER` / `CheckpointType.NONE` — `state.py`（经 `shenbi.pipeline.state` 导出）。
  - `tests/pipeline/test_routing_semantics_guards.py::PENDING_REPORT` 既有测试常量（「待人机复核 (resonance_pending)」共振报告文案，`test_routing_semantics_guards.py:22-29`；**不是** `chapter_loop` 属性）。
- Produces:
  - `_complete_chapter(state: PipelineState, chapter: int) -> bool`（签名不变；语义：`True` = 需要人审——新升 PER_CHAPTER **或** 保留既有待决检查点；`False` = auto 推进）。
  - structlog 事件 `per_chapter_deferred_by_checkpoint`，字段 `chapter: int`、`checkpoint: str`（`CheckpointType.value`）。

- [ ] **Step 1: 先写失败测试（扩展既有用例 + 两条回归钉）**

在 `tests/pipeline/test_routing_semantics_guards.py` 中：

(a) 先在 import 区（`from pathlib import Path` 之后）加 `import pytest`（测试签名注解需要；缺了 ruff F821 / basedpyright strict 会红）。把既有用例 `test_resonance_pending_blocks_chapter_completion`（`:58-75`）签名扩为 `(tmp_path: Path, monkeypatch: pytest.MonkeyPatch)`，在函数体开头加日志 spy（记录级别，用于判别 `log.warning`），并在既有断言后追加「穿过 `_complete_chapter`」的断言：

```python
def test_resonance_pending_blocks_chapter_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The per-chapter checkpoint must not rise silently over an
    unevaluatable hard gate — routing raises ESCALATION for adjudication,
    and chapter completion must retain it (spec #126).
    """
    seen: list[tuple[str, str, dict[str, object]]] = []
    for level in ("info", "warning", "error"):
        monkeypatch.setattr(
            cl.log, level, lambda event, _l=level, _s=seen, **kw: _s.append((_l, event, kw))
        )

    report = tmp_path / "audits" / "chapter-2-resonance.md"
    report.parent.mkdir(parents=True)
    report.write_text(PENDING_REPORT, encoding="utf-8")

    state = PipelineState.default(str(tmp_path))
    assert state.chapter_loop.per_chapter_review_enabled is True  # spec #126: discriminator
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    cl._parse_and_persist_resonance(state, tmp_path, 2, source="serial_step")
    assert state.pending_checkpoint.type == CheckpointType.NONE  # parsing alone does not block

    cl.route_revision_after_resonance(state, tmp_path, 2)
    cp = state.pending_checkpoint
    assert cp is not None and cp.type == CheckpointType.ESCALATION, cp
    assert "resonance_pending" in (cp.context or "") or "待人机复核" in (cp.context or "")

    # spec #126: chapter completion must not overwrite the pending hard gate.
    result = cl._complete_chapter(state, 2)
    assert result is True
    cp = state.pending_checkpoint
    assert cp.type == CheckpointType.ESCALATION, cp
    assert "resonance 硬门" in (cp.context or "")
    assert state.chapter_loop.current_chapter == 3
    assert state.chapter_loop.step_index == 0

    deferred = [(lvl, kw) for lvl, ev, kw in seen if ev == "per_chapter_deferred_by_checkpoint"]
    assert len(deferred) == 1
    assert deferred[0][0] == "warning"  # spec T1 pins log.warning，info 不算
    assert deferred[0][1]["chapter"] == 2
    assert deferred[0][1]["checkpoint"] == CheckpointType.ESCALATION.value
```

(b) 同文件追加两条回归钉：

```python
def test_complete_chapter_sets_per_chapter_without_pending(tmp_path: Path) -> None:
    """Characterization (spec #126): the no-pending path keeps the exact HEAD
    behaviour — PER_CHAPTER with the generic completion context.
    """
    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    assert state.pending_checkpoint.type == CheckpointType.NONE

    result = cl._complete_chapter(state, 2)
    assert result is True
    cp = state.pending_checkpoint
    assert cp.type == CheckpointType.PER_CHAPTER
    assert "Chapter 2 complete" in (cp.context or "")
    assert state.chapter_loop.current_chapter == 3
    assert state.chapter_loop.step_index == 0


def test_complete_chapter_auto_mode_keeps_pending_and_returns_false(tmp_path: Path) -> None:
    """Characterization (spec #126): the per_chapter_review_enabled=False branch is
    unchanged — returns False and does not clear an existing pending
    checkpoint (the loop top stops on it, not this function).
    """
    from shenbi.pipeline.machine import set_checkpoint

    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    # _complete_chapter reads the chapter_loop copy (:2544); --auto syncs both
    # copies at cli.py:1105-1110. Set both to mirror the production state.
    state.chapter_loop.per_chapter_review_enabled = False
    state.config.per_chapter_review_enabled = False
    set_checkpoint(state, CheckpointType.ESCALATION, chapter=2, context="pending hard gate")

    result = cl._complete_chapter(state, 2)
    assert result is False
    cp = state.pending_checkpoint
    assert cp.type == CheckpointType.ESCALATION
    assert cp.context == "pending hard gate"
```

- [ ] **Step 2: 跑测试确认 HEAD 红（仅主用例红，回归钉绿）**

Run: `uv run pytest tests/pipeline/test_routing_semantics_guards.py -q`
Expected: `1 failed, 8 passed`（本文件现存 7 用例＋新增 2 回归钉=9）——失败为 `test_resonance_pending_blocks_chapter_completion`，断言处 `assert cp.type == CheckpointType.ESCALATION` 实际得到 `CheckpointType.PER_CHAPTER`（HEAD 盲覆写）。两条新增回归钉此时应已 PASS。

- [ ] **Step 3: 实现槽守卫 + docstring**

`src/shenbi/pipeline/chapter_loop.py:69`：

```python
from shenbi.pipeline.machine import is_at_checkpoint, save_state, set_checkpoint
```

`src/shenbi/pipeline/chapter_loop.py:2469-2473` docstring 改为：

```python
def _complete_chapter(state: PipelineState, chapter: int) -> bool:
    """Advance to the next chapter, optionally setting a per-chapter checkpoint.

    Returns True when a per-chapter checkpoint is set — or when a checkpoint
    raised earlier in the same orchestration round is still pending, it is
    retained as-is (the hard-gate adjudication takes precedence over the
    per-chapter review; spec #126) — False when automatic advancement is
    configured.
    """
```

`src/shenbi/pipeline/chapter_loop.py:2544-2554` 改为（片段为 `_complete_chapter` 函数体内代码；仓库 ruff≥0.17 会把 markdown 代码块顶格格式化，实施时按函数体内 4 空格缩进）：

```python
if state.chapter_loop.per_chapter_review_enabled:
    # spec #126: a checkpoint raised earlier in this orchestration round
    # (e.g. the resonance_pending ESCALATION from _wave_close_for_n) must
    # not be overwritten by the generic per-chapter review — the human
    # would lose the hard-gate adjudication request ("章节不得静默过关").
    # Cursor already advanced above; retain the pending checkpoint and
    # report "review needed" (same contract as setting PER_CHAPTER).
    if is_at_checkpoint(state):
        log.warning(
            "per_chapter_deferred_by_checkpoint",
            chapter=chapter,
            checkpoint=state.pending_checkpoint.type.value,
        )
        return True
    set_checkpoint(
        state,
        CheckpointType.PER_CHAPTER,
        chapter=chapter,
        context=(f"Chapter {chapter} complete. Review before proceeding to chapter {chapter + 1}."),
    )
    return True
return False
```

- [ ] **Step 4: 跑测试确认全绿**

Run: `uv run pytest tests/pipeline/test_routing_semantics_guards.py -q`
Expected: `9 passed`。

- [ ] **Step 5: 类型面核对**

Run: `uv run mypy src/shenbi/pipeline/chapter_loop.py` 且 `uv run basedpyright tests/pipeline/test_routing_semantics_guards.py src/shenbi/pipeline/chapter_loop.py`
Expected: both exit 0（无新增 error）。

- [ ] **Step 6: 同轮更新 spec-deviations + Commit（显式 pathspec）**

先在 `.superpowers/sdd/2026-12-01-spec126-chapter-complete-checkpoint-overwrite/spec-deviations.md` 追加 `### T1` 段（SDD 核心原则 4：commit 当轮即更新）：记录「PER_CHAPTER 不补升、人审 ESCALATION 时需覆盖逐章评审面（context 不提示）」与执行期发现的任何偏差。

```bash
git add src/shenbi/pipeline/chapter_loop.py tests/pipeline/test_routing_semantics_guards.py
git commit -m "fix: spec #126 — _complete_chapter 检查点槽守卫（保留同轮待决 ESCALATION）"
```

- [ ] **Step 7: 全量门禁（阶段 7 预演，本 task 收尾）**

Run: `just check`
Expected: 全绿（exit 0；两段 pytest 全过）。

## AC 覆盖表

| AC（spec §2） | Task | Test / 判据 |
|---|---|---|
| 1. T1 判据全绿 | T1 | 三个用例（主用例 + 两条回归钉）+ `just check` exit 0 |
| 2. 回放：默认配置＋resonance_pending → `_complete_chapter` 后待决＝escalation（HEAD 为 per-chapter） | T1 | `test_resonance_pending_blocks_chapter_completion`（Step 2 HEAD 红 → Step 4 绿，同断言两态可判别） |
| 3. 实弹验收（随用户令） | —（gated） | 不在本 plan：需真实续跑窗口；离线不可验（F947），实弹随用户令 |

## 风险与取舍

**以 spec §3 全文为准**（本段仅为执行提醒，不替代 spec）：

- 步调：多一次人审（与 #125 规则 4 同族）。
- PER_CHAPTER 被保留的 ESCALATION 挤掉后不补升；检查点 context 不提示「逐章评审已并入」——执行期在 `spec-deviations.md ### T1` 记录该人工动作与偏差。
- 范围外（spec §3 已登记，本 plan 不修）：步骤内升 ESCALATION 后循环继续跑下一步（队列空时；`per_chapter_review_enabled=False` 可静默过关）；`--auto` 自动提交路径静默清除带标记产物；bundle 双待决单槽覆写；ESCALATION reject 不重评不重做；决议面反馈跨章/死键。
