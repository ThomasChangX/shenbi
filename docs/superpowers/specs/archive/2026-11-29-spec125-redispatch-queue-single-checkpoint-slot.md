# Spec #125 · 重派队列单检查点槽：一次排空至多一个检查点（redispatch-queue-single-checkpoint-slot）

**日期**：2026-11-29｜ **系列**：实现审计清偿批（#121 价值门 r2 轮实证拆出）｜ **状态**：Done (PR #403)（r3.5，2026-12-01 · 阶段 3 重审后的文字级修正——(g)(k) 两处不可判别主张删改、不变量去掉弱于规则 2 的「同组」限定、实证 E 指向 #126；r3.4 2026-12-01 · 阶段 3 设计审查修正——规则 2 收缩为「失败后整批停」（与规则 1 对称）、默认配置孪生立项 #126、六处文字级修正；r3.3 2026-12-01 · 价值门第 5 轮驳斥后定稿——不变量加「同组内／队列内」限定并登记三条范围外、规则 2(b) 扩到被顺延条目的同组后继、判据改为「4 个待决＋直调用例随槽守卫调整」、实证 D 改述为真实下游、删在真实流程不点火的批准面哨兵；r3.2 2026-12-01 · 第 4 轮驳斥小修——删与因果序归一冗余的 redo 归位、规则 2 补「祖先被丢弃后派生条目」处置、变异映射改正为可判别钉；r3.1 2026-12-01 · 第 3 轮驳斥改道——规则 2 增同组顺延（实证 F）／规则 3 取 `DERIVED_TRUTH_MAP` 声明次序／槽守卫改承重并钉放置位置（实证 E）／滞留哨兵改批准面＋事实核实机械漂移；r3 2026-12-01 专家团三席裁决——「顺延＋失败后不升检查点＋因果序」加权 8.33/10（三席 8.0／8.1／8.9）＋亲验补件、删 r2 的规则 3；r2 2026-12-01；r1.1／r1 2026-11-29）｜ **优先级**：🟠 P1

**动机证据**（取自 HEAD `c53c6f51`，代码面与现 HEAD 相同——`cli.py` 自 `2eac461a` 未变；实证＝离线重放，零派发，仅打桩 LLM 调用、G4 与 settle 预检；探针走真实链 `_execute_pending_re_dispatches → _emergency_cleanup → cmd_review`，专家席与第 3 轮驳斥者各自复跑与协调者基准逐行一致）：
- `src/shenbi/pipeline/cli.py:268-477`：`_execute_pending_re_dispatches` 的 for 循环（`:284-447`）逐条执行队列里的**全部**条目；其中 settle 重派（`:391-409` → `STATE_SETTLE`）与 planning redo（`:410-425` → `CHAPTER_MEMO`）两类条目成功（章号非空且过 G4）即经 `_raise_staging_checkpoint` 升检查点；`src/shenbi/pipeline/machine.py:69-87`：`set_checkpoint` 只有一个待决槽，后写覆写先写。批尾（`cli.py:449-476`）`remaining or dropped` 非空时再 `set_checkpoint(ESCALATION)`——同样覆写槽内已有的任何检查点。
- **实证 A（双升检查点条目同批）**（#121 r2 轮 8 格；r2 驳斥轮在 HEAD 复现）：

  | 同批条目 | 退出钩子 | 批后待决 | 批准提交 | 丢失（可见、不可挽回） |
  |---|---|---|---|---|
  | settle→memo | 未启动 | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | settle→memo | 已启动 | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | memo→settle | 未启动 | state-settle | 仅 settle 真相 | memo 的重做 plan |
  | memo→settle | 已启动 | state-settle | 仅 settle 真相 | memo 的重做 plan |

  先入队条目的产物在每一格都丢失；丢失时 `cmd_review(approve)` 返回 ok、队列已空，此后没有任何检查点代表被丢的那一条——#121 T2 的孤儿 ERROR 会在批准时点火（可见），但产物不可挽回。**可达性**：需手工／回灌状态——枚举「检查点类型×决定×前置队列×游标」120 组合，同批派发两个升检查点条目的 42 组其前置队列都已含跨章未排空的升检查点条目；单次评审至多入队一条（`_queue_re_dispatches` 的 PER_CHAPTER＝revision＋settle，`:1199`／`:1431`；`_defer_redo_to_re_dispatch_queue` 一条，`:1164`／`:1169`／`:1408`／`:1413`），循环顶每轮先排空再跑一步（`cli.py:525-530`）。实证 A 是不变量层面的缺陷，不是实弹主路径。
