# Spec #120 · 测量有效性清偿批（measurement-validity-repairs）：谓词级单源＋prereg 判据可达性修复＋#103 执行前补面

**日期**：2026-11-22｜ **系列**：v8.1 测量语义 lens 首批清偿｜ **状态**：Design（r1.2，2026-12-02 Revised）｜ **优先级**：🟠 P1

**动机证据**（2026-11-22 四臂盲测＋GLM 逐条亲验，底账 `docs/superpowers/meta-review-protocol.md` 头部；盲测材料=#106 r1 原文〔git `1ff91d2d`〕/#103 活跃文本/外部锚定 prereg/#119 T2）：
- **T1 面（三臂一致＋亲验证实）**：`src/shenbi/pipeline/review_checklist.py:362`（仅 import 常量 `TRANSITION_CAP_PER_1000`）＋`:391`（自算 `ceil(CAP×max(wc,1)/1000)`；「计数 ≥ 预算即 ERROR」的判定在**散文面** `skills/shenbi-review-group-craft/SKILL.md:237`，不在该代码块）vs `src/shenbi/gates/g4/chapter_drafting.py:1000-1001`（密度 `_density > CAP` FAIL）——「门 FAIL 章必不漏过评审」不变式依赖**两处独立维护的谓词表达**（门 `>` 密度 vs 评审 `≥` 计数）；另有**散文副本**（`skills/shenbi-chapter-drafting/anti-ai-reference.md:22` 自带派生公式文本）与陈旧文档（`docs/framework/gates.md:61` 仍写退役的 `max(5, wc//1000)`）。全仓无 first-fail 函数、无门↔评审对齐性质测试（反查命令见 §5）。**r1.2 更正**：原「两次独立取的 wc 输入」已在 r1.1 自认不成立（`word_count_md` 调 `word_count_md_text`，同一函数族）；原引「#119 残余清单已登记『谓词多源三处不同轴』」经价值门复核为**误引**（#119 归档残余仅指变体名文件检测；grep 仅命中本 spec 自身），缺陷本身由本条证据独立成立。
- **T2 面（DS 算术＋GLM 复算吻合＋三臂一致）**：`docs/research/2026-11-15-quality-external-anchor-prereg.md:8`「32 条已评分行」vs 更好 0／相当 73／更差 19＝**92 次锚点判定**（分母口径未写；r1.2 复核：实测含比较词的行 ~97 行来自 27 个审计文件，与「32 条已评分行」叙述不一致——分母须以 #110 动机节原始口径核实）；判据表四档在 n=12 下**非划分**——Fisher-z 半宽 1.96/√9≈0.653：CI 下限>0 需 ρ̂>0.575、>0.2 需 ρ̂≈0.695（**r1.2 更正：此为 Pearson 口径；prereg 声明 Spearman，秩相关方差近似 1.06/√(n-3)，对应阈值 ≈0.600／≈0.714，空白带更宽**）；0.3≤ρ<0.5 档 CI 必跨 0（与撤回档重叠、优先级未声明）、0.575≤ρ̂<0.695 三档皆不命中（无判定）、「可作读者代理」档实际门槛 ρ̂≈0.70；另：作者评人以 1/3 权重进面板均值与 ICC(2,k)（构念污染；**r1.2 复核：README:18 盲评纪律明文「评人事前看到判据表→该评人全部评分作废」，作者写/读判据表，其评分按纪律不可入主分析**——且低 ICC 可被同一文档的设计选择机械触发→错误作废）；随机序阅读剥夺叙事语境（代入感/继续读意愿构念系统性衰减，未入威胁声明）；bootstrap 仅重抽章（评人测量误差当零、未按 2/5/5 分层）。**人工面板未运行**（r2 执行包就绪、$0 API、随用户组织）——修复窗口=跑前。
- **T3 面（四臂/三臂一致）**：`docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md:24`（median+5 选章）——①阈值悬于上界：**v1 实测 32 行 median 79/sd 2.36 → +5=+2.12σ**，命中 ch19/33/39（每 12 章窗 0/1/1/0/0）；**v2 归档数据 10 行 median 84/最大 88 → +5=89 全书末零命中**（磁盘复核 `novel-xinghuo-vol1-v2-archived/truth/resonance_trend.md`，2026-12-02）——零候选失败已实证，且 `grep 零候选` 在 #103 全文零字；`skills/shenbi-style-learning/SKILL.md:267-289` 第四源「本窗共振分 top 章的段落优先进候选」（#103:34）——②章级分→段级范文＝层级错位（生态谬误）；③入池无资格集（审计未过/修订中/结构门 FAIL 章可入池）；④「读者信号」命名与启用未以 #115 外部锚定结论为门控（#103:25 仅有一处**方向相反**的 ρ<0.3 放松条款：confidence 降为参考列；本源无回滚条款）。#103 现状 Design r1 未执行——修订在执行前落地即根因修复。

