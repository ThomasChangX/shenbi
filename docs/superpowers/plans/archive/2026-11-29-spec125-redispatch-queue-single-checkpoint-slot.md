# Spec #125 重派队列单检查点槽 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **本仓 §Profile·infra 分流：两个 task 全部触及 `src/shenbi/pipeline/`（infra 模块），由协调者亲自实现（TDD），不分派 implementer；每个 task commit 后仍走 fresh-context 审查（audit-T<N>.md）。**

**Goal:** 让重派队列的一次排空至多处理到一个「事件」（升检查点或失败），使每条升检查点条目各得一次人审、settle 永不在其因果前驱落地之前重算、步骤内升起的 ESCALATION 不被重派重升覆写；并让人审经 `pipeline status` 看到待决文案与队列。

**Architecture:** 全部改动落在既有执行器 `cli._execute_pending_re_dispatches`（唯一消费点，src 内唯一调用方 `cli.py:527`）与 `cli.cmd_status`：入口加槽守卫、按 `DERIVED_TRUTH_MAP` 声明次序做组内归一、批内升检查点／失败后整批顺延（条目带 `deferred_reason` 键，`state.py` 序列化原样 round-trip）、队列按原下标重建；不新建机制、不改队列格式、不加 FAIL 门。测试走公开 seam（`cli.cmd_next` 排空＋`cli.cmd_review` 裁决，仅打桩 LLM／G4／`run_chapter_step`），钩子已启动格走子进程 driver。

**Tech Stack:** Python 3.11+（`requires-python = ">=3.11"`；CI 矩阵 3.11／3.12，本地 3.12）、pytest（`uv run pytest`）、structlog、既有 `crash_recovery.register_emergency_handlers` 退出钩子、`tests/support/redispatch_exit_driver.py` 子进程 driver。

**Spec:** `docs/superpowers/specs/2026-11-29-spec125-redispatch-queue-single-checkpoint-slot.md`（r3.5，main `e1ecc698`）。

## Global Constraints（逐字取自 spec「实现约束／观测／术语」——每个 task 隐含遵守）

- 执行器 docstring（`cli.py:269-276`）同步返回值语义——True＝已执行或被待决检查点扣住
- 升检查点调用保持现有 `context` 实参不变（`cli.py:405-408`／`:421-424`——协调者原型漏传，专家席实测发现）
- 失败反馈文案（含「阻断原因」子句）一字不改——原型简写文案实测使 2 个既有用例转红
- ESCALATION context 的追加句不得与现文句号重复（原型实测出现「。。」）
- `dispatch_skill(` 调用点留在本函数内（`tests/unit/pipeline/test_spec83_stale_declarations.py::test_settle_dispatch_sites_all_guarded`）
- 观测：`re_dispatch_deferred` INFO（点名顺延的 skill@chapter 列表与原因）；`re_dispatch_causal_reordered` INFO（点名被重排的组）；槽守卫命中 WARNING `re_dispatch_deferred_by_checkpoint`；ESCALATION context 在现文之后追加一句，点名**全部**顺延条目——升检查点条目「将在队列排空后各自提请人审」、其余「将在队列排空后执行」
- 顺延条目被执行时清除 `deferred_reason`；入队去重（按 skill＋chapter）不受该键影响；`pending_re_dispatches` 的序列化原样保留额外键（`state.py:413`／`:495`）
- 返回值契约不变：src 内唯一调用方 `cli.py:527`
- 「升检查点条目」＝`shenbi-state-settling@N`（→ `STATE_SETTLE`）、`shenbi-chapter-planning@N`（→ `CHAPTER_MEMO`），章号非空；「同组」＝`checkpoint_type` 与 `chapter` 两个既有键都相同
- 规则 3 按 `checkpoint_type` 取表、再按 skill 取下标；不在该表内的条目下标记 −1
- 槽守卫置于空队列早退（`cli.py:277-278`）**之后**，不得放在之前
- 逐条次序：unknown 类型检查 → 顺延判定（规则 1）→ 失败顺延判定（规则 2）→ 既有逐条逻辑
- 测试落点：公开 seam；照 `tests/pipeline/test_staging_checkpoint_commit_alarms.py` 的 spy 写法；不借模块属性访问规避私有导入 lint、不 `--update` `tests/private_imports_baseline.txt`；槽守卫直调用例落在基线内文件 `tests/unit/pipeline/test_queue_re_dispatch_gate.py`；钩子已启动格走子进程 driver（扩展 `tests/support/redispatch_exit_driver.py`）——进程内 `_emergency_cleanup` 受单次闩影响
- `cmd_status` 增 `checkpoint_context`（待决检查点的 context）与 `pending_re_dispatches`（每条 skill／chapter／attempts／deferred_reason，缺值取 null）；既有键不动
- 域约束：禁止真实 LLM 派发（`shenbi-dispatch`／`pipeline init|resume|review` 不用于验证）；`deps.json` 等生成物禁手改；全部 commit 显式列文件路径（禁 `git add -A`／`git add .`）
- 命令一律 `uv run ...`／`just`（与 CI 同构）；门禁 `just check`

---

## 文件结构

| 文件 | 动作 | 职责 |
|---|---|---|
| `src/shenbi/pipeline/cli.py` | 修改 | 执行器批语义（规则 1–5）＋`cmd_status` 两个新键 |
| `tests/pipeline/test_spec125_redispatch_batch_semantics.py` | 新建 | 公开 seam 的批语义用例（(a)(b)(b′)(c)(d)(e)(f)(g)(h)(i)） |
| `tests/unit/pipeline/test_queue_re_dispatch_gate.py` | 修改 | 槽守卫直调用例（基线内文件） |
| `tests/support/redispatch_exit_driver.py` | 修改 | 新增 `run2` 模式（两条目＋可选 `unsaved:on`） |
| `tests/pipeline/test_spec125_redispatch_defer_exit_chain.py` | 新建 | 子进程格：(a) 退出钩子四格＋(j) 保存时态一致性 |
| `tests/unit/pipeline/test_cli.py` | 修改 | `TestStatusCommand` 增两键用例；`TestReDispatchRetryCap::test_failed_entry_dropped_after_retry_cap` 先清槽 |
| `tests/pipeline/test_checkpoint_chapter_mismatch_guard.py` | 修改 | 两个 mismatch redo 用例先清槽 |
| `tests/pipeline/test_review_reject.py` | 修改 | `test_per_chapter_reject_queues_settle_redispatch_with_staging` 先清槽 |

回归面（每次 task 收尾跑；清单＝专家席扫描的 17 文件＋两个新 spec125 测试文件）：

```bash
uv run pytest tests/unit/pipeline/test_cli.py tests/unit/pipeline/test_queue_re_dispatch_gate.py \
  tests/unit/pipeline/test_audit_routed_settle_redispatch.py tests/integration/test_spec83_stale_chain.py \
  tests/unit/pipeline/test_spec83_stale_declarations.py tests/pipeline/test_redispatch_g4_and_draft_precheck.py \
  tests/pipeline/test_checkpoint_chapter_mismatch_guard.py tests/pipeline/test_review_reject.py \
  tests/unit/pipeline/test_review_reject_scoping.py tests/pipeline/test_redispatch_exit_cleanup_chain.py \
  tests/pipeline/test_staging_checkpoint_commit_alarms.py tests/unit/pipeline/test_drift_escalation_propagation.py \
  tests/unit/pipeline/test_escalation_pipeline_target_routing.py tests/unit/pipeline/test_chapter_loop.py \
  tests/unit/tools/test_regen_reset.py tests/pipeline/test_crash_recovery.py \
  tests/pipeline/test_private_imports_lint.py tests/pipeline/test_spec125_redispatch_batch_semantics.py \
  tests/pipeline/test_spec125_redispatch_defer_exit_chain.py -p no:cacheprovider -q --no-cov -p no:xdist
```

---

### Task 1: 执行器批语义（规则 1–5）

`复杂度: infra`（触及 `src/shenbi/pipeline/`——协调者亲自实现）· `test_kind: tdd_red_green`

**Files:**
- Create: `tests/pipeline/test_spec125_redispatch_batch_semantics.py`
- Create: `tests/pipeline/test_spec125_redispatch_defer_exit_chain.py`（子进程格）
- Modify: `tests/support/redispatch_exit_driver.py`（新增 `run2` 子命令；既有 `run`／`review` 不动）
- Modify: `tests/unit/pipeline/test_queue_re_dispatch_gate.py`（末尾追加 `TestSlotGuard`；导入增 `cli`／`set_checkpoint`）
- Modify: `src/shenbi/pipeline/cli.py:268-477`（`_execute_pending_re_dispatches`）＋在 `:267` 之后插入五个模块级助手
- Modify（既有用例随规则 4 调整）: `tests/pipeline/test_checkpoint_chapter_mismatch_guard.py:117-185`、`tests/pipeline/test_review_reject.py:269-322`、`tests/unit/pipeline/test_cli.py:1127-1158`

