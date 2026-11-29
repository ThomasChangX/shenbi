# Spec #121 · 实弹续跑解堵批（resume-unblock-batch）r2.7：钩子面本章证据行豁免（ch49 停机真因）＋结算预算「不扩大弃面则保留本章声明审计」＋重派升检查点打标记收口

**日期**：2026-11-24｜ **系列**：实现审计清偿批（expert-panel-implementation-audit · 2026-11-24 八席审计，协调者逐条亲验）｜ **状态**：Design（**r2.7，2026-11-29** · 阶段 5 重审 1 补正（删 00266 判据腿——r2.6 的重放是混合时代世界）；同日终审补正（r2.6 史条标记、AST 守卫盲区登记、L1 口径注——无需求变更）；r2.6 2026-11-29 · 阶段 5 判据腿修正（已被 r2.7 补正）；r2.5 2026-11-29 · 阶段 3 修复轮 3 重审修订（Minor 顺手修）；r2.4 2026-11-29 · 阶段 3 第二轮重审修订＋plan 期测试指令更正；r2.3 2026-11-29 · 阶段 3 重审修订；r2.2 2026-11-29 · 阶段 2／3 修订；r2.1 2026-11-29 · 价值门 GO 约束回写；r2 2026-11-29 · REWRITE；r1 2026-11-24）｜ **优先级**：🔴 P0

**r2.7 修订（2026-11-29 · 阶段 5 修复轮 1 的 scoped 重审抓出 r2.6 的前提误归属，协调者逐条亲验属实）**：
- **r2.6 的「00266 重放实测」是混合时代世界，不是 00266 重放**：00266 派发时刻的 15 条读**不含** live `truth/pending_hooks.md`（只含 staging 孪生）——live 面未归档、无从忠实物化；物化后 live 落为今日磁盘（ch49 标签行 5 条、CP-001×2，均为 00266 时点之后才存在），「17 行／16 行」是 00266 时代 staging × 今日 live 的混合数值。
- **忠实改前基线在归档里**：00265／00266 的 prompt 内嵌上一轮尝试的运行时判据＝hooks `content_dropped:1行`（本章 ch47 标签行 verbatim）＋零 `hook_row_dropped`——即 T3 前钩子项＝1、T3 后＝0，与动机节「离线确定性复现」（`00266 → content_dropped:1行`）与「修法可行性」（`00266 1→0`）两条 bullet 原本一致；r2.6 曾与之正面冲突，本版消除。
- **判据删 00266 腿**：忠实重放不可构造（live 面未归档），混合世界数值不得充当判据。豁免谓词的行为面由 00301 忠实腿（读集含 live 面、改前 1 个钩子项＝`content_dropped:3行`→改后全清过门，首审实测）＋结构型正负例＋首派金样覆盖。动机节上述两条 bullet 原样保留。

**r2.6 修订（2026-11-29 · 阶段 5 plan 首审 I-4 的协调者核查：00266 判据腿经真实重放证伪，按实测改判据）**（**已被 r2.7 补正**——下列「重放实测」数值是混合时代世界，判据腿已删；本段只作史条读）：
- 00266（ch47 修订后重派）重放实测：改前 `content_dropped` 17 行——含本章（ch47）标签行 1 条＋别章（ch49）标签行与字段行 16 条——另有 CP-001 注册行丢；T3 豁免只吃本章标签行，改后 16 行、本章行清零，别章行与 CP-001 仍报。这与本 spec 自己的负例「别章标签行被丢仍 FAIL」一致（豁免按设计不豁免别章行）；原判据「00266 重放的钩子项清零」不可达，改为「00266 重放的本章标签行钩子项清零；剩余钩子项如实披露、不作判据」。00301 腿不变（全清、过门——首审已实测）。（**r2.7 补正**：本条的「17 行／16 行」是混合时代世界数值——00266 的 live 面未归档，见 r2.7；判据腿已删，忠实改前基线＝归档运行时判据 1 行。）

**r2.5 修订（2026-11-29 · 阶段 3 修复轮 3 的 scoped 重审：7 项未决全部 ADDRESSED，无 Important 及以上；新规则零反例——50,541 组两趟对照跑真实执法函数；余 1 条 Minor 本轮顺手修，协调者复跑反例脚本复现属实）**：
- **判定第 3 步的理由从句改条件句**（重审 N-1）：「带保留趟需要平尾时 `T1 > T0` 必然成立」有反例——现状趟被地板检查拦下别面时裸差可为 −411／0／−33，带保留趟弃等尺寸另一面时相等（三例规则都正确回退，行为零影响）。r2.3 史条的同一句留作史实，以本判定段为准。
- 事件挂载读法显式化（「未采用且两趟不同时发」）；`extra_tail_chars` 载荷定义为 `max(0, T1 − T0)`。
- 首段对举补句（`:170` 同样不可判别）；回放任务段写明 377 字符边界（组装器空行不计入）。

**r2.4 修订（2026-11-29 · 阶段 3 修复轮 2 的 scoped 重审：10 条未决项全部 ADDRESSED，另报 2 条 Minor；协调者写 plan 时查出 T1 两条测试指令与条件保留不符）**：
- **平尾规则改为精确表述＋显式条款**（重审 R-2）：r2.3 的「保留结果的 prompt 必然更长、需要平尾时 `T1 > T0` 必然成立」在 N3 地板窗口不成立——审计顶到单文件帽、raw 落在 43 字符窗内且别无可弃面时，现状趟因地板检查不弃审计，两趟逐字节相同、一起进平尾。窗内今日不可达且无行为回归，但「靠不等式自动回退」不精确、`pinned_faces` 会失真。改为：**两趟都不需要平尾截断且 `D1 ⊆ D0`，才采用保留结果**；两趟逐字节相同的退化情形采用现状结果、不计入 `pinned_faces`、不发回退事件。
- **T1 测试指令更正**：`:56-85` 与 `:134-180` 两个既有用例的夹具在条件保留下都走回退路径（保留会多弃一面）——给它们加「审计正文在场」在修复后也红。改为补回退事件断言（先红后绿），保留生效路径由新增用例承担；「别章审计仍可弃」在公开缝下不可测（契约只声明本章一个审计读），由构造保证。
- 首派金样如实注明：HEAD 上是零 finding，该测试是回归护栏（豁免谓词单调，只可能新增 finding 或崩溃）。回放夹具清单补 `prompt` 实参与调用参数；平尾回退红测补载荷断言与「现状结果」的参照来源。
- 退化情形表述改精确（判定按「两趟逐字节相同」，不依赖「别无可弃面」）；T1-6／L4 的判别性来源同步为保留生效路径的内容级断言＋00301 回放。
- H1 标题升版（R-1）；r2.2 史条措辞对齐。

