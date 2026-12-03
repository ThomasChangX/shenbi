# Spec #128 · 高光资格集与接口包（highlight-qualification-interface）：#103 执行前补面（T3 拆分）

**日期**：2026-12-04｜ **系列**：拆分自 spec #120 T3（2026-12-03/04 用户裁决 B：T2/T3 分批；专家团三席一致建议）｜ **状态**：Design（r1.5，2026-12-04 · 证据分母/抽取顺序对齐）｜ **优先级**：🟡 P2

**关系**：
- 上游：**#120 T2**（人工面板判据/档位输出 `icc_point`/`icc_ci_upper`）——本件第四源启停以面板档位为输入；**#115 plan**（holdout 分支选择与窗口定义）；**#123 T1**（判官版本边界）。
- 下游：**#103**（本件修订其 spec 后方可执行）。

**动机证据**（#120 r1.2-r1.8 复核＋第 6 轮 fresh-context 驳斥；完整记录在 #120 工作区账本，摘要见 #120 spec 的 r1.7/r1.8 变更记录；关键实证）：
- `docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md:24` 的 median+5 选章：v1 实测 32 行 median 79/sd 2.40 → +5=+2.1σ；v1 全书 running median 口径的窗计数 0/1/1/1/0（命中 ch19/33/39）；v2 归档 10 行 median 84/max 88 → +5=89 全书零命中（磁盘复核 `novel-xinghuo-vol1-v2-archived/truth/resonance_trend.md`）；`grep 零候选` 在 #103 全文零字。
- 层级错位：章级 resonance 分 → 段级范文（生态谬误）；入池无资格集（审计未过/修订中/结构门 FAIL 章可入池）；`#103:25` 的 ρ<0.3 放松条款与门控方向相反；`skills/shenbi-style-learning/SKILL.md:267-289` 是既有三源 anchors（#103:34 第四源未落地）。
- **第 6 轮驳斥实证的可执行性缺口**（全部经协调者亲验）：
  - 四谓词中「非修订中」「结构门过」不可按字面执行——`ChapterStatus.IN_PROGRESS` 全仓无写入者（`state.py:115` 仅定义；`.status=` 只写 `COMPLETE`/`SETTLING_FAILED`）；`pending_re_dispatches` 是 `PipelineState` 顶层全局列表且当前非空（ch49 1 条）；`REQUIRED_STEPS` 无常量（`CHAPTER_STEPS:161` 存在，ch1 10 步/ch19 16 步不齐）；`bundle_chapters`（`chapter_loop.py:1528`）返回 `[N,N+1]` 场景束，follower 入参会取错束。
  - 文本版本谓词无阈值/解析规则：40 个 resonance 审计至少 4 种表形态（8 列/6 列/锚点子表/无评分表）＋ch11/12/27 ragged 行（无尾 `|`）；零引文会 vacuous pass；同章不同解析器可得 100% 或 60% 存活（ch21/ch33/ch14 实测分歧）。
  - **ch12 硬例**：window 1-12 top-1、overall 81、verdict 通过、非 overridden、confidence high——但审计证据引文 0/4（场景级重写）。旧文本分可挂新文本，资格集必须排除。
  - ch41 `status=pending` 且 `declarations_stale=True`（只回填 status 会掩盖声明面未同步）；ch49 有 1 条全局 pending re-dispatch。

**触及的不变量维度**：情绪节奏、能力活性（弱关联——#103 的选章/注入面）

---

## 1. 任务分解

### T1 · 文本版本判定单源（`audit_evidence.drift_class`）
- 新建 `src/shenbi/pipeline/audit_evidence.py`（~70 行）：
  - 表头名绑定：只取主评分表（含 `维度|得分|满分|证据`；无 `满分` 的 `### 锚点对照` 子表跳过）；行切分 `line.strip("|").split("|")`（兼容 ragged 行；**不用 `[1:-1]`**，其会丢无尾 `|` 行的尾格）。
  - 4 个判分维度行（情感落地/场景临场感/文笔质感/读者回报）；**块级存活判定见下（分类定义）**（归一化：去空白/标点，『』=「」）。
  - 分类（**顺序判定**）：**无审计文件 → unverifiable（先判，ch1/2/3 走此支）**；有审计但 `n_rows<4 → parse_fail`；`n_quotes==0 → unverifiable`；`evidence_ratio<0.5 → drift_material`；`evidence_ratio≥0.5 且 audit_ratio<1 → drift_minor`；两者=1 → `clean`。**定义**：`n_rows`＝主表 4 个判分维度行数；**单元＝「」引文块（一个「…」为一个单元，不按 L 区间计）**；**抽取顺序**：先从未归一化证据单元格抽「」引文块，再做归一化（『』只在存活比对时映射为「」——不得先映射后抽取，否则嵌套引号被误拆）；`n_quotes`＝4 行证据列引文块总数；**块内存活判定按分隔符集 `……`/`／`/`/`/`；`/`+` 分段**（归一化 ASCII `/` 与全角 `／`），全部片段在当前章归一化后存活才算块存活；`audit_ratio`＝存活块数/`n_quotes`；`evidence_ratio`＝「该行全部引文块存活」的**有引文维度行数** / **有引文的维度行数**（无引文行不计入分母；稀疏审计如 ch31 2/2 → clean；空行不判 material）。`parse_fail` 在资格集显式处置为**排除并披露**（不得由 `!= drift_material` 放行）。
