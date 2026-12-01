# Spec #126 · 章节完成检查点不得覆写待决检查点（chapter-complete-checkpoint-overwrite）

**日期**：2026-12-01｜ **系列**：实现审计清偿批（#125 价值门第 5、6 轮与阶段 3 设计审查登记的范围外项立项）｜ **状态**：Done (PR #405)（r1.2，2026-12-02 · 阶段 2 事实核实＋阶段 3 设计审查修正；阶段 8 终审 F1 修复同批——ESCALATION approve 随迁 staged truth 提交）｜ **优先级**：🟠 P1

**动机证据**（HEAD `f2f86127`，`src/shenbi/pipeline/chapter_loop.py`；实证＝代码阅读＋#125 第 6 轮 fresh-context 驳斥者直调 `_complete_chapter` 的双配置探针：默认配置 `before=escalation -> after=per-chapter`）：
- `route_revision_after_resonance`（`:3456-3467`）在 `cs.audit_results["resonance_pending"]` 时升 ESCALATION——文案「resonance 硬门待人机复核……章节不得静默过关」；现网由审计波次收尾 `_wave_close_for_n`（`:3237`）调用，其后 `_run_audit_wave_step` 无条件 `_advance`（`:4484`）。
- `_complete_chapter`（`:2544-2553`）在 `per_chapter_review_enabled` 时**无条件** `set_checkpoint(PER_CHAPTER)`——单待决槽盲覆写（`src/shenbi/pipeline/machine.py:69-87`）：同一编排轮内（审计波次步升起的 ESCALATION 在修订步收尾 `_advance`→`_complete_chapter` 时被覆写）被通用的「Chapter N complete」替换，人审拿不到硬门裁定请求，「不得静默过关」落空。默认配置、重派队列为空的正常路径下每个 `resonance_pending` 章节必经（队列非空时 #125 规则 4 先行截停，ESCALATION 幸存）。
- `chapter_loop.py` 全文零处 `is_at_checkpoint`：步骤运行器从不因槽内已有检查点而停。
- 既有测试 `tests/pipeline/test_routing_semantics_guards.py::test_resonance_pending_blocks_chapter_completion` 的 docstring 写明相反意图（「The per-chapter checkpoint must not rise silently over an unevaluatable hard gate」），却只断言到路由函数升 ESCALATION，未穿过 `_complete_chapter`。

**触及的不变量维度**：无（检查点状态机基建——不触叙事维度槽）

---

## 0. 根因

主环的章节收尾与 #125 实证 E 同族：步骤内升起的检查点之后，流程不认槽。#125 规则 4 只护住重派执行器（队列侧，`per_chapter_review_enabled=False` 配置自然可达）；默认配置下同一触发在 `_complete_chapter` 被主环自己覆写，无主。

**用户裁定（缺省取向，未裁前按缺省走价值门）**：`_complete_chapter` 升 PER_CHAPTER 前若槽非空，保留既有待决检查点（硬门裁定优先于逐章评审）、照常推进游标并返回 True；人审裁决该检查点后，下一次 resume 继续推进。不做多槽、不做检查点排队。

**备选案已评估**：
- 「`set_checkpoint` 全局拒绝盲覆写」——否决（同 #125）：波及核心状态机全部升检查点站点，异常逃逸即不存盘。
- 「并入 #125」——否决：主环收尾侧、非队列批语义（#125 阶段 3 设计审查 I2 裁定另立）。

## 1. 任务分解

### T1 · `_complete_chapter` 槽守卫

- `_complete_chapter`（`chapter_loop.py:2468-2554`）在游标推进之后、`per_chapter_review_enabled` 支内且 `set_checkpoint(PER_CHAPTER)` 之前：`if is_at_checkpoint(state): log.warning("per_chapter_deferred_by_checkpoint", ...)` 并 `return True`（点名被保留的检查点类型与章号）。`per_chapter_review_enabled=False` 支不变（仍 `return False`）。同步更新函数 docstring 返回值契约（True = 需要人审：新升 PER_CHAPTER 或既有检查点保留）。
- 测试：扩 `test_resonance_pending_blocks_chapter_completion` **直调** `cl._complete_chapter`（模块别名，避免 private-import baseline 增量；注意经 `run_chapter_step` 进入时 `step_index >= len` 直接 return True、与修复同态，不构成 HEAD 红），默认配置并显式钉 `per_chapter_review_enabled is True`（保判别力）——断言待决仍＝escalation、context 仍含「resonance 硬门」、游标已进下一章 step 0、返回 True，并捕获断言 `per_chapter_deferred_by_checkpoint` 事件恰一次（先例 `tests/pipeline/test_spec125_redispatch_batch_semantics.py:747`）；无待决时行为不变（回归钉：PER_CHAPTER＋「Chapter N complete」）；`per_chapter_review_enabled=False` 支不受影响（回归钉：return False、待决不被清除）。HEAD 必红（HEAD 待决＝per-chapter）。
- 判据：默认配置下 resonance_pending ESCALATION 存活到人审；`just check` 全绿。

