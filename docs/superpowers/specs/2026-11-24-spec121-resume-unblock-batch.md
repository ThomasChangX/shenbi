# Spec #121 · 实弹续跑解堵批（resume-unblock-batch）r2：钩子面本章证据行豁免（ch49 停机真因）＋结算预算恒保本章声明审计＋重派升检查点打标记收口

**日期**：2026-11-24｜ **系列**：实现审计清偿批（expert-panel-implementation-audit · 2026-11-24 八席审计，协调者逐条亲验）｜ **状态**：Design（**r2，2026-11-29** · /sdd-next 价值门 REWRITE；r1 2026-11-24）｜ **优先级**：🔴 P0

**r2 修订（2026-11-29 · 价值门驳斥复核，子 agent 五问＋协调者逐条亲验）**：
- **归因更正**：r1 把两处缺陷认作「ch49 卡点机制」不成立——G4.ss 不读取伏笔审计；ch49 被丢的 3 行在 prompt 里本就可见；T2 的致损臂在 vol1 现行配置下不可达。停机真因是**重派提示词与 G4.ss 钩子面基底行铁律互相矛盾**，不在任何 spec——新增 **T3**，本件据此才名实相符地「解堵」。
- **T1 重定性**为契约忠实性修复（非解堵项）：修法收窄为「去前缀后与契约读路径等值的块恒保」；测试改写目标更正（r1 点名的测试对修法不可判别）；补平尾守卫。
- **T2 解法收口**：单一 helper＋AST 守卫封住「将来新增站点再漏标」路径；WARN 只加 STATE_SETTLE 分支（CHAPTER_MEMO 批准并非静默）。
- 证据同步：行号、数字口径、日志覆盖面、可达性、「升格既有」表述逐项更正（见各节）。

**动机证据**（HEAD `20d5c167`；实弹数据＝vol1 截至 2026-11-09 最后一次真实派发；离线重放全部零派发、只读取派发归档的原始读快照）：

- **T3 面（ch49 停机真因 · 新增）**
  - 现行停机面：`pipeline-state.json` `pending_checkpoint.type=escalation chapter=49`「重派队列未能排空……shenbi-state-settling@ch49(attempts=1)」，条目 feedback＝`G4.ss.hooks_structure:…pending_hooks.md:content_dropped:3行`；被丢的是三条修订前的 `- 证据（第 49 章）: chapters/chapter-49.md 第3场（L166–L237…）` 行。
  - 两条各自被钉死的契约互相矛盾：①重派提示词 `src/shenbi/pipeline/cli.py:85-90`（`DERIVED_TRUTH_MAP["per-chapter"]` 的 settle 条目，`:292-305` 拼入）——「every evidence/证据 line reference (chapter-N.md Lnn) must be re-located against the POST-revision chapter text; never reuse pre-revision line numbers」，由 `tests/unit/pipeline/test_audit_routed_settle_redispatch.py:68-75` 钉死；②G4.ss 钩子面只豁免精确字段名的易变行（`HOOKS_VOLATILE_FIELDS`，`src/shenbi/pipeline/truth_io.py:710`；`_HOOKS_VOLATILE_RE`，`src/shenbi/gates/g4/state_settling.py:69-70`，唯一消费点 `_hooks_content_stream` `:80-88` → `_check_hooks_structure` `:598-640`）。
  - 模型照 ① 改写：归档派发 seq 00301（`observability/dispatches/00301-shenbi-state-settling-ch049-a1.json`）的任务头即上述指令，响应含 4 条改写后的 `- 证据（第 49 章）:`（自述「行号按修订后正文重校，故只标场次与引文」）；live `truth/pending_hooks.md` 有 5 条带 `L166–L237` 行号的修订前同类行 → ② 判 content_dropped。
  - **离线确定性复现**（HEAD：归档原始读快照复位＋真实写路径＋真实 `_re_dispatch_g4_must_fix`）：00301 → `1 must-fix`（与停机面 feedback 同文）；ch47 的 seq 00266 → `content_dropped:1行`（00264 的钩子项同形，另有 2 条 facts_ops 无关项）。
  - **修法可行性**（协调者探针，进程内 G4.ss）：把易变豁免扩为「易变字段＋可选 `（第 N 章）` 标签、N＝本次结算章」后，00301 的 must_fix 1→0、00266 1→0、00264 钩子项清除；别章的 `证据（第 48 章）` 与非易变字段 `自陈（第 49 章）` 仍受保护。
  - 先例：matrix 面已有本章 own-block 豁免（`state_settling.py:312-345` `_current_settle_chapter`／`_strip_increment_section`；probe31 ch2，spec #99 束7 裁决 #19 定性「模型按 upsert 语义合法、门错」）；钩子面漏了同构修复。
  - `证据（第 N 章）` 形态零教面（`skills/`、`src/` 全文检索零命中；钩子增量形态注入 `_hooks_increment_shape_injection` 教的是 `- 证据: …`）——模型自发变体，过门并被批准进 live 后即成基底行。