**触及的不变量维度**：情绪节奏、能力活性（弱关联——T3 修订 #103 的选章/注入面；T1 为门检单源纪律面、T2 为测量判据面，无叙事维度触面）

**r1.1 修订（2026-11-24 · 实现审计回写；动机锚点逐条复核全准）**：
- **T1 增补两项**（评测科学席实测，协调者重跑）：①**缓存版本未随公式 bump**——`src/shenbi/pipeline/review_checklist.py:105`（`version: int = 2`），#119 T2 改了预算公式却没动版本号（r1.2 复核：盘上 26 个缓存均 version=1，会被现行 v2 门自动重算——**潜在缺陷，当前零实例**）；T1 改谓词时同步处置并补传导测试，见 r1.2 重写；②**整数边界差一**——wc 为 1000 的整数倍时评审预算比门少报一个（wc=3000：评审首个 ERROR 计数 3、门首个 FAIL 计数 4）。属 §3 已登记的 floor+1 替代案范围，本件维持行为零变化，r1.2 起把它写成显式用例。
- **T1 字数口径已核同源**：门侧 `word_count_md` 与评审侧 `word_count_md_text` 是同一函数族（正文 CJK 计数）——动机里「两次独立取的 wc 输入」不构成缺口，T1 范围足够。
- **T3 修订清单补一行**：`#103:25`（confidence=high 合取项自带第三个 ρ<0.3 回退条件）——本件全文未提 confidence。T3 改写 #103 时须一并处置这一行（r1.2 已定死处置：删除该放松条款，见 §1 T3）。
- **T3 承接 #115 T4 第二条**：#115 原要改写 #103 的「anchors 第四源以 T3 结果为门」——该条由本件 T3 的「改名判官偏好源（shadow）＋启用前置挂钩 prereg r3 档位＋ρ<0.3 撤回条款」承接，#115 r2 已标注不再单独施工。
- **顺序**：T2（面板跑前窗口）时间敏感——本件在 INDEX 提到第 2 位，紧随 #121。

**r1.2 修订（2026-12-02 · 价值门 fresh-context 驳斥复核后重写；协调者逐条亲验）**：
- **T1 重写**：「门侧共享同一谓词表达」与「行为零变化」**算术互斥**——门首个失败计数=`floor(x)+1`，评审预算=`ceil(x)`，整千 wc 处恒差 1；任何单谓词二选一都改一侧行为。改为**同模块两个同源表达式**（first-fail 计数＋评审预算）＋性质测试钉不变量关系；补 exact-cap PASS 测试；缓存改为**存 wc、加载时用当前函数重算预算**（CAP/公式变更自动传导，不依赖人工 bump）；把源码面公式副本纳入 grep 测试，散文副本措辞同步。
- **T2 重写**：推断口径先钉死（Spearman ρ＋章×评人双层 bootstrap；解析附表用 Spearman 方差近似 1.06/√(n-3)，阈值 ≈0.600/≈0.714，显式标注为保守近似）；作者按盲评纪律出主分析后主面板 k=2，ICC 门槛按 ICC(2,2) 重述；阅读顺序定死（自然序主臂＋随机序敏感性臂）；分层 2/5/5 的章位混杂入威胁声明；`analyze.py` 编入 first-match 判据映射（面板产出机械落档）；删已完成的 #115:49 指针子项。
- **T3 重写**：`#103:25` 的 ρ<0.3 放松条款**删除**（与本源 kill 方向相反）；与 `#115 T2` holdout 的冲突**二择一写死**（采用「每张手法卡注入前 T3 外部确认」分支；holdout 分支下本源不得启用）；零候选告警/回退定事件名与红测义务；配额/血统保留并同步 §3 措辞（消除「仅四缺陷」矛盾）；明确资格集 G4 红测属 #103 执行面、不在本件施工。
- **证据卫生**：删「#119 残余清单」误引；`≥` 定位改到 SKILL:237；「+1.5σ」限定到 v2（v1 为 +2.12σ）；补 v2 零命中实证与 README 盲评纪律矛盾。

