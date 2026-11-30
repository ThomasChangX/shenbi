# Spec #125 · 重派队列单检查点槽：升检查点后余下条目顺延（redispatch-queue-single-checkpoint-slot）

**日期**：2026-11-29｜ **系列**：实现审计清偿批（#121 价值门 r2 轮实证拆出）｜ **状态**：Design（r2，2026-12-01 · 价值门 REWRITE：可达性更正＋失败压过升检查点的镜像变体并入＋行号对齐 HEAD `cabf0fcf`；r1.1 2026-11-29；r1 2026-11-29）｜ **优先级**：🟠 P1

**动机证据**（HEAD `cabf0fcf`，`cli.py` 与 `2eac461a` 相同；实证＝离线重放，零派发，仅打桩 LLM 调用与 G4）：
- `src/shenbi/pipeline/cli.py:268-477`：`_execute_pending_re_dispatches` 的 for 循环（`:284-447`）逐条执行队列里的**全部**条目；其中 settle 重派（`:391-409` → `STATE_SETTLE`）与 planning redo（`:410-425` → `CHAPTER_MEMO`）两类条目成功（章号非空且过 G4）即经 `_raise_staging_checkpoint` 升检查点；`src/shenbi/pipeline/machine.py:69-87`：`set_checkpoint` 只有一个待决槽，后写覆写先写。批尾（`cli.py:449-476`）`remaining or dropped` 非空时再 `set_checkpoint(ESCALATION)`——同样覆写槽内已有的任何检查点。
- **实证 A（双升检查点条目同批）**（#121 r2 轮 8 格；r2 驳斥轮在 HEAD 复现）：

  | 同批条目 | 退出钩子 | 批后待决 | 批准提交 | 静默丢失 |
  |---|---|---|---|---|
  | settle→memo | 未启动 | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | settle→memo | 已启动 | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | memo→settle | 未启动 | state-settle | 仅 settle 真相 | memo 的重做 plan |
  | memo→settle | 已启动 | state-settle | 仅 settle 真相 | memo 的重做 plan |

  先入队条目的产物在每一格都丢失。丢失时 `cmd_review(approve)` 返回 ok、队列已空，此后没有任何检查点代表被丢的那一条。
- **实证 B（失败压过升检查点——自然流程可达）**（r2 驳斥轮，HEAD 重放，协调者封锁网络复跑一致）：PER_CHAPTER 被拒入队的顺序是 `[chapter-revision@ch, state-settling@ch]`（`DERIVED_TRUTH_MAP`，`cli.py:74-92`）。revision 失败一次、settle 成功时——批后 `pending=escalation`、队列 `=[revision(attempts=1)]`、两份已打标记的 settle 真相在 staging；ESCALATION 批准返回 rc=0 且不提交不清暂存（`cli.py:808-809`）；下一次排空 revision 成功后 `pending=none`、队列空、**两份已打标记真相没有任何检查点拥有**。成功条目不会被重新入队（`cli.py:449` 只回写 `remaining`），settle 检查点永不 re-fire。
- 机制四要素：①单待决检查点槽；②批内逐条升检查点；③批尾 ESCALATION 无条件覆写；④批准提交末尾无条件 `clear_staging(project_dir)`（`cli.py:840-843`）——带标记的产物活过退出清理，却在后者批准时被清掉。
- **可达性更正（r2）**：r1 称「两条目可以来自两个不同的评审进程」——**已驳回**。`_orchestrate_to_checkpoint` 的 `while True` 每轮迭代顶（`cli.py:525-530`）先排空队列再做任何步骤，评审又必须先有待决检查点；一次 `cmd_review` 至多入队一条升检查点条目（`_queue_re_dispatches` 的 PER_CHAPTER＝revision＋settle，`:1199`／`:1431`；`_defer_redo_to_re_dispatch_queue` 一条，`:1164`／`:1169`／`:1408`／`:1413`）；带失败条目的排空必以 ESCALATION 收尾，而 ESCALATION 评审不入队（`:1200-1201`）。故实证 A 需要**手工编辑／恢复的状态或中断的 resume**；`pipeline-resume.log` 覆盖期内只有单条目排空（未核双条目，不结论）。**实证 B 不需要**——它就是 PER_CHAPTER 被拒后的正常路径，只要求 revision 重派失败一次。
- 既有注释已表达相反意图而未实现：`cli.py:452-455`「Failures dominate a concurrent settle re-raise: the settle checkpoint re-fires once the queue drains clean」。

**触及的不变量维度**：无（重派队列与检查点状态机基建——不触叙事维度槽）

---

## 0. 根因

重派队列把「批内全部条目一轮执行完」当作目标，而评审模型是「一次一个待决检查点」；两者叠加批尾 ESCALATION 的覆写与批准时的无条件清暂存，使「同批多条目各自拥有一次人审」不可能成立。#121 T2 的打标记只保证产物活过**退出清理**，管不到**批准时的清理**。