- **T1 面（结算预算降级序丢弃声明读面 · 契约忠实性）**
  - `src/shenbi/pipeline/dispatch_helper.py:319`（`SKILL_TOTAL_CHAR_BUDGET = {"shenbi-state-settling": 72_000}`）＋`:1392-1393`（`_BUDGET_DROP_TIERS` 首层 `("audits/",)  # 先弃：审计参考面`，spec #95 T3③ 降级序；执法函数 `:1405-1483`）vs `skills/shenbi-state-settling/SKILL.md:24`（契约读声明 `audits/chapter-N-foreshadowing.md`）与 `:151`（「唯一确证来源……对不上 = 结算与审计互相矛盾，G4 会拒」——**该拒收威胁无门实现**：`git grep -n -i foreshadowing -- src/shenbi/gates/` 无任何门读取该审计）。
  - 实证：ch41 三次（seq 189/191/193）95,835–97,000 token、零弃面；ch43 起 9/9 归档派发（attempt=1：本章首次结算 218/233/255/291、步内重试 293、修订后重派 264/265/266/301）弃面均含本章伏笔审计与 `prop_registry`，prompt 降至 49,266–53,350 token。读面快照（seq 00301）：`name_registry` 13,145＋`prop_registry` 15,987 字符＝29,132（72K 的 40.5%）；ch25→ch49 均速 +290（prop）／+312（name）字符/章——超预算是结构性的。
  - 两种同名产物与两种路径前缀：首派读 `staging/audits/chapter-N-foreshadowing.md`（步 8 `shenbi-foreshadowing-lifecycle` 走暂存的 lifecycle 报告；暂存孪生读取 `dispatch_helper.py:870-883`）；重派时暂存已清，读 live `audits/…`（步 13 `shenbi-review-group-plan` 直写覆盖的评审报告）。
  - 部分缓解（不构成修复）：`hooks_audit_scoped`（`src/shenbi/pipeline/read_extractors.py:86-96` `_grounding_hook_ids` 读计划∪本章审计）按点名保留钩分节——审计点名的钩分节（含既往证据行）经恒保面 `pending_hooks` 可见，审计正文不可见。
  - 把「审计先弃」钉成预期的测试：`tests/unit/pipeline/test_settle_total_budget.py:170`（`test_same_tier_multi_face_drop_content_intact`）；同文件 `:56-85`（`test_priority_face_drop_before_tail_cut`）的断言对修法不可判别（修前修后皆绿）。
  - 修后余量（vol1 副本实测）：恒保后 ch49 仍只再弃 `prop_registry`，`pending_hooks`／`current_state` 可见量逐字节不变；final 由 65,694→67,811（重派，余量 4,189）、63,291→70,277（首派，余量 1,723）。
