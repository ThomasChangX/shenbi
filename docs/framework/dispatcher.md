# Dispatcher

派发有两个入口。各有各的路由，写审计包装也不共用。

- `pipeline.dispatch_helper.dispatch_skill`：流水线的编排模块调它，比如 `pipeline/chapter_loop.py` 和 `genesis.py`。它有两条路由，加一个无后端时的终局分支。
- `shenbi-dispatch` 命令：独立入口，T1 单技能测试用。`dispatch_skill` 不拉起它。它也不读 `SHENBI_LLM_API_KEY`。

## `dispatch_skill` 的路由决策树

判定按先后做，命中一条就返回。

```mermaid
graph TD
    S["dispatch_skill"] --> K{"设了<br/>SHENBI_LLM_API_KEY ?"}
    K -->|是| R1["路由 1<br/>OpenAI 兼容 API<br/>dispatch_via_api"]
    K -->|否| C{"PATH 上有<br/>codex 或 zcode ?"}
    C -->|是| R2["路由 2<br/>IDE 智能体子进程<br/>_dispatch_via_ide"]
    C -->|否| R3["终局<br/>无后端，直接返回失败结果"]
    R1 --> W["_with_write_audit"]
    R2 --> W
```

| 先后 | 命中条件 | 派发体 | 写审计包装 | 成功时返回 | 失败时返回 |
|------|----------|--------|------------|------------|------------|
| 1 | `SHENBI_LLM_API_KEY` 非空 | `dispatch_via_api`，走 OpenAI 兼容 API | `_with_write_audit` | `DispatchResult(True, 0, <模型输出>, "")` | `DispatchResult(False, -1, "", <原因>)` |
| 2 | 没设 key，PATH 上找得到 `codex` 或 `zcode` | `_dispatch_via_ide`，拉起 `<cli> exec …` 子进程，提示词走 stdin | `_with_write_audit` | `DispatchResult(True, 0, <智能体 stdout>, <智能体 stderr>)` | `DispatchResult(False, -1, "", <原因>)`。智能体自己非零退出时是 `DispatchResult(False, <它的退出码>, <stdout>, <stderr>)` |
| 终局 | 三样都没有 | 没有派发体，不起任何进程 | 不经写审计 | 不会成功 | `DispatchResult(False, -1, "", <两条出路>)` |

`DispatchResult` 的四个字段依次是 `success`、`returncode`、`stdout`、`stderr`。

- **路由 1 不看 PATH。** key 和 IDE CLI 都在时走 API。
- **路由 2 的探测在 `_find_ide_cli`，先找 `codex`，再找 `zcode`。** 两者用同一组按 codex 写的参数：`exec --skip-git-repo-check -c sandbox_permissions=workspace-write -C <项目目录> -`。zcode 专属的参数没有测过。
- **终局分支**只记一条错误日志 `dispatch_no_backend`，然后返回失败结果。它不起子进程、不跑写审计、不写用量账本。`stderr` 原文是：

  ```text
  no LLM backend: SHENBI_LLM_API_KEY is not set and neither codex nor zcode is on PATH. Set SHENBI_LLM_API_KEY (API route), or install the codex or zcode CLI (IDE route).
  ```

- **写审计可以改写两条路由的结果。** 派发体返回成功，审计却发现越权写或漂移时，结果改写成 `DispatchResult(False, 2, <stdout>, <stderr> 加一行 write-audit GATE_FAIL: <原因>)`。
- **派发体抛出自己没接住的异常时，`dispatch_skill` 也抛。** `_with_write_audit` 记一条 `dispatch_exception`，照常审计，再把原异常抛出去。它不把异常改写成结果。
- **用量账本**在 `<项目目录>/cost/token-ledger.jsonl`。路由 1 每次尝试记一行，拿到用量的那一行记实测值，没拿到的记估算下界。路由 2 成功时记一行估算下界，带 `estimated: true`，因为 CLI 不报用量。
- **`round_dir` 只决定写审计的账本落在哪个目录**，也就是 `write-audit.jsonl` 和 `trace.jsonl` 所在的目录。不给就是项目目录。
- `DispatchContext.path_context` 给了值时，判定之前先把 `[path-context]` 行接在提示词末尾。两条路由都看得到这一行。
- 两条路由的超时都由 `_compute_dispatch_timeout` 算：基础 900 秒，按章节文件大小每 KB 加 30 秒，上限 1800 秒。`shenbi-state-settling` 再翻倍，仍受这个上限。

## 无后端时两个入口各给什么