## 2. 验收

1. T1 判据全绿；
2. 回放：默认配置＋resonance_pending → `_complete_chapter` 之后待决＝escalation（HEAD 为 per-chapter）——由 T1 直调用例承载（同 T1 断言，不单列执行）；
3. 实弹验收（随用户令）：续跑窗口内若出现 resonance_pending，人审看到的是硬门裁定文案而非通用逐章评审（实弹以 approve/reject 裁决；MODIFY 的跨章 feedback 面见 §3 范围外，不在本份验收）。

## 3. 风险

- 步调：多一次人审（与 #125 规则 4 同族）。
- PER_CHAPTER 被保留的 ESCALATION 挤掉后不再补升：该章的逐章评审面由人审 ESCALATION 时一并完成（已知取舍；检查点 context 不会提示「逐章评审已并入」，执行期记 spec-deviations 提醒人审动作）。
- 阶段 8 终审 F1 修复（本次纳入）：PER_CHAPTER approve 原本还承担「settle redo 后 staged truth 的提交」责任（`cli.py` 的 `_commit_staging_for_checkpoint` 文档）；守卫让 ESCALATION 成为唯一出口后，该提交点必须随迁——游标已过章（`_chapter_mismatch`）的 ESCALATION approve 现携带 `commit_pending_truth=True`，与 PER_CHAPTER 同法提交 `staging/truth/*.md`＋settle sidecar 并清 staging（无 staged truth 时保持 no-op 且不清 staging）。
- 范围外（既有、不动）：
  - 步骤内升 ESCALATION 后循环继续跑下一步（队列空时）；`per_chapter_review_enabled=False` 配置下该形态可静默过关（#125 规则 4 只护非空队列）。
  - `--auto` 的自动提交路径静默清除带标记产物（#125 实证 D 第二条下游）。
  - bundle 两成员同时 pending：第二次 `set_checkpoint(ESCALATION)` 在 `_complete_chapter` 之前覆写第一次（`chapter_loop.py:4479-4481` 逐成员 close）——单槽既定，用户裁定不做多槽/排队。
  - 人审 reject 被保留的 ESCALATION 只 `_reset_retry_budget`（`cli.py:1323-1324`）：不回卷、不重评硬门、不重做，resume 直接进下一章（既有 ESCALATION 语义，非本修法引入；本修法使其成为硬门唯一出口而更可见）。
  - 决议面随本修法可见化（既有 ESCALATION-at-completion 语义，另立项跟进）：人审选 MODIFY 时 feedback 无按章 redo 可落（`DERIVED_TRUTH_MAP` 无 escalation 键，`cli.py:62-93`），同时写 one-shot `modify_feedback`（`cli.py:1551-1552`）与死键 `ch{N}-pipeline-volume-align`（feedback 存储块 `cli.py:1465-1520` 无 decision 门，MODIFY 与 reject 均写；`ESCALATION_PIPELINE_TARGET` `chapter_loop.py:158-160` 无该映射）；one-shot 被下一章首个 serial dispatch 消费（`chapter_loop.py:1366-1371`）——第 N 章意见注入第 N+1 章。本份不修，实弹验收以 approve/reject 为主。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- 待决为其它类型（如步骤升起的 STATE_SETTLE）→ 同样保留（槽守卫不看类型）。
- PER_CHAPTER 被保留后游标已进下一章 → 与 `_complete_chapter` 现行游标推进一致，`run_chapter_step` 返回 True，循环即 return。
- bundle 章 → 同一路径（`_complete_chapter` 对领头章调用一次）；两成员同时 pending → 第二次升检查点在 `_complete_chapter` 前覆写第一次（单槽既定，见 §3 范围外）。
- `per_chapter_review_enabled=False` → 本就不升 PER_CHAPTER，零改动；队列非空时由 #125 规则 4 护住，空队列时该配置仍可静默过关（§3 范围外已登记）。
- 人审 reject 该 ESCALATION → `_reset_retry_budget`，PER_CHAPTER 不补升，且不重评硬门、不重做（既有 ESCALATION 语义；见 §3 范围外）。
- 人审 MODIFY 该 ESCALATION → feedback 无按章 redo 可落，one-shot 进入下一章首个 serial dispatch（决议面既有语义，见 §3 范围外；非根因复发——硬门仍被裁决）。
- 队列非空且待决（#125 实证 E 形）→ #125 规则 4 在循环顶护住，两件互补。

**⑤ 候选机制清单**（buy-before-build）：`is_at_checkpoint`（`machine.py:155`）＋ #125 规则 4「待决则扣住、log、返回 True」惯用法（`cli.py:337-345`，主出处；`closure.py:275-279` 为同族次例）。无新建机制。

**测量语义回执（v8.1 L1–L5，触及面：无阈值／门／评分）**：L1–L3、L5 未触及；L4——HEAD 必红断言＝`_complete_chapter` 之后的待决类型。