**Interfaces:**
- Consumes（既有，签名不变）: `cli._execute_pending_re_dispatches(state: PipelineState, project_dir: Path) -> bool`；`crash_recovery.register_emergency_handlers(project_dir: Path, state: PipelineState) -> None`（公开，`crash_recovery.py:61`）；`cli.save_state`（cli 模块级公开名，`cli.py:36` 自 machine 导入——`cmd_next` 与循环顶都经模块全局名调用，故可被子进程 driver 替换）；`machine.is_at_checkpoint(state) -> bool`；`cli.DERIVED_TRUTH_MAP: dict[str, list[tuple[str, str]]]`；`cli._REDO_RE_DISPATCH: dict[str, tuple[str, str]]`；`cli.RE_DISPATCH_RETRY_CAP = 3`；`cli._redispatch_step(skill) -> ChapterStep`；`chapter_loop._raise_staging_checkpoint(state, step, chapter, project_dir, *, checkpoint_type=None, artifact=None, context=None) -> None`（函数内既有局部导入）
- Produces（Task 2 与测试依赖）: 模块级 `DEFERRED_BY_RAISE = "checkpoint_raised"`、`DEFERRED_BY_FAILURE = "prior_failure"`；`_re_dispatch_tag(entry: dict[str, Any]) -> str`（`"<skill>@ch<chapter>"`）；队列条目新键 `deferred_reason`（序列化 round-trip）；日志事件 `re_dispatch_deferred_by_checkpoint`（WARNING）、`re_dispatch_causal_reordered`（INFO，字段 `groups: list[str]`）、`re_dispatch_deferred`（INFO，字段 `entries: list[str]`，每项 `"<skill>@ch<chapter>[<deferred_reason>]"`）；ESCALATION `context` 追加句「已顺延的升检查点条目 … 将在队列排空后各自提请人审；已顺延条目 … 将在队列排空后执行。」；执行器返回值语义 True＝已执行或被待决检查点扣住；driver 子命令 `run2 <project_dir> <first:settle|memo> <second:settle|memo> <hook:on|hook:off> <unsaved:on|unsaved:off> <marker>`（`first`／`second` 只用于命令形状，队列由测试落盘）

- [ ] **Step 0: 记录 BASE**

```bash
git rev-parse HEAD   # 记入 progress.md 阶段 6 ledger：Task 1 BASE
```

- [ ] **Step 1: 写公开 seam 的失败测试**（新建 `tests/pipeline/test_spec125_redispatch_batch_semantics.py`）

