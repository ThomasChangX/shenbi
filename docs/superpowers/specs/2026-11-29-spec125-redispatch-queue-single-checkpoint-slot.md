# Spec #125 · 重派队列单检查点槽：一次排空至多一个检查点（redispatch-queue-single-checkpoint-slot）

**日期**：2026-11-29｜ **系列**：实现审计清偿批（#121 价值门 r2 轮实证拆出）｜ **状态**：Design（r3，2026-12-01 · 价值门连续两次 REWRITE 熔断后用户令专家团三席裁决——「顺延＋失败后不升检查点＋因果序」加权 8.33/10（三席 8.0／8.1／8.9），r3＝该方案＋三席亲验补件、删 r2 的规则 3；r2 2026-12-01；r1.1／r1 2026-11-29）｜ **优先级**：🟠 P1

**动机证据**（HEAD `c53c6f51`，`cli.py` 自 `2eac461a` 未变；实证＝离线重放，零派发，仅打桩 LLM 调用、G4 与 settle 预检；探针走真实链 `_execute_pending_re_dispatches → _emergency_cleanup → cmd_review`，三席各自复跑与协调者基准逐行一致）：
- `src/shenbi/pipeline/cli.py:268-477`：`_execute_pending_re_dispatches` 的 for 循环（`:284-447`）逐条执行队列里的**全部**条目；其中 settle 重派（`:391-409` → `STATE_SETTLE`）与 planning redo（`:410-425` → `CHAPTER_MEMO`）两类条目成功（章号非空且过 G4）即经 `_raise_staging_checkpoint` 升检查点；`src/shenbi/pipeline/machine.py:69-87`：`set_checkpoint` 只有一个待决槽，后写覆写先写。批尾（`cli.py:449-476`）`remaining or dropped` 非空时再 `set_checkpoint(ESCALATION)`——同样覆写槽内已有的任何检查点。
- **实证 A（双升检查点条目同批）**（#121 r2 轮 8 格；r2 驳斥轮在 HEAD 复现）：

  | 同批条目 | 退出钩子 | 批后待决 | 批准提交 | 静默丢失 |
  |---|---|---|---|---|
  | settle→memo | 未启动 | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | settle→memo | 已启动 | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | memo→settle | 未启动 | state-settle | 仅 settle 真相 | memo 的重做 plan |
  | memo→settle | 已启动 | state-settle | 仅 settle 真相 | memo 的重做 plan |

  先入队条目的产物在每一格都丢失；丢失时 `cmd_review(approve)` 返回 ok、队列已空，此后没有任何检查点代表被丢的那一条。**可达性**：需手工／回灌状态——枚举「检查点类型×决定×前置队列×游标」120 组合，同批派发两个升检查点条目的 42 组其前置队列都已含跨章未排空的升检查点条目；单次评审至多入队一条（`_queue_re_dispatches` 的 PER_CHAPTER＝revision＋settle，`:1199`／`:1431`；`_defer_redo_to_re_dispatch_queue` 一条，`:1164`／`:1169`／`:1408`／`:1413`），循环顶每轮先排空再跑一步（`cli.py:525-530`）。实证 A 是不变量层面的缺陷，不是实弹主路径。