- **T2 面（重派升检查点漏打暂存标记）**
  - `cli.py:384-396`（重派 `shenbi-state-settling` 成功后 `set_checkpoint(STATE_SETTLE)`）与 `:397-409`（重派 `shenbi-chapter-planning` 后 `CHAPTER_MEMO`）均未调用 `_mark_staged_for_checkpoint`（`src/shenbi/pipeline/chapter_loop.py:1947`；全仓调用点仅 `:2706/:2742/:4654`）；退出清理 `src/shenbi/pipeline/crash_recovery.py:202-209` → `clear_staging(preserve_checkpointed=True)`（`checkpoint.py:264-322`）；退出钩子注册唯一点 `chapter_loop.py:4107-4109`（`step_idx == 0`）；队列排空唯一点 `cli.py:509-514`（编排循环顶）。
  - **main HEAD 真实函数复现**（`_execute_pending_re_dispatches` → `_emergency_cleanup` → `cmd_review(approve)`，仅打桩 LLM 调用与 G4；条目两类型 × 钩子两态 × 自然/补标记共 8 格）：钩子已启动＋自然行为 → settle 的 13 个暂存文件退出后归零、memo 2→0，批准返回 ok → **重做产物丢失**；补标记 → 全存活并提交；钩子未启动四格皆提交。
  - 告警面：STATE_SETTLE 批准零告警（`cli.py:766-774` 的 WARN 仅 PER_CHAPTER 分支）；CHAPTER_MEMO 批准**非静默**——`checkpoint.py:117` `ERROR staging_file_missing`＋`cli.py:797` `WARN staging_commit_target_missing`（但单章 redo 的 bundle 孪生计划在健康路径同样触发这对日志，不可作损失信号）。
  - **可达性**：vol1 现行配置（`chapter_memo_review_required`／`state_settle_review_required`／`per_chapter_review_enabled` 全 true）下**不可达**——评审入队的条目总在新进程首轮循环顶排空（此前无 step 运行）；进程内入队（`chapter_loop.py:4853-4864`，audit-routed 修订成功）后 `_complete_chapter` 先升 PER_CHAPTER 并返回（`:2517-2526`）。日志期 445 个进程中 9 次排空、0 次带钩子。`pipeline init --auto`（`cli.py:1812-1816`，三评审全关）下确定可达＝**活缺陷**。
  - 未确认项：`pipeline-resume.log` 时间戳止于 2026-11-01T17:21Z，不覆盖 11-08/09 的 ch47、ch49 四次重做（264/265/266/301）；磁盘证据显示这四次均未到检查点（G4 败），不存在 T2 暴露面。「`snapshots/` 无 emergency 快照」不具证据力（13 次清理均发生在章稿尚不存在的 planning 步）。
  - 在飞残留：vol1 游标 ch51 step 0、`_has_pending_staging_step(state)` 为真（实测），resume 残留清理跳过；`staging/truth/` 的 11 个未标记目标是 seq 00301 的 G4 败产物，会留到下次排空并成为 ch49 重试的合并基底与读孪生。

**触及的不变量维度**：承诺与债务（钩）——T3 直接（钩子分节本章证据行的 upsert 语义）；T1 弱关联（证据面在场与否，不改判定判据）；T2 为暂存生命周期基建，无叙事维度触面。

---

## 0. 根因

三处都是「两条各自正确的规则在衔接处互相打脸」：

- **T3**：提示词契约（修订后行号会漂，证据行必须按修订后正文重定位）↔ 门契约（非易变行逐字保真）。模型实际写出的证据行带章号标签，不在易变豁免内；重做结算必然改写本章证据行，门必然拒收。matrix 面在 probe31／#99 已按「本章 own-block＝合并拥有的 upsert 单元」修过，钩子面漏了同构修复。
- **T1**：spec #95 T3③ 为 settle prompt 无界膨胀建了 72K 预算与分级降级序；「先弃审计参考面」对一般技能合理，但对 settle 而言该路径是契约声明读面。降级序没有「本技能声明读面恒保」的概念。（G4 并不读它，所以这是忠实性缺陷，不是门禁缺陷。）
- **T2**：C30 R1（F318）的「升检查点 → 打标记 → 退出清理只留带标记产物」把打标做成每个升检查点站点的手工义务；chapter_loop 三处做了，cli 重派队列里两个同构站点（probe2 matrix-D 修复与 #53 memo redo 共用同一队列）被漏掉。

**用户裁定**：
- **T3 门语义（缺省取向，未裁前按缺省走价值门）**：钩子分节内「易变字段＋`（第 N 章）` 标签、N＝本次结算章」的行，视同无标签易变字段（本章增量的 upsert 单元，对齐 #99 matrix own-block 先例）；别章标签行、非易变字段带标签行仍是基底行。
- 其余无——纯缺陷修复，行为变化仅限三条缺陷路径；零付费派发（验收全离线，回放用既有派发归档）。