```python
"""Spec #125: one checkpoint per queue drain — batch semantics of the re-dispatch queue.

Public seams only (zero private imports):
- ``cli.cmd_next`` performs the loop-top drain (``cli.py:525-530``). ``chapter_loop.run_chapter_step``
  (public) is stubbed to "at checkpoint", so the loop returns right after the queue and the state
  stays a genuine CHAPTER_LOOP state (``_chapter_mismatch`` keeps its meaning).
- ``cli.cmd_review`` decides the raised checkpoint — the public entry for reject / modify / approve.
- LLM dispatch and the structural gate are stubbed on their PUBLIC module attributes
  (``dispatch_helper.dispatch_skill``, ``cli.run_gate_g4``), as tests/support/redispatch_exit_driver.py does.
Scripted facts: a settle records the chapter text it computed from; a revision rewrites the
chapter text; derived-truth re-syncs record the live truth they read — "computed on the committed
text" is assertable.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from shenbi.pipeline import chapter_loop, cli, dispatch_helper
from shenbi.pipeline.machine import load_state, save_state, set_checkpoint
from shenbi.pipeline.state import (
    ChapterState,
    CheckpointData,
    CheckpointType,
    PipelinePhase,
    PipelineState,
)


# ----------------------------------------------------------------- helpers (alarms-file spy pattern)
def _spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, object]]]:
    seen: list[tuple[str, dict[str, object]]] = []
    for level in ("info", "warning", "error"):
        monkeypatch.setattr(cli.log, level, lambda event, _s=seen, **kw: _s.append((event, kw)))
    return seen


def _events(seen: list[tuple[str, dict[str, object]]], name: str) -> list[dict[str, object]]:
    return [kw for ev, kw in seen if ev == name]


def _entry(skill: str, chapter: int | None, cp: str = "per-chapter", **kw: Any) -> dict[str, Any]:
    return {
        "skill": f"shenbi-{skill}",
        "checkpoint_type": cp,
        "chapter": chapter,
        "feedback": None,
        **kw,
    }


def _project(
    tmp_path: Path,
    queue: list[dict[str, Any]],
    *,
    drafts: tuple[int, ...] = (1, 2),
    current_chapter: int = 1,
    pending: tuple[CheckpointType, int] | None = None,
    live_truth: str | None = None,
) -> Path:
    for sub in ("chapters", "truth", "plans"):
        (tmp_path / sub).mkdir()
    for n in drafts:
        (tmp_path / "chapters" / f"chapter-{n}.md").write_text(f"T1 ch{n}\n", encoding="utf-8")
    if live_truth is not None:
        (tmp_path / "truth" / "current_state.md").write_text(live_truth, encoding="utf-8")
    state = PipelineState.default(str(tmp_path))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = current_chapter
    state.chapter_loop.step_index = 1  # != 0: the loop skips the trigger fan-out
    state.pending_re_dispatches = [dict(e) for e in queue]
    if pending:
        state.pending_checkpoint = CheckpointData(type=pending[0], chapter=pending[1])
    save_state(tmp_path, state)
    return tmp_path


def _next(project: Path) -> int:
    return cli.cmd_next(argparse.Namespace(project_dir=str(project)))


def _review(project: Path, decision: str, feedback: str | None = None) -> int:
    fb = None
    if feedback:
        fb = project / "feedback.txt"
        fb.write_text(feedback, encoding="utf-8")
    return cli.cmd_review(
        argparse.Namespace(
            project_dir=str(project),
            decision=decision,
            feedback=str(fb) if fb else None,
            redo_steps=None,
        )
    )


class _World:
    """Dispatch trace with scripted failures and G4 verdicts; derived resyncs record what they read."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        fail: dict[tuple[str, int | None], list[str]] | None = None,
    ):
        self.calls: list[str] = []
        self.fail = {k: list(v) for k, v in (fail or {}).items()}
        self.g4: list[dict[str, Any]] = []
        self.seen: dict[str, str | None] = {}
        monkeypatch.setattr(dispatch_helper, "dispatch_skill", self._dispatch)
        monkeypatch.setattr(cli, "run_gate_g4", self._g4)
        monkeypatch.setattr(chapter_loop, "run_chapter_step", lambda state, pd: True)

    def _g4(self, *a: Any, **k: Any) -> dict[str, Any]:
        return self.g4.pop(0) if self.g4 else {"status": "PASS", "must_fix": []}

    def _dispatch(
        self, skill: str, project_dir: str, prompt: str, uses_staging: bool = False, **kw: Any
    ):
        pd = Path(project_dir)
        ch = (
            int(prompt.split("[Chapter ")[1].split("]", maxsplit=1)[0])
            if "[Chapter " in prompt
            else None
        )
        self.calls.append(f"{skill}@{ch}")
        seq = self.fail.get((skill, ch))
        if seq and seq.pop(0) == "FAIL":
            return SimpleNamespace(success=False, stderr="truncated", returncode=1)
        if skill == "shenbi-state-settling" and ch is not None:
            base = (pd / "chapters" / f"chapter-{ch}.md").read_text(encoding="utf-8").strip()
            (pd / "staging" / "truth").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "truth" / "current_state.md").write_text(
                f"SETTLE ch{ch} base={base}\n", encoding="utf-8"
            )
        elif skill == "shenbi-chapter-planning" and ch is not None:
            (pd / "staging" / "plans").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "plans" / f"chapter-{ch}-plan.md").write_text(
                f"PLAN ch{ch}\n", encoding="utf-8"
            )
        elif skill == "shenbi-chapter-revision" and ch is not None:
            (pd / "chapters" / f"chapter-{ch}.md").write_text(f"T2 ch{ch}\n", encoding="utf-8")
        elif skill.removeprefix("shenbi-") in (
            "relationship-map",
            "foreshadowing-resolve",
            "pacing-design",
        ):
            live = pd / "truth" / "current_state.md"
            self.seen[skill.removeprefix("shenbi-")] = (
                live.read_text(encoding="utf-8").strip() if live.exists() else None
            )
        return SimpleNamespace(success=True, stderr="", returncode=0)

    def since(self, mark: int) -> list[str]:
        return self.calls[mark:]


def _queue(project: Path) -> list[str]:
    return [
        f"{e['skill'].replace('shenbi-', '')}@{e.get('chapter')}"
        + (f"[{e['deferred_reason']}]" if e.get("deferred_reason") else "")
        for e in load_state(project).pending_re_dispatches
    ]


def _pending(project: Path) -> str:
    return load_state(project).pending_checkpoint.type.value


def _context(project: Path) -> str:
    return load_state(project).pending_checkpoint.context or ""


def _read(project: Path, rel: str) -> str | None:
    p = project / rel
    return p.read_text(encoding="utf-8").strip() if p.exists() else None


# ----------------------------------------------------------------- rule 1: defer after a raise
@pytest.mark.parametrize(
    ("first", "second", "first_cp", "second_cp", "first_live", "second_live", "first_context"),
    [
        (
            "state-settling",
            "chapter-planning",
            "state-settle",
            "chapter-memo",
            "truth/current_state.md",
            "plans/chapter-2-plan.md",
            "Re-settlement after chapter 1 revision — review the staged truth increments before the chapter closes",
        ),
        (
            "chapter-planning",
            "state-settling",
            "chapter-memo",
            "state-settle",
            "plans/chapter-1-plan.md",
            "truth/current_state.md",
            "Re-planned chapter 1 after a review redo — review the staged chapter plan before the chapter resumes",
        ),
    ],
)
def test_two_raisers_each_get_their_own_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    first,
    second,
    first_cp,
    second_cp,
    first_live,
    second_live,
    first_context,
) -> None:
    """Shape A: the FIRST entry's checkpoint owns the batch; the second waits its turn."""
    cp = "state-settle" if first == "state-settling" else "chapter-memo"
    project = _project(tmp_path, [_entry(first, 1, cp), _entry(second, 2)])
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)

    assert _next(project) == 0
    assert _pending(project) == first_cp  # HEAD: the second entry's checkpoint
    assert world.calls == [f"shenbi-{first}@1"]  # HEAD: both dispatched
    assert _queue(project) == [f"{second}@2[checkpoint_raised]"]  # HEAD: queue emptied
    assert len(_events(seen, "re_dispatch_deferred")) == 1
    assert (
        load_state(project).pending_checkpoint.context == first_context
    )  # raise context unchanged
    assert _events(seen, "staging_marked_orphans_cleared") == []

    assert _review(project, "approve") == 0
    assert _read(project, first_live) is not None
    m = len(world.calls)
    assert _next(project) == 0
    assert _pending(project) == second_cp
    assert world.since(m) == [f"shenbi-{second}@2"]
    assert _queue(project) == []
    assert _review(project, "approve") == 0
    assert _read(project, second_live) is not None and _read(project, first_live) is not None
    assert _events(seen, "staging_marked_orphans_cleared") == []
    assert _next(project) == 0 and _pending(project) == "none"


def test_deferred_only_batch_never_raises_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deferred entries must not enter ``remaining``: a false ESCALATION would overwrite the raise."""
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2),
            _entry("pacing-design", None, "chapter-memo"),
        ],
    )
    _World(monkeypatch)
    assert _next(project) == 0
    assert _pending(project) == "state-settle"  # not "escalation"
    assert _queue(project) == [
        "chapter-planning@2[checkpoint_raised]",
        "pacing-design@None[checkpoint_raised]",
    ]


def test_three_entries_advance_one_checkpoint_per_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(
        tmp_path,
        [
            _entry("state-settling", 1, "state-settle"),
            _entry("chapter-planning", 2),
            _entry("pacing-design", None, "chapter-memo"),
        ],
    )
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "chapter-memo"
    assert world.calls == ["shenbi-state-settling@1", "shenbi-chapter-planning@2"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.calls == [
        "shenbi-state-settling@1",
        "shenbi-chapter-planning@2",
        "shenbi-pacing-design@None",
    ]
    assert _queue(project) == []


def test_deferred_reason_cleared_when_entry_executes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deferred raiser that fails on its own round must not keep a stale deferred_reason."""
    project = _project(
        tmp_path, [_entry("state-settling", 1, "state-settle"), _entry("chapter-planning", 2)]
    )
    _World(monkeypatch, fail={("shenbi-chapter-planning", 2): ["FAIL"]})
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert _review(project, "approve") == 0
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert _queue(project) == ["chapter-planning@2"]  # no stale [checkpoint_raised]


# ----------------------------------------------------------------- rule 2: stop the batch after a failure
def test_failure_before_raiser_defers_raiser_and_keeps_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shape B: settle must not compute truth for a chapter whose revision has not landed."""
    project = _project(
        tmp_path, [_entry("chapter-revision", 1), _entry("state-settling", 1)], current_chapter=2
    )
    seen = _spy(monkeypatch)
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})

    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == ["shenbi-chapter-revision@1"]  # HEAD: settle dispatched too
    assert not (
        project / "staging" / "truth" / "current_state.md"
    ).exists()  # HEAD: staged T1 truth
    assert _queue(project) == ["chapter-revision@1", "state-settling@1[prior_failure]"]
    assert (  # the held raiser is named, with the "will be reviewed" wording
        "已顺延的升检查点条目 shenbi-state-settling@ch1 将在队列排空后各自提请人审"
        in _context(project)
    )
    assert _review(project, "approve") == 0
    m = len(world.calls)
    assert _next(project) == 0
    assert _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-chapter-revision@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert (
        _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"
    )  # HEAD: never committed
    assert _read(project, "chapters/chapter-1.md") == "T2 ch1"
    assert _events(seen, "staging_marked_orphans_cleared") == []
    assert _queue(project) == [] and not (project / "staging").exists()


def test_dropped_predecessor_lets_settle_run_on_unchanged_chapter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cap-dropped revision is a failure too; the settle then runs on the UNCHANGED text — which is correct."""
    project = _project(
        tmp_path,
        [_entry("chapter-revision", 1, attempts=2), _entry("state-settling", 1)],
        current_chapter=2,
    )
    _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0 and _pending(project) == "escalation"
    assert _queue(project) == ["state-settling@1[prior_failure]"]  # revision dropped at cap
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T1 ch1"


def test_unrelated_failure_still_holds_a_raiser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(b-prime) The raiser sits in ANOTHER group than the failing entry — rule 2 stops the batch regardless."""
    project = _project(
        tmp_path,
        [_entry("relationship-map", 2, "state-settle"), _entry("state-settling", 1)],
        current_chapter=3,
    )
    world = _World(monkeypatch, fail={("shenbi-relationship-map", 2): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"  # HEAD: settle raised over the failure
    assert world.calls == ["shenbi-relationship-map@2"]  # HEAD: settle dispatched too
    assert not (project / "staging" / "truth" / "current_state.md").exists()
    assert _queue(project) == ["relationship-map@2", "state-settling@1[prior_failure]"]
    assert _review(project, "approve") == 0
    m = len(world.calls)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-relationship-map@2", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T1 ch1"


@pytest.mark.parametrize("kind", ["dispatch-fail", "g4-must-fix", "draft-missing"])
def test_every_failure_kind_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    if kind == "dispatch-fail":
        project = _project(
            tmp_path,
            [_entry("chapter-revision", 1), _entry("state-settling", 2)],
            current_chapter=3,
        )
        world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
        expect_queue = ["chapter-revision@1", "state-settling@2[prior_failure]"]
    elif kind == "g4-must-fix":
        project = _project(
            tmp_path, [_entry("state-settling", 1, "state-settle"), _entry("chapter-planning", 2)]
        )
        world = _World(monkeypatch)
        world.g4 = [{"status": "FAIL", "must_fix": ["G4.ss.missing_evidence: x"]}]
        expect_queue = ["state-settling@1", "chapter-planning@2[prior_failure]"]
    else:  # draft-missing: the dropped entry and the held-back raiser target DIFFERENT chapters
        project = _project(
            tmp_path,
            [_entry("chapter-revision", 1), _entry("state-settling", 2)],
            drafts=(2,),
            current_chapter=3,
        )
        world = _World(monkeypatch)
        expect_queue = ["state-settling@2[prior_failure]"]
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert _queue(project) == expect_queue
    assert (
        "shenbi-state-settling@2" not in world.calls
        and "shenbi-chapter-planning@2" not in world.calls
    )


def test_failure_holds_unrelated_entries_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 2 is a full stop: an entry from another group waits behind a failure as well."""
    project = _project(
        tmp_path,
        [
            _entry("chapter-revision", 1),
            _entry("state-settling", 1),
            _entry("relationship-map", 2, "state-settle"),
        ],
        current_chapter=3,
    )
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == ["shenbi-chapter-revision@1"]  # HEAD: three dispatched
    assert _queue(project) == [
        "chapter-revision@1",
        "state-settling@1[prior_failure]",
        "relationship-map@2[prior_failure]",
    ]


@pytest.mark.parametrize("decision", ["reject", "modify"])
def test_escalation_decision_keeps_deferred_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    """ESCALATION reject / modify do not touch the queue: the deferred raiser stays for the next drain."""
    project = _project(
        tmp_path, [_entry("chapter-revision", 1), _entry("state-settling", 1)], current_chapter=2
    )
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0 and _pending(project) == "escalation"
    assert _review(project, decision, feedback="tighten pacing") == 0
    assert _pending(project) == "none"
    assert _queue(project) == ["chapter-revision@1", "state-settling@1[prior_failure]"]
    m = len(world.calls)
    assert _next(project) == 0
    assert _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-chapter-revision@1", "shenbi-state-settling@1"]


# ----------------------------------------------------------------- rule 3: causal order at the consumer
@pytest.mark.parametrize("decision", ["reject", "modify"])
def test_per_chapter_decision_puts_revision_before_queued_settle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    """Shape C: the audit-routed settle is already queued when PER_CHAPTER is decided."""
    project = _project(
        tmp_path,
        [_entry("state-settling", 1)],
        current_chapter=2,
        pending=(CheckpointType.PER_CHAPTER, 1),
    )
    assert _review(project, decision, feedback="tighten the ending") == 0
    assert _queue(project) == [
        "state-settling@1",
        "chapter-revision@1",
    ]  # enqueue is unchanged on disk
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == [
        "shenbi-chapter-revision@1",
        "shenbi-state-settling@1",
    ]  # HEAD: settle first
    assert len(_events(seen, "re_dispatch_causal_reordered")) == 1
    assert _review(project, "approve") == 0
    assert (
        _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"
    )  # HEAD: base=T1, silent
    assert _queue(project) == []


def test_per_chapter_decision_with_failing_revision_escalates_before_settle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(
        tmp_path,
        [_entry("state-settling", 1)],
        current_chapter=2,
        pending=(CheckpointType.PER_CHAPTER, 1),
    )
    assert _review(project, "reject", feedback="tighten the ending") == 0
    world = _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"  # HEAD: settle raised over the failure
    assert world.calls == ["shenbi-chapter-revision@1"]
    assert _queue(project) == ["chapter-revision@1", "state-settling@1[prior_failure]"]
    assert _review(project, "approve") == 0
    m = len(world.calls)  # the retry lands first; the settle only then gets its turn
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.since(m) == ["shenbi-chapter-revision@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"


def test_in_flight_inverted_queue_is_normalised_at_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queue HEAD wrote before the upgrade ([settle, revision]) is corrected at the first drain."""
    project = _project(
        tmp_path, [_entry("state-settling", 1), _entry("chapter-revision", 1)], current_chapter=2
    )
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == [
        "shenbi-chapter-revision@1",
        "shenbi-state-settling@1",
    ]  # HEAD: settle first
    assert len(_events(seen, "re_dispatch_causal_reordered")) == 1
    assert _review(project, "approve") == 0
    assert _read(project, "truth/current_state.md") == "SETTLE ch1 base=T2 ch1"


# ----------------------------------------------------------------- derived resyncs never run ahead of their producer
_DERIVED_QUEUE = [
    _entry("state-settling", 1, "state-settle"),
    _entry("relationship-map", 1, "state-settle"),
    _entry("foreshadowing-resolve", 1, "state-settle"),
]


@pytest.mark.parametrize("decision", ["reject", "modify"])
def test_redo_of_rejected_settle_lands_before_derived_resyncs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, decision: str
) -> None:
    """(f) success branch: the mismatch redo is normalised ahead of the deferred resyncs."""
    project = _project(tmp_path, _DERIVED_QUEUE, current_chapter=5, live_truth="OLD-TRUTH")
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == [
        "shenbi-state-settling@1"
    ]  # HEAD: three dispatched, resyncs read OLD-TRUTH
    assert world.seen == {}
    assert _review(project, decision, feedback="fix rows") == 0
    assert _queue(project) == [
        "relationship-map@1[checkpoint_raised]",
        "foreshadowing-resolve@1[checkpoint_raised]",
        "state-settling@1",
    ]
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.calls[-2:] == ["shenbi-relationship-map@1", "shenbi-foreshadowing-resolve@1"]
    assert world.seen == {
        "relationship-map": "SETTLE ch1 base=T1 ch1",
        "foreshadowing-resolve": "SETTLE ch1 base=T1 ch1",
    }


def test_failed_settle_holds_derived_resyncs_until_it_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(f) failure branch: resyncs must not read the pre-redo truth while the settle is failing."""
    project = _project(tmp_path, _DERIVED_QUEUE, current_chapter=5, live_truth="OLD-TRUTH")
    world = _World(monkeypatch, fail={("shenbi-state-settling", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == ["shenbi-state-settling@1"]  # HEAD: resyncs dispatched on OLD-TRUTH
    assert world.seen == {}
    assert _queue(project) == [
        "state-settling@1",
        "relationship-map@1[prior_failure]",
        "foreshadowing-resolve@1[prior_failure]",
    ]
    assert (
        "已顺延条目 shenbi-relationship-map@ch1、shenbi-foreshadowing-resolve@ch1 将在队列排空后执行"
        in _context(project)
    )
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1", "shenbi-state-settling@1"]
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.seen == {
        "relationship-map": "SETTLE ch1 base=T1 ch1",
        "foreshadowing-resolve": "SETTLE ch1 base=T1 ch1",
    }


def test_dropped_settle_lets_resyncs_recompute_on_live_truth(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """(f) dropped branch: the redo never happened, so the resyncs recompute from the live truth — and say so."""
    project = _project(
        tmp_path,
        [dict(_DERIVED_QUEUE[0], attempts=2), *_DERIVED_QUEUE[1:]],
        current_chapter=5,
        live_truth="OLD-TRUTH",
    )
    world = _World(monkeypatch, fail={("shenbi-state-settling", 1): ["FAIL"]})
    assert _next(project) == 0
    assert _pending(project) == "escalation"
    assert world.calls == [
        "shenbi-state-settling@1"
    ]  # HEAD: resyncs ran before the ESCALATION was decided
    assert _queue(project) == [
        "relationship-map@1[prior_failure]",
        "foreshadowing-resolve@1[prior_failure]",
    ]
    assert "将在队列排空后执行" in _context(project)
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "none"
    assert world.calls[-2:] == ["shenbi-relationship-map@1", "shenbi-foreshadowing-resolve@1"]
    assert world.seen == {"relationship-map": "OLD-TRUTH", "foreshadowing-resolve": "OLD-TRUTH"}


# ----------------------------------------------------------------- dedup / unknown
def test_reject_ping_pong_never_duplicates_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(
        tmp_path,
        [_entry("state-settling", 1, "state-settle"), _entry("chapter-planning", 2)],
        current_chapter=5,
    )
    world = _World(monkeypatch)
    rounds = (
        ("state-settle", "shenbi-state-settling@1"),
        ("chapter-memo", "shenbi-chapter-planning@2"),
    ) * 3
    for expected_pending, call in rounds:
        before = len(world.calls)
        assert _next(project) == 0
        assert _pending(project) == expected_pending  # HEAD: both dispatched, the second wins
        assert world.since(before) == [call]
        assert _review(project, "reject", feedback="again") == 0
        skills = [e["skill"] for e in load_state(project).pending_re_dispatches]
        assert sorted(skills) == [
            "shenbi-chapter-planning",
            "shenbi-state-settling",
        ]  # two, never a duplicate


@pytest.mark.parametrize("after", ["raise", "failure"])
def test_unknown_entry_never_survives_a_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, after: str
) -> None:
    """Current HEAD contract kept: unknown-type entries are skipped in the drain that meets them."""
    bogus = _entry("no-such-skill", 7, "no-such-type")
    if after == "raise":
        project = _project(tmp_path, [_entry("state-settling", 1, "state-settle"), bogus])
        _World(monkeypatch)
        expect_queue: list[str] = []
    else:
        project = _project(tmp_path, [_entry("chapter-revision", 1), bogus], current_chapter=2)
        _World(monkeypatch, fail={("shenbi-chapter-revision", 1): ["FAIL"]})
        expect_queue = ["chapter-revision@1"]
    assert _next(project) == 0
    assert _queue(project) == expect_queue


def test_stale_rejected_settle_stops_the_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 2 counts the pre-settle stale rejection as a failure too (the fifth failure branch)."""
    project = _project(
        tmp_path, [_entry("state-settling", 1, "state-settle"), _entry("chapter-planning", 2)]
    )
    st = load_state(project)
    st.chapter_loop.chapter_states["1"] = ChapterState(declarations_stale=True)
    save_state(project, st)
    (project / "genre-config.json").write_text(
        '{"market_params": {"stale_declarations": {"shadow": false}}}', encoding="utf-8"
    )
    world = _World(monkeypatch)
    assert _next(project) == 0 and _pending(project) == "escalation"  # HEAD: planning dispatched
    assert world.calls == []
    assert _queue(project) == ["state-settling@1", "chapter-planning@2[prior_failure]"]


# ----------------------------------------------------------------- rule 4: the slot guard (natural path)
def test_step_raised_escalation_holds_the_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Shape E: a step raises ESCALATION and lets the loop continue with a queued raiser behind it."""
    project = _project(tmp_path, [], current_chapter=2)
    seen = _spy(monkeypatch)
    world = _World(monkeypatch)

    def step(state: PipelineState, pd: Path) -> bool:
        # mirrors chapter_loop.py:3456-3467 -> :4878 -> :2772
        set_checkpoint(state, CheckpointType.ESCALATION, chapter=1, context="resonance_pending")
        state.pending_re_dispatches.append(_entry("state-settling", 1))
        return False

    monkeypatch.setattr(chapter_loop, "run_chapter_step", step)
    assert _next(project) == 0
    st = load_state(project)
    assert st.pending_checkpoint.type == CheckpointType.ESCALATION  # HEAD: state-settle
    assert st.pending_checkpoint.context == "resonance_pending"
    assert _queue(project) == [
        "state-settling@1"
    ]  # order intact: the guard hit before normalisation
    assert world.calls == []
    assert len(_events(seen, "re_dispatch_deferred_by_checkpoint")) == 1
    assert _events(seen, "re_dispatch_causal_reordered") == []
    # the human decides the ESCALATION first; the raiser gets its turn afterwards
    assert _review(project, "approve") == 0
    assert _next(project) == 0 and _pending(project) == "state-settle"
    assert world.calls == ["shenbi-state-settling@1"]
```

