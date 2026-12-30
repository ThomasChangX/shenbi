# Spec #101 · 草写批粒度可配置化（drafting-batch-granularity）：`bundle_chapters` 单源开关＋scene-split 单章容形＋双章教面按开关生效

**日期**：2026-11-24（r1）→ **r2 修订 2026-12-05**（编号沿用台账预留的「#101 候选」；提交史无 `spec #101` 匹配，不触发已完成未归档预检）｜ **系列**：实弹续跑解堵（vol2 束8/9 台账定论立项）｜ **状态**：Design（**Revised r2**，2026-12-05）｜ **优先级**：🔴 P0（台账 2026-11-09 建议 P1；按 ch37–50 实证升 P0——**2026-12-05 用户已裁 P0**；本轮取件由 INDEX 文件序决定，不受此标注影响）
**Depends on**：#121（已完结归档 PR #394；vol1 ch49/50 结算已完结，实弹解堵已落地）
**修订依据（r1→r2）**：2026-12-05 价值门驳斥轮——同血统臂 15 条＋异血统席（`sdd-seat-deepseek`）14 条发现，`sdd-verifier` 批验证 10 条主张**全部证实**，协调者 4 项覆盖抽查全中。裁决 **REWRITE**（本 spec 第 1 次）：问题真实、修复未在 main 落地，但 **④ 判改道**（按 r1 描述实施后根因仍可复发）＋ **⑤ 部分驳斥**（「无新建机制」不成立）＋ **③ 降级**（T4 判据按 r1 写法不可判别）＋ 事实锚点漂移（调用点 16→18、5 个行号指向无关代码）。三态表、覆盖抽查与席位成本见 `.superpowers/sdd/2026-11-24-spec101-drafting-batch-granularity/progress.md`；协议 §9 已追加本轮标定底账。

**动机证据**（台账 `novel-xinghuo-vol1/vol1-ledger.md`，2026-11-09 用户令「按你的建议执行」的对照探针）：
- `:470`「核心结论：双章批粒度 = 草写约束振荡的根因（容量假设确证）。单章批对照探针（同模型/同教面/prompt 仅去 ch50 块+改单章指令）：ch49-only 首派 3494（场景 1322/1140/1040）、ch50-only 首派 3234/3265——双双 in-band、validate_split 零 issue、钩全落款、prop_handoff 0」；「同一模型单章首派 2/2 全过，双章批 0/8 首派全过」；
- `:472`「首派带内率对照：双章批 0/2（束9）vs 单章批 2/2（探针）——#100 教学+clause 在单章面已足，双章面失守于容量而非教学」；
- `:480`「分叉落点（新 spec 候选 #101）：草写批粒度可配置化/单章制——`bundle_chapters` 当前恒 [N,N+1]（volume_map 派生），scene-split 硬校验 bundle 章集==[N,N+1]；单章批需框架开关（drafting 侧单章 + scene-split 章集匹配 + settle follower 语义 + review 面）。建议优先级 P1（生产税：每章省 2-8 派）」——**r2 更正**：`:480` 的「scene-split 硬校验章集==[N,N+1]」**在 main 已失效**（见 T2）；同段「自 2026-11-09 至今未立项（`specs/` 与 `archive/` 无 #101 文件、INDEX 无行）」是立项前时点，HEAD 已不成立（spec 自身在盘、INDEX 有行）；
- **生产税实测**：草写派发（token 账本 `novel-xinghuo-vol1/cost/token-ledger.jsonl`）ch43／45／47 各 6 次、ch49 一批 18 次——每批只产两章（**r2 独立复算成立**）；升级检查点（`pipeline-state.json` `checkpoint_history` type=escalation）ch1–24＝6、ch25–36＝6、ch37–50＝25（**r2 独立复算成立**，口径须改 leader：见 T4）；
- **代码触点**（r2 按 HEAD `a779c1ca` 重锚）：`src/shenbi/pipeline/chapter_loop.py:1528-1546`（`bundle_chapters`——`[chapter, chapter+1]`，卷界 singleton；**单一来源函数**）；**18 处调用点**（src 17＋tools 1）：`chapter_loop.py` 12 处（1562／1838／1869／1977／2497／2543／2717／4252／4699／4718／4915／5113）、`cli.py:827/:894`、`dispatch_helper.py:1366`、`gates/g4/state_settling.py:300/:384`、`tools/report_longitudinal.py:226`；`chapter_loop.py:4919`（框架 prompt 双章块**已条件化** `if len(bundle_set) > 1`）；`chapter_loop.py:1562/:1572`（唯一章集校验，动态派生）；`scene_splitter.py:166-167`（只拒 >2 章）、`:3-4`／`:81`（契约自述「one drafting dispatch = 2 consecutive chapters」「1-2 chapters from one bundle」）；
- **反证边界**（如实登记，防过度承诺）：单章不保证首派过门——2026-11-15 Goodhart r2 单章重跑「G4.cd 通过率：A 1/9（11.1%）vs B 2/9（22.2%）」（`reports/2026-11-15-goodhart-r2-single-chapter.md:10`），主导失败项是 `voice_density`。本件目标是消除**双章互挤型**振荡及由它产生的重派税与升级税，不是把首派过门率提到 1。