---

## 0. 根因

三个工件都定型于 v8.1 测量语义 lens 之前（PR #383，2026-11-22），且各自缺一道当时不存在的机制：T1——「单源」义务在 #119 T2 被执行为**常量级**，谓词与输入不在义务面（v8.1 L1「单源须覆盖谓词与输入」正是补此）；T2——预注册判据表未经「分支互斥穷尽＋给定 n 每档可达」检查（v8.1 L4）；T3——选章/入池/门控设计未经活性/闭环/层级检查（v8.1 L1/L2/L3）。本件＝lens 的**首批消费与清偿**：把盲测实证缺陷修在各自不可逆动作之前（T2 面板跑前、T3 spec 执行前、T1 行为面扩散前）。

r1.2 补充根因（价值门复核）：T1 的「单源」若不覆盖**谓词表达本身**（而非只覆盖常量与预算公式），就会允许门/评审/散文三处各自沿 ±1 边界漂移——#119 T2 的保守向差一（整千严一词）是**有意裁定**，不能被「共享单一谓词」抹平，只能被「同源两表达式＋关系测试」钉住。T2 的判据表缺陷在**推断口径未先于表格钉死**（Pearson 近似冒充 Spearman）与**执行工具不编码判据**（analyze.py 无档位映射）两层。T3 的缺陷在**选章信号来自被测判官且无外部门控/无零候选告警**，且与 #115 T2 holdout 的既有约束未对账。

## 1. 任务分解

### T1 · 谓词级单源＋门↔评审对齐性质测试（r1.2 重写）
- 单源模块（落点 `src/shenbi/gates/g4/chapter_drafting.py`，与 `TRANSITION_CAP_PER_1000` 同址、最小 import 面；plan 期若出现循环依赖改 `gates/shared.py`）导出**两个同源表达式**：
  - `transition_first_fail_count(wc: int) -> int = floor(CAP × max(wc, 1) / 1000) + 1`——门侧首个失败计数；与现行 `_density > CAP` **逐点等价**（含 wc=0 护栏：tc≥1 即失败）；
  - `transition_review_budget(wc: int) -> int = ceil(CAP × max(wc, 1) / 1000)`——评审侧预算（现行行为；整千 wc 处比门首个失败计数小 1 = #119 保守向裁定）。
  - **行为零变化是硬约束**：不接受把门侧改为 `ceil` 谓词（那会把 `density == CAP` 从 PASS 改为 FAIL，违反 #119 已裁定边界行为），也不接受把评审预算改为 `floor+1`（那会撤销整千保守向——floor+1 全区间替代案仍登记在 §3，不混入本件）。
- `review_checklist.py:391` 改为消费 `transition_review_budget(wc)`、删本地 `math.ceil` 与常量 import；门侧 `_check` 改为 `tc >= transition_first_fail_count(ctx.wc)`（或保留密度式并对函数做等价断言，plan 期定最小 diff；mf 报文形与密度显示不变）。
- **缓存传导**：缓存 JSON 增 `word_count` 字段；加载时用**当前函数**重算 `transition_budget`（CAP/公式变更自动生效，不再依赖人工 bump）；`version` 2→3（schema 变更）；既有断言 `version == 2` 的测试同步改 3（至多改常量面）。
- 性质测试（纯新增，落 `tests/property/gates/test_gate_invariants.py` 或新文件）：wc ∈ 0..30000（hypothesis）断言 `transition_review_budget(wc) ≤ transition_first_fail_count(wc)`；整千边界显式用例（wc=1000/3000/6000：budget 1/3/6 vs first_fail 2/4/7）。**test_kind=regression_guard**——现行实现已满足该不等式，无红相可烧，禁止伪装 tdd_red_green。
- 门侧 exact-cap PASS 测试（现存缺失面）：wc=3000、tc=3（density 恰等 CAP）→ PASS；tc=4 → FAIL（杀 `>`→`>=` 变异）。
- 源码面拼写副本纳入 pin：`tests/unit/gates/g4/test_transition_cap_single_source.py` 扩面——除 `X = 数值` 外，`src/` 内出现 `ceil(`/`floor(` 与 `TRANSITION_CAP_PER_1000` 同式引用且不在单源模块的，判红。
- 散文/文档同步（不带可漂移数值）：`skills/shenbi-review-group-craft/SKILL.md:237`、`skills/shenbi-chapter-drafting/anti-ai-reference.md:22` 改为「预算由框架注入（评审侧首个失败计数）；门侧首个失败计数在整千 wc 处比预算大 1（保守向）；勿自行计算」；`docs/framework/gates.md:61` 退役 `max(5, wc//1000)`/:931 表述，改指 `TRANSITION_CAP_PER_1000` 密度单源。
- 判据：`git grep -n "TRANSITION_CAP_PER_1000" src/` 仅命中单源模块及其消费方；扩面 grep 测试绿；性质测试绿；exact-cap PASS 测试绿；既有 re-pin/边界表零行为变化（至多改 import/version 面）；`just check` 全绿。
  - 已知边界：SKILL 散文不可机器执行——单源义务到「注入预算＋措辞不携带可漂移数值」为止；更强约束（散文 lint）另立项。