**备选案已评估**：
- **T3-a**「改重派提示词，要求保留旧证据行、另起新 bullet」——否决：与钉死测试 #41 相反；修订前行号本身已失真（保留＝留错数据）；文件随每次修订单调膨胀。
- **T3-b**「教面强制 `- 证据:` 精确形」——不足：live 已有约 50 章带标签行，门修复不可省。教面是否须声明两种形态等价列为 T3 的 plan 期核对项。
- **T1**「降级序整体反转（audits 最后弃）」——否决：对非 settle 技能无证据，且超预算是结构性的。「登记表窗口切片」是根治，归 #111 T4，与本件不互斥。「SKILL 删掉『唯一确证来源』声明」——否决：声明本身是 probe20 MH12 的正确教训。
- **T2-a**「由 `state.pending_checkpoint` 经 `_checkpoint_staging_targets` 派生保留集」（整类消灭打标义务）——方向更彻底，但要改退出清理与 resume 清理的谓词，而 C30 R1 有事故史（F318），爆炸半径大于本批；登记为后续候选。
- **T2-b**「只补两处调用，helper／lint 留候选」（r1 原案）——否决：博弈路径「将来新增站点再漏标」仍通。
- 「重派路径不升检查点、并入 PER_CHAPTER」——否决：改变 probe2 matrix-D／#53 的既定评审语义。

## 1. 任务分解

### T3 · G4.ss 钩子面本章证据行豁免（ch49 停机真因）
- `_check_hooks_structure` 的易变豁免扩为：易变字段名后带 `（第 N 章）` 标签、且 N＝本次结算章（章号取同目录 `state-settling-decisions.json` 的 `chapter`，复用 `_current_settle_chapter`）的 colon bullet 视同易变；无标签易变字段、别章标签行、非易变字段带标签行的既有判定不变。`HOOKS_VOLATILE_FIELDS` 仍是字段名的单一来源、不改值；标签解析容数字两侧空格双形（#99 ④ 束7 H4 教训），plan 期先查 `truth_io` 既有 `第N章` 解析可否复用，不可复用则在 G4 侧做等值比较，不自写第二份章号正则。
- 测试（红绿，输入用归档真产物副本）：seq 00301 响应＋派发时刻 live `pending_hooks` 快照——现判 content_dropped:3 → 修后过门；负例三则（别章标签行被丢仍 FAIL／非易变字段带标签被改写仍 FAIL／无 sidecar 时不豁免）；既有钩子面测试零改动通过；回归红绿回撤验证。
- 判据：`git grep` 可见豁免谓词；00301、00266 重放的钩子项清零；负例三则红；`just check` 全绿。

### T1 · 结算预算：本技能声明读面恒保
- 谓词：块路径去 `staging/` 前缀后，与 settle 契约 `audits/` 下读声明经 `resolve_or_skip_ctx`（`src/shenbi/contracts/paths.py:161`，`dispatch_helper.py:865` 已用）解析出的本章路径等值 → 不进任何弃面层。路径单源＝契约读声明，不新建路径规则、不写通配。settle 契约只声明本章一个审计读，「bundle 成员章一并」无对象，不做。
- `_enforce_skill_total_budget` 增加恒保集入参（调用点 `:1380-1382`）；其余面按既有层级降级。
- 平尾守卫：恒保块不得被平尾截断切到（实现二选一：截断前把恒保块前置，或截断绕开恒保块）；红测＝构造恒保块位于后段且弃尽仍超预算 → 恒保块完整在场。
- 测试：改写 `test_settle_total_budget.py:170`（先红后绿）；给 `test_priority_face_drop_before_tail_cut` 加内容级断言（审计正文在场）；执法函数直测（两种前缀等价／别章审计仍可弃／平尾守卫）；非 settle 技能零影响（预算仅 settle 有，差分断言）。
- 回放报告（只读、零派发）：对 ch43–49 九次派发，以归档的原始读快照（不取磁盘现状）做基线 vs 修后 dry-run 组装，报告恒保块在场、final 字符数、离 72K 余量、仍弃面清单；落 `reports/`，项目目录零新增文件。
- 判据：`git grep -n "BUDGET_DROP_TIERS" src/` 可见恒保谓词；红测转绿；回放 9/9 恒保块在场并给出余量；`just check` 全绿。

### T2 · 升暂存承载检查点＋打标记收口
- 单一 helper（置于 `_mark_staged_for_checkpoint` 旁）：升检查点后立即打标记；chapter_loop 三处与 cli 重派两处全部改走 helper（step 按技能名自 `CHAPTER_STEPS` 解析）；AST 守卫（lint 或等价测试）禁止对暂存承载的检查点类型直接调 `set_checkpoint`——「将来新增站点再漏标」由构造封住。
- WARN：仅 STATE_SETTLE 批准且无暂存真相时加（文案点名检查点类型与章号）；CHAPTER_MEMO 不加（已有 ERROR＋WARN）。
- 整链回归测试 2×2（条目两类型 × 钩子两态；真实三函数链，仅打桩 LLM 与 G4）：钩子未启动两格为对照格（修前即绿）；必红性由钩子已启动两格承担（撤掉修复必红）。测试对私有名的导入不得突破 `tests/private_imports_baseline.txt` 的子集不变式——走公开入口，或落在基线已登记的文件内。
- 判据：两处重派站点可见 helper 调用（`git grep`）；AST 守卫对「直接调 `set_checkpoint`」的变异体必红；整链四格全绿且撤掉修复钩子已启动两格必红；`test_staging_lifecycle.py`／`test_audit_routed_settle_redispatch.py` 零改动通过；`just check` 全绿。