**r2.3 修订（2026-11-29 · 阶段 3 修复轮 1 的 scoped 重审：33 条 finding 全部 ADDRESSED，修订 diff 另报 3 条新破坏，协调者与审查员各自独立查出首条）**：
- **删 T1 平尾守卫**：帕累托判据下它是不可达代码——只要现状趟真的弃了审计，带保留趟需要平尾时 `T1 > T0` 就成立、判据回退（上一轮重审以 1,064 行合成超预算 prompt 实证守卫触发 0 次）。改为显式规则，红测改写为回退断言。
- 余量上界更正为 1.3–9.9K（首审表格一处笔误被沿用）；T1 回放夹具收敛为 00301 一条真实路径（一个完整读面世界约 750KB，三世界过重）；T3 首派不变性金样的夹具来源写明（只钉钩子文件面的门输出）。
- 措辞瑕疵六处同步（既有调用零改动／三条断言／回放期望值的来源／净增字符数等）。

**r2.2 修订（2026-11-29 · 阶段 2 事实核实［134 条引用：✓117／机械漂移 5／歧义漂移 6／失效 0］＋阶段 3 设计审查［FULL audit：1 Critical／6 Important／13 Minor，协调者逐条亲验］）**：
- **T1 改为「不扩大弃面则保留」**（设计审查 C-1）：无条件保留会让 `name_registry`（背后有活门与合并键风险）在几章后被整面挤出预算，而被保留的审计没有任何门读。新判定＝先按现状降级序算弃面集 D0 与尾截量，再带保留算一次得 D1；仅当 D1 ⊆ D0 且尾截量不增时才保留，否则回退现状并告警。九次归档派发上 D1 ⊆ D0，验收一条不失。
- **T3 实现面补全**（I-1）：`_check_hooks_structure` 须新增 `project_dir` 形参、生产调用点 `:1223` 须改传——否则 bundle 孪生章豁免是零接线。正负例一律经公开入口 `g4_state_settling`。
- **T2 整链测试编排改两段式子进程**（I-2）：在 `cmd_next` 之前用旧 state 注册退出钩子，退出时会把旧 state 写回磁盘、冲掉刚升的检查点（已实验坐实）。AST 守卫条款写死「字面量」定义并改为 fail-closed（I-5）；`PER_CHAPTER` 不纳入的理由改写（阶段 2 A4）。
- **测试纪律通用化**（I-3）：三个任务的测试都不直接导入 `shenbi.pipeline` 私有名，也不借模块属性访问规避 `lint_private_imports`；T1 全部测试走公开缝 `build_skill_prompt`。
- **金样改前采集**（I-4）：首派金样在未改动的 HEAD 上采集后入库；回放期望值分「改前采集的基线」与「设计给定的保留结果」两类（r2.3 细化）；以哈希钉死的回放测试为判据，一次性报告只作披露。
- 补 T1 的 token 成本与输出触顶风险（I-6）、STATE_SETTLE 告警的测试（M-9）、暂存孪生前缀的组装级测试（M-6）、推导注释更正的任务承载（M-7）、新 lint 的接线守卫与 helper 性质测试（M-10）；T3 教面本批不动（M-1）。
- 行号与计数同步：钉死测试 `:68-75`（断言 `:74-75`）；`set_checkpoint` 定义 `machine.py:69-87`；台账裁决 #19 `:428-434`；去前缀内联 12–16 行（按口径）；余量数字改为区间。

**修订史**：r2（价值门 REWRITE）更正归因——G4.ss 不读取伏笔审计、ch49 被丢的 3 行在 prompt 里本就可见、T2 致损臂在 vol1 现行配置下不可达；停机真因是重派提示词与 G4.ss 钩子面基底行铁律互相矛盾，新增 T3；T1 重定性为契约忠实性修复。r2.1（价值门 GO 约束回写）把同族机制升级为 7 章复发、裁定标签语法三项、把「多条目同批」实证后拆出为 #125。

**动机证据**（HEAD `7292b2d1`，代码面与 `d684d7a2` 相同；实弹数据＝vol1 截至 2026-11-09 最后一次真实派发；离线重放全部零派发、只读取派发归档的原始读快照；核心证据经三名独立审查员与协调者各复现一次）：

- **T3 面（ch49 停机真因）**
  - 现行停机面：`pipeline-state.json` `pending_checkpoint.type=escalation chapter=49`「重派队列未能排空……shenbi-state-settling@ch49(attempts=1)」，条目 feedback＝`G4.ss.hooks_structure:…pending_hooks.md:content_dropped:3行`；被丢的是三条修订前的 `- 证据（第 49 章）: chapters/chapter-49.md 第3场（L166–L237…）` 行。
  - 两条各自被钉死的契约互相矛盾：①重派提示词 `src/shenbi/pipeline/cli.py:85-90`（`DERIVED_TRUTH_MAP["per-chapter"]` 的 settle 条目，`:291-305` 拼入）——「every evidence/证据 line reference (chapter-N.md Lnn) must be re-located against the POST-revision chapter text; never reuse pre-revision line numbers」，由 `tests/unit/pipeline/test_audit_routed_settle_redispatch.py:68-75` 钉死（断言在 `:74-75`，只钉 `line reference`／`POST-revision` 两子串）；②G4.ss 钩子面只豁免精确字段名的易变行（`HOOKS_VOLATILE_FIELDS`，`src/shenbi/pipeline/truth_io.py:710`；`_HOOKS_VOLATILE_RE`，`src/shenbi/gates/g4/state_settling.py:69-71`，唯一消费点 `_hooks_content_stream` `:80-88` → `_check_hooks_structure` `:598-640`）。
  - 模型照 ① 改写：归档派发 seq 00301（`observability/dispatches/00301-shenbi-state-settling-ch049-a1.json`）的任务头即上述指令，响应含 4 条改写后的 `- 证据（第 49 章）:`（自述「行号按修订后正文重校，故只标场次与引文」）；live `truth/pending_hooks.md` 有 5 条带 `L166–L237` 行号的修订前同类行 → ② 判 content_dropped。
  - **离线确定性复现**（HEAD：归档原始读快照复位＋真实写路径＋真实 `_re_dispatch_g4_must_fix`）：00301 → `1 must-fix`，与停机面 feedback 段落逐字节相同（1901 字符）；ch47 的 seq 00266 → `content_dropped:1行`（00264 的钩子项同形，另有 2 条 facts_ops 无关项）。00265 在 HEAD 上过门——它把 live 行逐字放了回去，修订前行号至今留在 live。
  - **历史面**：`pipeline-manifest.json` 中钩子面丢行记录 12 条——本章证据行 9 条，覆盖 ch23／25／31／37／39／47／49 共 7 章；另 3 条是 ch41 重做时改写了第 39 章的行。ch47 与 ch41 均以人工手术收场（台账 `vol1-ledger.md:428-434` 裁决 #19、`:362`）。
  - **修法可行性**（协调者探针与两名独立审查员复核，进程内 G4.ss）：把易变豁免扩为「易变字段＋可选 `（第 N 章）` 标签、N＝本次结算章」后，00301 的 must_fix 1→0、00266 1→0、00264 钩子项清除，队列排空并升起 `state-settle` 检查点；别章的 `证据（第 48 章）` 与非易变字段 `自陈（第 49 章）` 仍受保护；首派 00218／00233／00255／00291 的 G4 输出修前修后逐字节相同。
  - 先例：matrix 面已有本章 own-block 豁免（`state_settling.py:312-345` `_current_settle_chapter`／`_strip_increment_section`；bundle 孪生章 `_bundle_exempt_chapters` `:346-357`，调用处显式穿 `project_dir`（`:1138-1140`）；probe31 ch2，spec #99 束7 裁决 #19 定性「模型按 upsert 语义合法、门错」）；钩子面漏了同构修复。
  - 标签形态：`证据（第 N 章）` 字面零教面（钩子增量形态注入 `_hooks_increment_shape_injection` 教的是 `- 证据: …`）；同形「带（第N章…）标签另起新行」的语法自 #99 ① 起在 matrix 面有教（`skills/shenbi-state-settling/SKILL.md:103`、`state_settling.py:222-228`）。live 现有带标签易变 bullet **60 行、21 种形态、18 个章号**：有空格形 50、无空格形 6（`证据（第41章）`×4、`证据（第45章）`×2）、带后缀形 4（如 `证据（第 29 章·第五例）`）；半角括号与中文数字零出现。