**触及的不变量维度**：字量结构（弱关联——双章各自字数带硬门是互挤面之一，本件不改带值与门检）；情绪节奏、叙事纪律（POV/声口）（弱关联——声口密度门与字数带互挤是观测到的形态，不改判定判据）

---

## 0. 根因

双章批把两章的全部硬门（字数带、场景预算、声口密度、钩落款、prop_handoff…）压进一次派发，写手模型在固定输出预算下无法同时满足，表现为约束交换振荡；框架侧 `bundle_chapters` 恒返回两章，生产上没有任何开关可以退回单章。教学面（#95／#100）已被探针证明在单章面足够。

**用户裁定（2026-12-05 用户裁：按协调者建议执行——三项均采 r1 原建议；后续若改任一项仍回阶段 1 重裁）**：
(a) 优先级——**P0**（本件按 ch37–50 实证标 P0，台账原建议 P1；本轮取件由 INDEX 文件序决定，不受此标注影响）；
(b) 开关缺省值——**缺省保持双章（＝2，行为零变化）**，vol1 自 ch51 起显式开单章；
(c) 在飞项目与粒度切换——**不含回填／迁移工具，按 `AGENTS.md` contract-upgrade 纪律走显式声明路径**：开关只影响其开启之后的 bundle 解析，已存在的双章产物（plans／chapters／decisions／snapshots 的 N、N+1 对）不重写；**切换规则**：2→1 允许卷内（vol1 自 ch51 起——ch50 是已完结双章束的 follower，ch51 起为新 leader）；1→2 只允许在卷界，或须重生成 N+1（leader 章 N 在＝2 下要求 N+1 存在）。

**备选案已评估并否决**：
- 「手植 bundle／人工手术续跑」（束5 #14 先例）——每两章一次人工，生产税不消，只是把振荡成本转成人力；
- 「提高写手档位或输出预算硬扛双章」——#98／#100 已证问题在约束数而非预算；分档实验（#107）尚未裁定；
- 「全局改单章、删除 bundle 机制」——卷界 singleton、settle 双块、review 跟班章读等语义都以 bundle 成员集为轴，删除面过大；单源开关即覆盖；
- 「规划保持双章、仅草写拆单」——**r2 删除**：planning 与 drafting 同经 `bundle_chapters`（`chapter_loop.py:4915-4922`），T1 的单键机制下不可实现；若将来需要 planning 独立粒度，另立 spec；
- 「改 volume_map 形状绕过开关」（每章一段 → 恒 singleton）——**r2 登记为非法路径**：`parse_volume_spans`（`_shared.py:92-98`）无最小长度约束，但卷界语义／漂移±3／保量／release-split 全以卷为单位；须加守卫而非利用。

## 1. 任务分解

### T1 · 单源开关（读取源钉死）
- 配置键 `drafting_batch_size: 1|2`，缺省 **2**（＝现状，差分零变化）〔(b) 已裁〕；落点＝`PipelineConfig`（`state.py:61`，与 `per_chapter_review_enabled` 同层——属运行策略而非文体配置）＋`ChapterLoopStateData`（`state.py:218`）**双面同步**（先例：`cli.py:1140/:1144` 双写＋`:1143` 注释 keep both in sync）；
- `bundle_chapters(project_dir, chapter)` 读取该键：＝1 时返回 `[chapter]`——18 处调用点自动传导（卷界 singleton 语义不变）；
- **读取源（r2 新增）**：现签名只有 `project_dir`＋`chapter`，无 state／config 形参，而 gates（`state_settling.py:300/:384`）与 tools（`report_longitudinal.py:226`）无 state 上下文 → plan 期二选一：(i) 改签名传 config（18 调用点＋3 个 `lambda pd, ch:` 测试替身）；(ii) 函数内读 `pipeline-state.json`（须钉一致性策略：读盘失败 fail-loud 还是退回 2；改了未 save 的内存态分叉如何处理）；
- **守卫（r2 新增）**：`volume_map.md` 形状可绕过开关（`chapter_loop.py:1538-1539` 缺文件即 `[chapter]`；`parse_volume_spans` 无最小长度约束，每章一段即恒 singleton）→ 加最小 span 长度校验或显式声明该路径非法；
- 判据：单测三分支（＝1 恒 singleton／＝2 与缺省逐字节现状〔vol1 volume_map 真 fixture〕／非法值 fail-loud）；`git grep` 判据**收窄**为「除 `bundle_chapters` 外无第二处解析**成员集**」，并显式裁定两处两章字面量的归属——`chapter_loop.py:1771`（XC fanout 跨章复验，N+1 缺席即退化）与 `read_extractors.py:925`（章块提取，同）——二者不解析成员集，不受开关约束。