- **实证 B（失败压过升检查点——自然可达）**（r2 驳斥轮）：PER_CHAPTER 被拒入队的顺序是 `[chapter-revision@ch, state-settling@ch]`（`DERIVED_TRUTH_MAP`，`cli.py:61-92`）。revision 失败一次、settle 成功时——批后 `pending=escalation`、队列 `=[revision(attempts=1)]`、两份已打标记的 settle 真相在 staging；ESCALATION 批准返回 rc=0 且不提交不清暂存（`cli.py:808-809`）；下一次排空 revision 成功后 `pending=none`、队列空、**两份已打标记真相没有任何检查点拥有**。成功条目不会被重新入队（`cli.py:449` 只回写 `remaining`），settle 检查点永不 re-fire。
- **实证 C（入队去重破坏因果序——自然可达，零告警）**：审计路由的修订成功后 `_on_revision_success` 把 settle@N 入队（`chapter_loop.py:4878`），随后 `_complete_chapter` 升 `PER_CHAPTER@N`、循环即 return——队列带着未排空的 settle@N 离开循环。人 **reject 或 modify** PER_CHAPTER@N → `_queue_re_dispatches` 按 skill＋chapter 去重（`cli.py:169-172`）保住旧 settle 的位置、revision 追加其后 → `[settle@N, revision@N]`。HEAD 排空：settle 先对**未修订**章算出并升检查点，revision 后落地——批准后 live 真相 `SETTLE base=T1` 而章已是 `T2`，`orphan_errors=0`、无任何告警；若 revision 失败则退化为实证 B。`DERIVED_TRUTH_MAP` 的注释（`cli.py:79`）明言「Order matters: revision lands first」，去重让这条次序落空。vol1 运行日志里审计路由 settle 入队出现过 6 次（ch5/7/25/31/37/39），`pipeline-state.json` 的 `checkpoint_history`（112 条）里 per-chapter reject／modify 均为 0 次——C 未在 vol1 实际发生，但前件是正常流程。
- **实证 D（实证 B 的下游——滞留真相回不到任何检查点）**：滞留的带标记 settle 真相不会被任何检查点提交。真实下游两种：默认配置下循环继续，下一个检查点是下一章 CHAPTER_MEMO，其批准面只提交 plan 文件，带标记 truth 被 #121 T2 当孤儿清除（ERROR 可见、产物丢失）；chapter-memo 评审关闭的配置下走 `_advance` 的自动提交路径，`clear_staging`（`chapter_loop.py:2709`／`:2753`）**静默**清除（零告警）。合成序列（紧接着一次 PER_CHAPTER 批准）下则被整目录 glob（`cli.py:775-781`）未经人审提交。无论哪条，重做的真相都丢了；装上顺延规则后既存残留仍如此——修法只阻断新增，不清旧账。
- **实证 E（步骤升起的 ESCALATION 被重派重升覆写——自然可达于 `per_chapter_review_enabled=False` 配置）**：`route_revision_after_resonance`（`chapter_loop.py:3456-3467`；现网由审计波次收尾 `_wave_close_for_n` `:3237` 调用）升 ESCALATION（resonance 硬门待人机复核）后 `run_chapter_step` 仍继续到 `_on_revision_success`（`:5123`；修订步成功即把 settle@N 入队 `:4878`）→ `_complete_chapter` 在该配置下返回 False（`:2554`）→ `_advance` 返回 False（`:2772`）→ 循环顶**带着非空槽**调用执行器（`cli.py:525-530` 只在排空之后才查槽）→ settle 重升的 STATE_SETTLE 覆写 ESCALATION（探针：`pending=state-settle escalation_survived=False`）。默认配置下同一 ESCALATION 改被 `_complete_chapter` 的 PER_CHAPTER 覆写（`:2544-2553`）——主环盲覆写，另立 #126。
- **实证 F（失败条目的派生重算读到旧真相——自然可达）**：`[settle@1 失败, relationship-map@1, foreshadowing-resolve@1]`（STATE_SETTLE@1 被 modify 时 `_defer_redo`＋`_queue_re_dispatches` 的自然入队形态，`:1413`／`:1431`）：HEAD 在 settle 失败后照旧执行两条派生重算，读到的是 live 旧真相；下一轮 settle 重试才落地 → 派生真相过期、无任何告警。只顺延升检查点条目的修法在这一支仍通（第 3 轮驳斥实测）。
- 机制六要素：①单待决检查点槽；②批内逐条升检查点；③批尾 ESCALATION 无条件覆写；④批准提交末尾无条件 `clear_staging(project_dir)`（`cli.py:840-843`）——带标记的产物活过退出清理，却在后者批准时被清掉；⑤入队去重保位不保因果序，批内执行也不认条目间的因果依赖；⑥执行器不认槽——循环顶先排空、后查槽。
- 既有注释已表达相反意图而未实现：`cli.py:454-455`「Failures dominate a concurrent settle re-raise: the settle checkpoint re-fires once the queue drains clean」。

**触及的不变量维度**：无（重派队列与检查点状态机基建——不触叙事维度槽）

---

## 0. 根因

重派队列把「批内全部条目一轮执行完」当作目标，而评审模型是「一次一个待决检查点」；两者叠加批尾 ESCALATION 的覆写与批准时的无条件清暂存，使「同批多条目各自拥有一次人审」不可能成立；入队去重与批内执行都不认条目间的因果依赖——去重只保条目、不保位置（因果在后的 settle 排到 revision 之前），执行在失败之后照旧跑派生重算；执行器又不认槽，步骤内升起的检查点会被重派重升覆写。#121 T2 的打标记只保证产物活过**退出清理**，管不到**批准时的清理**，也管不到次序。

