# Gates

Shenbi uses 11 validation gates to enforce pipeline integrity (G0-G7 plus G_TRANSITION/G_DISPATCH/G_RECONCILE):

| Gate | Purpose |
|------|---------|
| G0 | Round creation environment check |
| G1 | Pre-dispatch input validation |
| G2 | Output file validation |
| G3 | Scoring readiness |
| G4 | Skill-specific quality checks |
| G5 | T2 phase boundary |
| G6 | T3 pipeline integrity |
| G7 | Post-round audit |

Run via `just gate <Gx> [args]` or `uv run shenbi-validate <Gx>`.

## Result schema: sampling disclosure (C29)

Gate result JSON (`GateResult`, `src/shenbi/status.py`) carries two optional
disclosure keys introduced by C29 (spec #43):

- `checks[].input_sampled: true` — attached by a check when any of its input
  text was read as a clipped prefix (`clip_with_disclosure()` in
  `gates/shared.py`, replaces raw `[:3000]`/`[:5000]` slicing).
- `sampling_disclosed: "n/m checks ran on sampled input"` — top-level summary
  aggregated by `gate_G5`/`gate_G6`, persisted in gate-marker JSON by
  `write_gate_marker` and surfaced in the G7.13 re-run note.

Both keys are additive (`GateResult` is `total=False`); consumers reading only
`status`/`checks` are unaffected. Count-based sampling caps
(`files_sampled`/`findings_capped`) are documented in
[_sampling-policy.md](sampling-policy.md).

## G1.4 `.bak` 写豁免裁决（spec #48 C34 / F412）

G1.4 对 in-place 修改型 skill（`BACKUP_SKILLS` 名单）在 dispatch 前创建源文件 `.bak` 备份。这是 gate checker「纯验证无副作用」规则的**唯一成文豁免**：

- **豁免范围**：仅 G1.4 的幂等备份写（`.bak` 已存在即跳过，不重写）；不含其他任何写。
- **裁决（Option B，2026-09-07）**：保留 checker 内写而非移至 dispatcher 预阶段（Option A）。理由：G2.11 truth-diff 的 `.bak` 读方契约（`bak_path`，gates/shared.py）与 dispatcher 失败恢复路径已依赖「G1 运行时 .bak 已存在」时序；Option A 需迁移 executor run_g1 subprocess 接线 + G1.4 SKIP 分支 + G2.11 读方三处，破坏面大于收益，且引入「G1 未跑但 G2.11 期望 .bak」新时序洞。
- **锚定**：`.bak` 锚定 = 源文件同目录（见 [paths.md](paths.md)）。

## 写审计自身故障的放行裁决（spec #94 T5 / r2.3 增补）

生产派发路由（API 与 IDE CLI，经 `pipeline/dispatch_helper.py` 的 `_with_write_audit`）在写审计基础设施自己出错时放行：后置快照、`audit_writes`、账本记录三环任一抛异常，派发结果照常返回，这次派发没有审计结论。这是 AGENTS.md「no gate can be skipped」的一类成文例外：被跳过的不是 gate，是审计基础设施自己出错时的那次审计。它和上面 G1.4 一节不是同一条规则的豁免：G1.4 豁免的是「checker 无副作用」，本节豁免的是「门不可跳过」。

- **被跳过的不是 gate**：写审计照常尝试执行（`finally` 钩子，派发抛异常时也跑），出错的只是这一次审计的基础设施（快照、比对、记账）。审计链正常跑完时的结论语义不变：违规或漂移照样把 rc=0 的派发降为 GATE_FAIL（`success=False`、`returncode=2`）。
- **范围只限这一种出错**：只有审计链抛出基础设施异常才放行。只管 `shenbi-dispatch` 命令的 `dispatch_with_write_audit`（`dispatcher/executor.py`）在同一种出错下做法不同：置 rc=2 并抛出（spec #38 F517），本节不改变它。
- **放行时留下的可查标记**：除 `write_audit_infra_error` 错误日志外，`audit/record.py` 的 `record_audit_skipped` 向账本 `write-audit.jsonl` 追加一行（`skill`、`audit_skipped: true`、`exc_type`、`exc_msg`），并向 trace 追加一条 `AUDIT_SKIPPED` 事件。账本行故意不带 `blocked`：没有结论，不冒充通过，也不冒充拦截。账本和 trace 各自尽力写、绝不抛出；两处都写不进去时只剩 `write_audit_skip_marker_failed` 错误日志，派发结果仍不受影响。
- **事后怎么查**：按 `"audit_skipped": true` 数 `write-audit.jsonl` 的行，或按 `action == "AUDIT_SKIPPED"` 筛 `trace.jsonl`，得到没被审计的派发清单。
- **钉住它的测试**：`tests/unit/pipeline/test_dispatch_skill_write_audit.py` 的 `test_audit_infra_crash_preserves_dispatch_result`（放行不变）与 `test_audit_infra_crash_leaves_machine_checkable_skip_marker`（留痕）。

## spec #80 前向门回放口径

manifest 门行对**已生成章不回放**（spec #83 T7 文档化）：`pipeline-manifest.json` 的 G4 门记录为 latest-wins 面——历史失败重试记录被最新结果覆盖，对已生成章节回放历史门行既不可达也不构成验收面。卷一 10-29 章的记录剥离即此口径；卷二起 regen-accept 判据 2b 按本口径执行（读最新记录，不回放重放历史）。

### g4_cross_chapter —— 非注册表门（spec #89 T5）

`g4_cross_chapter`（src/shenbi/gates/g4/cross_chapter.py）**不在 build_checkers 注册表**：
pipeline 于 chapter_loop.py 直连调用（需跨章上下文装配——上一章内容/前窗 plan——
注册表的 per-round 单文件形态装不下）。注册表口径的「哪些门存在」不包含它；
新增跨章门须同样走直连+本文档登记，不得默默进注册表。

## 散文↔门裕度（spec #93 T2）

散文（SKILL.md 教学面）与门（G4 执行面）的阈值**有意不同**——提示比门严是 prompt 工程设计：
自动化生成文本在对应指标上天然偏多，门给裕度防重派风暴，散文保持高压引导模型自律。
改任一侧前先读本节；把散文「对齐」到门值=改变 LLM 行为，属 prompt 变更须走内容批。

- **转折词**：散文预算 1/3000（chapter-drafting SKILL 字面 ×5 :92-94/:108/:185＋公式形态 [字数/3000] :174）
  / 门限 1/1000（`chapter_drafting.py` 的 `TRANSITION_CAP_PER_1000` 定义处；阈值单源见 spec #127）——3× 裕度。
- **疲劳词**：散文面=禁用词出现即报错＋慎用词每章 >3 报警（genre-config SKILL.md 疲劳词管理节）
  / 门面=禁用∪慎用命中 >8 FAIL（chapter_drafting.py `_check_fatigue`，spec #93 T6 接线后门实读
  genre-config 词表）——门对禁用词同样给自动化裕度（散文零容忍 vs 门 ≤8），与转折词同一裕度模式。