- **实证 B（失败压过升检查点——自然可达）**（r2 驳斥轮）：PER_CHAPTER 被拒入队的顺序是 `[chapter-revision@ch, state-settling@ch]`（`DERIVED_TRUTH_MAP`，`cli.py:61-92`）。revision 失败一次、settle 成功时——批后 `pending=escalation`、队列 `=[revision(attempts=1)]`、两份已打标记的 settle 真相在 staging；ESCALATION 批准返回 rc=0 且不提交不清暂存（`cli.py:808-809`）；下一次排空 revision 成功后 `pending=none`、队列空、**两份已打标记真相没有任何检查点拥有**。成功条目不会被重新入队（`cli.py:449` 只回写 `remaining`），settle 检查点永不 re-fire。
- **实证 C（入队去重破坏因果序——自然可达，零告警）**：审计路由的修订成功后 `_on_revision_success` 把 settle@N 入队（`chapter_loop.py:4878`），随后 `_complete_chapter` 升 `PER_CHAPTER@N`、循环即 return——队列带着未排空的 settle@N 离开循环。人 **reject 或 modify** PER_CHAPTER@N → `_queue_re_dispatches` 按 skill＋chapter 去重（`cli.py:169-172`）保住旧 settle 的位置、revision 追加其后 → `[settle@N, revision@N]`。HEAD 排空：settle 先对**未修订**章算出并升检查点，revision 后落地——批准后 live 真相 `SETTLE base=T1` 而章已是 `T2`，`orphan_errors=0`、无任何告警；若 revision 失败则退化为实证 B。`DERIVED_TRUTH_MAP` 的注释（`cli.py:79`）明言「Order matters: revision lands first」，去重让这条次序落空。vol1 运行日志里审计路由 settle 入队出现过 6 次（ch5/7/25/31/37/39），PER_CHAPTER 拒绝在该窗口 0 次——C 未在 vol1 实际发生，但前件是正常流程。
- **实证 D（实证 B 的下游——滞留真相未经人审落地）**：滞留的带标记 settle 真相会被下一次 PER_CHAPTER 批准的整目录 glob（`cli.py:775-781`）**未经人审**直接提交（`orphan_errors=0`），或成为下一次 settle 的 staged-first 合并基底（`dispatch_helper.py:2489`、`:875-883`）。装上顺延规则后既存残留仍如此——修法只阻断新增，不清旧账。
- 机制五要素：①单待决检查点槽；②批内逐条升检查点；③批尾 ESCALATION 无条件覆写；④批准提交末尾无条件 `clear_staging(project_dir)`（`cli.py:840-843`）——带标记的产物活过退出清理，却在后者批准时被清掉；⑤入队去重保位不保因果序。
- 既有注释已表达相反意图而未实现：`cli.py:452-455`「Failures dominate a concurrent settle re-raise: the settle checkpoint re-fires once the queue drains clean」。

**触及的不变量维度**：无（重派队列与检查点状态机基建——不触叙事维度槽）

---

## 0. 根因

重派队列把「批内全部条目一轮执行完」当作目标，而评审模型是「一次一个待决检查点」；两者叠加批尾 ESCALATION 的覆写与批准时的无条件清暂存，使「同批多条目各自拥有一次人审」不可能成立；入队去重又只保条目、不保位置不变量，使因果在后的 settle 排到 revision 之前。#121 T2 的打标记只保证产物活过**退出清理**，管不到**批准时的清理**，也管不到次序。

**用户裁定**：价值门连续两次 REWRITE 熔断后，用户令（2026-12-01）「组织 3 个相关领域专家，分析根因、给出方案、评分，按能达到 8/10 以上的方案继续执行」。三席（状态机与持久化语义／人审工作流与数据所有权／测试设计与回归验证）以同一证据包、同一评分口径（正确性 40／架构 20／可验证性 20／运维 20）独立打分：七个候选中只有「顺延＋失败后不升检查点＋因果序」三席各自 ≥8.0（均值 8.33）。**本件按该方案＋三席用探针亲验的补件执行**；r2 的「缺省取向」至此裁定。

**备选案已评估**：
- 「批准时按检查点面 scoped 清理、保留别检查点的带标记产物」——否决：被保留的产物没有任何待决检查点会批准它，等于把静默丢失换成静默滞留。
- 「多个待决检查点槽」——否决：`pending_checkpoint` 是单槽，全仓 `is_at_checkpoint`／`cmd_review`／resume 转移逻辑都按单槽写，改动面远大于收益。
- 「只做 #121 T2 的 ERROR 可见性补丁」——不足：可见不等于不丢（三席 3.6–4.6）。
- 「升检查点后让失败条目留队、ESCALATION 推到下一次排空」——否决：已达重试上限的 `dropped` 条目不回写队列，推迟即静默丢弃；实证 B 形状下站住的 settle 是对未修订章算出的，批准即提交错真相。
- 「失败压过已升检查点时原位回队」（r2 规则 3）——**不取（r3）**：顺延规则之下「升检查点之后批内又失败」结构上不可达，是不可测的死规则；若保留，回队后的第二次 settle 会按 staged-first 基底规则合并到第一次的 staged 文件上，且最多白付 `RE_DISPATCH_RETRY_CAP` 次派发。三席一致。
- 「因果序只在入队点修」——不取：漏掉 HEAD 已写出的在飞倒序队列 `[settle@N, revision@N]`（原型实测仍提交 `base=T1` 而章 `T2`）；改为在唯一消费点归一（规则 3）。
- 「拆成两件（因果序另立 spec）」——不取：实证 C 的两个入口在第二件落地前持续静默提交过期真相。
- 「显式所有权」（产物带 owner、批准只提交自有、无主产物重提）——否决：按文件而非按所有者打标记需新元数据；无主产物「只保留」即实证 D 的机理、「重新入队」又撞 staged-first 双重合并；不治实证 C。三席 4.0–5.5。
- 「单槽写保护」（`set_checkpoint` 拒绝盲覆写）——否决：fail-loud 变体的异常逃出 `_orchestrate_to_checkpoint`（只接两类异常）→ 不存盘、整批重派；回队变体非幂等；波及核心状态机全部升检查点站点。三席 3.0–5.5。
- 「双升检查点」运行时断言——不取：顺延规则下不可达，只能注入私有状态才可测，不留不可测分支。
- 「每轮只执行一条」——不取：对纯非升检查点条目批次无谓串行化。