- **T1 面（结算预算降级序丢弃声明读面 · 契约忠实性）**
  - `src/shenbi/pipeline/dispatch_helper.py:319`（`SKILL_TOTAL_CHAR_BUDGET = {"shenbi-state-settling": 72_000}`）＋`:1392-1393`（`_BUDGET_DROP_TIERS` 首层 `("audits/",)  # 先弃：审计参考面`，spec #95 T3③ 降级序；执法函数 `:1405-1483`，唯一调用点 `:1382`）vs `skills/shenbi-state-settling/SKILL.md:24`（契约读声明 `audits/chapter-N-foreshadowing.md`）与 `:151`（「唯一确证来源……对不上 = 结算与审计互相矛盾，G4 会拒」——**该拒收威胁无门实现**：`git grep -n -i foreshadowing -- src/shenbi/gates/` 的命中全是 lifecycle 技能自身的门与注释，没有门打开该审计文件校验 settle 输出）。
  - 实证：ch41 三次（seq 189/191/193）95,835–97,000 token、零弃面；ch43 起 9/9 归档派发（attempt=1：本章首次结算 218/233/255/291、步内重试 293、修订后重派 264/265/266/301）弃面均含本章伏笔审计与 `prop_registry`，prompt 降至 49,266–53,350 token。读面快照（seq 00301）：`name_registry` 13,145＋`prop_registry` 15,987 字符＝29,132（72K 的 40.5%）；ch25→ch49 每章增长约 290–340 字符（两种口径）——超预算是结构性的。
  - 两种同名产物与两种路径前缀：首派读 `staging/audits/chapter-N-foreshadowing.md`（步 8 `shenbi-foreshadowing-lifecycle` 走暂存的 lifecycle 报告；暂存孪生读取 `dispatch_helper.py:870-883`）；重派时暂存已清，读 live `audits/…`（步 13 `shenbi-review-group-plan` 直写覆盖的评审报告）。
  - 部分缓解（不构成修复）：`hooks_audit_scoped`（`src/shenbi/pipeline/read_extractors.py:86-96` `_grounding_hook_ids` 读计划∪本章审计）按点名保留钩分节——审计点名的钩分节（含既往证据行）经 `pending_hooks` 可见，审计正文不可见。
  - 把「审计先弃」钉成预期的测试：`tests/unit/pipeline/test_settle_total_budget.py:170`（`test_same_tier_multi_face_drop_content_intact`）；同文件 `:56-85`（`test_priority_face_drop_before_tail_cut`）的断言对修法不可判别（修前修后皆绿）。两条夹具在条件保留改法下都走回退路径（`:170` 断言的「先弃审计」正是回退后的弃面序）、修前修后皆绿——`:170` 同样不可判别，判别性由 T1 测试指令的重写承担。
  - **保留的代价**（归档读快照逐字节重建，过 HEAD 执法函数）：九次派发保留后都只再弃 `prop_registry`，余量 1.3–9.9K 字符——最薄处是首次结算的步内重试读面（00293：63.6K→70.6K，余量约 1.3K）。现行停滞条目（feedback 含 G4 注记）约 65.7K→67.8K，余量约 4.1–4.2K；首派 00291 约 60.6K→65.1K，余量约 6.9K。余量耗尽后，降级序第二层按 prompt 顺序先弃 `prop_registry` 再弃 `name_registry`（13K 整面出局）。
  - **`name_registry` 出局的后果不是推测**：合并键是首格（`SKILL.md:66`），同键旧行在合并时被整行丢弃（`truth_io.py:1822-1857`）——盲写的增量若撞键，live 的同键行会塌缩成一行；`G4.ss.identity_row_match` 依赖它（manifest 在 ch23／25／27／29 实报过），`G4.xc` 与 `shenbi-chapter-planning` 都读它。
- **T2 面（重派升检查点漏打暂存标记）**
  - `cli.py:384-396`（重派 `shenbi-state-settling` 成功后 `set_checkpoint(STATE_SETTLE)`）与 `:397-409`（重派 `shenbi-chapter-planning` 后 `CHAPTER_MEMO`）均未调用 `_mark_staged_for_checkpoint`（`src/shenbi/pipeline/chapter_loop.py:1947`；全仓调用点仅 `:2706/:2742/:4654`）；退出清理 `src/shenbi/pipeline/crash_recovery.py:202-209` → `clear_staging(preserve_checkpointed=True)`（`checkpoint.py:264-322`）；退出钩子注册唯一点 `chapter_loop.py:4107-4109`（`step_idx == 0`）；队列排空唯一点 `cli.py:509-514`（编排循环顶）。
  - **main HEAD 真实函数复现**（`_execute_pending_re_dispatches` → `_emergency_cleanup` → `cmd_review(approve)`，仅打桩 LLM 调用与 G4；条目两类型 × 钩子两态 × 自然/补标记共 8 格）：钩子已启动＋自然行为 → settle 的 13 个暂存文件退出后归零、memo 2→0，批准返回 ok → **重做产物丢失**；补标记 → 全存活并提交；钩子未启动四格皆提交。
  - 告警面：STATE_SETTLE 批准零告警（`cli.py:766-774` 的 WARN 仅 PER_CHAPTER 分支）；CHAPTER_MEMO 批准**非静默**——`checkpoint.py:117` `ERROR staging_file_missing`＋`cli.py:797` `WARN staging_commit_target_missing`（但单章 redo 的 bundle 孪生计划在健康路径同样触发这对日志，不可作损失信号）。
  - **可达性**：vol1 现行配置（`chapter_memo_review_required`／`state_settle_review_required`／`per_chapter_review_enabled` 全 true）下**不可达**——评审入队的条目总在新进程首轮循环顶排空（此前无 step 运行）；进程内入队（`chapter_loop.py:4853-4864`，audit-routed 修订成功）后 `_complete_chapter` 先升 PER_CHAPTER 并返回（`:2517-2526`）。日志期 9 次排空、0 次带钩子。`pipeline init --auto`（`cli.py:1812-1816`，三评审全关）下确定可达＝**活缺陷**。
  - **多条目同批（已实证，现行配置可达）**：两条目同批时在一轮内全部执行，待决检查点只有一槽（`src/shenbi/pipeline/machine.py:69-87`），后者覆写前者；即使补了标记，前一条的产物活过退出清理，也在后者批准时被 `cli.py:799-802` 的无条件 `clear_staging` 清掉——settle→memo 同批，批准只提交 memo 的产物，settle 的全部重做真相静默丢失，队列已空、无人再为它升检查点。可达路径：PER_CHAPTER 被拒入队的 settle 重派（`_queue_re_dispatches`，`cli.py:158-182`）与旧章 CHAPTER_MEMO 被拒入队的 memo 重派（`_defer_redo_to_re_dispatch_queue`，`cli.py:127-155`，#53）同处一个进程的首轮循环顶。**这是另一条根因，拆出为 #125**；本件只加可见性补丁。
  - 未确认项：`pipeline-resume.log` 时间戳止于 2026-11-01T17:21Z，不覆盖 11-08/09 的 ch47、ch49 四次重做（264/265/266/301）；磁盘证据显示这四次均未到检查点（G4 败），不存在 T2 暴露面。「`snapshots/` 无 emergency 快照」不具证据力（13 次清理全部发生在章稿落盘之前：6 次在 planning 步、7 次在 context-prepare 步）。
  - 在飞残留：vol1 游标 ch51 step 0、`_has_pending_staging_step(state)` 为真（实测），resume 残留清理跳过；`staging/truth/` 的 11 个未标记目标是 seq 00301 的 G4 败产物，会留到下次排空并成为 ch49 重试的合并基底与读孪生。