**用户裁定**：价值门连续两次 REWRITE 熔断后，用户令（2026-12-01）「组织 3 个相关领域专家，分析根因、给出方案、评分，按能达到 8/10 以上的方案继续执行」。三席（状态机与持久化语义／人审工作流与数据所有权／测试设计与回归验证）以同一证据包、同一评分口径（正确性 40／架构 20／可验证性 20／运维 20）独立打分：七个候选中只有「顺延＋失败后不升检查点＋因果序」三席各自 ≥8.0（均值 8.33）。**本件按该方案＋三席用探针亲验的补件执行**；r2 的「缺省取向」至此裁定。r3.1：第 3 轮价值门的 fresh-context 驳斥在该方案内找到两条仍通路径（实证 E、F），按同方向小范围修订，方案不变。r3.2：第 4 轮驳斥确认主干经 14 条路径不破，删一条冗余规则、补一处处置、把变异映射改成可判别的钉。r3.3：第 5 轮驳斥确认核心 12 条路径不破、13 个变异各被杀，剩余项为不可达态的限定与判据措辞，定稿。

**备选案已评估**：
- 「批准时按检查点面 scoped 清理、保留别检查点的带标记产物」——否决：被保留的产物没有任何待决检查点会批准它，等于把静默丢失换成静默滞留。
- 「多个待决检查点槽」——否决：`pending_checkpoint` 是单槽，全仓 `is_at_checkpoint`／`cmd_review`／resume 转移逻辑都按单槽写，改动面远大于收益。
- 「只做 #121 T2 的 ERROR 可见性补丁」——不足：可见不等于不丢（三席 3.6–4.6）。
- 「升检查点后让失败条目留队、ESCALATION 推到下一次排空」——否决：已达重试上限的 `dropped` 条目不回写队列，推迟即静默丢弃；实证 B 形状下站住的 settle 是对未修订章算出的，批准即提交错真相。
- 「失败压过已升检查点时原位回队」（r2 规则 3）——**不取（r3）**：顺延规则之下「升检查点之后批内又失败」结构上不可达，是不可测的死规则；若保留，回队后的第二次 settle 会按 staged-first 基底规则合并到第一次的 staged 文件上，且最多白付 `RE_DISPATCH_RETRY_CAP` 次派发。三席一致。
- 「失败后只顺延升检查点条目」（r3 规则 2 原文）——**不取（r3.1）**：失败条目的同组派生重算在失败的同批照旧执行、读到旧真相（实证 F）；r3.1 改为同组条目一并顺延，r3.4 进一步改为整批停。
- 「因果序只在入队点修」——不取：漏掉 HEAD 已写出的在飞倒序队列 `[settle@N, revision@N]`（原型实测仍提交 `base=T1` 而章 `T2`）；改为在唯一消费点归一（规则 3）。
- 「因果序另立序对常量」——不取（r3.1）：`DERIVED_TRUTH_MAP` 的列表次序已是单源（其注释明言 Order matters），另立常量＝第二真值源；改为按其下标归一。
- 「槽守卫只是防御面」——不取（r3.1）：实证 E 是自然路径，守卫承重。
- 「mismatch redo 归位到顺延条目之前」（r3／r3.1 的独立规则）——**不取（r3.2）**：规则 3 的组内归一已覆盖同组全部形状（redo 是表外条目，下标 −1，自然排在本组派生重算之前；变异实测关掉归位规则后成功支仍绿）；跨组独立条目与 redo 的先后只是次序偏好——各自对当时的 live 真相计算，不是正确性问题。
- 「失败后只停升检查点条目」（r3）／「＋同组条目」（r3.1–r3.3）——不取（r3.4，阶段 3 设计审查 I1）：全停在既有回归面零新增红、正确性探针全绿；少两条子句与一枚传递钉（r3.3 正因传递关系补过一次），顺带盖住跨组同章对在失败之后的形状。代价见规则 2。
- 「并入本件修默认配置孪生（`_complete_chapter` 覆写步骤内升起的 ESCALATION）」——不取（r3.4）：主环收尾侧、非队列批语义，另立 #126。
- 「祖先被丢弃后级联丢弃同组派生条目」——不取（r3.2）：派生重算的职责是把 live 真相（含人工 MODIFY 已落地的编辑）同步到派生文件；祖先的重做增量从未产生，级联丢弃会让派生文件与 live 真相脱节（见规则 2 的处置）。
- 「滞留哨兵」——不取（r3.3）：放排空尾漏「滞留＋空队列 resume」格；放 PER_CHAPTER 批准面在真实流程永不点火（滞留产物先被 CHAPTER_MEMO 批准的孤儿 ERROR 或自动提交路径清除，第 5 轮驳斥实测）。既存滞留只可能出自 #121 之后的构建、vol1 无，不留死分支。
- 「拆成两件（因果序另立 spec）」——不取：实证 C 的两个入口在第二件落地前持续静默提交过期真相。
- 「显式所有权」（产物带 owner、批准只提交自有、无主产物重提）——否决：按文件而非按所有者打标记需新元数据；无主产物「只保留」即实证 D 的机理、「重新入队」又撞 staged-first 双重合并；不治实证 C。三席 4.0–5.5。
- 「单槽写保护」（`set_checkpoint` 拒绝盲覆写）——否决：fail-loud 变体的异常逃出 `_orchestrate_to_checkpoint`（只接两类异常）→ 不存盘、整批重派；回队变体非幂等；波及核心状态机全部升检查点站点。三席 3.0–5.5。
- 「双升检查点」运行时断言——不取：顺延规则下不可达，只能注入私有状态才可测，不留不可测分支。
- 「每轮只执行一条」——不取：对纯非升检查点条目批次无谓串行化。