## 1. 任务分解

### T1 · 单检查点批语义

`_execute_pending_re_dispatches` 的批内不变量：**一次排空至多升一个检查点；升检查点与失败不在同一批共存；每个成功派发的升检查点条目之后必有一个待决检查点拥有它的产物。**

术语：「升检查点条目」＝`shenbi-state-settling@N`（→ `STATE_SETTLE`）、`shenbi-chapter-planning@N`（→ `CHAPTER_MEMO`），章号非空；「失败」＝该条目进了 `remaining` 或 `dropped`——派发失败、G4 must-fix、settle 过期硬拒、草稿缺失、达 `RE_DISPATCH_RETRY_CAP` 五支。

1. **顺延**：某条目成功升检查点后，未处理的余下条目原样保留在 `state.pending_re_dispatches`（`deferred_reason="checkpoint_raised"`），本轮不再执行；`remaining or dropped` 触发 ESCALATION 的判定只看失败／丢弃条目，顺延条目**不得**进入 `remaining`（否则 `cli.py:449-450` 的 ESCALATION 会覆写刚升的检查点）；终队列按原下标序重建。
2. **失败后不升检查点**：批内已出现失败／丢弃条目时，其后尚未派发的升检查点条目不派发、直接顺延（`deferred_reason="prior_failure"`）；非升检查点类条目照旧执行（保持现行行为）。settle 永远不在其因果前驱（revision）未落地时重算。
3. **因果序归一（消费端）**：排空入口先把因果在先的条目移到同章后继之前——`chapter-revision` → `state-settling`；序对是单源常量，测试钉住它与 `DERIVED_TRUTH_MAP["per-chapter"]` 的声明次序一致。放在唯一消费点而非入队点：同时封住新入队（实证 C）与在飞倒序队列（升级后首次排空即归一）。INFO `re_dispatch_causal_reordered`（点名被移动的 skill@chapter）。
4. **redo 归位**：`_defer_redo_to_re_dispatch_queue`（`cli.py:127-155`）的 mismatch redo 插到队列中首个顺延条目之前（无顺延条目则照旧 append）。依据：顺延条目按构造排在该升检查点条目之后（多为其产物的派生重算）；已升检查点被 reject／modify 后 redo 若追加到它们之后，派生条目先于重做执行、读到旧真相——原型实测 `[settle@1 → 升, relationship-map@1, foreshadowing-resolve@1]` 被 reject 后派生件读到的是空真相（被拒的结算产物已丢弃、live 仍是旧真相），归位后读到重做后的新真相。
5. **槽守卫**：排空入口若待决槽非空 → ERROR `re_dispatch_slot_not_empty`，不派发，返回 True（调用方 `cli.py:527-530` 随即在待决检查点处返回）。现行 `cmd_next`／`cmd_resume` 对待决检查点拒跑（`cli.py:1478-1486`、`:1729-1736`）、循环顶升检查点即 return，本守卫在自然流程不可达；它把「执行器不认槽」由调用方约定变为执行器自明——修后「待决＋未试升检查点条目在队」是常态盘态，不变量不再只靠两处调用方拒绝与循环顶早退。
6. **判定次序**（每条目）：unknown 类型检查（`cli.py:291-297`，现行「不活过一次排空」）→ 顺延判定（规则 1）→ 失败顺延判定（规则 2）→ 既有逐条逻辑。否则升检查点之后的 unknown 条目会被顺延一轮（原型实测）。