**触及的不变量维度**：承诺与债务（钩）——T3 直接（钩子分节本章证据行的 upsert 语义）；T1 弱关联（证据面在场与否，不改判定判据）；T2 为暂存生命周期基建，无叙事维度触面。

---

## 0. 根因

三处都是「两条各自正确的规则在衔接处互相打脸」：

- **T3**：提示词契约（修订后行号会漂，证据行必须按修订后正文重定位）↔ 门契约（非易变行逐字保真）。模型实际写出的证据行带章号标签，不在易变豁免内；合规的重做结算必然改写本章证据行，门必然拒收。逐字复原旧行虽可过门，却把修订前已失真的行号留在 live（00265）。matrix 面在 probe31／#99 已按「本章 own-block＝合并拥有的 upsert 单元」修过，钩子面漏了同构修复。
- **T1**：spec #95 T3③ 为 settle prompt 无界膨胀建了 72K 预算与分级降级序；「先弃审计参考面」对一般技能合理，但对 settle 而言该路径是契约声明读面。降级序没有「本技能声明读面优先」的概念。（G4 并不读它，所以这是忠实性缺陷，不是门禁缺陷。）预算是零和的：让审计进来的字符必然从别的面扣除，所以修法必须是「有余量才保留」而不是「无条件保留」。
- **T2**：C30 R1（F318）的「升检查点 → 打标记 → 退出清理只留带标记产物」把打标做成每个升检查点站点的手工义务；五个同构站点里 chapter_loop 三处做了，cli 重派队列两处被漏掉（漏标率 2/5）——手工义务需要结构守卫。

**用户裁定**：
- **T3 门语义与标签语法（缺省取向，未裁前按缺省走价值门）**：钩子分节内「易变字段＋`（第 N 章…）` 标签、N∈本次结算的章号集」的行，视同无标签易变字段（本章增量的 upsert 单元，对齐 #99 matrix own-block 先例）；章号集＝sidecar 章 ∪ bundle 成员章；标签容数字两侧空格、容 `章` 后带后缀文字、括号限全角；别章标签行、非易变字段带标签行仍是基底行。
- **T1 的「不扩大弃面则保留」是设计审查裁定的技术取向**，不是用户裁定项。
- 其余无——纯缺陷修复，行为变化仅限三条缺陷路径；零付费派发（验收全离线，回放用既有派发归档）。

**备选案已评估**：
- **T3-a**「改重派提示词，要求保留旧证据行、另起新 bullet」——否决：保留的是修订前已失真的行号，文件随每次修订单调膨胀；且单改提示词治不了「门把合法 upsert 判拒」。（钉死测试只钉两个子串，并不排斥此案。）
- **T3-b**「教面强制 `- 证据:` 精确形」——不足：live 已有 60 行带标签证据行（18 个章号），门修复不可省。教面本批不动（见 T3）。
- **T1-a**「无条件恒保＋披露」（r2.1 原案）——否决：预算零和，几章后会把 `name_registry` 整面挤出去（见动机证据）。
- **T1-b**「审计块抽取器」——降体量且所有区间受益，但要过封闭 extractor 注册表与契约变更，属 #111 的读面收编，本批不做。
- **T1-c**「给保留设上限」——只看块长不看总预算，弱于「不扩大弃面」判定。
- **T1-d**「与 #111 T4 绑定或整个移出本批」——最干净，但 T1 会被排到多件之后，且验收 4 的「prompt 含本章伏笔审计块」作废；条件保留在九次归档上与无条件保留等价，故本批先落条件保留，并向 #111 T4 登记三件事（见风险）。
- **T1-e**「降级序整体反转」「SKILL 删掉『唯一确证来源』声明」——否决：对非 settle 技能无证据；声明本身是 probe20 MH12 的正确教训。
- **T2-a**「由 `state.pending_checkpoint` 经 `_checkpoint_staging_targets` 派生保留集」（整类消灭打标义务）——方向更彻底，但要改退出清理与 resume 清理的谓词，而 C30 R1 有事故史（F318），爆炸半径大于本批；登记为后续候选。
- **T2-b**「只补两处调用，helper／lint 留候选」（r1 原案）——否决：博弈路径「将来新增站点再漏标」仍通。
- **T2-c**「多条目同批的结构性修复（升检查点后余下条目顺延）」——本件不做：它改的是队列语义而非打标义务，见 #125。
- 「重派路径不升检查点、并入 PER_CHAPTER」——否决：改变 probe2 matrix-D／#53 的既定评审语义。

## 1. 任务分解

三个任务文件面互不依赖；执行顺序 T3 → T1 → T2（T3 是解堵项，先落）。