## 1. 任务分解

### T1 · 单检查点批语义

`_execute_pending_re_dispatches` 的批内不变量：**一次排空至多升一个检查点；升检查点与失败不在同一批共存；每个成功派发的升检查点条目之后必有一个待决检查点拥有它的产物；队列内任一条目的派生重算不在它落地或出队之前执行（规则 2 整批停保证）。**

术语：「升检查点条目」＝`shenbi-state-settling@N`（→ `STATE_SETTLE`）、`shenbi-chapter-planning@N`（→ `CHAPTER_MEMO`），章号非空；「失败」＝该条目进了 `remaining` 或 `dropped`——派发失败、G4 must-fix、settle 过期硬拒、草稿缺失、达 `RE_DISPATCH_RETRY_CAP` 五支；「同组」＝条目的 `checkpoint_type` 与 `chapter` 两个既有键都相同（同一次评审决议入队的条目；规则 3 的归一单位）。

1. **顺延**：某条目成功升检查点后，未处理的余下条目原样保留在 `state.pending_re_dispatches`（`deferred_reason="checkpoint_raised"`），本轮不再执行；`remaining or dropped` 触发 ESCALATION 的判定只看失败／丢弃条目，顺延条目**不得**进入 `remaining`（否则 `cli.py:449-450` 的 ESCALATION 会覆写刚升的检查点）；终队列按原下标序重建（规则 1、2 之下每轮至多一个失败条目且必在全部顺延条目之前，故与「`remaining`＋顺延」拼接等价——实现任取，不作判别点）。
2. **失败后整批停**：批内出现失败／丢弃条目后，余下未处理条目一律顺延（`deferred_reason="prior_failure"`），不论是否升检查点条目、是否同组——与规则 1 对称：一次排空至多处理到一个「事件」（升检查点或失败）。于是升检查点永不被批尾 ESCALATION 覆写（实证 B），settle 不在因果前驱落地之前重算，失败条目的派生重算不在它落地之前执行（实证 F），跨组的同章因果对在失败之后同样被盖住。**祖先被丢弃后的处置**：失败条目达上限／草稿缺失被丢弃后，其余顺延条目在下一次排空照常执行——派生重算对**当前 live 真相**重算（含人工 MODIFY 已落地的编辑；被丢弃的重做增量从未产生），ESCALATION 文案点名这些条目；升检查点后继（revision 被丢弃后的 settle@N）同理：对未再修订的章重算并升检查点，真相与章一致。被丢弃条目的反馈留在 ESCALATION 轨迹里；重新入队需后续评审决议再次入队或人工编辑状态（无专用 CLI 动词，登记范围外）。代价：因果无关条目晚一轮执行；多个无关条目各自失败时每轮只处理一个失败（有界：每条目至多 `RE_DISPATCH_RETRY_CAP` 次）。
3. **因果序归一（消费端）**：排空入口把每个同组条目按 `DERIVED_TRUTH_MAP[checkpoint_type]` 的列表下标稳定归一（按 `checkpoint_type` 取表、再按 skill 取下标——同一 skill 在不同表里下标不同）——不在该表内的条目（`_REDO_RE_DISPATCH` 的 redo，即重做本体的 settle／planning）下标记 −1，排在本组的派生重算之前；只在本组条目所占的位置内部重排，不跨组移动（同章不同 `checkpoint_type` 的跨组对见范围外）。序的单源就是该表的声明次序（`cli.py:79`），不另立常量。放在唯一消费点而非入队点：同时封住新入队（实证 C）与在飞倒序队列（升级后首次排空即归一）。INFO `re_dispatch_causal_reordered`（点名被重排的组）。
4. **槽守卫（承重）**：置于空队列早退（`cli.py:277-278`）**之后**——待决槽非空时 WARNING `re_dispatch_deferred_by_checkpoint`，不派发，返回 True（调用方 `cli.py:527-530` 随即 `save_state` 并在待决检查点处返回；队列原样保留，待该检查点裁决后的下一次 resume 继续排空）。自然路径见实证 E：`cmd_next`／`cmd_resume` 的拒跑（`cli.py:1478-1486`、`:1729-1737`）与循环顶早退只覆盖「进入循环时槽空」，盖不住「步骤内升检查点后循环继续」；守卫让 ESCALATION 存活到人审。**不得放在空队列早退之前**——那会在「待决＋空队列」的每次循环顶误报（驳斥实测）。
5. **判定次序**：排空入口依次为 ①空队列早退（`cli.py:277-278`，返回 False）→ ②槽守卫（规则 4）→ ③因果序归一（规则 3；守卫命中时不归一，队列原样保留）→ ④逐条处理：unknown 类型检查（`cli.py:291-297`，现行「不活过一次排空」）→ 顺延判定（规则 1）→ 失败顺延判定（规则 2）→ 既有逐条逻辑。否则升检查点之后的 unknown 条目会被顺延一轮（原型实测）。