### T2 · prereg 判据表 r3 修复（跑前窗口）（r1.2 重写）
- `docs/research/2026-11-15-quality-external-anchor-prereg.md` 增 **r3 修正**节（评分仍未开始——与 r2 同一合法性前提：冻结前修正）：
  - **推断口径先钉死**：主分析 Spearman ρ＋**章×评人双层 bootstrap** 5000 次（评人测量误差入 CI）；解析可达域附表用 **Spearman 方差近似**（SE=1.06/√(n-3)，n=12）并显式标注「近似/保守下界（bootstrap 双层 CI 更宽，所需 ρ̂ 只会更高）」：CI 下限>0 需 ρ̂≳0.60、>0.2 需 ρ̂≳0.71；
  - 判据表重写为**单调穷尽划分**（声明 first-match 优先级）＋每档可达域算术附表：`ρ̂≥≈0.71 且 CI 下限>0.2`＝可作读者代理；`ρ̂≥≈0.60 且 CI 下限>0`＝弱代理（只作 rank）；`≈0.60>ρ̂ 或 CI 跨 0`＝不可作读者代理（撤定位）；**空白带 [≈0.60, ≈0.71) 设「证据不足/维持 shadow」档**；方向性预注册（期望 ρ>0）保留；
  - **主面板＝2 名未读过本书且未见判据表的读者**（作者按 README:18 盲评纪律已不可入主分析）；作者评人降为**敏感性分析单列**并披露纪律冲突；ICC 门槛维持 ≥0.5 但按 **ICC(2,2)**（k=2）重述；若用户能组织第三名读者（+2 人时），k=3 优先、评分前定死；
  - **阅读顺序定死**：自然序主臂＋随机序敏感性臂（执行包 order 文件按双臂重生成，key 不变）；「语境错配」入威胁声明，随机序 ρ 解读为下界；
  - **分层 2/5/5 的章位混杂入威胁声明**：低带 n=2 恰为最早两章（ch2/ch3），带×章位/时间不可分；报告如实报每带 n 与章号，不做带级推断；
  - **「92 次锚点比较」口径标注**：分母＝锚点判定行非章行；执行期以 #110 动机节原始口径核实，并记录与「32 条已评分行」叙述的差异（r1.2 复核实测 ~97 行/27 文件）；
  - `reports/external-anchor-20261115/analyze.py` 编入 first-match 判据映射（ρ̂×CI 形态→档位）与双层 bootstrap，使面板产出**机械落档**；T2 改动面＝docs＋analyze.py 小改动；
  - `#115:49` 的 r3 指针已在（#115 r2），本件只核验、不重写。
- 判据：机械划分检查——ρ̂∈{-1..1 步长 0.01}×CI 形态枚举验证每情形恰落一档（一次性脚本，不入 tests）；作者不在主分析路径；双臂/双层/近似标注在案；`just check` docs 面绿。