### T3 · G4.ss 钩子面本章证据行豁免（ch49 停机真因）
- 豁免谓词：`_hooks_content_stream` 对「易变字段名＋全角括号标签」的 colon bullet，标签内捕获章号 N；N∈本次结算章号集则视同易变。章号集＝`_current_settle_chapter(pf)`（同目录 `state-settling-decisions.json` 的 `chapter`）经 `_bundle_exempt_chapters(project_dir, chapter)` 展开（sidecar 缺失或不可解析 → 不豁免，沿用保守语义）。`HOOKS_VOLATILE_FIELDS` 仍是字段名的单一来源、不改值。
- 实现面：
  - 标签匹配用模块级两段式正则（字段名 alternation 由 `HOOKS_VOLATILE_FIELDS` 渲染＋括号内 `第\s*(\d+)\s*章` 捕获章号＋`[^）]*` 容忍后缀），命中后做 `int(N) in exempt_chapters` 的等值判定；不做每次调用插值编译。标签字面量放模块级 `#:` 注释，不进 docstring（RUF002）。
  - 章号集经 `_check_hooks_structure(pf, project_dir=None)` → `_dropped_content_lines` → `_dropped_hook_section_lines` → `_hooks_content_stream` 穿透：下游三个函数加带默认值的关键字参数（既有调用零改动）；**`_check_hooks_structure` 新增 `project_dir` 形参，生产调用点 `state_settling.py:1223` 改传 `project_dir=project_dir`**（传法同 `:1138-1140` 的 matrix 面）——不穿这一层，bundle 豁免在生产路径上拿不到 `project_dir`，等于零接线。
  - 门反馈文本 `_format_drops` 与重派提示词本批都不改：T3 落地后被报出的行才真正是基底行，「原样保留」此时是正确指令。
  - 教面本批不动（契约 frontmatter、钩子增量形态注入、SKILL 正文均不改——避免 `skill_contract_sha256` 漂移与钉死短语的连带面）。
- 测试（全部经公开入口 `g4_state_settling(fps, rd, project_dir=…)`；红绿）：
  - 夹具照 `tests/fixtures/spec99/` 的做法（内容哈希命名＋`SHA256SUMS`；staged 不入库，由测试经真实写路径现场合并）：00301 的 dispatch 记录＋响应 blob＋`truth/pending_hooks.md` 的原始读快照（约 70K）。
  - 正例：00301（现判 content_dropped:3 → 修后过门）；无空格标签一则；bundle 孪生章标签一则（手写 `outline/volume_map.md`，经公开入口传 `project_dir`）；带后缀标签一则。
  - 负例三则：别章标签行被丢仍 FAIL；非易变字段带标签被改写仍 FAIL；无 sidecar 时不豁免。
  - 首派不变性（只钉钩子文件面的门输出——T3 只改这一面的比对流）：ch47 与 ch49 各一。staged＝该章 settle 首派读到的 `staging/truth/pending_hooks.md` 原始读快照（00255／00291），live＝同章 lifecycle 派发读到的 `truth/pending_hooks.md` 快照（00254／00290），sidecar 取自该次响应；期望值＝**在未改动的 HEAD 上采集**的 `g4_state_settling` 输出金样（去掉 `timestamp`、临时路径替换为占位符后入库；改前采集，防止自己给自己判卷）。两个金样在 HEAD 上都是零 finding；豁免谓词对 live 与 staged 两条流同删同标签行、只减不增，所以这条测试是回归护栏——抓「新增 finding 或崩溃」，首派不变性实质由单调性保证。
  - 结构型输入在物化后的 live／staged 上改一行构造（G0.9 允许）；既有钩子面测试零改动通过；回归红绿回撤验证。
- 判据：`git grep` 可见豁免谓词与 `:1223` 的 `project_dir` 传参；00301 重放的钩子项清零（由 FAIL 转过门——读集含 live 面，忠实重放）；正负例齐；首派金样逐字节一致；`just check` 全绿。（00266 的判据腿已删——r2.7：live 面未归档，忠实重放不可构造；豁免对第二真实章的生效由动机节「修法可行性」bullet 的归档运行时判据（`00266 1→0`）佐证。）

### T1 · 结算预算：本章声明审计「不扩大弃面则保留」
- 保留集：块路径去 `staging/` 前缀后，与 settle 契约 `audits/` 下读声明经 `resolve_or_skip_ctx`（`src/shenbi/contracts/paths.py:161`，`dispatch_helper.py:865` 已用）解析出的本章路径等值的块。路径单源＝契约读声明，不新建路径规则、不写通配。settle 契约只声明本章一个审计读，「bundle 成员章一并」无对象，不做。
- 判定（帕累托条件，取代 r2.1 的无条件恒保）：
  1. 先按现状降级序算一次，得弃面集 D0 与尾截量 T0（纯计算，不落日志）；
  2. 再带保留集算一次，得 D1 与尾截量 T1；
  3. 若 D1 ⊆ D0（按去前缀路径比较）且两趟都无平尾截断（T0 = T1 = 0），采用保留结果；否则采用现状结果——未采用且两趟不同时发 `settle_budget_pin_abandoned`（WARN；载荷 `pin_targets`／`extra_faces`／`extra_tail_chars`＝`max(0, T1 − T0)`——跨面地板形态下裸差可为负），逐字节相同的退化情形不发。
  - 无论采用哪个结果，`settle_budget_degraded` 只对最终结果发一次（现有字段不变，增 `pinned_faces`）。
  - 短路：保留集为空，或在超预算 prompt 里命中零块（发 `settle_budget_pin_no_match` WARN——契约读声明将来改成 glob 或聚合形态时，`resolve_or_skip_ctx` 返回字面 pattern，保留会静默失效）→ 单趟现状执法。
- 平尾规则（取代 r2.2 的平尾守卫）：**两趟都不需要平尾截断、且 `D1 ⊆ D0`，才采用保留结果**；其余情形一律采用现状结果。理由：两趟弃同一些别的面时，带保留趟的截断前长度恰好多出审计块净长，需要平尾即 `T1 = T0 + 审计块净长 > T0`；但带保留趟可能多弃面（含被地板检查拦下的面）或弃等尺寸的另一面，这一不等式一般不成立，也不是判据。退化情形是现状趟因 N3 地板检查（`dispatch_helper.py:1431-1432`）没有弃审计——审计顶到单文件帽、raw 落在「地板＋审计块净长」附近的窄窗内（默认预算下 43 字符）：窗内别无可弃面时两趟一起进平尾；另有可弃面时两趟同样弃它、不进平尾，但它同样被地板检查拦下或小于超额时两趟一起进平尾——两种形态下两趟都逐字节相同，一律采用现状结果、不计入 `pinned_faces`、不发回退事件。「两趟都无平尾」是显式条款，不靠不等式自动回退；被采纳的保留结果永不进入平尾截断，故不设守卫。上界断言 `:1469` 与下界断言 `:1473` 对最终结果原样成立。
- 实现约束：纯核心函数（输入 prompt、保留集、预算 → 结果与指标）＋单次日志包装；三条断言（`:1469`、`:1473`、`:1476`）只对最终结果各做一次；回退判定不得用异常控制流。
- 测试（**全部经公开缝 `build_skill_prompt`**，不直测执法函数——`_enforce_skill_total_budget` 等私有名不在 `tests/private_imports_baseline.txt` 内）：
  - 两个既有用例（`:56-85`、`:134-180`）的夹具在条件保留下都走回退路径（保留会多弃一面）：各补回退事件断言（`settle_budget_pin_abandoned` 的 `extra_faces`、`settle_budget_degraded` 的 `pinned_faces == []`），先红后绿——钉住「回退时弃面与现状一致」。
  - 保留生效路径由新增用例承担：内容级断言审计正文在场、`pinned_faces` 点名审计块；两种前缀等价，含一条 `uses_staging=True` 的组装级测试（暂存孪生前缀 `staging/audits/…`——现有预算测试全走 live 前缀）。
  - 保留集只含契约解析出的路径（结构上命不中别章审计——契约只声明本章一个审计读）；条件回退两种形态（现状趟只弃审计即可达标 → 保留多弃 `prop_registry`；现状趟弃审计＋`prop_registry` 才达标 → 保留多弃 `name_registry`）；零命中 WARN。
  - 平尾回退红测：两章逼近 32K 单文件帽，使弃尽各层后仍超预算 → 发 `settle_budget_pin_abandoned`（`extra_faces == []`、`extra_tail_chars > 0`——回退由尾截而非多弃面触发）、最终 prompt 与现状结果逐字节一致（参照＝改前在 HEAD 上对同一结构型夹具采集的、时钟行归一后的哈希）、审计块不在场、`len(user_prompt) <= 预算 + 400`。
  - 非 settle 技能零影响（预算仅 settle 有——钉 `SKILL_TOTAL_CHAR_BUDGET` 只含 settle）。