### T2 · 教面与契约面按开关生效（r1 的「只动注入条件」改为正文／契约编辑）
- **框架面零工作量（已在 main）**：`chapter_loop.py:4919` 的双章块已条件化；scene-split singleton 容形已存在（`chapter_loop.py:1562/:1572` 唯一章集校验由 `bundle_chapters` 动态派生；`scene_splitter.py:166-167` 只拒 >2 章）→ **r1 的「`split_bundle`／`validate_split` 接受 singleton 章集」工作项删除**（台账 `:480` 该句在 main 已失效；`git log -S "CH 标记章号与 bundle 章集不符"` 唯一命中 #72 的 `4cb46d9f`，自始派生）；
- **教面正文编辑（r2 承重）**：`dispatch_skill` 以整份 SKILL.md 作 `system_prompt`（`dispatch_helper.py:827-829`），**无按节注入通道**（`_strip_autogen_blocks:243-253` 只删 AUTO-GENERATED／AUTO-CHECK）→ 双章措辞须在 `skills/shenbi-chapter-drafting/SKILL.md:59`（「一次派发 = 连续 2 章」）与 `skills/shenbi-chapter-planning/SKILL.md:65/:68` 按开关条件化。plan 期二选一：(i) 新增按节剥离机制（形状先例 `_strip_autogen_blocks`，须为双章块加节标记）；(ii) 接受 SKILL.md 正文编辑并登记与 #96／#102 的文件面冲突（撞面按共享文件表规约 plan 首步 re-anchor）；
- **契约 writes 收窄（r2 新增）**：drafting `SKILL.md:37` `chapters/chapter-{N+1}-decisions.json`、planning `SKILL.md:35` `plans/chapter-{N+1}-plan.md`（＋`:37` plan-decisions）在＝1 下不得进入 "Files to create"（`dispatch_helper.py:1172-1175`）与 `missing_paths` 逐路径要求（`:3136-3145`）、quarantine（`:3165-3171`）；可复用既有 `outputs_override`／`prompt_outputs`（`dispatch_helper.py:771-780/1078-1098`）；
- 契约自述同步：`scene_splitter.py:3-4`／`:81`（「one drafting dispatch = 2 consecutive chapters」「1-2 chapters from one bundle」）随开关同步；
- 判据：dry-run manifest——＝1 时 drafting／planning 的 system_prompt 无双章措辞、writes 无 N+1 路径；＝2 时与 HEAD 逐字节一致；singleton bundle 过 `validate_split`；planning／drafting／settle／review 各一次 fixture 演练全绿。

### T3 · settle 与 review 面的 follower 语义（机制名更正＋写侧补齐）
- **settle 侧零工作量（已在 main）**：`_bundle_exempt_chapters` 直返 `bundle_chapters`（`state_settling.py:373-384`），singleton 自然收缩；核对 #99（基底行保真）在 singleton 下无假阳性；
- **review 读侧机制更正**：r1 的「走 OPTIONAL_READS 缺读不报错」**机制名错**——`OPTIONAL_READS`（`dispatch_helper.py:518-571`）零 `chapter-{N+1}` 条目；真实容错来自 `missing_audit_reads(..., bundle=wave_chapters)` 的 offset 门（**`audit_layer.py:375`**）＋ build_prompt 静默丢读（`dispatch_helper.py:880` → `:642 return []`）。**登记契约**：调用方必须传 `bundle=`（反例：`resonance_backfill.py:69` 未传＝静默跳过）；
- **写侧补齐（r2 新增）**：`audit_report_paths`（`audit_layer.py:187-208`）解析契约 writes 含 `audits/chapter-{N+1}-*.md`（review-resonance `SKILL.md:30`、review-group-craft `SKILL.md:17/21/25`），而 `_filter_completed_audit_tasks` 要求全路径存在（`chapter_loop.py:407`）→ singleton 下幽灵审计可致后续 N+1 评审被跳；须按 bundle 宽度过滤写侧路径；
- **gaps 非空会整波升 ESCALATION**（`chapter_loop.py:4303-4320`）→ 判据须覆盖；
- 判据：fixture 项目（真产物副本）开关两态下 settle G4 与四组 review 的 dry-run 均无 FAIL；跟班章缺读零 ERROR；写侧无 N+1 审计路径要求。