- 实现约束：升检查点调用保持现有 `context` 实参不变（`cli.py:405-408`／`:421-424`——协调者原型漏传，专家席实测发现）；失败反馈文案（含「阻断原因」子句）一字不改——原型简写文案实测使 2 个既有用例转红；`dispatch_skill(` 调用点留在本函数内（`tests/unit/pipeline/test_spec83_stale_declarations.py::test_settle_dispatch_sites_all_guarded`）。
- 观测：`re_dispatch_deferred` INFO（点名顺延的 skill@chapter 列表与原因）；ESCALATION context 在现文之后追加「另有已顺延的升检查点条目将在队列排空后各自提请人审：…」。
- 顺延条目被执行时清除 `deferred_reason`；入队去重（`cli.py:136-140`、`:169-172`，按 skill＋chapter）不受该键影响；`pending_re_dispatches` 的序列化原样保留额外键（`state.py:413`／`:495`）。
- 返回值契约不变：全仓唯一调用方 `cli.py:527`；实测不存在「返回 True、无待决检查点、队列未空」。
- 测试（公开 seam：`cli.cmd_next` 排空＋`cli.cmd_review` 裁决，`chapter_loop.run_chapter_step` 打桩为「在检查点」——不用 `phase=COMPLETED` 停车，会使 `_chapter_mismatch` 失效、改变 reject 路由；仅打桩 LLM 与 G4；照 `tests/pipeline/test_staging_checkpoint_commit_alarms.py` 的 spy 写法；不借模块属性访问规避私有导入 lint、不 `--update` 基线；槽守卫用例落在基线内文件 `tests/unit/pipeline/test_queue_re_dispatch_gate.py`；钩子已启动格走子进程 driver（扩展 `tests/support/redispatch_exit_driver.py`）——进程内 `_emergency_cleanup` 受单次闩影响，钩子空转会让「活过清理」断言虚假通过）：
  - (a) 实证 A 整链：2（顺序）× 2（退出钩子未启动／已启动）四格；断言批后待决＝先入队条目的检查点、余下条目仍在队列且带 `deferred_reason`、`re_dispatch_deferred` 点火一次、批准提交先入队者的全部产物、下一次排空后待决＝后入队者的检查点、再批准提交后者、零丢失（以批准后 live 文件内容断言）。
  - (b) 实证 B 两格（revision 失败一次；达上限丢弃）：首轮 settle **未被派发**、待决＝escalation、staging 无 settle 产物；批准后下一轮 revision 落地（或已丢弃）、settle 对落地后的章升检查点；批准提交，零滞留。
  - (c) 实证 C 两入口（PER_CHAPTER reject／modify，revision 成功）：断言排空次序 `[revision, settle]`、提交的真相对修订后的章算出。**HEAD 必红**（HEAD 提交 `base=T1` 而章 `T2`）。
  - (d) 实证 C × revision 失败一次：待决＝escalation、settle 未派发；批准后下一轮 revision 落地、settle 升检查点并提交。
  - (e) 在飞倒序队列：预置 HEAD 写出的 `[settle@N, revision@N]` → 归一日志一次、提交的真相对修订后的章算出。只在入队点修的实现必红。
  - (f) redo 归位：`[settle@1, relationship-map@1, foreshadowing-resolve@1]` → 升 settle → reject 与 modify（均 chapter mismatch）两支：redo 位于顺延条目之前、派生件读到已提交的新真相。只做顺延不做归位的实现必红。
  - (g) 三条及以上逐轮顺延，每轮至多升一个；非升检查点类条目在升检查点之前照旧执行、在失败之后照旧执行；unknown 类型条目在升检查点之后／失败之后两格均不活过一次排空。
  - (h) 顺延期间重复入队（reject 乒乓）去重仍生效、无重复条目；ESCALATION 被 reject／modify 后顺延条目原地不动。
  - (i) 槽守卫：有待决检查点时调用执行器 → 零派发、ERROR 一次、返回 True、待决检查点不变。
  - (j) 崩溃窗口：升检查点后、`save_state` 前触发退出钩子（活状态）→ 钩子落盘的态＝待决＋顺延条目带 `deferred_reason`；重入后零孤儿哨兵。
  - (k) 变异可判别（专家席实测表，每条规则／子句各有必红场景）：关顺延 → (a) 红；关失败后不升 → (b) 红；关因果序 → (c)(e) 红；顺延进 `remaining` → (a) 红（假 ESCALATION）；不按原下标重建 → (b) 红；「不清 `deferred_reason`」与「失败后连非升检查点条目也顺延」两条在基准场景是盲的——须各补一条针对性用例（顺延后再失败／失败后非升检查点条目执行）。