- 哈希钉死的回放测试（先例 `tests/unit/pipeline/test_settle_budget_replay.py`＋`tests/fixtures/spec95/00189-reads/`；体量考虑只取一条真实路径——一个完整读面世界约 750KB）：修订后重派 00301 的十五个原始读快照入库，测试在 tmp 项目里物化该世界、经公开缝 `build_skill_prompt` 重组装——调用形态与线上派发一致：`prompt` 实参取归档 prompt 的任务段（`[Chapter 49] …` 至 `## Output Format` 之前，含评审反馈行；不含其前组装器插入的空行——任务段实为 377 字符），`chapter=49`、`uses_staging=True`、`json_mode=True`。入库的期望值有两类：**改前采集的基线**（现状执法的最终 prompt＝归档最终 prompt，逐字节往返是重组装保真的证据）与**设计给定的保留结果**（审计块在场、只再弃 `prop_registry`、`pinned_faces` 点名审计块）。首次结算路径（暂存孪生前缀）与最薄余量由结构型测试覆盖；九次派发的保留结果入一次性报告。facts 面不在归档读集，回放只比 prompt；时钟行比较前归一化。
- 一次性回放报告（九次派发：保留是否生效、final 字符数、余量、仍弃面清单）落 `reports/`，只作披露，不作判据。
- 推导注释更正：`dispatch_helper.py:315-316` 的「0.80 tokens/char」改为 user-only 口径实测约 0.83，并注明整 prompt 口径不同。（**终审补正**：归档数据亲验——0.80 与 0.83 是**同一口径**（`prompt_tokens` 含 system ÷ user prompt 字符数），分别为预算落地前（ch41，seq 189/191/193：0.793–0.799）与落地后（ch43 起，九次归档：0.826–0.840）的实测；本条所称「整 prompt 口径」的 119,928 chars 实为 user prompt 字符数。分母含 system 字符的真整 prompt 口径约 0.61–0.68，不是本常量的换算依据。实现注释按此写。）
- 判据：`git grep -n "BUDGET_DROP_TIERS" src/` 可见保留判定；红测转绿；00301 回放测试钉死；现行停滞条目上保留生效（D1 ⊆ D0）；`just check` 全绿。

### T2 · 升暂存承载检查点＋打标记收口
- 单一 helper `_raise_staging_checkpoint`（置于 `chapter_loop.py` 的 `_mark_staged_for_checkpoint` 旁；私有名，`cli.py` 侧函数内 import 加 `# pyright: ignore[reportPrivateUsage]`，沿用 `cli.py` 既有的同款先例）：`checkpoint_type` 缺省取 `step.checkpoint`，settle 显式传 `STATE_SETTLE`（settle 步的 `step.checkpoint` 为 `None`）；升检查点后立即 `_mark_staged_for_checkpoint`。五站点迁移：`chapter_loop.py:2699-2707`、`:2735-2743`（缺省取 `step.checkpoint`）、`:4639-4654`（两支 context 合并为一次调用）、`cli.py:388`、`:401`（step 按技能名自 `CHAPTER_STEPS` 解析）。
- AST 守卫（新 lint，照 `tools/lint_gate_status_comparisons.py` 的 `scan_file`／`scan`／`main` 骨架）：
  - 对 `set_checkpoint(` 的第 2 位置参数或 `checkpoint_type=` 实参判定：`CheckpointType.<成员>` 属性表达式算「字面量」；非暂存允许集 {NONE, GENESIS_COMPLETE, ESCALATION, PER_CHAPTER, VOLUME_BOUNDARY, BOOK_CLOSURE} 显式判绿；其余形态——`CheckpointType.STATE_SETTLE`／`CHAPTER_MEMO`、未知成员、`step.checkpoint`、变量、调用——一律判红（fail-closed），调用点必须在 helper 函数体内。
  - lint 自检：允许集 ∪ {STATE_SETTLE, CHAPTER_MEMO} 必须恰等于 `set(CheckpointType)`（新增枚举成员不会被默认放行）。
  - 覆盖 `x.set_checkpoint(` 属性调用形态；`set_checkpoint` 的别名导入判红。
  - 豁免＝限定名 `shenbi.pipeline.chapter_loop._raise_staging_checkpoint` 的函数体内（结构证明，不按函数名配置）；并断言「被豁免的调用点恰为该函数体内那 1 处」。
  - 接线：加入 justfile 的 `lint` recipe，并加一条接线引用测试（`tools/lint_*.py` 现有 35 个，其中 3 个未在 justfile 出现）。
  - `PER_CHAPTER` 不纳入：它的升起点 `_complete_chapter`（`chapter_loop.py:2517-2526`）所在的进程若带着未提交的暂存真相，必是自 settle 步之后续跑的进程（未注册退出钩子）——今日无致损路径，登记为观察项。
- 告警：
  - STATE_SETTLE 批准且无暂存真相时 WARN（文案点名检查点类型与章号）；CHAPTER_MEMO 不加（已有 ERROR＋WARN）。
  - 孤儿清除 ERROR：`_commit_staging_for_checkpoint` 在末尾 `clear_staging` 之前，若存在「已标记 ∧ 不属于本次提交面 ∧ 文件存在」的暂存产物 → `ERROR` 点名（文件存在这一条不可省——`commit_staging` 对缺失文件先抛错，晚于它的 `_unmark_checkpointed` 不会执行）。多条目同批场景下待决为后者，前者的 WARN 不会点火，由这条 ERROR 覆盖；结构性修复见 #125。
  - 两条告警各有一条测试。