- [ ] **Step 2: 写子进程格的失败测试**（新建 `tests/pipeline/test_spec125_redispatch_defer_exit_chain.py`）

```python
"""Spec #125 (a) hook-on cells + (j) save-time state consistency, via the subprocess driver.

The cleanup under test is the atexit hook, so the scene runs in a child interpreter.
- hook:off cells are the controls;
- hook:on cells prove the FIRST raiser's marked product survives the exit cleanup while the
  second entry waits its turn (HEAD: both dispatched, the second's checkpoint wins, the first's
  product is cleared as an orphan at approve);
- unsaved:on is (j): the driver swallows cmd_next's save_state so the exit hook sees exactly the
  executor's in-memory result (pending + deferred queue) — and persists THAT.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from shenbi.pipeline.machine import load_state, save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType, PipelinePhase, PipelineState

DRIVER = Path(__file__).resolve().parents[1] / "support" / "redispatch_exit_driver.py"
MARKER = "spec125-defer-marker"
# checkpoint_type values are the queue entry's serialized form (cp.type.value as cli.py writes it).
_SETTLE_1 = {"skill": "shenbi-state-settling", "checkpoint_type": "per-chapter", "chapter": 1}
_MEMO_1 = {"skill": "shenbi-chapter-planning", "checkpoint_type": "chapter-memo", "chapter": 1}
_SETTLE_2 = {"skill": "shenbi-state-settling", "checkpoint_type": "per-chapter", "chapter": 2}
_MEMO_2 = {"skill": "shenbi-chapter-planning", "checkpoint_type": "chapter-memo", "chapter": 2}
#: order → (queue, first checkpoint, second checkpoint, first live/staged product, second live/staged product)
ORDERS: dict[
    str, tuple[list[dict[str, Any]], CheckpointType, CheckpointType, str, str, str, str]
] = {
    "settle:memo": (
        [_SETTLE_1, _MEMO_2],
        CheckpointType.STATE_SETTLE,
        CheckpointType.CHAPTER_MEMO,
        "truth/current_state.md",
        "staging/truth/current_state.md",
        "plans/chapter-2-plan.md",
        "staging/plans/chapter-2-plan.md",
    ),
    "memo:settle": (
        [_MEMO_1, _SETTLE_2],
        CheckpointType.CHAPTER_MEMO,
        CheckpointType.STATE_SETTLE,
        "plans/chapter-1-plan.md",
        "staging/plans/chapter-1-plan.md",
        "truth/current_state.md",
        "staging/truth/current_state.md",
    ),
}


def _seed(project: Path, queue: list[dict[str, Any]]) -> None:
    (project / "chapters").mkdir()
    for n in (1, 2):
        (project / "chapters" / f"chapter-{n}.md").write_text(
            f"# Chapter {n}\n正文\n", encoding="utf-8"
        )
    state = PipelineState.default(str(project))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 3
    state.chapter_loop.step_index = 0
    state.pending_checkpoint = CheckpointData(type=CheckpointType.NONE)
    state.pending_re_dispatches = [dict(e) for e in queue]
    save_state(project, state)


def _driver(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DRIVER), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@pytest.mark.parametrize("hook", ["hook:on", "hook:off"])
@pytest.mark.parametrize("order", ["settle:memo", "memo:settle"])
def test_first_raiser_survives_the_exit_cleanup_and_gets_its_review(
    tmp_path: Path, hook: str, order: str
) -> None:
    queue, first_cp, second_cp, first_live, first_staged, second_live, second_staged = ORDERS[order]
    _seed(tmp_path, queue)
    first, second = order.split(":")

    run = _driver("run2", str(tmp_path), first, second, hook, "unsaved:off", MARKER)
    assert run.returncode == 0, run.stderr
    st = load_state(tmp_path)
    assert st.pending_checkpoint.type == first_cp  # HEAD: the second's checkpoint
    assert [e.get("deferred_reason") for e in st.pending_re_dispatches] == ["checkpoint_raised"]
    staged = tmp_path / first_staged
    assert staged.exists(), f"exit cleanup wiped the first raiser's product ({order}, {hook})"
    assert MARKER in staged.read_text(encoding="utf-8")
    assert not (tmp_path / second_staged).exists()  # the second entry has not run yet

    assert _driver("review", str(tmp_path)).returncode == 0
    assert MARKER in (tmp_path / first_live).read_text(encoding="utf-8")
    assert (
        _driver("run2", str(tmp_path), first, second, "hook:off", "unsaved:off", MARKER).returncode
        == 0
    )
    assert load_state(tmp_path).pending_checkpoint.type == second_cp
    assert _driver("review", str(tmp_path)).returncode == 0
    assert MARKER in (tmp_path / second_live).read_text(encoding="utf-8")


def test_exit_hook_persists_the_executors_in_memory_result(tmp_path: Path) -> None:
    """(j) The hook fires between the executor's return and save_state: the in-memory state IS the final state."""
    queue, first_cp, _, first_live, first_staged, _, _ = ORDERS["settle:memo"]
    _seed(tmp_path, queue)

    run = _driver("run2", str(tmp_path), "settle", "memo", "hook:on", "unsaved:on", MARKER)
    assert run.returncode == 0, run.stderr
    st = load_state(tmp_path)
    assert st.pending_checkpoint.type == first_cp  # persisted by the hook, not by cmd_next
    assert [e.get("deferred_reason") for e in st.pending_re_dispatches] == ["checkpoint_raised"]
    assert (tmp_path / first_staged).exists()
    assert _driver("review", str(tmp_path)).returncode == 0
    assert MARKER in (tmp_path / first_live).read_text(encoding="utf-8")
    assert (
        _driver(
            "run2", str(tmp_path), "settle", "memo", "hook:off", "unsaved:off", MARKER
        ).returncode
        == 0
    )
    assert load_state(tmp_path).pending_checkpoint.type == CheckpointType.CHAPTER_MEMO
    assert _driver("review", str(tmp_path)).returncode == 0
    assert MARKER in (tmp_path / "plans" / "chapter-2-plan.md").read_text(encoding="utf-8")
```