| 入口 | 给什么 |
|------|--------|
| `dispatch_skill` | 返回 `DispatchResult(False, -1, "", <两条出路>)`，不抛异常 |
| `shenbi-dispatch` 命令 | G1 通过之后抛 `DispatcherError`。`dispatch_with_write_audit` 记一条 `dispatch_exception`，照常记一行审计，再把异常抛出去。命令以未捕获的 traceback 退出，退出码是 1，消息在最后一行 |

两处消息写的是同样两条出路。一条是给流水线设上 `SHENBI_LLM_API_KEY`，让 `dispatch_skill` 走 API 路由。另一条是装 `codex`，`dispatch_skill` 也认 `zcode`。

`shenbi-dispatch` 那一条也写了环境变量的名字，但命令本身不读它，读它的是流水线的 API 路由。它的原文是：

```text
internal mode has no LLM backend, cannot score. Install the codex CLI for dispatch, or set SHENBI_LLM_API_KEY and use the pipeline API entrypoint (pipeline/dispatch_helper).
```

## 两个写审计包装各管哪条路由

| 包装 | 管哪条路由 | 快照根 | 账本目录 | 派发成功而审计不过 | 审计链自己出错 |
|------|------------|--------|----------|--------------------|----------------|
| `dispatch_helper._with_write_audit` | `dispatch_skill` 的路由 1、2 | 项目目录。`uses_staging=True` 时连 `staging/` 下的副本一起看，比对前折回声明路径 | `round_dir`，不给就是项目目录 | 改写成 `DispatchResult(False, 2, …)` | 放行：记 `write_audit_infra_error` 错误日志，账本留一行 `audit_skipped: true`，trace 留一条 `AUDIT_SKIPPED`，派发结果不变 |
| `executor.dispatch_with_write_audit` | 只有 `shenbi-dispatch` 命令 | `round_dir` | `round_dir` | 返回码改成 2 | 不放行：返回码置 2，并抛出 |

两个包装的拓扑相同。它们依次做前快照、派发、后快照、比对、记账，这几步放在 `finally` 里，派发抛异常时也跑。跑完之后，派发抛出的异常原样再抛出。两个包装各管各的入口，不合并。放行那一条的完整裁决见 [gates.md](gates.md) 的「写审计自身故障的放行裁决」一节。

## `shenbi-dispatch` 命令

```bash
uv run shenbi-dispatch <skill> <test_type> <round_dir> [prompt]
```

调用链依次经过 `dispatcher.cli.main`、`dispatch_with_write_audit`、`executor.dispatch`。多词的提示词用空格接成一个。

| 步骤 | 做什么 | 退出码 |
|------|--------|--------|
| 参数 | 不足 3 个时记一条 usage 日志 | 1 |
| G1 | 跑 `uv run shenbi-validate G1 …`。设了 `SHENBI_G1_SKIP_READS` 时，先丢掉匹配其中样式、并且不存在的读 | 不过时是 1 |
| `detect_mode()` | 纯探测，不抛异常。PATH 上有 `codex` 返回 `codex`，否则返回 `internal` | |
| `codex` | `modes.codex.dispatch_codex` 用 `codex exec -C <round_dir> -o <raw> <prompt>` 取回评分 JSON，做单评分者塌缩检查，再跑 `uv run shenbi-score …`，把完成情况写进 `progress.json`，把评分 JSON 打到 stdout | 成功是 0。失败是 1 或评分子进程的退出码。超时抛异常 |
| `internal` | 没装 codex。硬拒绝，抛 `DispatcherError`，见上面「无后端时两个入口各给什么」 | 1 |
| G2 | 执行之后才跑，要非 pipeline 轮次、执行成功、有声明输出三样都成立。非 pipeline 轮次指目录里没有 `pipeline-state.json`。pipeline 轮次跳过，输出交给 G4 和 G6 | 不过时是 1 |

实现：`src/shenbi/dispatcher/`（`cli.py`、`executor.py`、`modes/codex.py`）。

钉住这一页的测试：

- `tests/unit/pipeline/test_dispatch_helper.py`：路由先后和终局分支
- `tests/unit/pipeline/test_dispatch_skill_write_audit.py`：路由 1、2 的写审计，含审计链出错时放行
- `tests/unit/test_t4_scatter_guards.py`：`shenbi-dispatch` 的写审计链出错时置 2 并抛出
- `tests/unit/dispatcher/test_cli_backend_selection.py`：命令的两种后端
- `tests/unit/test_dispatcher_modes.py`：`detect_mode` 之后的硬拒绝