- 实现约束：执行器 docstring（`cli.py:269-276`）同步返回值语义——True＝已执行或被待决检查点扣住；升检查点调用保持现有 `context` 实参不变（`cli.py:405-408`／`:421-424`——协调者原型漏传，专家席实测发现）；失败反馈文案（含「阻断原因」子句）一字不改——原型简写文案实测使 2 个既有用例转红；ESCALATION context 的追加句不得与现文句号重复（原型实测出现「。。」）；`dispatch_skill(` 调用点留在本函数内（`tests/unit/pipeline/test_spec83_stale_declarations.py::test_settle_dispatch_sites_all_guarded`）。
- 观测：`re_dispatch_deferred` INFO（点名顺延的 skill@chapter 列表与原因）；ESCALATION context 在现文之后追加一句，点名**全部**顺延条目——升检查点条目「将在队列排空后各自提请人审」、其余「将在队列排空后执行」（后者若因祖先被丢弃而出队，这句是人得知它们仍会执行的唯一入口）。
- 顺延条目被执行时清除 `deferred_reason`；入队去重（`cli.py:136-140`、`:169-172`，按 skill＋chapter）不受该键影响；`pending_re_dispatches` 的序列化原样保留额外键（`state.py:413`／`:495`）。
- 返回值契约不变：src 内唯一调用方 `cli.py:527`；实测不存在「返回 True、无待决检查点、队列未空」。
- 测试（公开 seam：`cli.cmd_next` 排空＋`cli.cmd_review` 裁决，`chapter_loop.run_chapter_step` 打桩为「在检查点」——不用 `phase=COMPLETED` 停车，会使 `_chapter_mismatch` 失效、改变 reject 路由；仅打桩 LLM 与 G4；照 `tests/pipeline/test_staging_checkpoint_commit_alarms.py` 的 spy 写法；不借模块属性访问规避私有导入 lint、不 `--update` 基线；槽守卫直调用例落在基线内文件 `tests/unit/pipeline/test_queue_re_dispatch_gate.py`；钩子已启动格走子进程 driver（扩展 `tests/support/redispatch_exit_driver.py`）——进程内 `_emergency_cleanup` 受单次闩影响，钩子空转会让「活过清理」断言虚假通过）：
  - (a) 实证 A 整链：2（顺序）× 2（退出钩子未启动／已启动）四格；断言批后待决＝先入队条目的检查点、余下条目仍在队列且带 `deferred_reason`、`re_dispatch_deferred` 点火一次、批准提交先入队者的全部产物、下一次排空后待决＝后入队者的检查点、再批准提交后者、零丢失（以批准后 live 文件内容断言）；重升检查点的 context 文案与 HEAD 逐字相同。
  - (b) 实证 B 两格（revision 失败一次；达上限丢弃）：首轮 settle **未被派发**、待决＝escalation、staging 无 settle 产物、ESCALATION 文案点名顺延的 settle；批准后下一轮 revision 落地（或已丢弃）、settle 对落地后的章升检查点；批准提交，零滞留。
  - (b′) 异组升检查点条目在失败之后：`[relationship-map@2 失败, settle@1]`——首轮 settle 未派发、staging 无 settle 产物；批准后下一轮提交。**HEAD 必红**（HEAD 上 settle 被派发后遭 ESCALATION 覆写、真相滞留）。同组的 (b) 形只看得到「失败条目之后的条目被顺延」，区分不了「只停升检查点条目」与「整批停」；本条杀 HEAD（与 (b) 等价）；「只停升检查点条目」的变异由 (f) 失败支与 (g) 异组格钉住。
  - (c) 实证 C 两入口（PER_CHAPTER reject／modify，revision 成功）：断言排空次序 `[revision, settle]`、提交的真相对修订后的章算出。**HEAD 必红**（HEAD 提交 `base=T1` 而章 `T2`）。
  - (d) 实证 C × revision 失败一次：待决＝escalation、settle 未派发；批准后下一轮 revision 落地、settle 升检查点并提交。
  - (e) 在飞倒序队列：预置 HEAD 写出的 `[settle@N, revision@N]` → 归一日志一次、提交的真相对修订后的章算出。只在入队点修的实现必红。
  - (f) 派生重算次序三支，队列均为 `[settle@1, relationship-map@1, foreshadowing-resolve@1]`：**成功支**——settle 升检查点、派生顺延，reject 与 modify（均 chapter mismatch）后 redo 经规则 3 归一到本组之前，派生件读到重做后的新真相（把表外条目下标记成非 −1 的实现必红）；**失败支**——settle 失败一次，两条派生顺延、未派发，ESCALATION 批准后 settle 重试升检查点、派生再次顺延，批准后派生件读到新真相（只顺延升检查点条目的实现必红）；**丢弃支**——settle 预置 `attempts=2` 再失败即达上限丢弃，两条派生顺延且被 ESCALATION 文案点名（「将在队列排空后执行」），批准后派生对 live 真相重算。**HEAD 必红**（HEAD 上派生件在失败的同批即执行、读到旧真相；丢弃支在 ESCALATION 裁决之前执行）。
  - (g) 三条及以上逐轮顺延，每轮升至多一个；失败之后异组条目也顺延——`[revision@1 失败, settle@1, relationship-map@2]`：首轮只派发 revision，重建后队列须为 `[revision@1, settle@1[prior_failure], relationship-map@2[prior_failure]]`（HEAD 派发两条，必红）；顺延条目在下一轮执行并失败后，留在队列的条目不再带 `deferred_reason`（回归钉）；unknown 类型条目在升检查点之后／失败之后两格均不活过一次排空（回归钉）。
  - (h) 顺延期间重复入队（reject 乒乓）去重仍生效、无重复条目；ESCALATION 被 reject／modify 后顺延条目原地不动。
  - (i) 槽守卫两支：**自然路径**——`cmd_next`＋`run_chapter_step` 打桩为「升 ESCALATION、追加 settle@1、返回 False」（镜像 `chapter_loop.py:3456-3467` → `:4878` → `:2772`）→ 退出时待决仍＝escalation、队列保留且原序不变（守卫命中不归一）、零派发、WARNING 一次。**HEAD 必红**（HEAD 退出时待决＝state-settle）。**直调**（基线内文件）：待决＋非空队列 → 返回 True、零派发；待决＋空队列 → 返回 False、零告警。
  - (j) 保存时态一致性：触发点＝执行器返回之后、`cli.py:528` 的 `save_state` 之前触发退出钩子（活状态）→ 钩子落盘的态＝待决＋顺延条目带 `deferred_reason`、且队列已按原下标重建；重入后零孤儿哨兵。（生产两条钩子路径都不落在该窗口：atexit 在末次 `save_state` 之后、紧急标志只在章步边界检查——本条钉的是「执行器返回时内存态即最终态」，懒重建的实现在此必红。）
  - (k) 变异可判别（协调者与两轮 fresh-context 驳斥者各自实测）：关顺延 → (a) 红；规则 2 只停升检查点条目 → (f) 失败支红、(g) 异组顺延格红（(b′) 的 settle 本就是升检查点条目，钉不住这一变异——(b′) 只与 (b) 等价、杀 HEAD）；关因果序 → (c)(e) 红；表外条目下标不是 −1（未排在本组派生重算之前）→ (f) 成功支红；顺延进 `remaining` → (a) 红（假 ESCALATION）；关槽守卫／放错位置 → (i) 红。回归钉（HEAD 绿、实现走样则红，不作 HEAD 必红计）：顺延后再失败清除 `deferred_reason`、unknown 不活过一次排空、待决＋空队列零告警。