- **单源**：#120 T2 的 12 章 drift 分类一次性脚本与本模块共享同一规则表（r3 记录脚本与输出；#120 T2 任务面已列该交付）；本模块落地后用同一 golden 表回归对齐。
- 判据：golden 表（12 章样本＋ch12/ch16/ch19/ch49/ch15/ch17/ch21/ch39 的已知存活率）红测；同一审计在 8 列/6 列/ragged 三种表形态下结果一致；`just check` 绿。

### T2 · 资格集谓词单源（四谓词＋文本版本）
- `src/shenbi/pipeline/chapter_loop.py` 新增：
  - `REQUIRED_STEPS`（4 行，由 `CHAPTER_STEPS:161` 派生 14 项，去条件步 `pipeline-volume-align`/`shenbi-chapter-revision`）；
  - `chapter_structurally_complete(state, ch)`（7 行：`status==COMPLETE ∨ steps_done ⊇ REQUIRED_STEPS`）；
  - `bundle_leader(dir, ch)`（follower 归一化，供去重）。
- `src/shenbi/pipeline/state.py` 新增 `pending_re_dispatch_for(state, ch)`（3 行章级过滤）。
- 资格集（写入 #103 spec）：
  - **审计通过**＝`match_verdict_scoped=="通过"`（`gates/g4/verdict_fence.py`）∧ `check_audit_starve_verdict==[]`（`pipeline/llm_output_integrity.py:405`）；
  - **文本版本**＝`drift_class(...) ∈ {clean, drift_minor, unverifiable}`（T1 单源；**ch12 必须排除**；`drift_material`/`parse_fail` 排除并披露）；
  - **非修订中**＝`status ∉ {IN_PROGRESS, SETTLING_FAILED}` ∧ `pending_re_dispatch_for(state, ch) == []`（`revision_count` 只披露，不作判据）；
  - **结构门过**＝`chapter_structurally_complete(state, ch)`（**禁拿 per-skill `gate-markers/` 当章级门**——其是 per-skill 文件）；
  - **去重**＝`ch ∉ bundle_chapters(dir, bundle_leader(dir, current_ch))`（防 follower off-by-one）。
  - 合取项：非 `human_overridden` ∧ `confidence=high`（按 `#103:25` 基率规则可降为参考列）∧ overall ≥ 截至当前窗全书 running median（下限在 `[median, median+2]` 内由 #103 plan 附可达性算术定形）；卷界卷 top-1 保留；零候选 `highlight_selection_starved` WARN＋本窗不选（沿用旧锚点），红测覆盖零候选。
- ch41 披露：按析取支（steps_done 含 14 项）通过资格集，但 `status=pending`/`declarations_stale=True` 须在报告披露；**不建回填工具**（回填会掩盖 stale）。
- 判据：#103 spec 修订含上述谓词与来源；`tools/lint_invariant_coverage.py` 过；每条谓词有单测/红测（#103 执行面）；ch12 排除、ch41 析取支/披露、ch49 章级过滤各有 fixture 级用例。