## 2. 验收
1. T1–T3 判据全绿；
2. 对 vol1 只读重放：按 ch49 现存 pending_re_dispatch 条目 dry-run 一次 settle 组装，`audits/chapter-49-foreshadowing.md` 块完整在场；全程零派发、项目目录零新增文件；
3. **离线解堵判据**：seq 00301（ch49 修订后重做结算的归档响应）在 HEAD 重放，由 `G4.ss.hooks_structure … content_dropped:3行` 转为过门；
4. 实弹验收（随用户令，≈1 章以内）：ch49 重做结算首派过 G4.ss（T3），其 prompt 含本章伏笔审计块（T1），批准后 live truth 含本次增量。T2 不设实弹判据——vol1 现行配置下致损臂不触发，「进程退出后 `staging/truth/` 仍在」修前即成立；T2 的判据是整链回归四格。

## 3. 风险
- **T3 放宽面**：重做结算可替换或删除本章证据行而不报——与 matrix own-block 同一取舍（本章增量是合并拥有的 upsert 单元）；别章行与稳定字段的保护不变。门语义变更随 PR 披露。
- **预算压力去向（T1）**：恒保后 ch49 首派路径余量由 8,709 降至 1,723 字符；`prop_registry` 修前即弃、修后仍弃，`pending_hooks`／`current_state` 修前修后都被完整保留。下一牺牲面是 `name_registry`（13.2K），按近 6 章增速估计约 ch51 起整面落弃（外推，非实测）——根治归 #111 T4；披露行如实列出被弃／被截面。
- **平尾与旧优先级路径（T1）**：72K 口径下弃尽所有弃层后剩余约 35.6K，平尾今日够不着恒保块（预算 ≤47K 才切到）——守卫＋红测。raw 总量 >128K 时 `_budgeted_truncate`＋`_get_priority` 先于层级执法、live 审计判 LOW（0.2）：ch49 raw 约 76–86K，按增速约 ch118 后触发——本件不覆盖，交 #111 T3 体量哨兵。
- **同路径三写者（披露，不在本批）**：`audits/chapter-N-foreshadowing.md` 被 `shenbi-foreshadowing-lifecycle`（步 8，暂存）／`shenbi-review-group-plan`（步 13，live）／`shenbi-review-foreshadowing` 共用；重派时读到的是评审报告，而非 SKILL 所称的 step 7 lifecycle 报告——契约归属候选，另立项。
- **T2 标记后的语义**：带标记产物在 reject 路径由 `_reject_staging_scoped` 清理（既有语义）；「标记集＝批准时会提交的集」这一 docstring 不变式由整链测试守门。`--auto` 模式下重派成功后无条件升 STATE_SETTLE（`cli.py:384-396` 不看评审开关）——既有行为，修复后该模式下暂存不再被清，但多出的检查点本身不在本件范围。
- **多条目同批（未实证，仅代码阅读）**：`set_checkpoint` 只有一个待决槽（`machine.py:76-88`），同批多条目各自升检查点时后者覆写前者；前一条的带标记产物活过退出，却在后者批准时被 `clear_staging` 清掉——登记候选，不在本批。
- **共享文件面**：`chapter_loop.py`（T2 helper 迁三处；#101／#112／#113／#122 之后执行者 plan 首步 re-anchor）、`cli.py` 重派函数（#94 T2）、`dispatch_helper.py` 预算函数（#113 T0 同函数的 `_UNTRUSTED_BLOCK_RE`、#111 T4）、`gates/g4/state_settling.py`（T3 新触面；#101 动 `:273/:357` 的 bundle 成员集，不同函数面）——本件排在这些之前。
- **在飞项目**：零迁移（不改任何运行工件格式）。vol1 的 11 个未标记残留目标在续跑时的处置见 plan（ch49 重试以它为合并基底）。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- T3-1 别章证据行借豁免被丢 → 封：章号取 sidecar 等值比较，负例红测。
- T3-2 非易变字段带 `（第 N 章）` 标签被改写 → 封：仅易变字段名可带标签，负例红测。
- T3-3 无 sidecar／不可解析 → 不豁免（沿用 `_current_settle_chapter` 的保守语义）。
- T3-4 模型删除本章证据行而不替换 → **通**：放宽面，与 matrix own-block 同取舍，披露。
- T3-5 审计在场与否改变模型是否改写证据行 → 不可离线核验，属实弹验收（随用户令）。
- T1-1 路径前缀变体（`staging/` 与否）→ 封：去前缀等值。
- T1-2 通配过宽把全章审计报告一并恒保 → 封：精确等值契约读路径。
- T1-3 平尾切到恒保块 → 封：守卫＋红测。
- T1-4 raw>128K 旧优先级路径截断 live 审计 → **通**：披露，交 #111 T3 哨兵。
- T1-5 审计改名／换形态 → 封：路径由契约解析派生。
- T1-6 测试仍绿而恒保失效 → 封：内容级断言＋`:170` 改写。
- T2-1 将来新增升检查点站点再漏标 → 封：单一 helper＋AST 守卫。
- T2-2 多条目同批后者覆写前者 → **通**：未实证，登记候选。
- T2-3 配置开关 → 无开关可绕；`--auto` 下由不可达变可达，是该模式的修复收益。
- 退出钩子未启动的进程（自非 step 0 处续跑）本就不受影响——非缺陷路径。