- 判据：实证 A–D 在修后「每条目各得一次检查点、零丢失、零过期真相」；既有重派测试零回归（专家席逐文件点名 17 文件 224 用例：单条目与纯成功路径不受影响，`tests/pipeline/test_review_reject.py:294-321` 依赖空队列下 revision 先 settle 且一批消费完——因果序归一在无后继时保持 append，不受影响）；`just check` 全绿。

### T2 · 哨兵与人审可见性收敛

- **#121 T2 的孤儿 ERROR 保留为哨兵**：T1 之后正常流程不再产生「已标记但不属于任何待决检查点」的产物（升检查点与批内失败互斥）；(a)–(j) 全链零点火；人为造孤儿时点火一次（既有用例 `test_marked_orphan_cleared_on_approve_errors` 不动）。
- **滞留哨兵**：排空结束且无待决检查点时，若仍有带标记的 staged 产物 → ERROR `staging_marked_strays`（点名文件）。此时队列里已没有任何会为它们升检查点的条目，它们只会在下一次 STATE_SETTLE／PER_CHAPTER 批准时被整目录 glob 未经人审提交（实证 D）。只报不处置。放在排空尾而非 resume 入口：升检查点后、`save_state` 前被硬杀的重入会再次升检查点，入口判定会把这种窗口误报为滞留。
- **人审可见**：`cmd_status` 增两个键——`checkpoint_context`（待决检查点的 context；ESCALATION 文案是人看到顺延条目的唯一入口）与 `pending_re_dispatches`（每条 skill／chapter／attempts／deferred_reason）。既有键不动。
- 判据：两条哨兵用例与 status 新键用例绿；仓内除 `tests/test_justfile_injection.py` 外无 `cmd_status` 键断言，零回归。

## 2. 验收

1. T1–T2 判据全绿；
2. 回放实证 A–C（含 C 的 reject／modify 两入口与在飞倒序队列）：修后每条目各经一次人审、队列清空、零丢失、零过期真相；
3. 回放实证 D：修后 `[revision 失败, settle]` 不再产生滞留；人为造滞留（带标记产物＋队列里只剩非升检查点条目）首次排空后哨兵点火一次；
4. 实弹验收（随用户令）：vol1 现存队列 1 条（settle@ch49）、待决 escalation——不触发顺延／归一／守卫，行为与修前一致；续跑窗口内若出现顺延，日志有 `re_dispatch_deferred`，各检查点各经一次人审。

## 3. 风险