- 判据：实证 A–F 在修后「每条升检查点条目各得一次检查点、零丢失、零过期真相（派生重算只在其祖先落地或出队后对当时的 live 真相执行）、重派重升不覆写待决检查点」；既有重派测试除下述 4 个用例外零回归（专家席回归面扫描 17 文件 224 用例，文件清单见 SDD 账本；第 5、6 轮驳斥者与设计审查者以规则原型各自实跑：**调整前恰下列 4 个红，先清槽再直调后全过**）；**须随规则 4 调整的 4 个用例**——`tests/pipeline/test_checkpoint_chapter_mismatch_guard.py::test_mismatch_settle_redo_entry_carries_prompt_and_re_raises`、`::test_mismatch_memo_redo_re_raises_chapter_memo`、`tests/pipeline/test_review_reject.py::test_per_chapter_reject_queues_settle_redispatch_with_staging`、`tests/unit/pipeline/test_cli.py::TestReDispatchRetryCap::test_failed_entry_dropped_after_retry_cap`：它们在「待决检查点未清＋直调执行器」这个生产流不可达的态下断言派发，须改为先清槽再直调（规则 4 的契约变更，不是回归；清槽后断言不变）；`just check` 全绿。

### T2 · 哨兵与人审可见性收敛

- **#121 T2 的孤儿 ERROR 保留为哨兵**：T1 之后正常流程不再产生「已标记但不属于任何待决检查点」的产物（升检查点与批内失败互斥）；(a)–(j) 全链零点火；人为造孤儿时点火一次（既有用例 `test_marked_orphan_cleared_on_approve_errors` 不动）。它也是 HEAD 期既存滞留产物在默认配置下的真实出口（实证 D 第一条下游）。本件之后它在正常流程零点火是预期（转为纯后备哨兵），不是熄火——既有用例保活。
- **不设滞留哨兵**：真实流程里滞留产物到不了 PER_CHAPTER 批准面（默认配置先被下一次非 truth 面批准的孤儿 ERROR 清除；memo 评审关闭时被自动提交路径清除）——批准面哨兵是死分支，不留。
- **人审可见**：`cmd_status` 增两个键——`checkpoint_context`（待决检查点的 context；ESCALATION 文案是人看到顺延条目的唯一入口）与 `pending_re_dispatches`（每条 skill／chapter／attempts／deferred_reason）。既有键不动。
- 测试与判据：孤儿哨兵在 T1 全链零点火、人为孤儿点火一次；status 新键用例；仓内 `status` 键断言均为子集读取（`tests/unit/pipeline/test_cli.py:165-167`、`tests/unit/pipeline/test_e2e.py`），无键集相等断言——新增两键零回归。

## 2. 验收