### T4 · 实弹验收（随用户令，预注册；判据按 r2 重写）
- 对象：vol1 ch51 起连续 ≥6 章，开关＝1（vol1 卷 2＝ch37–86，ch51 在卷中段；卷界 singleton 不会与本窗混淆）；
- **基线重算（r1 的「≈1.8 次/章」口径错）**：`pipeline-state.json` `checkpoint_history` type=escalation，ch37–50 合计 25 条，逐章 `37:4 39:2 41:1 43:3 45:2 47:5 49:8`——**全为奇数 leader 章**，7 个 follower 章 0 条 → **leader 口径基线 25/7≈3.57 次/leader**（r1 的 25/14≈1.8 把结构上不可能升级的 follower 计入分母）；
- 预注册判据（跑前冻结）：
  ① **每 2 章全技能派发总数不升**（r1 只量草写，漏计按束聚簇的固定派发面：ch43 五个 review 技能各 1 派＋settle／lifecycle 各 1 派，单章化后翻倍）；草写派发数／章基线换算为**每章** 3/3/3/9（p50=3），并预注册最小效应量（如 p50 ≤2）；
  ② r1 的「双章互挤型重派（反馈同时点名两章章号且分属不同 check id 族）计数＝0」在 singleton 下**构造性为零**（`scene_splitter.py` 全部 issue id 只带单章号；`chapter_loop.py:1583` 逐章 `validate_split`）→ 改为可判形式：**单章重派计数**＋XC-fanout（`chapter_loop.py:1785` 前缀「跨章复验 ch{n}」）单独报，作正向对照；
  ③ escalation ≤ leader 口径阈值（基线 3.57/leader，观测散布 1–8），并**剔除**基线中的非互挤条目：手工 bundle 重建（ch39/ch41）、手工植入稿（ch49）、已修假阳性（PR #318/#319，ch49）；25 条中 4 条 `feedback=null`；
  ④ 字数带首派带内率**只记录不作硬判据**（单章 1/9–2/9 的历史读数在 n=6 下不可判）；
  ⑤ 回退条件：连续 2 章草写三振 → 关回双章；**预注册提前终止如何判定**（终止即「非结论」）＋最小可判章数（n=6 与「第 2 章即可终止」互斥，须写死）；
- **模型与 thinking 钉死（L5 更正）**：r1 的「基线取 ch37–50 同一模型档（deepseek-flash）」不成立——账本 ch1–45 纯 `deepseek-v4-flash`、ch47 起混用 `deepseek-flash`（首个 flash 行 2026-11-08T01:23 ch47 planning），仓库缺省仍是 `deepseek-v4-flash`（`dispatch_helper.py:3724 SHENBI_LLM_MODEL`）；T4 须显式钉模型＋thinking 政策，基线按模型拆分（**可比基线仅 ch47/ch49 两批**）；
- 判据：报告落 `reports/`；五项逐项判定；成本记录。

## 2. 验收
1. T1–T3 判据全绿、缺省行为差分零变化；
2. T4 实弹报告（随令）；
3. `just check` 全绿。