- **步调变化**：同批多条目由「一轮＋一次人审」变为「逐轮＋各一次人审」。`--auto` 只是 init 期配置，执行器的升检查点处从不读 `*_review_required`（HEAD 即阻塞，#121 已披露）；顺延使每个顺延的升检查点条目多一次 approve＋resume。
- **同章草稿缺失 × 失败**：`[revision@N 草稿缺失→丢弃, settle@N]` 下 settle 先顺延、下一轮才因草稿缺失丢弃 → 两次 ESCALATION（HEAD 一次），终态相同。不把草稿预检提到失败顺延判定之前：那会在升检查点之后制造 dropped（覆写），除非再引入一条次序特判——代价大于收益。
- **顺延条目的新鲜度**：前一条检查点被 reject 时其产物由 `_reject_staging_scoped` 清掉，后一条的派发输入可能因此变化——与「分两个进程先后入队」的既有行为一致，由 (f) 钉住 mismatch 支。非 mismatch reject 的游标回卷会等顺延条目排空后才生效（循环顶先排空）——该支前件要求升检查点时游标仍停在该章，默认配置下 `_complete_chapter` 升 PER_CHAPTER 时游标已进下一章，属合成态；次序差异可接受。
- **ESCALATION 被 reject／modify 的人审反馈**写 `retry_feedback`、不进队列条目——既有死线（三席均复现），规则 2 使升检查点条目更常经 ESCALATION；范围外。
- **共享文件面**：`cli.py` `_execute_pending_re_dispatches`／`_defer_redo_to_re_dispatch_queue`／`_queue_re_dispatches`（#121 T2 的 helper 调用点同函数；#94 T2 拟整函数搬家；#112 状态机性质测试；#114 escalation 分诊读同一失败语义）——本件排在 #121 之后、这四者之前。
- **在飞项目**：零迁移（队列格式不变）。vol1：队列 1 条；staging 为 2026-11-09 的未打标记残留（`checkpointed` 计数 0），不触发滞留哨兵。HEAD 期已滞留的带标记产物只可能出自 #121（2026-11-29）之后的构建——本件不迁移，由滞留哨兵点名、人工处置。
- **范围外（既有、不动）**：MODIFY 路径的 `discard_staging`（`cli.py:1302-1304`）会清掉无主带标记产物；PER_CHAPTER MODIFY 的 `_queue_re_dispatches` 不带 feedback（`cli.py:1431`）；硬杀后 `attempts` 不落盘；硬杀于升检查点后 `save_state` 前的重入以 staged 为基底二次合并（规则 1 只缩小窗口、不新增）。登记为 spec-deviations 候选，不在本件修。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- 后入队者会失败 → 它在顺延中尚未尝试，`attempts` 不动；下一次排空时才按既有 attempts／feedback 逻辑处理。
- 顺延期间别的评审重复入队同一条目 → 既有 `already` 去重（按 skill＋chapter，不看 `deferred_reason`）仍生效（实测 reject 乒乓 6 轮无重复）。
- 余下条目无限顺延（前一检查点长期不裁）→ 与单条目检查点无人裁决同性质，非新增风险。
- 三条及以上同批 → 逐轮顺延，每轮升一个（规则 2 下每轮可排掉任意多条非升检查点条目）。
- 前一检查点被 reject／modify（chapter mismatch）→ redo 归位到顺延条目之前（规则 4），派生重算读到重做后的真相。
- 前一检查点被 reject（非 mismatch）→ 游标回卷后循环顶先排空顺延条目（见风险）。
- 顺延条目进了 `remaining` → 规则 1 明令分列，否则假 ESCALATION 覆写（plan 期须有测试钉住：升检查点＋顺延时 `remaining` 为空）。
- 失败发生在升检查点之前 → 规则 2 不派发，不存在「失败覆写」。
- 失败发生在升检查点之后 → 规则 1 整批停，结构上不可达。
- 在飞倒序队列 `[settle@N, revision@N]` → 规则 3 在消费端归一（只在入队点修则漏）。
- 待决检查点未裁就进入执行器 → 规则 5 守卫，不派发。
- unknown 类型条目夹在升检查点之后 → 规则 6 先判，当轮丢弃，不进 `remaining`／`dropped`、不算失败。
- 硬杀于升检查点后、`save_state` 前 → 重入重派（staged-first 合并自身产物）再升检查点，零丢失；既有窗口，不新增。
- 前驱达上限被丢弃 → settle 下一轮对未修订章重算并升检查点（章未变，真相与章一致），ESCALATION 文案点名该顺延条目。
- 同章草稿缺失 × 失败 → 两次 ESCALATION，终态同 HEAD（见风险）。
- HEAD 期已滞留的带标记产物 → 新增路径已封；既存者由 T2 滞留哨兵点名。
- 顺延后再失败 → `deferred_reason` 在执行时清除，不污染 `prior_failure` 语义（针对性用例钉住）。

**⑤ 候选机制清单**（buy-before-build）：
- `remaining`／`dropped` 二分的既有结构（`cli.py:282-283`、`:449-476`）＝直接升格为三分（新增顺延一类）＋触发判定只看失败类；`attempts`／`feedback`／`blocked_reason` 条目注解键＝既有，`deferred_reason` 同形；redo 归位＝把条目 dict 插到既有下标；因果序归一＝对既有列表的一次稳定移动；槽守卫＝函数前置条件检查；滞留哨兵复用 `checkpoint.staging_checkpointed_targets`（`checkpoint.py:176`）；status 新键是既有 `CheckpointData.context`／`pending_re_dispatches` 的透出。无新建机制。

**测量语义回执（v8.1 L1–L5，触及面：无阈值／门／评分）**：L1 未触及；L2 未触及；L3 未触及；**L4 可判别性**——(a) 四格按顺序×退出钩线互斥穷尽，「零丢失」以批准后 live 文件内容断言，HEAD 必红；(b)(c)(d)(e) 各有 HEAD 必红的中间断言（首轮 settle 未派发／提交真相对修订后章算出／归一日志）；(f) 对「只顺延不归位」的实现必红；(k) 给出每条规则与子句的变异必红映射，两条基准盲区已指明须补的用例；L5 未触及。