**用户裁定（缺省取向，未裁前按缺省走价值门）**：某条目成功升检查点后，本轮不再处理余下条目——余下条目原样保留在队列，待该检查点裁决后的下一次 resume 继续排空；仅失败／丢弃条目触发 #46 的 ESCALATION。

**备选案已评估**：
- 「批准时按检查点面 scoped 清理、保留别检查点的带标记产物」——否决：被保留的产物没有任何待决检查点会批准它，等于把静默丢失换成静默滞留。
- 「多个待决检查点槽」——否决：`pending_checkpoint` 是单槽，全仓 `is_at_checkpoint`／`cmd_review`／resume 转移逻辑都按单槽写，改动面远大于收益。
- 「只做 #121 T2 的 ERROR 可见性补丁」——不足：可见不等于不丢。
- 「升检查点后让失败条目留队、ESCALATION 推到下一次排空（不覆写）」——否决（r2）：已达重试上限的 `dropped` 条目不回写队列（`cli.py:449`），推迟即静默丢弃，#46 失去意义。
- 「失败后仍派发后续升检查点条目、被覆写者原位重新入队」作为实证 B 的唯一修法——不取（r2）：settle 会对未落地的修订章重算，每次白付一次派发（上限 `RE_DISPATCH_RETRY_CAP` 次）；改为失败后不派发（下文规则 2），原位重新入队只留给「失败发生在升检查点之后」的残余形状（规则 3）。

## 1. 任务分解

### T1 · 单检查点批语义

`_execute_pending_re_dispatches` 的批内不变量：**一次排空至多升一个检查点，且每个成功派发的升检查点条目之后必有一个待决检查点拥有它的产物**。三条规则：

1. **顺延**：某条目成功升检查点后，未处理的余下条目原样保留在 `state.pending_re_dispatches`（带 `deferred_reason` 供观测），本轮不再执行；`remaining or dropped` 触发 ESCALATION 的判定只看失败／丢弃条目，顺延不计入（顺延条目**不得**进入 `remaining`，否则 `cli.py:449-450` 的 ESCALATION 会覆写刚升的检查点）。
2. **失败后不升检查点**：批内已出现失败／丢弃条目时，其后尚未派发的升检查点类条目（settle 重派、planning redo）不派发、直接顺延（`deferred_reason` 注明「前序条目失败」）；非升检查点类条目照旧执行（保持现行行为）。settle 永远不在其因果前驱（revision）未落地时重算。
3. **失败压过已升检查点时原位回队**：升检查点之后批内又出现失败／丢弃条目 → #46 的 ESCALATION 照旧覆写（保持「排不空的队列阻断推进」），但被覆写的升检查点条目**按原位置重新入队**（`attempts` 不变，不计一次尝试），使 `cli.py:452-455` 注释承诺的「队列排空后 re-fire」成真。有界性：回队只在批内有失败时发生，失败消耗 `attempts` 至上限后丢弃，故回队次数 ≤ 同批失败条目的重试上限之和。

- 观测：`re_dispatch_deferred` INFO（点名顺延的 skill@chapter 列表与原因）；`re_dispatch_checkpoint_preempted` WARNING（规则 3 回队）。
- 顺延条目被执行时清除 `deferred_reason`；入队去重（`cli.py:136-140`、`:169-173`，按 skill＋chapter）不受该键影响；`pending_re_dispatches` 的序列化原样保留额外键（`state.py:413`／`:495`）。
- 测试（真实 `_execute_pending_re_dispatches` → 真实 `_emergency_cleanup` → 真实 `cmd_review`，仅打桩 LLM 与 G4；测试落点与私有导入基线纪律同 #121 T2——不借模块属性访问规避 lint）：
  - (a) 实证 A 整链：2（顺序）× 2（退出钩子未启动／已启动）四格；断言批后待决＝先入队条目的检查点、余下条目仍在队列且带 `deferred_reason`、日志 `re_dispatch_deferred` 点火一次、批准提交先入队者的全部产物、下一次排空后待决＝后入队者的检查点、再批准提交后者、零丢失（以批准后 live 文件内容断言）。
  - (b) 前一检查点被 reject（mismatch 与非 mismatch 两支）：顺延条目仍在队列，下一次排空照常升后者检查点。
  - (c) 实证 B：`[revision 失败一次, settle]`——首轮 settle **未被派发**、待决＝escalation、staging 无 settle 产物；批准后第二轮 revision 成功、settle 升检查点；批准提交，零丢失。
  - (d) 规则 3：`[settle 成功, 其后条目失败]`——待决＝escalation，settle 条目按原位置回队且 `attempts` 不变，已打标记产物仍在 staging；ESCALATION 批准后下一次排空 settle 重新升检查点，批准提交。
  - (e) 三条及以上：`[settle, memo, 非升检查点条目]` 逐轮顺延，每轮至多升一个。
  - (f) 零回归：非升检查点类条目在升检查点之前照旧执行、在失败之后照旧执行；unknown 类型条目现行静默跳过行为不变。