## 3. 风险
- **规划连续性下降**（每章独立规划）——既有跨章审计（long-span／arc-payoff）兜底＋T4⑤ 回退；
- **契约面改动（r2 新增）**：契约 writes 收窄＋SKILL.md 正文编辑＝contract-upgrade 面，按 `AGENTS.md` 纪律须同批给迁移工具或显式声明「无既有工件受影响」〔(c) 已裁：走显式声明，不做回填〕；
- **singleton 下的未测分支**（18 处调用点，含 `tools/report_longitudinal.py:226`）——T3 fixture 演练＋#112 性质测试（I9「wave savepoint 覆盖 bundle 全员」）交叉；
- **粒度切换的兼容**：2→1 允许卷内；1→2 只允许在卷界或须重生成 N+1〔(c) 已裁〕；
- **开关在派发后翻转（r2 新增）**：`chapter_loop.py:2543 chapter + len(bundle_chapters(...))` 与实际已派发束不一致 → 游标跳章／覆写已落盘章；plan 期加守卫（现无运行期覆写 CLI，先例仅 init 期 `--auto`）；
- **「无 volume_map」与「开关=1」同形（r2 新增）**：`chapter_loop.py:1538-1539` 意图单章与数据缺失单章不可区分 → 随 T1 守卫；
- **写侧幽灵审计（r2 新增）**：`chapter_loop.py:407` 要求全路径存在 → T3 写侧过滤；
- **共享文件面**：`chapter_loop.py`（18 处调用点）· drafting／planning SKILL.md（与 #96／#102 撞面）· `scene_splitter.py`／`audit_layer.py`／`dispatch_helper.py`——顺序 **#121 → #101 → #122 → #112／#113／#114**；撞面按共享文件表规约 plan 首步 re-anchor。

## 4. 立项预答（价值门 ④⑤ 前置；r2 更正）

**④ 博弈路径清单**：
- 开关＝1 但 SKILL.md 正文仍教两章 → 模型照写两章 → `chapter_loop.py:1572` 章集不符 → 草写重派死循环（**r1 的「只动注入条件」闭不了此路径**；T2 正文／契约编辑闭合）；
- 契约 writes／"Files to create" 仍含 N+1 产物 → 每派发 quarantine／空写（T2 契约收窄闭合）；
- 开关读取源与内存态分叉（state 未 save、外部工具读旧值）→ 开关静默 ＝2（T1 读取源钉死闭合）；
- 卷内混合粒度（切换章）解析出错 → (c) 切换规则；
- 开关在派发后翻转致游标跳章 → 守卫；
- volume_map 形状旁路 → 守卫；
- 写侧幽灵审计致后续评审被跳 → T3 写侧过滤；
- 写手在单章下仍振荡（非双章型，如 `voice_density` 单门不过）→ 不在本件范围，T4⑤ 回退并转 #122（修订证据面）。

**⑤ 候选机制清单**（buy-before-build）：`bundle_chapters` 单源（成员集解析 100%，升格既有）；卷界 singleton（`parse_volume_spans`——形状旁路须守卫，不可用作开关）；框架 prompt 双章块（`chapter_loop.py:4919`，**已条件化，零工作量**）；`missing_audit_reads(bundle=)` offset 门（`audit_layer.py:375`，review 读侧 100%）；`outputs_override`／`prompt_outputs`（`dispatch_helper.py:771-780/1078-1098`，写侧收窄 60–70%）；`PipelineConfig`／`ChapterLoopStateData` 键位（`state.py:61`／`:218`，双面同步先例 `cli.py:1140/:1144`）；`_strip_autogen_blocks`（按条件删 SKILL.md 块的**形状**先例 ~40%，须加节标记）；`OPTIONAL_READS`（**不适用**：零 `chapter-{N+1}` 条目）；#98／#100 的分档与 clause 机制（已证单章面足够，不重做）。
**新增机制（r1 的「无新建机制」不成立）**：配置键＋读路径＋两 SKILL.md 正文编辑（或按节剥离机制）＋契约 writes 收窄。

**测量语义回执（v8.1 L1–L5，触及面：实弹判据；r2 更正）**：L1 构念与口径——判据①改「每 2 章全技能派发总数」＋草写基线换算为每章；判据③改 leader 口径（25/7≈3.57）；判据②r1 写法构造性为零，已改可判形式；「双章互挤型」归类须机器可判，不靠人工归类。L2 闭环与污染——基线与判据同取自本流水线自有读数，无独立核验源（弱触及，如实登记）。L3 活性与负荷去路——r1 的「阈值与基线间距远大于观测波动（单章 0–4 次）」**不成立**（观测散布 1–8/leader，且「0–4」无出处）；阈值须落在 leader 基线之外并给噪声带出处；点火后负荷去路仅 T4⑤（须定义「三振」口径）。L4 可判别性——判据①须给最小效应量算术（n=6 的 p50＝第 3/4 值均值）；判据②r1 写法近乎不可证伪；判据⑤须定义提前终止判定。L5 时点保真——模型＋thinking 政策须钉死（`SHENBI_LLM_MODEL`），基线按模型拆分（ch1–45 `deepseek-v4-flash` vs ch47/49 `deepseek-flash`＋thinking 启用），可比基线仅 ch47/ch49 两批。