- [ ] **Step 3: 扩展 driver**（`tests/support/redispatch_exit_driver.py`）

模块 docstring 的 Usage 段末尾追加一行：

```python
    python redispatch_exit_driver.py run2 <project_dir> <settle|memo> <settle|memo> <hook:on|hook:off> <unsaved:on|unsaved:off> <marker>
```

在 `def _review` 之前插入：

```python
def _run2(args: argparse.Namespace) -> int:
    """Spec #125: two raisers in one queue; optionally swallow cmd_next's save so the exit hook
    persists exactly the executor's in-memory result (spec #125 (j)).
    """
    project = Path(args.project_dir)
    from shenbi.logging import configure_logging

    configure_logging()
    from shenbi.pipeline import cli, crash_recovery, dispatch_helper
    from shenbi.pipeline.machine import load_state
    from shenbi.pipeline.state import PipelineState

    def fake_dispatch(skill: str, project_dir: str, prompt: str, **kwargs: object) -> object:
        pd = Path(project_dir)
        ch = (
            int(prompt.split("[Chapter ")[1].split("]", maxsplit=1)[0])
            if "[Chapter " in prompt
            else 1
        )
        if skill == "shenbi-state-settling":
            (pd / "staging" / "truth").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "truth" / "current_state.md").write_text(
                _CURRENT_STATE_STAGED.format(marker=f"{args.marker}-settle-ch{ch}"),
                encoding="utf-8",
            )
        else:
            (pd / "staging" / "plans").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "plans" / f"chapter-{ch}-plan.md").write_text(
                f"# 第{ch}章 章节备忘\n\n{args.marker}-memo-ch{ch}\n", encoding="utf-8"
            )
        return dispatch_helper.DispatchResult(True, 0, "", "")

    dispatch_helper.dispatch_skill = fake_dispatch  # type: ignore[assignment]
    cli.run_gate_g4 = lambda *a, **k: {"status": "PASS", "must_fix": []}  # type: ignore[assignment]
    captured: list[PipelineState] = []
    if args.unsaved == "unsaved:on":
        # cli calls save_state through its module global: replacing it keeps cmd_next from
        # persisting, so the hook below sees the executor's result and nothing else.
        cli.save_state = lambda project_dir, state: captured.append(state)  # type: ignore[assignment]
    rc = cli.cmd_next(argparse.Namespace(project_dir=str(project)))
    if args.hook == "hook:on":
        crash_recovery.register_emergency_handlers(
            project, captured[0] if captured else load_state(project)
        )
    return rc
```

`main()` 里 `review_p = sub.add_parser("review")` 之前插入：

```python
    run2_p = sub.add_parser("run2")
    run2_p.add_argument("project_dir")
    run2_p.add_argument("first", choices=["settle", "memo"])
    run2_p.add_argument("second", choices=["settle", "memo"])
    run2_p.add_argument("hook", choices=["hook:on", "hook:off"])
    run2_p.add_argument("unsaved", choices=["unsaved:on", "unsaved:off"])
    run2_p.add_argument("marker")
```

`main()` 末尾的分发行改为：

```python
    if args.mode == "run2":
        return _run2(args)
    return _run(args) if args.mode == "run" else _review(args)
```

- [ ] **Step 4: 写槽守卫直调用例**（`tests/unit/pipeline/test_queue_re_dispatch_gate.py`）

`tests/unit/pipeline/test_queue_re_dispatch_gate.py` 的导入块（`:19-24`）改为（`cli` 与 `set_checkpoint` 为新增，其余保持 isort 次序）：

```python
from shenbi.pipeline import cli
from shenbi.pipeline.cli import _execute_pending_re_dispatches
from shenbi.pipeline.dispatch_helper import DispatchResult
from shenbi.pipeline.machine import set_checkpoint
from shenbi.pipeline.state import CheckpointType, PipelineState
```

文件末尾追加：

```python
class TestSlotGuard:
    """spec #125 rule 4: a pending checkpoint holds the queue.

    The guard sits AFTER the empty-queue early return — a pending checkpoint
    with an empty queue is the loop-top's normal state and must stay silent.
    """

    def test_pending_checkpoint_holds_a_non_empty_queue(self, tmp_path):
        state = _state(tmp_path)
        set_checkpoint(state, CheckpointType.ESCALATION, chapter=1, context="stuck")
        calls: list[str] = []

        def _dispatch(skill, project_dir, prompt, **kwargs):
            calls.append(skill)
            return DispatchResult(True, 0, "", "")

        with patch("shenbi.pipeline.dispatch_helper.dispatch_skill", _dispatch):
            assert _execute_pending_re_dispatches(state, tmp_path) is True
        assert calls == []  # nothing dispatched behind a pending checkpoint
        assert [e["skill"] for e in state.pending_re_dispatches] == ["shenbi-state-settling"]
        assert state.pending_checkpoint.type == CheckpointType.ESCALATION
        assert state.pending_checkpoint.context == "stuck"

    def test_pending_checkpoint_with_empty_queue_returns_false(self, tmp_path):
        state = PipelineState.default(str(tmp_path))
        set_checkpoint(state, CheckpointType.ESCALATION, chapter=1)
        with patch.object(cli.log, "warning") as warn:
            assert _execute_pending_re_dispatches(state, tmp_path) is False
        warn.assert_not_called()  # spec (i): the loop top's normal state stays silent
```

- [ ] **Step 5: 跑全部新测试，确认在 HEAD 上必红**

```bash
uv run pytest tests/pipeline/test_spec125_redispatch_batch_semantics.py tests/pipeline/test_spec125_redispatch_defer_exit_chain.py tests/unit/pipeline/test_queue_re_dispatch_gate.py::TestSlotGuard -p no:cacheprovider -q --no-cov -p no:xdist
```

Expected: 合计 `31 failed, 3 passed`——进程内文件 25 红／2 绿（绿＝回归钉 `test_unknown_entry_never_survives_a_drain` 两格，HEAD 上本就绿）；子进程文件 5 格全红（HEAD 一批派发两条、第二个检查点胜出）；`TestSlotGuard::test_pending_checkpoint_holds_a_non_empty_queue` 红、`::test_pending_checkpoint_with_empty_queue_returns_false` 绿（回归钉）。

- [ ] **Step 6: 实现**（`src/shenbi/pipeline/cli.py`）