### T3 · #103 执行前补面（spec 修订 r2）（r1.2 重写）
- `2026-11-15-spec103-highlight-distill.md` 修订（`Status:` 加 `Revised 2026-12-02`）：
  - **选章**：median+5 → **窗口相对排名 top-1 ∧ 绝对下限（全书 running median，不得用 +5 悬于上界）∧ 资格集**；下限精确值由 #103 plan 在 [median, median+2] 内按当前分布附可达性算术定形；**零候选显式告警＋回退**：`highlight_selection_starved` WARN（带窗口/资格计数）＋本窗不选（沿用旧锚点），红测覆盖零候选路径；v2 零命中实证入动机；
  - **第四源**：改名「判官偏好源（shadow）」；默认 off；启用前置＝#115 外部锚定结论档位挂钩（prereg r3 判据表）；kill 条件回滚（ρ<0.3 → 本源停用、保持 shadow）；
  - **`#103:25` 处置定死**：**删除**其「ρ<0.3 → confidence 降为参考列」的放松条款（与本源 kill 方向相反，且外部锚失败不构成 confidence 不可用的理由）；confidence 合取项仅保留 judge-reliability 基率 >50% 触发；外部锚失败只处置第四源；
  - **与 `#115 T2` holdout 的裁决**：采用「每张手法卡注入前有 T3 外部确认」分支（holdout 分支与第四源定义不可兼容——第四源恰按同窗 resonance 分选章）；**#115 T2 若选 holdout 分支，则本源不得启用**（在 #103 文本中写死二择一语义）；
  - **资格集**：审计通过 ∧ 非修订中 ∧ 结构门过 ∧ 与当前草写章去重；**其 G4 红测属 #103 执行面，不在本件施工**——本件只写入义务与判据；
  - **配额上限（≤1/3）＋锚点血统代数登记**（防「锚点的后代」自繁殖）保留；§3 风险措辞同步改为「四缺陷＋门控＋防自繁殖」，消除「仅四缺陷」与配额/血统并存的矛盾；
  - **层级**：段级入池需段级可归因证据，否则降整章级锚点；
  - 修订处以 v8.1 L1-L5 逐问格式记录（lens 首批消费者示范）。
- INDEX 行状态同步（#103 → Design r2）＋依赖列加 `#120 T3`。
- 判据：每处修订可追溯盲测发现编号（①②③④）；`Status:` Revised 标记；INDEX 计数/状态同步；`tools/lint_invariant_coverage.py` 过。

## 2. 验收
1. T1-T3 判据全绿；
2. T1 行为差分＝零（性质测试＋exact-cap PASS 测试＋既有边界表；门/评审两侧判定逐点不变；缓存重算传导红测）；
3. T2 修复在人工面板启动前落地——若用户已组织面板，T2 改道为「跑后敏感性分析补节」并回价值门重裁；主面板人数/阅读序/推断口径在评分开始前定死；
4. T3 修订入账后 #103 方可被取队执行（INDEX 依赖标注）。

## 3. 风险与备选
- **T1 floor+1 替代案**（全区间精确对齐、消灭一字翻转）仍不混入——改变 #119 整千保守向裁定；本件以「同一模块两个同源表达式＋性质测试钉关系」实现单源；如做替代案须独立差分＋真实章回放验收；
- **T1 散文面边界**：SKILL/anti-ai-reference 的派生公式文本不可机器执行，只能靠措辞更新＋源码 grep 测试防副本；更强约束（散文/AST lint）登记后续候选；
- **T1 缓存 schema 变更**：version 2→3 使在飞缓存全部重算一次（26 个 v1 缓存本就会被 v2 门重算，成本一次）；
- **T2 与预注册冻结的张力**：r3 仍属「评分开始前」修正（与 r2 同前提），合法性成立；面板已启动则触发验收 3 改道；推断口径（Spearman＋双层 bootstrap）必须在评分前定死，不允许跑后挑选；
- **T2 主面板 k=2**：ICC(2,2) 比 k=3 更噪——门槛维持 0.5 但释义按 k=2，报告 CI；组织第三名读者可选（+2 人时）；
- **T3 修订面**：盲测四缺陷＋门控＋防自繁殖（配额/血统），不再扩；#103 其余面维持 r1 裁定；
- 执行顺序：T2（时间窗）→ T1（独立）→ T3；三 task 无相互依赖，单 PR 或分 PR 由 plan 期定。

## 4. 立项预答（价值门 ④⑤ 前置 · r1.2 同步）