**⑤ 候选机制清单**（buy-before-build）：
- **T3**：`_current_settle_chapter`（`state_settling.py:312-330`，matrix 面已用）＝章号单源直接复用；`HOOKS_VOLATILE_FIELDS`＝字段名单源不改；唯一改点 `_hooks_content_stream`。无新建机制。
- **T1**：`resolve_or_skip_ctx`（`contracts/paths.py:161`）＝路径单源。现状的「恒保」只是「不匹配任何 tier key」的涌现属性，不是可扩展机制——本件新建一个等值谓词＋一个入参（r1「直接升格、覆盖 100%」的表述不成立）。去 `staging/` 前缀无共享 helper（仓内内联约 20 处）——本件内联一处 `removeprefix`，不新建 helper。
- **T2**：`_mark_staged_for_checkpoint`（`chapter_loop.py:1947`）＝标记逻辑直接复用；step 解析 `next(s for s in CHAPTER_STEPS if s.skill == skill)`（`cli.py:217` 同款）；`per_chapter_no_staged_truth` WARN＝文案先例。新建的只有「升检查点＋打标记」helper 与 AST 守卫。
- 回放先例：#119 的 review 预算回放与 #116 的 gate-power 回放（只读重组＋真产物输入）。

**测量语义回执（v8.1 L1–L5，触及面：预算阈值）**：
- **L1 构念与口径**——弃面／截面以字符计，披露行与预算同单位。「0.80 tokens/char」是 user-only 口径（`prompt_tokens` 含 system prompt，分母只取 user 字符，实测 0.79–0.84；整 prompt 口径 0.61–0.68）——72K 常量对应 58K–63.5K token，60K 目标在 −3%～+6% 内成立，推导注释待更正。「单源」覆盖谓词与输入：恒保谓词的路径来自契约读声明（输入单源），T3 的章号来自 sidecar。
- **L2 闭环与污染——已触及**：台账 `vol1-ledger.md:471` 把 `settle_budget_degraded` 记为「按设计 WARN」，同条又记「无 content_dropped／own-block 假阳性」——WARN 被当按设计消费，载荷不区分「参考面」与「契约声明读面」。
- **L3 活性与负荷去路**——raw >72K 自 ch43 起每章成立，恒保后每次 settle 都点火；ch49 修后余量 4,189（重派）／1,723（首派）；下一牺牲面 `name_registry`。
- **L4 可判别性**——T2 四格互斥穷尽，但只有钩子已启动两格对修复可判；T1 的可判别性由内容级断言与 `:170` 承担（r1 点名的断言不可判别）；T3 由归档响应重放的正例与三条负例承担。
- **L5 时点保真**——回放只能用在线派发时刻的归档读快照：磁盘现状对 ch43–49 的首派与步内重试快照有 98–99% 字符不一致（truth 表已增长、暂存孪生已消失），仅修订后重派 00301 为 13/15 读一致（两章正文只差标题数字）。