> 执行期偏离（终审 M7 注记）：落盘后的实现去掉了下面代码块里「按下标重建」遗留的 `(idx, entry)` 元组层——`remaining`／`dropped`／`deferred` 为裸 dict 列表、循环为 `for entry in state.pending_re_dispatches`，队列重建仍走 id 集合（spec r3.5：二者等价）；Step 3 的 driver 取 `captured[-1]`（非 `captured[0]`）。

在 `:267`（`_re_dispatch_g4_must_fix` 之后、`_execute_pending_re_dispatches` 之前）插入：

```python
#: spec #125: the two queue skills whose success raises a checkpoint (chapter-tagged).
_RE_DISPATCH_RAISER_SKILLS = frozenset({"shenbi-state-settling", "shenbi-chapter-planning"})
#: Queue-entry annotation written when rule 1 (a raise ahead) / rule 2 (a failure ahead) holds it back.
DEFERRED_BY_RAISE = "checkpoint_raised"
DEFERRED_BY_FAILURE = "prior_failure"


def _re_dispatch_tag(entry: dict[str, Any]) -> str:
    """``<skill>@ch<chapter>`` — the queue-entry tag used in logs and ESCALATION context."""
    return f"{entry.get('skill')}@ch{entry.get('chapter')}"


def _re_dispatch_group(entry: dict[str, Any]) -> tuple[str | None, int | None]:
    """(checkpoint_type, chapter): entries queued by ONE review decision form a causal group."""
    return (entry.get("checkpoint_type"), entry.get("chapter"))


def _is_re_dispatch_raiser(entry: dict[str, Any]) -> bool:
    """A queue entry whose success raises a checkpoint (chapter-tagged settle / planning redo)."""
    return entry.get("skill") in _RE_DISPATCH_RAISER_SKILLS and entry.get("chapter") is not None


def _re_dispatch_table_index(entry: dict[str, Any]) -> int:
    """Rule 3 sort key: the skill's position in ``DERIVED_TRUTH_MAP[checkpoint_type]``; -1 when unlisted."""
    table = DERIVED_TRUTH_MAP.get(entry.get("checkpoint_type") or "", [])
    return next((i for i, (s, _p) in enumerate(table) if s == entry.get("skill")), -1)


def _normalize_re_dispatch_order(queue: list[dict[str, Any]]) -> list[str]:
    """Rule 3 (consumer side): stable-sort each causal group by declaration order, in place.

    Only permutes inside the slots a group already occupies (no cross-group moves). Entries the
    table does not list — the ``_REDO_RE_DISPATCH`` redo that PRODUCES what the group's other
    entries re-derive — sort first. Returns the reordered groups as ``"<checkpoint_type>@ch<n>"``.
    """
    slots: dict[tuple[str | None, int | None], list[int]] = {}
    for i, entry in enumerate(queue):
        slots.setdefault(_re_dispatch_group(entry), []).append(i)
    reordered: list[str] = []
    for key, idxs in slots.items():
        if len(idxs) < 2:
            continue
        ordered = sorted((queue[i] for i in idxs), key=_re_dispatch_table_index)
        if [id(e) for e in ordered] != [id(queue[i]) for i in idxs]:
            for i, entry in zip(idxs, ordered, strict=True):
                queue[i] = entry
            reordered.append(f"{key[0]}@ch{key[1]}")
    return reordered
```

把 `:268-477` 的 `_execute_pending_re_dispatches` 整函数替换为（逐条分支体逐字取自 HEAD，只改入口、顺延判定、落点记法与批尾）：

```python
def _execute_pending_re_dispatches(state: PipelineState, project_dir: Path) -> bool:
    """Drain the re-dispatch queue — at most one "event" per drain (spec #125).

    Returns True when the caller must re-persist: something was executed, or a
    pending checkpoint held the queue (rule 4). An "event" is a checkpoint raise
    or a failure; once one happens the rest of the batch is deferred with a
    ``deferred_reason`` and keeps its queue position. Rules (spec #125 T1):
    1 stop after a raise; 2 stop after a failure / drop; 3 causal groups are
    normalised by ``DERIVED_TRUTH_MAP`` declaration order at this, the only
    consumer; 4 a pending checkpoint holds the queue — checked AFTER the
    empty-queue early return (never before: a pending checkpoint with an empty
    queue is the loop top's normal state); 5 per entry: unknown type first,
    then the deferral checks, then the existing logic. Failed entries accumulate
    an ``attempts`` count and are DROPPED (error log) after
    :data:`RE_DISPATCH_RETRY_CAP` tries — an infinite silent retry loop is how a
    single truncated revision became a 73-call money pit (probe session, Stage 2
    friction).
    """
    if not state.pending_re_dispatches:
        return False
    if is_at_checkpoint(state):  # rule 4
        log.warning(
            "re_dispatch_deferred_by_checkpoint",
            checkpoint=state.pending_checkpoint.type.value,
            entries=[_re_dispatch_tag(e) for e in state.pending_re_dispatches],
        )
        return True
    reordered = _normalize_re_dispatch_order(state.pending_re_dispatches)  # rule 3
    if reordered:
        log.info("re_dispatch_causal_reordered", groups=reordered)

    from shenbi.pipeline.dispatch_helper import dispatch_skill

    remaining: list[tuple[int, dict[str, Any]]] = []
    dropped: list[tuple[int, dict[str, Any]]] = []
    deferred: list[tuple[int, dict[str, Any]]] = []
    raised = False
    failed = False
    for idx, entry in enumerate(state.pending_re_dispatches):
        skill = entry.get("skill", "")
        ch = entry.get("chapter")
        # Skip entries for checkpoint types no longer in DERIVED_TRUTH_MAP
        # (stale state from a previous pipeline version).
        prompt_suffix_lookup = DERIVED_TRUTH_MAP.get(entry.get("checkpoint_type", ""), [])
        redo_entry = _REDO_RE_DISPATCH.get(entry.get("checkpoint_type", ""))
        if not prompt_suffix_lookup and redo_entry is None:
            log.warning(
                "re_dispatch_unknown_type",
                checkpoint_type=entry.get("checkpoint_type", ""),
                skill=skill,
            )
            continue
        if raised:  # rule 1: one raise per drain, the rest keeps its turn
            entry["deferred_reason"] = DEFERRED_BY_RAISE
            deferred.append((idx, entry))
            continue
        if failed:  # rule 2: nothing runs behind a failure in the same batch
            entry["deferred_reason"] = DEFERRED_BY_FAILURE
            deferred.append((idx, entry))
            continue
        entry.pop("deferred_reason", None)  # executed this round: the deferral is spent
        prompt_suffix = ""
        for s, p in prompt_suffix_lookup:
            if s == skill:
                prompt_suffix = p
                break
        if not prompt_suffix and redo_entry is not None and redo_entry[0] == skill:
            # #53 mismatch-deferred redo entries carry their own instruction
            # (their skill is not a DERIVED_TRUTH_MAP propagation member).
            prompt_suffix = redo_entry[1]
        prompt = prompt_suffix
        if ch:
            prompt = f"[Chapter {ch}] {prompt_suffix}"
        fb = entry.get("feedback")
        if fb:  # conditional: MODIFY-queued entries have no feedback (never render None)
            prompt += f"\n\nHuman review feedback (incorporate these changes): {fb}"

        # Staging-gated skills (state-settling writes truth through
        # staging/) must re-dispatch through their gated write path too —
        # a live-direct write would bypass the STATE_SETTLE review.
        from shenbi.pipeline.chapter_loop import CHAPTER_STEPS  # pyright: ignore[reportPrivateUsage]

        uses_staging = any(s.skill == skill and s.uses_staging for s in CHAPTER_STEPS)

        # #51 ghost-chain guard: never dispatch a draft-consuming writer for
        # a chapter whose chapters/chapter-N.md does not exist — the dispatch
        # would fabricate derived truth from nothing (probe21: a settle
        # re-run on the un-drafted ch2 poisoned every later truth file).
        if skill in _DRAFT_CONSUMING_RE_DISPATCH_SKILLS and ch is not None:
            draft = project_dir / "chapters" / f"chapter-{ch}.md"
            if not draft.exists():
                log.error("re_dispatch_draft_missing", skill=skill, chapter=ch, expected=str(draft))
                entry["blocked_reason"] = (
                    f"{skill}@ch{ch}: chapters/chapter-{ch}.md 不存在——"
                    "禁止对未起草章节重派（幽灵链防护 #51），需人工回卷游标后重试"
                )
                dropped.append((idx, entry))
                failed = True
                continue

        # spec #83 §10 行 4 站点②：cli 重派队列 settle entry 派发前 stale 检查——
        # 修订后重派 settle 的主战场（PASS-with-warnings 流程下 stale 保持 True）。
        # hard 路由镜像本函数 G4 失败 entry 分支（attempts++ + feedback + 保持排队）。
        if skill == "shenbi-state-settling" and ch is not None:
            from shenbi.pipeline.chapter_loop import _pre_settle_guard  # pyright: ignore[reportPrivateUsage]

            _st_demoted, _st_hard = _pre_settle_guard(state, project_dir, ch)
            if _st_hard:
                log.error(
                    "re_dispatch_settle_stale_rejected",
                    chapter=ch,
                    items=_st_hard[:2],
                )
                entry["attempts"] = int(entry.get("attempts", 0)) + 1
                _old_fb = entry.get("feedback")
                _st_msg = _st_hard[0] if _st_hard else ""
                # audit-T5 M4：镜像 G4 失败分支的追加保留语义——人审反馈不因过期拒收丢失
                entry["feedback"] = (
                    (f"{_old_fb}\n{_st_msg}" if _old_fb else _st_msg)
                    if (_old_fb or _st_msg)
                    else entry.get("feedback")
                )
                if entry["attempts"] >= RE_DISPATCH_RETRY_CAP:
                    log.error(
                        "re_dispatch_dropped", skill=skill, chapter=ch, attempts=entry["attempts"]
                    )
                    dropped.append((idx, entry))
                else:
                    remaining.append((idx, entry))
                failed = True
                continue

        result = dispatch_skill(skill, project_dir, prompt, uses_staging=uses_staging)
        if result.success:
            g4_must_fix = _re_dispatch_g4_must_fix(project_dir, skill, ch)
            if g4_must_fix is not None:
                # #51: failed structural gate consumes an attempt with the
                # must-fix wired forward — never re-raise a review checkpoint
                # over unvalidated staging.
                entry["attempts"] = int(entry.get("attempts", 0)) + 1
                g4_note = f"上次重派输出未过 G4 结构门：{g4_must_fix}"
                prev_fb = entry.get("feedback")
                entry["feedback"] = f"{prev_fb}\n\n{g4_note}" if prev_fb else g4_note
                log.error(
                    "re_dispatch_g4_failed",
                    skill=skill,
                    chapter=ch,
                    attempts=entry["attempts"],
                    must_fix=str(g4_must_fix)[:300],
                )
                if entry["attempts"] >= RE_DISPATCH_RETRY_CAP:
                    dropped.append((idx, entry))
                else:
                    remaining.append((idx, entry))
                failed = True
                continue
            log.info("re_dispatch_ok", skill=skill)
            if skill == "shenbi-state-settling" and ch is not None:
                # The re-settled increments ride staging — re-raise the
                # settle checkpoint so the human reviews them (approve
                # commits; the orchestrate loop returns on the checkpoint).
                # spec #121 T2: raise through the helper so the staged
                # products are marked and survive the exit cleanup.
                from shenbi.pipeline.chapter_loop import _raise_staging_checkpoint  # pyright: ignore[reportPrivateUsage]

                _raise_staging_checkpoint(
                    state,
                    _redispatch_step(skill),
                    ch,
                    project_dir,
                    checkpoint_type=CheckpointType.STATE_SETTLE,
                    context=(
                        f"Re-settlement after chapter {ch} revision — review "
                        "the staged truth increments before the chapter closes"
                    ),
                )
                raised = True
            elif skill == "shenbi-chapter-planning" and ch is not None:
                # #53 mismatch-deferred memo redo: the re-planned memo rides
                # staging — without re-raising CHAPTER_MEMO it would be
                # orphaned with no commit gate.
                from shenbi.pipeline.chapter_loop import _raise_staging_checkpoint  # pyright: ignore[reportPrivateUsage]

                _raise_staging_checkpoint(
                    state,
                    _redispatch_step(skill),
                    ch,
                    project_dir,
                    context=(
                        f"Re-planned chapter {ch} after a review redo — review "
                        "the staged chapter plan before the chapter resumes"
                    ),
                )
                raised = True
        else:
            entry["attempts"] = int(entry.get("attempts", 0)) + 1
            # #45 (probe20): attempt-N stderr rides into the entry's feedback
            # so attempt N+1's prompt carries corrective signal — the queue
            # path used to retry byte-identically (15270/15270 tokens, 3
            # deterministic rejections). #30 wired the chapter_loop dispatch
            # sites only; this is the family fix.
            stderr_note = f"上次派发失败（输出未落盘）：{result.stderr[:2000]}"
            prev_fb = entry.get("feedback")
            entry["feedback"] = f"{prev_fb}\n\n{stderr_note}" if prev_fb else stderr_note
            if entry["attempts"] >= RE_DISPATCH_RETRY_CAP:
                log.error(
                    "re_dispatch_retry_cap_exceeded",
                    skill=skill,
                    chapter=ch,
                    attempts=entry["attempts"],
                    last_error=result.stderr[:200],
                )
                dropped.append((idx, entry))  # checkpoint trail keeps the feedback
                failed = True
                continue
            log.warning("re_dispatch_failed", skill=skill, stderr=result.stderr[:200])
            remaining.append((idx, entry))
            failed = True

    # spec #125 rule 1: the queue keeps its order (equivalent to remaining + deferred
    # under rules 1-2 — at most one failing entry per drain, always ahead of the deferred ones).
    keep = {id(e) for _, e in remaining} | {id(e) for _, e in deferred}
    state.pending_re_dispatches = [e for e in state.pending_re_dispatches if id(e) in keep]
    if deferred:
        log.info(
            "re_dispatch_deferred",
            entries=[f"{_re_dispatch_tag(e)}[{e['deferred_reason']}]" for _, e in deferred],
        )
    if remaining or dropped:
        # #46 (probe20): a queue that cannot drain BLOCKS chapter advancement
        # by raising a human checkpoint — the orchestrate loop used to roll
        # into the next chapter while failures rode along (ch2 planned on
        # empty templates). Failures dominate a concurrent settle re-raise:
        # the settle checkpoint re-fires once the queue drains clean.
        stuck = [
            f"{e.get('skill')}@ch{e.get('chapter')}(attempts={e.get('attempts')})"
            for _, e in [*remaining, *dropped]
        ]
        reasons = [
            str(e.get("blocked_reason"))
            for _, e in [*remaining, *dropped]
            if e.get("blocked_reason")
        ]
        context = (
            "重派队列未能排空——仍失败或已达重试上限："
            + "、".join(stuck)
            + "。最近失败原因已并入各条目反馈；approve 后将带反馈重试，"
            "持续失败需人工裁决。"
        )
        if reasons:
            context += " 阻断原因：" + "；".join(reasons)
        if deferred:
            # spec #125: name EVERY held entry — the raisers will get their review,
            # the rest simply runs; without this the human cannot see them waiting.
            held = [_re_dispatch_tag(e) for _, e in deferred if _is_re_dispatch_raiser(e)]
            others = [_re_dispatch_tag(e) for _, e in deferred if not _is_re_dispatch_raiser(e)]
            parts: list[str] = []
            if held:
                parts.append(
                    "已顺延的升检查点条目 " + "、".join(held) + " 将在队列排空后各自提请人审"
                )
            if others:
                parts.append("已顺延条目 " + "、".join(others) + " 将在队列排空后执行")
            context += " " + "；".join(parts) + "。"
        set_checkpoint(
            state,
            CheckpointType.ESCALATION,
            chapter=dropped[0][1].get("chapter") if dropped else remaining[0][1].get("chapter"),
            context=context,
        )
    return True
```