**④ 博弈路径清单（假设修法全部实施，根因能否复发）**：
- T1：①第三处消费方再手写公式 → 源码面扩面 grep 测试＋散文措辞改「注入值，勿自算」；散文仍可能被 LLM 重算 → 已知边界（无可执行面，登记后续 lint）；②门侧绕开函数直改（`>`→`>=`）→ exact-cap PASS 测试（`density==CAP` 必须 PASS）；③缓存公式/CAP 传导断点 → 缓存存 wc、加载重算（CAP 变更自动生效）；④性质测试恒真（`ceil ≤ floor+1` 是数学恒等）→ 降级为 regression_guard，另以 exact-cap 与边界用例承担红相；⑤`docs/framework/gates.md:61` 文档漂移 → 同批清偿。
- T2：①判据表事后改写适配 → 预注册冻结纪律＋r3 日期戳＋`analyze.py` 编入映射（判定机械化，人工套档空间关闭）；②主面板被作者污染 → 作者出主分析＋README 纪律对齐（k=2 重述）；③低带 n=2 与章位混杂 → 威胁声明＋不做带级推断；④双层 bootstrap 与解析附表不一致 → 附表标注「保守近似下界」＋以 bootstrap 为实际 CI；⑤推断口径跑后挑选 → r3 内先钉死。
- T3：①#103 执行期绕过资格集 → 资格集写入 #103 判据＋其 G4 红测属执行面；②shadow 消费面零路由（#106 先例）＋默认 off；③`#103:25` 与新门控方向相反 → 删除放松条款，统一为「外部锚失败只停第四源」；④与 #115 T2 holdout 冲突 → 二择一写死；⑤零候选回退缺失 → `highlight_selection_starved` 事件＋回退红测；⑥「未触及」敷衍逐问回执 → v8.1 已定无逐问回执＝无效复核。

**⑤ 候选机制清单（buy-before-build）**：
- T1：`gates/shared.py` 既有 helper 位（章体口径单源，备选落点）；`tests/property/gates/test_gate_invariants.py` hypothesis 框架（复用）；`test_transition_cap_single_source.py` 既有 pin 范式（扩面）；`lint_threshold_reconciliation`（仅裕度对账，不覆盖谓词面——#119 已证，非替代）。
- T2：`reports/external-anchor-20261115/analyze.py`（既有分析脚本，升格编入判定映射）；#115 r2 L4 功率回执（已在，引用不重写）；#115:49 r3 指针（已在）。
- T3：#115 已含 holdout/外部锚定面——复用其结论作门控而非新建验证机制；告警先例＝`resonance_window_starved` WARN（#106）；资格集挂在既有 anchors 半操作化规则上而非并列新增第四源。

## 5. 价值门复核记录（r1.2 · 2026-12-02）

- 缺位主张反查（仓库根目录可直接执行；「空」=无输出）：
  - `grep -rn "first_failing" src/ tests/ tools/` → 空
  - `grep -rEn "range\([^)]*30000|for wc in" tests/` → 空
  - `comm -12 <(grep -rl "g4_chapter_drafting" tests/ | sort) <(grep -rl "review_checklist" tests/ | sort)` → 空（无同文件对齐测试）
  - `grep -nE "零候选|starved" docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md` → 空
  - `grep -nE "资格集|eligib" docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md` → 空（无资格集；「结构门」仅风险节 `:53`/`:55` 提及）
  - `grep -nE "分母|判定数|92" docs/research/2026-11-15-quality-external-anchor-prereg.md` → 空（分母口径全文未写；相关措辞仅 `:42`「多重比较」行）
- 面板未运行：`find reports/external-anchor-20261115 -type f -name "ratings-rater*.csv" ! -name "*template*"` 与 `-name "analysis.md"` 均空；目录仅 README/analyze.py/12 章/key/3×order/3×template；git 仅入库一次（`7a3bcace`）。
- v2 零命中：磁盘复核 `novel-xinghuo-vol1-v2-archived/truth/resonance_trend.md` n=10、median 84、max 88、sd 3.27 → median+5=89 零命中。
- 缓存：盘上 26 个 `review-checklist-*.json` 均 version=1（会被 v2 门重算）。
- `ls src/shenbi/gates/g4/` 无 `style_learning.py`；`grep -rn "self_reinforcement_suspect\|holdout" src/` → 空。
- `grep -nE "0\.3|0\.5|档|tier|decision" reports/external-anchor-20261115/analyze.py` → 仅 `:134` ICC 门槛行（0.5），无四档判定映射。
- 误引更正：`grep -rn "不同轴\|谓词多源" docs/` → 仅命中本 spec；`grep -n "残余" docs/superpowers/specs/archive/2026-11-21-spec119-post118-calibration-cleanup.md` → `:18` 仅变体名文件检测。