- helper 性质测试：任何经 helper 升起的暂存承载检查点，其产物必被标记（防 helper 将来长出「不标记」开关而守卫仍放行）。
- 整链回归 2×2（条目两类型 × 钩子两态；真实 `cmd_next` → atexit 清理 → `cmd_review`，仅打桩 LLM 与 G4）：钩子未启动两格为对照格（修前即绿）；必红性由钩子已启动两格承担。**两段式子进程编排**：
  1. 父进程在 tmp 项目落盘状态（非空队列、无待决检查点、章稿存在）；
  2. 子进程①（驱动脚本是 `tests/` 下的真实文件，受 lint 扫描，不藏进字符串）：打桩两个公开名（`shenbi.pipeline.dispatch_helper.dispatch_skill`；memo 格另打桩 `run_gate_g4`——先例 `tests/pipeline/test_checkpoint_chapter_mismatch_guard.py`）→ `cmd_next(args)` →（钩子格）`register_emergency_handlers(project_dir, load_state(project_dir))` → 自然退出；
  3. 父进程断言暂存存活／被清与磁盘上的检查点类型；
  4. 走公开 `cmd_review(approve)`，断言 live 含本次增量。
  **不得在 `cmd_next` 之前用旧 state 对象注册退出钩子**：atexit 清理会把注册时的 state 写回磁盘（`crash_recovery.py:156-186`），冲掉 `cmd_next` 刚升的检查点——修复落地后钩子已启动两格会永远红。settle 格可用能过真实 G4 的极简暂存产物，不必打桩 G4。
- 测试纪律（T1–T3 通用）：测试不直接 import `shenbi.pipeline` 私有名，也不借模块属性访问（如 `cli_mod._x`）规避 `lint_private_imports`。
- 判据：五站点可见 helper 调用（`git grep`）；AST 守卫的变异测试（内联片段；真实源码文本替换后恰在该行报红）必红、HEAD 存量 6 处在 helper 落地后归零；lint 与 helper 原子落地（lint 在 HEAD 上为红，是「先门后修」的有意例外）；整链四格全绿且撤掉修复钩子已启动两格必红；两条告警与 helper 性质测试齐；`test_staging_lifecycle.py`／`test_audit_routed_settle_redispatch.py` 零改动通过；`just check` 全绿。

## 2. 验收
1. T1–T3 判据全绿；
2. 对 vol1 只读重放：按 ch49 现存 pending_re_dispatch 条目 dry-run 一次 settle 组装，保留生效（不扩大弃面），`audits/chapter-49-foreshadowing.md` 块完整在场；全程零派发、项目目录零新增文件；
3. **离线解堵判据**：seq 00301（ch49 修订后重做结算的归档响应）在 HEAD 重放，由 `G4.ss.hooks_structure … content_dropped:3行` 转为过门并升起 `state-settle` 检查点；
4. 实弹验收（随用户令，≈1 章以内）：ch49 重做结算首派过 G4.ss（T3），其 prompt 含本章伏笔审计块（T1），批准后 live truth 含本次增量；并记录该次派发的 `prompt_tokens`／`completion_tokens`／`finish_reason`（T1 的成本观测）。T2 不设实弹判据——vol1 现行配置下致损臂不触发，「进程退出后 `staging/truth/` 仍在」修前即成立；T2 的判据是整链回归四格。

## 3. 风险
- **T3 放宽面**：重做结算可替换或删除本章证据行而不报——与 matrix own-block 同一取舍（本章增量是合并拥有的 upsert 单元）；别章行与稳定字段的保护不变。豁免是逐行、跨全部钩分节的：未被本次重做选中的钩分节里，本章证据行同样可被删而不报。门语义变更随 PR 披露。
- **T3 残留**：①伪造 sidecar 章号可使别章行取得豁免——全仓无任何位置校验 sidecar 章号与派发章一致（历史 31/31 一致），与 matrix 面同一信任边界；②重做时改写**别章**标签行（ch41 的三条记录）不在 T3 范围，仍判拒；③半角括号标签不覆盖（数据零出现）；④门侧容错而合并侧不归一：`证据（第49章）` 与 `证据（第 49 章）` 是两个合并名，重做时会插入重复行而非死锁。
- **预算压力去向（T1）**：条件保留保证任何派发都不劣于现状。保留生效时每次 settle 净增约 1.8–7.0K 字符输入（约 1.5–5.8K token）。随 prompt 增长，保留会「生效→回退→生效」：宽裕时生效；紧时回退；极紧时现状本来也要弃 `name_registry`，保留反而免费——非单调但自洽，披露行与 `settle_budget_pin_abandoned` 如实给出。输出侧：`executor_config.toml` 的 settle `max_tokens = 49152`，近期完成量已到 68–83%（00291／00301／00266）；审计在场可能让证据行更长，方向不利——验收 4 记录 token 与 `finish_reason`。
- **平尾与旧优先级路径（T1）**：两趟都无平尾才采用保留结果（见 T1 平尾规则），被采纳的保留块永不进平尾；N3 地板窗口的退化情形与现状逐字节相同。72K 口径下弃尽所有弃层后剩余约 30–37K，今日真实分布离平尾很远。raw 总量 >128K 时 `_budgeted_truncate`＋`_get_priority` 先于层级执法：live 审计判 LOW（0.2），而 `staging/audits/…` 判 HIGH（1.0）——同一路径族的前缀不对称；ch49 raw 约 76–86K，按增速约 ch118 后触发。本件不覆盖，交 #111 T3。
- **向 #111 T4 登记**（本批不做）：审计块抽取器；`name_registry` 在降级序中的位置（它背后有活门与合并键风险，不该与 `recall_registry` 同层）；`_get_priority` 的 `staging/` 前缀归一。
- **同路径三写者（披露，不在本批）**：`audits/chapter-N-foreshadowing.md` 被 `shenbi-foreshadowing-lifecycle`（步 8，暂存）／`shenbi-review-group-plan`（步 13，live）／`shenbi-review-foreshadowing` 共用；重派时读到的是评审报告，而非 SKILL 所称的 step 7 lifecycle 报告——契约归属候选，另立项。
- **T2 标记后的语义**：带标记产物在 reject 路径由 `_reject_staging_scoped` 清理（既有语义）；「标记集＝批准时会提交的集」这一 docstring 不变式在**单条目**下由整链测试守门，多条目下不成立（#125）。`--auto` 模式下重派成功后无条件升 STATE_SETTLE（`cli.py:384-396` 不看评审开关）——既有行为，修复后该模式下暂存不再被清，但多出的检查点本身不在本件范围。
- **AST 守卫的盲区**：①直接给 `state.pending_checkpoint` 赋值的写法不经 `set_checkpoint`（src 内仅 `machine.py` 与 `state.py` 的几处）；②字符串形取函数（`getattr(machine, "set_checkpoint")`）。两者守卫不覆盖，登记。终审补记：别名赋值、`functools.partial`、当回调传入、属性取值——四种「把 `set_checkpoint` 当值引用」的写法原也是盲区，终审后已由同一 lint 判红（`referenced as a value`），守卫 docstring 与此条同步。
- **共享文件面**：`chapter_loop.py`（T2 helper 迁三处；#101／#112／#113／#122／#125 之后执行者 plan 首步 re-anchor）、`cli.py` 重派函数（#125、#94 T2）、`dispatch_helper.py` 预算函数（#113 T0 同函数的 `_UNTRUSTED_BLOCK_RE`；#111 T4）、`gates/g4/state_settling.py`（T3 新触面；#101 动 `:273/:357` 的 bundle 成员集，不同函数面）——本件排在这些之前。
- **在飞项目**：零迁移（不改任何运行工件格式）。vol1 的 11 个未标记残留目标在续跑时的处置见 plan 文末「执行后回写」（ch49 重试以它为合并基底；本件不含清理步骤——不改运行工件）。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- T3-1 别章证据行借豁免被丢 → 封：章号取 sidecar 等值比较，负例红测。
- T3-2 非易变字段带 `（第 N 章）` 标签被改写 → 封：仅易变字段名可带标签，负例红测。
- T3-3 无 sidecar／不可解析 → 不豁免（沿用 `_current_settle_chapter` 的保守语义）。
- T3-4 模型删除本章证据行而不替换 → **通**：放宽面，与 matrix own-block 同取舍，披露。
- T3-5 审计在场与否改变模型是否改写证据行 → 不可离线核验，属实弹验收（随用户令）。
- T3-6 伪造 sidecar 章号使别章行取得豁免 → **通**：与 matrix 面同一信任边界（历史零发生），披露。
- T3-7 bundle 孪生章标签、带后缀标签 → 封：纳入章号集与标签语法，各有正例钉住，且经公开入口传 `project_dir`（防零接线）。
- T3-8 重做时改写别章标签行 → 不在范围（模型越界改写，门正确拒收）。
- T3-9 首派行为被改变 → 封：金样改前采集，逐字节一致。
- T1-1 路径前缀变体（`staging/` 与否）→ 封：去前缀等值。
- T1-2 通配过宽把全章审计报告一并保留 → 封：精确等值契约读路径。
- T1-3 平尾切到保留块 → 封：显式条款「两趟都无平尾才采用」（被采纳的保留结果永不进入平尾截断，故不设守卫）；退化情形采用现状结果。
- T1-4 raw>128K 旧优先级路径截断 live 审计 → **通**：披露，交 #111 T3。
- T1-5 审计改名／换形态 → 封：路径由契约解析派生。
- T1-6 测试仍绿而保留失效 → 封：保留生效路径的内容级断言（审计正文在场＋`pinned_faces` 点名审计块，含 `staging/` 前缀的组装级用例）＋00301 真实回放。
- T1-7 契约改成 glob／聚合形态 → 保留失效但不再静默：零命中 WARN。
- T1-8 保留挤掉 `name_registry` → 封：不扩大弃面才保留，否则回退并告警。
- T1-9 两趟执法发出两条降级日志或重复断言 → 封：纯核心＋单次日志包装。
- T2-1 将来新增升检查点站点再漏标 → 封：单一 helper＋AST 守卫（结构证明豁免，新枚举成员 fail-closed）。
- T2-2 多条目同批后者覆写前者 → **通**：已实证，现行配置可达——拆出 #125；本批加孤儿清除 ERROR 使其不再静默。
- T2-3 配置开关 → 无开关可绕；`--auto` 下由不可达变可达，是该模式的修复收益。
- T2-4 helper 长出「不标记」开关 → 封：helper 性质测试。
- T2-5 新 lint 忘接线 → 封：接线引用测试。
- 退出钩子未启动的进程（自非 step 0 处续跑）本就不受影响——非缺陷路径。