1. T1–T2 判据全绿；
2. 回放实证 A–C（含 C 的 reject／modify 两入口与在飞倒序队列）：修后每条目各经一次人审、队列清空、零丢失、零过期真相；
3. 回放实证 D：修后 `[revision 失败, settle]` 不再产生滞留（ESCALATION 批准后的排空结束时 staging 无带标记产物）；
4. 回放实证 E：`per_chapter_review_enabled=False`＋步骤内升 ESCALATION＋同一步入队 settle → 修后 ESCALATION 存活到人审、队列保留；
5. 回放实证 F：修后派生重算在 settle 落地并批准之后执行、读到新真相；settle 达上限丢弃后派生重算在 ESCALATION 裁决之后对 live 真相执行、且被 ESCALATION 文案点名；
6. 实弹验收（随用户令）：vol1 现存队列 1 条（settle@ch49）、待决 escalation——不触发顺延／归一／守卫，行为与修前一致；续跑窗口内若出现顺延，日志有 `re_dispatch_deferred`，各检查点各经一次人审。

## 3. 风险

- **步调变化**：同批多条目由「一轮＋一次人审」变为「逐轮＋各一次人审」。`--auto` 只是 init 期配置，重派执行器的两处重升点（`cli.py:391-425`）不读 `*_review_required`（HEAD 即阻塞，#121 已披露）；顺延使每个顺延的升检查点条目多一次 approve＋resume。
- **同章草稿缺失 × 失败**：`[revision@N 草稿缺失→丢弃, settle@N]` 下 settle 先顺延、下一轮才因草稿缺失丢弃 → 两次 ESCALATION（HEAD 一次），终态相同。不另加「草稿预检先于顺延判定、但后于升检查点判定」的次序特判：角落个案、收益小。
- **顺延条目的新鲜度**：前一条检查点被 reject 时其产物由 `_reject_staging_scoped` 清掉，后一条的派发输入可能因此变化——与「分两个进程先后入队」的既有行为一致，由 (f) 钉住 mismatch 支。非 mismatch reject 的游标回卷会等顺延条目排空后才生效（循环顶先排空）——该支前件要求升检查点时游标仍停在该章，默认配置下 `_complete_chapter` 升 PER_CHAPTER 时游标已进下一章，属合成态；次序差异可接受。
- **ESCALATION 被 reject／modify 的人审反馈**写 `retry_feedback`、不进队列条目——既有死线（三席均复现），规则 2 使升检查点条目更常经 ESCALATION；范围外。
- **共享文件面**：`cli.py` `_execute_pending_re_dispatches`／`_defer_redo_to_re_dispatch_queue`／`_commit_staging_for_checkpoint`（#121 T2 的 helper 调用点同函数；#94 T2 拟整函数搬家；#112 状态机性质测试；#114 escalation 分诊读同一失败语义）——本件排在 #121 之后、这四者之前。
- **在飞项目**：零迁移（队列格式不变）。vol1：队列 1 条；staging 为 2026-11-09 的未打标记残留（`checkpointed` 计数 0）。HEAD 期已滞留的带标记产物只可能出自 #121（2026-11-29）之后的构建——本件不迁移；既存者的下游见实证 D（默认配置下由 #121 孤儿 ERROR 可见地清除；memo 评审关闭时被自动提交路径静默清除，登记范围外）。
- **范围外（既有、不动，登记 spec-deviations 候选）**：步骤内升 ESCALATION 后循环仍继续（队列空时下一步照跑；默认配置下 `_complete_chapter` 的 PER_CHAPTER 覆写同步骤升起的 ESCALATION——**已立项 #126**）；`--auto` 的自动结算整目录提交残留、其 `clear_staging`（`chapter_loop.py:2709`／`:2753`）静默清除带标记滞留产物（实证 D 第二条下游）；**跨 `checkpoint_type` 的同章因果对**（如 `[settle@N（state-settle redo）, revision@N（per-chapter）]`）不在规则 3 的组内归一范围（失败之后由规则 2 整批停盖住；无失败时的倒序需两次评审决议之间不排空，单待决槽下经 CLI 不可达，HEAD 也从不写出此态）；**非 mismatch MODIFY 的派生条目先于主环回卷重做执行**（STATE_SETTLE 被 modify 且游标仍在本章时，`_queue_re_dispatches` 入队的派生重算在循环顶先于回卷后的 settle 步骤执行、读到旧真相——HEAD 既有，属主环次序而非队列批语义）；ESCALATION modify 的人工编辑被队列重做覆写；MODIFY 路径的 `discard_staging`（`cli.py:1302-1304`）会清掉无主带标记产物；PER_CHAPTER MODIFY 的 `_queue_re_dispatches` 不带 feedback（`cli.py:1431`）；硬杀后 `attempts` 不落盘；硬杀于升检查点后 `save_state` 前的重入以 staged 为基底二次合并（规则 1 只缩小窗口、不新增）；前驱达上限丢弃后 settle 对被拒章重算并呈人审（人可 reject 进 redo 循环，受上限约束）。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- 后入队者会失败 → 它在顺延中尚未尝试，`attempts` 不动；下一次排空时才按既有 attempts／feedback 逻辑处理。
- 顺延期间别的评审重复入队同一条目 → 既有 `already` 去重（按 skill＋chapter，不看 `deferred_reason`）仍生效（实测 reject 乒乓 6 轮无重复）。
- 余下条目无限顺延（前一检查点长期不裁）→ 与单条目检查点无人裁决同性质，非新增风险。
- 三条及以上同批 → 逐轮顺延，每轮升一个（规则 1、2 下每轮至多处理到一个事件）。
- 前一检查点被 reject／modify（chapter mismatch）→ redo 入队后在下一次排空入口被规则 3 归一到本组之前，派生重算读到重做后的真相。
- 前一检查点被 reject（非 mismatch）→ 游标回卷后循环顶先排空顺延条目（见风险）。
- 顺延条目进了 `remaining` → 规则 1 明令分列，否则假 ESCALATION 覆写（plan 期须有测试钉住：升检查点＋顺延时 `remaining` 为空）。
- 失败发生在升检查点之前 → 规则 2 不派发，不存在「失败覆写」。
- 失败发生在升检查点之后 → 规则 1 整批停，结构上不可达。
- 失败条目之后的条目（同组派生重算、异组条目、升检查点条目）→ 规则 2 一律顺延（实证 F；异组顺延由 (g) 钉住）。
- 同章不同 `checkpoint_type` 的跨组因果对 → 失败之后由规则 2 盖住；无失败时的倒序为范围外（经 CLI 不可达，见范围外）。
- 在飞倒序队列 `[settle@N, revision@N]` → 规则 3 在消费端归一（只在入队点修则漏）。
- 步骤内升检查点后循环顶进执行器（实证 E）→ 规则 4 守卫：不派发、返回 True、检查点存活。
- 规则 2 只停升检查点条目 → 异组派生重算在失败同批执行、读到旧真相（(f) 失败支、(g) 异组格钉住）。
- 守卫被放在空队列早退之前 → 「待决＋空队列」每次循环顶误报（spec 明令位置，(i) 直调空队列支钉住）。
- unknown 类型条目夹在升检查点之后 → 规则 5 的 unknown 先判，当轮丢弃，不进 `remaining`／`dropped`、不算失败。
- 硬杀于升检查点后、`save_state` 前 → 重入重派（staged-first 合并自身产物）再升检查点，零丢失；既有窗口，不新增。
- 前驱达上限被丢弃，后继是升检查点条目（revision 丢弃后的 settle@N）→ 下一轮对未再修订的章重算并升检查点（章未变，真相与章一致），ESCALATION 文案点名该顺延条目。
- 前驱达上限被丢弃，后继是非升检查点条目的派生重算（settle 丢弃后的 relationship-map／foreshadowing-resolve）→ 下一轮对当前 live 真相重算（规则 2 的处置）；ESCALATION 文案点名；不级联丢弃。
- 同章草稿缺失 × 失败 → 两次 ESCALATION，终态同 HEAD（见风险）。
- HEAD 期已滞留的带标记产物 → 新增路径已封；既存者按实证 D 的真实下游处置（默认配置下由 #121 孤儿 ERROR 可见地清除）。
- 顺延后再失败 → `deferred_reason` 在执行时清除，不污染 `prior_failure` 语义（针对性用例钉住）。