- [ ] **Step 7: 跑全部新测试转绿**

```bash
uv run pytest tests/pipeline/test_spec125_redispatch_batch_semantics.py tests/pipeline/test_spec125_redispatch_defer_exit_chain.py tests/unit/pipeline/test_queue_re_dispatch_gate.py tests/pipeline/test_redispatch_exit_cleanup_chain.py -p no:cacheprovider -q --no-cov -p no:xdist
```

Expected: `44 passed`——进程内 27 例、子进程 9 例（新 5＋既有 #121 的 4）、`test_queue_re_dispatch_gate.py` 8 例（含 `TestSlotGuard` 两格）。

- [ ] **Step 8: 调整 4 个在「待决＋直调」态下断言派发的既有用例**（规则 4 的契约变更；清槽后断言不变）

`tests/pipeline/test_checkpoint_chapter_mismatch_guard.py`——导入改为：

```python
from shenbi.pipeline.machine import clear_checkpoint, set_checkpoint
from shenbi.pipeline.state import CheckpointType, PipelinePhase, PipelineState, ReviewDecision
```

`test_mismatch_settle_redo_entry_carries_prompt_and_re_raises`（`:126` 的 `_apply_reject_redo` 之后）与 `test_mismatch_memo_redo_re_raises_chapter_memo`（`:168` 的 `_apply_reject_redo` 之后）各加一行（第三个调用点 `test_mismatch_modify_freezes_cursor_and_queues_redo` 不直调执行器，不动）：

```python
    cli_mod._apply_reject_redo(state, state.pending_checkpoint, feedback="…")
    clear_checkpoint(state, ReviewDecision.REJECT)  # spec #125 rule 4: slot empty before a resume
```

（第一行是既有行，只作定位；新增的是第二行。）

`tests/pipeline/test_review_reject.py`——导入改为：

```python
from shenbi.pipeline.machine import clear_checkpoint, set_checkpoint
from shenbi.pipeline.state import CheckpointType, PipelineState, ReviewDecision
```

`test_per_chapter_reject_queues_settle_redispatch_with_staging`：在 `ran = cli_mod._execute_pending_re_dispatches(state, tmp_path)` 这一行之前加：

```python
    clear_checkpoint(state, ReviewDecision.REJECT)  # spec #125 rule 4: slot empty before a resume
```

`tests/unit/pipeline/test_cli.py::TestReDispatchRetryCap::test_failed_entry_dropped_after_retry_cap`：函数开头的局部导入为（`ReviewDecision` 并入既有的 state 导入，保持 isort 次序）：

```python
        from shenbi.pipeline.cli import RE_DISPATCH_RETRY_CAP, _execute_pending_re_dispatches
        from shenbi.pipeline.machine import clear_checkpoint
        from shenbi.pipeline.state import PipelineState, ReviewDecision
        from tests.unit.pipeline.conftest import write_chapter_drafts
```

循环改为（每轮「resume」之前先由人审批准上一轮的 ESCALATION）：

```python
        # drive the executor across "resumes" until the cap exhausts
        for _ in range(RE_DISPATCH_RETRY_CAP + 2):
            clear_checkpoint(state, ReviewDecision.APPROVE)
            _execute_pending_re_dispatches(state, tmp_path)
```

- [ ] **Step 9: 跑回归面**