### T3 · 第四源三态与档位映射（消费 #120 T2 面板输出）
- 第四源改名「判官偏好源（shadow）」；落点 `style/judge_preference_shadow.md`；drafting contract 不读、style-learning anchors 候选池不消费（B/C 候选不进 `style/anchors.md`）；零接线判据＝`drafting reads` 与 `OPTIONAL_READS["shenbi-chapter-drafting"]`（`dispatch_helper.py`）双面均不含（双面负向测试）。
- **三态（全组合穷尽）**：`off`（面板前/无档位/D/ICC CI 上限<0.5）→ `shadow`（有档位且 #115 T2 未落地；`B/C`；`A∧ICC 点估计<0.5`；**`A∧ICC 点估计≥0.5∧#115 T2 已落地∧无用户令`（候选待令）**）→ `armed`（#115 T2 落地＋`A`＋`ICC 点估计≥0.5`＋用户令）。**非 armed/off 的一切组合一律 shadow**；真值表覆盖全部组合。
- `analyze.py` 输出 `analysis.json` sidecar（`tier`/`rho_point`/`rho_ci_low`/`rho_ci_high`/`icc_point`（=ICC(2,2)）/`icc_ci_upper`/`icc_32_point`/`icc_ci_upper_method`；#120 T2 交付）；三态从该 sidecar 读取；**A 档语义**＝「95% 双侧 CI 下限 >0.2（即单侧 97.5% 置信 ρ>0.2）且点估计≥0.5」，不得写成「ρ≥0.5 已验证」。
- holdout：窗口定义归 #115 plan；落地前 holdout 不激活（两者 shadow）；排除同窗已评章；零候选 starved 回退（不得回退纳入已评章）；判官版本不可计算时退化为「窗内全部已评分章」并披露，落地时补 `judge_version`（发布批次＋#123 T1 边界）；冷启动零候选写空 shadow＋`highlight_selection_starved` WARN，红测覆盖首次运行。
- `#103:25`：删除 ρ<0.3 放松条款＋显式记录 **#110 T3 第二闸 supersession**；基率 >50% 闸保留；基率 ≤50% 项目行为变化如实登记。
- 层级：playbook 卡新增 **`取证层级: 章级|段级`** 字段（r1.7 曾名 `归因层级`，现定名 `取证层级`；与既有三层归因（结构/节奏/语言）不同轴、不替代）；段级入池需段级可归因证据，否则「章级取证、段级摘录」（仍 ≤300 字摘录，归因只到章级）。
- **档位→启停**：A→armed 候选（用户令＋#115 T2）；**B→shadow/rank-only（须 ICC 点估计≥0.5；<0.5 仅披露、不排序）**；C→shadow；D→off。
- **与 #115 T2 同受约束（迁自 #120 r1.3）**：`highlight_playbook` 与第四源同受 #115 T2 约束；**不得把 12 章章级 T3 研究当卡级确认**——卡级机制归 #115 plan 定义。
- 判据：shadow 双面负测；三态全组合真值表测试（含 ICC 两输入、ICC CI 上限、A∧ICC≥0.5∧#115 落地∧无用户令）；#103 spec 修订入账；`#103:25` 删除与 supersession 记录可在 diff 复核。

### T4 · #103 spec 修订与 INDEX
- `2026-11-15-spec103-highlight-distill.md` 修订（`Status:` 加 `Revised 2026-12-04`）＋INDEX 依赖列 `#128`。
- 判据：每处修订可追溯本条 T1-T3；`tools/lint_invariant_coverage.py` 过；INDEX 计数/状态同步。

---

## 2. 验收
1. T1-T4 判据全绿；
2. #103 执行时资格集/三态/层级可机械执行（红测覆盖：ch12 排除、ch41 析取支＋披露、ch49 章级过滤、holdout 零候选、冷启动、ICC 两输入、`bundle_chapters` follower 归一、ragged/锚点子表解析）；
3. `just check` 全绿。

## 3. 风险与备选
- 文本版本解析器口径漂移 → golden 表＋单源函数；#120 T2 的一次性脚本与 #128 模块共享规则表并回归对齐。
- 结构门过用析取支会放过 follower 的 1–2 步完成 → 以 `bundle_leader` 判定束完成，follower 随束。
- ch41 stale：析取支通过但披露；若用户要求清零，另立回填工具（不在本件）。
- holdout 分支会使 playbook 每窗 starved/停更 → 在 #115 plan 分支对比中明示。
- 三态消费 #120 T2 输出：若面板未跑，全部 `off`；若 T2 改道，本件三态随之冻结在 shadow。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单（假设修法全部实施，根因能否复发）**：
①#103 执行期绕过资格集 → 资格集写入 #103 spec＋其 G4 红测属执行面；②shadow 落 anchors 即真注入 → 独立文件＋双面零接线负测；③`#103:25` 放松条款回潮 → 删除＋#110 supersession 记录；④与 #115 T2 holdout 冲突 → 同受约束、holdout 下第四源禁用、卡级归 #115 plan；⑤零候选回退缺失 → `highlight_selection_starved`＋回退红测；⑥文本版本 vacuous pass → `n_quotes==0→unverifiable`；⑦证据列 4 表形态/ragged → header 绑定＋`strip("|")`＋锚点子表跳过；⑧`pending_re_dispatches` 全局列表误用 → 章级 helper；⑨`IN_PROGRESS` 死谓词 → 只用 `COMPLETE`/析取支＋`SETTLING_FAILED` 排除；⑩`bundle_chapters` follower off-by-one → leader 归一；⑪playbook 字段轴混淆 → `取证层级` 与三层归因分离；⑫ICC 低信度仍 armed → 三态加 `icc_point`/`icc_ci_upper` 输入。

**⑤ 候选机制清单（buy-before-build）**：
`match_verdict_scoped`（verdict 解析，`verdict_fence.py`）；`check_audit_starve_verdict`（饿死判定）；`bundle_chapters`（场景束）；`ChapterStatus`/`steps_done`（章状态）；`CHAPTER_STEPS`（必检步骤派生源）；`resonance_window_starved`（告警先例，`resonance_policy.py:151`）；`strip_narrative_body`/`strip_scene_markers`（reader 副本，`gates/shared.py:411`）；`anchor_position_counts`（仅参考，其 `[1:-1]` 行切分不复制）。