**⑤ 候选机制清单**（buy-before-build）：
- `remaining`／`dropped` 二分的既有结构（`cli.py:282-283`、`:449-476`）＝直接升格为三分（新增顺延一类）＋触发判定只看失败类；`attempts`／`feedback`／`blocked_reason` 条目注解键＝既有，`deferred_reason` 同形；「同组」＝既有条目键 `checkpoint_type`＋`chapter`；因果序归一＝按 `DERIVED_TRUTH_MAP` 既有声明次序的组内稳定排序，不另立常量；槽守卫＝`closure.py:275-279`「待决则不派发、返回 True」的既有惯用法（`is_at_checkpoint` 既有）；status 新键是既有 `CheckpointData.context`／`pending_re_dispatches` 的透出。无新建机制。

**测量语义回执（v8.1 L1–L5，触及面：无阈值／门／评分）**：L1 未触及（「升检查点条目」「失败」「同组」三术语均对应既有键或既有分支；「零过期真相」的口径＝派生重算只在其祖先落地或出队后对当时的 live 真相执行（主环回卷次序见范围外）；`chapter` 为空的条目不是升检查点条目，按普通条目处理）；L2 未触及；L3 未触及；**L4 可判别性**——(a) 四格按顺序×退出钩线互斥穷尽，「零丢失」以批准后 live 文件内容断言，HEAD 必红；(b)(b′)(c)(d)(e)(f)(g)(i) 各有 HEAD 必红的中间断言（首轮 settle 未派发／提交真相对修订后章算出／归一日志／派生件读到新真相或时序在 ESCALATION 裁决之后／ESCALATION 存活）；(k) 给出每条规则与子句的变异必红映射（协调者探针逐条实测：只停升检查点条目的变异只有 (f) 失败支与 (g) 异组格能杀；「按原下标重建」在整批停之下是不可杀的等价变异，不作判别点），并明示槽守卫直调支、清除 `deferred_reason`、unknown 不活过一次排空为回归钉（HEAD 绿、实现走样则红）而非 HEAD 必红；(a) 断言重升 context 文案不变、(b)(f) 断言 ESCALATION 文案点名顺延条目、(i) 断言守卫命中时队列原序保留——第 5 轮指出的无钉子句由此补钉；L5 未触及。