```bash
uv run pytest tests/unit/pipeline/test_cli.py tests/unit/pipeline/test_queue_re_dispatch_gate.py \
  tests/unit/pipeline/test_audit_routed_settle_redispatch.py tests/integration/test_spec83_stale_chain.py \
  tests/unit/pipeline/test_spec83_stale_declarations.py tests/pipeline/test_redispatch_g4_and_draft_precheck.py \
  tests/pipeline/test_checkpoint_chapter_mismatch_guard.py tests/pipeline/test_review_reject.py \
  tests/unit/pipeline/test_review_reject_scoping.py tests/pipeline/test_redispatch_exit_cleanup_chain.py \
  tests/pipeline/test_staging_checkpoint_commit_alarms.py tests/unit/pipeline/test_drift_escalation_propagation.py \
  tests/unit/pipeline/test_escalation_pipeline_target_routing.py tests/unit/pipeline/test_chapter_loop.py \
  tests/unit/tools/test_regen_reset.py tests/pipeline/test_crash_recovery.py \
  tests/pipeline/test_private_imports_lint.py tests/pipeline/test_spec125_redispatch_batch_semantics.py \
  tests/pipeline/test_spec125_redispatch_defer_exit_chain.py -p no:cacheprovider -q --no-cov -p no:xdist
```

Expected: `258 passed, 1 skipped`（既有跳过；`test_private_imports_lint.py` 过＝未新增私有导入）。

- [ ] **Step 10: Commit**

```bash
git add src/shenbi/pipeline/cli.py tests/pipeline/test_spec125_redispatch_batch_semantics.py tests/pipeline/test_spec125_redispatch_defer_exit_chain.py tests/support/redispatch_exit_driver.py tests/unit/pipeline/test_queue_re_dispatch_gate.py tests/pipeline/test_checkpoint_chapter_mismatch_guard.py tests/pipeline/test_review_reject.py tests/unit/pipeline/test_cli.py
git commit -m "fix: spec #125 T1 — 重派队列一次排空至多一个检查点（顺延／失败后整批停／因果序消费端归一／槽守卫）"
```

---

### Task 2: `pipeline status` 露出待决文案与队列（T2）

`复杂度: infra`（触及 `src/shenbi/pipeline/`——协调者亲自实现）· `test_kind: tdd_red_green`

**Files:**
- Modify: `src/shenbi/pipeline/cli.py:1014-1041`（`cmd_status`；行号在 Task 1 落地后以 `def cmd_status` 定位）
- Modify: `tests/unit/pipeline/test_cli.py`（`TestStatusCommand` 增一例；`:25-30` 的 state 导入增 `CheckpointData`）

**Interfaces:**
- Consumes: `CheckpointData.context: str | None`（`state.py`）；`PipelineState.pending_re_dispatches: list[dict[str, Any]]`（`state.py:256`）
- Produces: `cmd_status` JSON 增两键 `checkpoint_context: str | None`、`pending_re_dispatches: list[dict[str, str | int | None]]`（每项 `skill`／`chapter`／`attempts`／`deferred_reason`，缺值 `None`）；既有六键不动

- [ ] **Step 1: 写失败测试**（`tests/unit/pipeline/test_cli.py`）

`:25-30` 的导入改为：

```python
from shenbi.pipeline.state import (
    CheckpointData,
    CheckpointType,
    ClosureState,
    GenesisState,
    PipelinePhase,
)
```

作为 `TestStatusCommand` 的新方法追加在 `test_status_missing_project` 之后（下面的代码块被格式化工具脱去了类体缩进——落盘时整体缩进 4 空格放入类体，`self` 参数保留）：

```python
def test_status_exposes_checkpoint_context_and_queue(
    self, tmp_path: Path, sample_seed_content: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec #125 T2: the human sees the pending checkpoint's text and the queue with deferral reasons."""
    project_dir = _init_project(tmp_path, monkeypatch, sample_seed_content)
    state = load_state(project_dir)
    state.pending_checkpoint = CheckpointData(
        type=CheckpointType.ESCALATION, chapter=1, context="重派队列未能排空"
    )
    state.pending_re_dispatches = [
        {
            "skill": "shenbi-state-settling",
            "checkpoint_type": "per-chapter",
            "chapter": 1,
            "attempts": 1,
            "deferred_reason": "prior_failure",
        },
        {"skill": "shenbi-chapter-revision", "checkpoint_type": "per-chapter", "chapter": 2},
    ]
    save_state(project_dir, state)

    rc, out = _run(["status", str(project_dir)], monkeypatch)
    result = json.loads(out)

    assert rc == 0
    assert result["checkpoint_context"] == "重派队列未能排空"
    assert result["pending_re_dispatches"] == [
        {
            "skill": "shenbi-state-settling",
            "chapter": 1,
            "attempts": 1,
            "deferred_reason": "prior_failure",
        },
        {
            "skill": "shenbi-chapter-revision",
            "chapter": 2,
            "attempts": None,
            "deferred_reason": None,
        },
    ]
```

- [ ] **Step 2: 跑测试确认失败**

```bash
uv run pytest "tests/unit/pipeline/test_cli.py::TestStatusCommand" -p no:cacheprovider -q --no-cov -p no:xdist
```

Expected: `test_status_exposes_checkpoint_context_and_queue` FAIL with `KeyError: 'checkpoint_context'`；其余两例 PASS。

- [ ] **Step 3: 实现**（`cli.py` `cmd_status` 的 `emit_json` 字典，在 `"checkpoint_artifact": cp.artifact,` 之后追加两键）

```python
            "checkpoint_context": cp.context,
            "pending_re_dispatches": [
                {
                    "skill": e.get("skill"),
                    "chapter": e.get("chapter"),
                    "attempts": e.get("attempts"),
                    "deferred_reason": e.get("deferred_reason"),
                }
                for e in state.pending_re_dispatches
            ],
```

- [ ] **Step 4: 跑测试确认通过**

```bash
uv run pytest "tests/unit/pipeline/test_cli.py::TestStatusCommand" tests/unit/pipeline/test_e2e.py -p no:cacheprovider -q --no-cov -p no:xdist
```

Expected: `15 passed`（`test_e2e.py` 对 status 键是子集读取，新增两键零回归）。

- [ ] **Step 5: Commit**

```bash
git add src/shenbi/pipeline/cli.py tests/unit/pipeline/test_cli.py
git commit -m "feat: spec #125 T2 — pipeline status 露出待决检查点文案与重派队列"
```

---

## AC 覆盖表

| Spec 验收 | Task | 测试 |
|---|---|---|
| 1 T1–T2 判据全绿 | 1–2 | 各 task 测试＋阶段 7 `just check` |
| 2 回放实证 A–C（含 C 的 reject／modify 两入口与在飞倒序队列） | 1 | (a) `test_two_raisers_each_get_their_own_checkpoint`、(b) `test_failure_before_raiser_defers_raiser_and_keeps_order`／`test_dropped_predecessor_lets_settle_run_on_unchanged_chapter`、(b′) `test_unrelated_failure_still_holds_a_raiser`、(c) `test_per_chapter_decision_puts_revision_before_queued_settle`、(d) `…with_failing_revision_escalates_before_settle`、(e) `test_in_flight_inverted_queue_is_normalised_at_drain`、子进程四格 `test_first_raiser_survives_the_exit_cleanup_and_gets_its_review` |
| 3 回放实证 D（修后不再产生滞留） | 1 | (b) 末尾 `not (project / "staging").exists()`＋孤儿哨兵零点火 |
| 4 回放实证 E（ESCALATION 存活到人审） | 1 | (i) `test_step_raised_escalation_holds_the_queue`＋`TestSlotGuard`；(j) `test_exit_hook_persists_the_executors_in_memory_result` |
| 5 回放实证 F（派生重算在祖先落地／出队后执行） | 1 | (f) 三支 |
| 6 实弹验收 | — | 随用户令，不在本 plan（vol1 现存队列 1 条，不触发顺延） |

**测试层级**：全部为 T1 单元／集成（进程内公开 seam＋子进程 driver），无真实派发（F947 离线可复验：只打桩 `dispatch_skill`／`run_gate_g4`／`run_chapter_step`）。**fixture 真实性**（G0.9）：无 `tests/fixtures/` 手写 fixture；场景输入为 tmp_path 内构造的结构性状态文件（pipeline-state.json／章草稿），属「constructed structural inputs」豁免类。

## 变异可判别验证（阶段 7 执行，逐条留输出）

对 `cli.py` 临时施加下列变异，各跑点名的用例确认转红，再 `git checkout -- src/shenbi/pipeline/cli.py` 复原：

| 变异 | 点名用例（必红） |
|---|---|
| 规则 1 关闭（`if raised:` 分支注释掉） | (a) `test_two_raisers_each_get_their_own_checkpoint` |
| 规则 2 关闭（`if failed:` 分支注释掉） | (f) `test_failed_settle_holds_derived_resyncs_until_it_lands`、(g) `test_failure_holds_unrelated_entries_too` |
| 规则 3 关闭（`reordered = _normalize_re_dispatch_order(...)` 行注释掉） | (c)、(e) |
| 表外下标非 −1（`_re_dispatch_table_index` 的默认返回改 `99`） | (f) `test_redo_of_rejected_settle_lands_before_derived_resyncs` |
| 顺延进 `remaining`（规则 1 分支改 `remaining.append((idx, entry))`） | (a)（假 ESCALATION） |
| 槽守卫关闭（`if is_at_checkpoint(state):` 分支注释掉） | (i)＋`TestSlotGuard::test_pending_checkpoint_holds_a_non_empty_queue` |
| 槽守卫前移到空队列早退之前 | `TestSlotGuard::test_pending_checkpoint_with_empty_queue_returns_false` |
| unknown 检查移到顺延判定之后 | (g) `test_unknown_entry_never_survives_a_drain[raise]` |

子进程格与进程内格的「HEAD 必红」证据＝Task 1 Step 5 的实跑输出（测试先于实现落盘，红在先、绿在后）。

## 回归面与门禁

- 每 task 收尾：上文「回归面」命令（17 文件＋两个新 spec125 测试文件）全绿（Task 1 调整 4 个既有用例后）。
- 阶段 7：`just check` 全绿。