- 判据：实证 A 四格与实证 B 在修后「每条目各得一次检查点、零丢失」；既有重派测试零回归；`just check` 全绿。

### T2 · 与 #121 T2 的 ERROR 哨兵收敛

- 顺延与原位回队后，「已标记但不属于任何待决检查点」的孤儿不再由正常流程产生（实证 A、实证 B 两条产生路径均封死）；#121 T2 的 ERROR 保留为哨兵。
- 判据：该 ERROR（`staging_marked_orphans_cleared`）在 T1 (a)–(e) 全链里零点火；人为制造孤儿（测试内给一个无关产物打标记）时点火一次（既有用例 `test_marked_orphan_cleared_on_approve_errors` 不动）。

## 2. 验收

1. T1–T2 判据全绿；
2. 回放实证 A：修后 `settle→memo`、`memo→settle`（退出钩子未启动／已启动四格）两组产物均各自经批准提交，队列在第二次排空后清空；
3. 回放实证 B：修后首轮 settle 未派发、待决＝escalation；第二次排空后待决＝state-settle；批准后两份真相 live，哨兵零点火；
4. 实弹验收（随用户令）：续跑窗口内若出现顺延或回队，日志有 `re_dispatch_deferred`／`re_dispatch_checkpoint_preempted`，各检查点各经一次人审。

## 3. 风险

- **步调变化**：同批多条目由「一轮＋一次人审」变为「逐轮＋各一次人审」；`--auto` 模式下重派成功仍无条件升检查点（#121 已披露），顺延会多一次 resume。
- **顺延条目的新鲜度**：前一条检查点被 reject 时其产物由 `_reject_staging_scoped` 清掉，后一条的派发输入可能因此变化——与「分两个进程先后入队」的既有行为一致，由 T1 (b) 钉住。非 mismatch reject 的游标回卷会等顺延条目排空后才生效（循环顶先排空）——次序差异，可接受，(b) 钉住。
- **共享文件面**：`cli.py` `_execute_pending_re_dispatches`（#121 T2 的 helper 调用点同函数；#94 T2 拟整函数搬家；#112 状态机性质测试；#114 escalation 分诊读同一失败语义）——本件排在 #121 之后、这四者之前。
- **在飞项目**：零迁移；vol1 现存队列只有 1 条（settle@ch49），不触发顺延或回队。
- **范围外（既有、不动）**：MODIFY 路径的 `discard_staging`（`cli.py:1302-1304`）会清掉无主带标记产物；unknown 类型条目静默跳过（`cli.py:291-297`）。登记为 spec-deviations 候选，不在本件修。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- 后入队者会失败 → 它在顺延中尚未尝试，`attempts` 不动；下一次排空时才按既有 attempts／feedback 逻辑处理。
- 顺延期间别的评审进程重复入队同一条目 → 既有 `already` 去重（按 skill＋chapter，不看 `deferred_reason`）仍生效。
- 余下条目无限顺延（前一检查点长期不裁） → 与单条目检查点无人裁决同性质，非新增风险。
- 三条及以上同批 → 逐轮顺延，每轮升一个（规则 2 下每轮可排掉任意多条非升检查点条目）。
- 前一检查点被 reject → 后一条在下一次排空时照常执行（输入可能已因回退而变，见风险）。
- 顺延条目留在 `remaining` → 规则 1 明令分列，否则假 ESCALATION 覆写（plan 期须有测试钉住：升检查点＋顺延时 `remaining` 为空）。
- 失败发生在升检查点之前 → 规则 2 不派发，不存在「失败覆写」。
- 失败发生在升检查点之后 → 规则 3 原位回队；回队不耗 attempts 但失败条目耗，循环有界。
- 已升检查点后余下条目全是非升检查点类且成功 → 不顺延（无检查点可升），整轮排空——与单条目等价。
- 规则 2 被绕过（失败条目是 unknown 类型、走了静默跳过）→ unknown 条目不进 `remaining`／`dropped`，不算失败，与现行一致；非新增路径。

**⑤ 候选机制清单**（buy-before-build）：
- `remaining`／`dropped` 二分的既有结构（`cli.py:282-283`、`:449-476`）＝直接升格为三分（新增顺延一类）＋触发判定只看失败类；`attempts`／`feedback` 条目注解键＝既有；回队＝把条目 dict 插回原下标，无新结构。无新建机制。

**测量语义回执（v8.1 L1–L5，触及面：无阈值／门／评分）**：L1 未触及；L2 未触及；L2 之外注：规则 3 的回队次数上界由 `RE_DISPATCH_RETRY_CAP` 派生，非新阈值；L3 未触及；**L4 可判别性**——(a) 四格按顺序×退出钩线互斥穷尽，「零丢失」以批准后 live 文件内容断言，在 HEAD 上必红（r2 驳斥轮重放：HEAD 仅后入队者内容落地）；(c)(d) 各有「HEAD 必红」的中间断言（首轮 settle 未派发／回队后 attempts 不变）；L5 未触及。