**⑤ 候选机制清单**（buy-before-build）：
- **T3**：`_current_settle_chapter`（`state_settling.py:312-330`）与 `_bundle_exempt_chapters`（`:346-357`，matrix 面已用）＝章号集单源直接复用；`HOOKS_VOLATILE_FIELDS`＝字段名单源不改；夹具与金样做法＝`tests/fixtures/spec99/` 与 `tests/unit/gates/g4/test_spec99_h4_redgreen.py` 先例。新建的只有标签匹配正则与 `project_dir` 穿参。
- **T1**：`resolve_or_skip_ctx`（`contracts/paths.py:161`）＝路径单源；现状降级序＝D0 的现成计算；回放测试＝`test_settle_budget_replay.py` 先例。新建的只有「两趟比较」的纯核心、单次日志包装与两条 WARN 事件。去 `staging/` 前缀无共享 helper（仓内内联 12–16 行，按口径）——本件内联一处 `removeprefix`，不新建 helper。
- **T2**：`_mark_staged_for_checkpoint`（`chapter_loop.py:1947`）＝标记逻辑直接复用；step 解析 `next(s for s in CHAPTER_STEPS if s.skill == skill)`（`cli.py:217` 同款）；`per_chapter_no_staged_truth` WARN＝文案先例；AST lint 骨架＝`tools/lint_gate_status_comparisons.py`；打桩与极简暂存产物＝`tests/pipeline/test_checkpoint_chapter_mismatch_guard.py` 先例。新建的只有 helper 与守卫。
- 回放先例：#119 的 review 预算回放与 #116 的 gate-power 回放（只读重组＋真产物输入）。

**测量语义回执（v8.1 L1–L5，触及面：预算阈值、门语义）**：
- **L1 构念与口径**——弃面／截面以字符计，披露行与预算同单位。`dispatch_helper.py:315-316` 的「0.80 tokens/char」是 user-only 口径且与实测（约 0.83）不符；按该口径 72K 字符对应约 60K token，推导注释把 user-only 与整 prompt 两个口径混在一起（T1 更正；终审补正见 T1「推导注释更正」条——0.80／0.83 实为同口径两个时代的实测）。「保留是否生效」以「弃面集是否扩大」判定，比较域是去前缀路径。T3 改的是「基底行」的定义，`content_dropped:N行` 的计数口径随之变小（仓内无以该计数为基线的 lint）。「单源」覆盖谓词与输入：T1 的路径来自契约读声明，T3 的章号集来自 sidecar 与 `bundle_chapters`。
- **L2 闭环与污染——已触及**：台账 `vol1-ledger.md:471` 把 `settle_budget_degraded` 记为「按设计 WARN」，同条又记「无 content_dropped／own-block 假阳性」——WARN 被当按设计消费，载荷不区分「参考面」与「契约声明读面」。T3：门的三段式反馈文本（「以上行原样保留于输出……不要改写基底行」）与重派提示词方向相反，00265 正是照此把失真行号放回才过门——这是闭环里的污染源，T3 对本章标签行关掉了它。金样必须改前采集，否则是不变性测试的自证。
- **L3 活性与负荷去路**——T1：raw >72K 自 ch43 起每章成立，每次 settle 都进执法支路；保留在九次归档上全部生效，最薄余量约 1.3K；预算再紧则回退现状。T3：每次「提交后重做结算」点火，负荷从「门重试→重派上限→escalation」转为「人审看到被替换的证据行」。
- **L4 可判别性**——T2 四格互斥穷尽，但只有钩子已启动两格对修复可判；T1 的可判别性由保留生效路径的内容级断言与 00301 回放承担；T3 由归档响应重放的正例与负例承担，首派不变性由改前采集的金样承担；平尾回退由构造的红测承担。
- **L5 时点保真**——回放只能用在线派发时刻的归档读快照：磁盘现状与首派、步内重试快照差异大（四个首派各仅 1/15 读逐字节相同），仅修订后重派 00301 为 13/15 读一致；九次派发的执行前 prompt 都能由读快照精确重建（逐字节往返）。facts 面无归档快照，回放须剔除或标注。
