# Spec #120 · 测量有效性清偿批（measurement-validity-repairs · T2/T3）：prereg 判据可达性修复＋#103 执行前补面

**日期**：2026-11-22｜ **系列**：v8.1 测量语义 lens 首批清偿｜ **状态**：Design（r1.7，2026-12-03 · 第 5 轮驳斥后接口修订）｜ **优先级**：🟠 P1

**拆分与用户裁定（2026-12-03）**：
- **T1 已拆出 → spec #127**（`2026-12-03-spec127-transition-predicate-single-source.md`，用户点名先 GO；已完结 PR #413+#414）。本文件 §1 T1／§2 验收 2／§3 T1 条目／§4 ④⑤ T1 条目／§5 T1 反查均为历史，施工以 #127 为准。
- **用户裁定（2026-12-03，专家团意见＋协调者 100% 亲验后；原「待裁定」五项全部落定）**：
  1. **T2 text_drift 处置 = A3 重抽样补章＋三档漂移规则**：`drift_material`（证据段缺失/场景级重写）→ 排除并按替换规则补章；`drift_minor`（个别句改写、证据段仍在）→ 保留＋披露；`unverifiable`（无 resonance 审计）→ 保留＋披露（低带 2/2 无锚，排除会消灭低带并致 ρ 膨胀 +0.12）。替换规则：同带、有审计、证据引文归一化存活、章号最近者；已验证替补：中带 ch15/ch17、高带 ch21/ch39（均证据 100% 存活；规则与 tie-break 见 r1.7）。**mtime 不作漂移判据**。
  2. **T2 ICC 规则 = B1＋B3**：主规则 ICC(2,2) 的 95% bootstrap CI 上限 <0.5 → 面板无效；点估计 <0.5 仅触发低信度敏感性附录（不作废）；ICC 输入矩阵钉死为 12×2、每格＝5 题原始分算术平均；ICC(2,2) 与 ICC(3,2) 并报；闸功效数披露（真 ICC 0.2→18.2%、0.3→15.8%、0.4→11.0%、0.5→6.3%、0.7→1.2%）。
  3. **T2 分层/选择偏差 = C5**：两评人配平读数序（rater1 章号升序、rater2 章号降序；场次趋势在面板均值中一阶抵消）；主 estimand 预注册为 12 章样本内 ρ（32 章外推仅 exploratory）；选择偏差量化入报告（样本/总体 sd 比 1.357，真 ρ=0.5/0.6/0.7 → E[样本 ρ̂] +0.09~+0.12）；分层 bootstrap 只作报告变体、不作偏差修正。
  4. **T3 holdout 分支 = D1＋接口补钉**：分支选择仍归 #115 plan；本件只钉两分支行为，并补钉「同窗口」定义（#115 plan 未落地前 holdout 不激活）、判官版本（`judge_version`；落地前不可计算则退化为「窗内全部已评分章」并披露）、零接线判据（`drafting reads`＋`OPTIONAL_READS` 双面）、冷启动零候选、资格集四谓词来源。
  5. **T2 可达性注记 = E1′ 先行＋模拟表延后**：文字注记先入 prereg（A≈28% 须带配置标签：「direct chapter 28.5%／direct double 13.2%／2/5/5 stratified double 27.8%」；`#115:14`「至多不否决」文案纪律入 prereg）；精确模拟表待 `analyze.py` r3 定稿后生成（参数化 n∈{10,11,12}，四维标注，脚本入库可复跑）。
- **跨项订正（本版一并落实）**：A 档恢复 prereg r2 的效应量合取项 **ρ̂≥0.5**（r1.4 CI-only 表删除未记录，记 supersession）；解析附表标注 **Fisher-z 空间**口径（`z=atanh(ρ̂)`，`SE_z=1.06/√(n−3)`），防止被误读为 ρ 空间的线性 SE。
- **执行期修订（非用户决策，恢复施工时直接做）**：`档位` 列 header 别名族（`confidence∪档位`，`tools/report_longitudinal.py:115` 现按 `confidence` 绑定）；§5「全仓（除本 spec）→ 空」宽口径措辞失实（窄口径 0／宽口径 210 行）；**资格集原语更正**：`is_pure_chapter` 仅文件名形态、`check_audit_starve_verdict` 仅饿死判定，均不覆盖「审计通过/非修订中/结构门过」——逐谓词来源见 §1 T3；NaN/全同分/tie-break 规则；选择偏差/赢家诅咒注记。

**动机证据**（2026-11-22 四臂盲测＋GLM 逐条亲验，底账 `docs/superpowers/meta-review-protocol.md` 头部；盲测材料=#106 r1 原文〔git `1ff91d2d`〕/#103 活跃文本/外部锚定 prereg/#119 T2）：
- **T1 面（三臂一致＋亲验证实）**：`src/shenbi/pipeline/review_checklist.py:362`（仅 import 常量 `TRANSITION_CAP_PER_1000`）＋`:391`（自算 `ceil(CAP×max(wc,1)/1000)`；「计数 ≥ 预算即 ERROR」的判定在**散文面** `skills/shenbi-review-group-craft/SKILL.md:237`，不在该代码块）vs `src/shenbi/gates/g4/chapter_drafting.py:1000-1001`（密度 `_density > CAP` FAIL）——「门 FAIL 章必不漏过评审」不变式依赖**两处独立维护的谓词表达**（门 `>` 密度 vs 评审 `≥` 计数）；另有**散文副本四处**（`skills/shenbi-chapter-drafting/anti-ai-reference.md:22`、`docs/framework/gates.md:61`、`docs/framework/style-directives.md:34`、`docs/framework/gate-calibration-proposals.md:64`〔历史「现状」栏〕）与 `review_checklist.py:388-390` 注释。全仓无 first-fail 函数、无门↔评审对齐性质测试（反查命令见 §5）。**r1.2 更正**：原「两次独立取的 wc 输入」已在 r1.1 自认不成立（`word_count_md` 调 `word_count_md_text`，同一函数族）；原引「#119 残余清单已登记『谓词多源三处不同轴』」经价值门复核为**误引**（#119 归档残余仅指变体名文件检测；grep 仅命中本 spec 自身），缺陷本身由本条证据独立成立。
- **T2 面（DS 算术＋GLM 复算吻合＋三臂一致）**：`docs/research/2026-11-15-quality-external-anchor-prereg.md:8`「32 条已评分行」vs 更好 0／相当 73／更差 19＝**92 次锚点判定**（分母口径未写；r1.2 复核：含比较词原始行 ~97 行来自 27 个审计文件——分母须以 #110 动机节原始口径核实）；判据表四档在 n=12 下**非划分**——Fisher-z 半宽 1.96/√9≈0.653：CI 下限>0 需 ρ̂>0.575、>0.2 需 ρ̂≈0.695（**r1.2 更正：Pearson 口径；prereg 声明 Spearman，秩相关方差近似 1.06/√(n-3)，对应阈值 ≈0.600／≈0.714，空白带更宽**）；0.3≤ρ<0.5 档 CI 必跨 0（与撤回档重叠、优先级未声明）、0.575≤ρ̂<0.695 三档皆不命中（无判定）、「可作读者代理」档实际门槛 ρ̂≈0.70；另：作者评人以 1/3 权重进面板均值与 ICC(2,k)（构念污染；**r1.2 复核：README:18 盲评纪律不得读判据表＋README:42「任一评人事前看到…→ 该评人全部评分作废」，作者写/读判据表，其评分按纪律不可入主分析**——且低 ICC 可被同一文档的设计选择机械触发→错误作废）；随机序阅读剥夺叙事语境（代入感/继续读意愿构念系统性衰减，未入威胁声明）；bootstrap 仅重抽章（评人测量误差当零、未按 2/5/5 分层）。**人工面板未运行**（r2 执行包就绪、$0 API、随用户组织）——修复窗口=跑前。
- **T3 面（四臂/三臂一致）**：`docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md:24`（median+5 选章）——①阈值悬于上界：**v1 实测 32 行 median 79/样本 sd 2.40（总体 sd 2.36）→ +5=+2.1σ**，命中 ch19/33/39（全书 running median 口径的 12 章窗计数 **0/1/1/1/0**；r1.3 更正：r1.2 误作窗内 median）；**v2 归档数据 10 行 median 84/最大 88 → +5=89 全书末零命中**（磁盘复核 `novel-xinghuo-vol1-v2-archived/truth/resonance_trend.md`，2026-12-02）——零候选失败已实证，且 `grep 零候选` 在 #103 全文零字；`skills/shenbi-style-learning/SKILL.md:267-289` 是**既有三源** anchors 规则（奔涌/金句/母题；r1.3 更正：r1.2 措辞易读作第四源已存在），#103:34 第四源「本窗共振分 top 章的段落优先进候选」尚未落地——②章级分→段级范文＝层级错位（生态谬误）；③入池无资格集（审计未过/修订中/结构门 FAIL 章可入池）；④「读者信号」命名与启用未以 #115 外部锚定结论为门控（#103:25 仅有一处**方向相反**的 ρ<0.3 放松条款：confidence 降为参考列；本源无回滚条款）。#103 现状 Design r1 未执行——修订在执行前落地即根因修复。

**触及的不变量维度**：情绪节奏、能力活性（弱关联——T3 修订 #103 的选章/注入面；T1 为门检单源纪律面、T2 为测量判据面，无叙事维度触面）

**r1.1 修订（2026-11-24 · 实现审计回写；动机锚点逐条复核全准）**：
- **T1 增补两项**（评测科学席实测，协调者重跑）：①**缓存版本未随公式 bump**——`src/shenbi/pipeline/review_checklist.py:105`（`version: int = 2`），#119 T2 改了预算公式却没动版本号（r1.2 复核：盘上活跃项目 26 个＋v2 归档 10 个＝36 个缓存均 version=1，会被现行 v2 门自动重算——**潜在缺陷，当前零实例**）；T1 改谓词时同步处置并补传导测试，见 r1.2 重写；②**整数边界差一**——wc 为 1000 的整数倍时评审预算比门少报一个（wc=3000：评审首个 ERROR 计数 3、门首个 FAIL 计数 4）。属 §3 已登记的 floor+1 替代案范围，本件维持行为零变化，r1.2 起把它写成显式用例。
- **T1 字数口径已核同源**：门侧 `word_count_md` 与评审侧 `word_count_md_text` 是同一函数族（正文 CJK 计数）——动机里「两次独立取的 wc 输入」不构成缺口，T1 范围足够。
- **T3 修订清单补一行**：`#103:25`（confidence=high 合取项自带第三个 ρ<0.3 回退条件）——本件全文未提 confidence。T3 改写 #103 时须一并处置这一行（r1.2 已定死处置：删除该放松条款并记录 supersession，见 §1 T3）。
- **T3 承接 #115 T4 第二条**：#115 原要改写 #103 的「anchors 第四源以 T3 结果为门」——该条由本件 T3 的「改名判官偏好源（shadow）＋启用前置挂钩 prereg r3 档位＋ρ<0.3 撤回条款」承接，#115 r2 已标注不再单独施工。
- **顺序**：T2（面板跑前窗口）时间敏感——本件在 INDEX 提到第 2 位，紧随 #121。

**r1.2 修订（2026-12-02 · 价值门 fresh-context 驳斥复核后重写；协调者逐条亲验）**：
- **T1 重写**：「门侧共享同一谓词表达」与「行为零变化」**算术互斥**——门首个失败计数=`floor(x)+1`，评审预算=`ceil(x)`，整千 wc 处恒差 1；任何单谓词二选一都改一侧行为。改为**同模块两个同源表达式**（first-fail 计数＋评审预算）＋性质测试钉不变量关系；补 exact-cap PASS 测试；缓存改为**存 wc、加载时用当前函数重算预算**（CAP/公式变更自动传导，不依赖人工 bump）；把源码面公式副本纳入 grep 测试，散文副本措辞同步。
- **T2 重写**：推断口径先钉死（Spearman ρ＋章×评人双层 bootstrap；解析附表用 Spearman 方差近似 1.06/√(n-3)，阈值 ≈0.600/≈0.714，显式标注为「所需 ρ̂ 的下界」）；作者按盲评纪律出主分析后主面板 k=2，ICC 门槛按 ICC(2,2) 重述；阅读顺序定死；分层 2/5/5 的章位混杂入威胁声明；`analyze.py` 编入 first-match 判据映射（面板产出机械落档）；删已完成的 #115:49 指针子项。
- **T3 重写**：`#103:25` 的 ρ<0.3 放松条款**删除**；与 `#115 T2` holdout 的冲突**二择一写死**；零候选告警/回退定事件名与红测义务；配额/血统保留并同步 §3 措辞；明确资格集 G4 红测属 #103 执行面、不在本件施工。
- **证据卫生**：删「#119 残余清单」误引；`≥` 定位改到 SKILL:237；「+1.5σ」限定到 v2（v1 为 +2.1σ）；补 v2 零命中实证与 README 盲评纪律矛盾。

**r1.3 修订（2026-12-02 · 第 1 轮驳斥后熔断、用户授权微修；只钉接口不扩面）**：
- **T2 判据表重排**：删除按 ρ̂ 区间的空白带（与弱代理档字面重叠、first-match 行序未写导致空白带多数不可达）→ 改为**按 CI 维度 keyed 的固定行序划分**（A: CI_low>0.2；B: 0<CI_low≤0.2；C: CI_low≤0 且 ρ̂≥0.60。D: CI_low≤0 且 ρ̂<0.60），逐情形恰落一档；解析阈值只入可达域附表、不作档界。
- **T2 ICC 规则**：点估计 <0.5 的假作废率过高（模拟：真 ICC 0.7 约 13-20%、真 0.6 约 31-35%）→ 改为「ICC(2,2) 的 95% bootstrap **CI 上限 <0.5** 才判面板无效；点估计仅披露」，`analyze.py` 补 ICC CI。
- **T2 单臂**：删除随机序臂（同一评人读双臂=记忆污染且 12 人时；不同评人=k 不足；「随机序为下界」不可识别）→ **自然序单臂**（章号升序）+ 章位/分数带混杂威胁声明；执行包 order/template/README/预算同步更新。
- **T3 第四源档位映射**：A→armed 候选（用户令＋#115 T2 约束）；B→shadow/rank-only；C→shadow；D→off（kill）。
- **T3 与 #115 T2 统一语义**：`highlight_playbook` 与第四源**同受** #115 T2 约束；holdout 分支下第四源不得启用、playbook 候选排除同窗已评章；per-card 分支的卡级机制归 #115 plan 定义，**不得把 12 章章级 T3 研究当卡级确认**；#115 T2 落地前两者均默认 shadow（产出可落盘、注入/路由零接线）。
- **T3 选章合取项补全**：非 `human_overridden`、`confidence=high`（按 :25 基率规则可降为参考列）、卷界卷 top-1 路径逐项保留。
- **T3 #110 T3 supersession 记录**：删除 `#103:25` 的 ρ<0.3 闸即取代 #110 T3 第二闸；基率 >50% 闸保留；基率 ≤50% 项目的行为变化如实登记。
- **T3 章级回退定义**：段级入池需段级可归因证据；否则降「章级取证、段级摘录」（仍 ≤300 字摘录，归因只到章级；anchors 格式不变）。
- **T1 补齐**：散文副本清单补 `style-directives.md:34`、`gate-calibration-proposals.md:64`、`review_checklist.py:388-390` 注释；源码 pin 扩面覆盖**不引常量的字面公式**（`ceil(…/1000)`、`max(5,…//1000)`）；wc=0 显式用例；v3 缓存缺 `word_count` → 重算（fail closed，禁默认 0）。
- **证据更正**：v1 窗计数 0/1/1/1/0；缓存 36（活跃 26＋v2 归档 10）；README:18＋:42 双引；sd 样本/总体并列；#115 L4 的 0.575 随 r3 失效加注；style-learning:267-289 仅为既有三源。

**r1.4 修订（2026-12-03 · 第三轮价值门 REWRITE 熔断后用户授权「只钉接口不扩面」；第三轮亲验记录在 progress.md）**：
- **T1 门侧消费方式钉死（二选一取 a）**：门 `_check_transitions` 判定改为 `tc >= transition_first_fail_count(ctx.wc)`（`_density` 仅保留用于 mf 报文与 density 显示，不再作谓词）；删除「或保留密度式并对函数做等价断言」分支——消除 first-fail 函数仅测试消费的 dead-wire 面。逐点等价已全枚举验证（wc 0..30000、tc 0..39 零反例）。
- **T1 测试复用**：不新起独立性质文件；在既有 `tests/unit/pipeline/test_review_checklist_precompute.py` 上扩写——保留其 999/1000/4999/6000/9000 边界表（wc=6000 tc=6 review ERROR vs gate PASS）与 `version == 2` 断言（改 3），新增 wc=0、exact-cap（wc=3000 tc=3 PASS/4 FAIL）与 wc∈0..30000 的 hypothesis 关系断言（`budget(wc) ≤ first_fail(wc)`）；`tests/property/gates/test_gate_invariants.py` 仅在既有文件不适合时启用。
- **T2 判据表证据规则重定义（未确认 ≠ 证伪）**：四档改为按 **CI_low 与 CI_high 两界**取值——A: `CI_low > 0.2` 可作读者代理；B: `0 < CI_low ≤ 0.2` 弱代理（只作 rank）；C: `CI_low ≤ 0 且 CI_high ≥ 0` 证据不足/维持 shadow（不撤定位）；D: `CI_high < 0` 不可作读者代理（撤定位，证据为负相关）。删除 r1.3 的 `ρ̂ ≥ 0.60` 档界（该界在解析 CI 下使 C 不可达，且把「未确认」误判为「证伪」——独立复算：ρ̂=0.60→CI_low≈+0.0006 落 B；真 ρ=0.6 时 r1.3 表判 D 约 50-65%）；`ρ̂` 仅作披露量。解析可达域附表按同一近似更新：A 需 ρ̂≳0.714、B 需 ρ̂∈(≳0.600, ≳0.714]、C 需 ρ̂∈[≳−0.600, ≳0.600]、D 需 ρ̂≲−0.600；附表措辞改为「所需 ρ̂ 的参考下界（bootstrap 通常更高、非必然）」，判定一律以 bootstrap CI 为准。
- **T2 ICC CI 变体钉死＋构念**：ICC(2,2) 在**原始评分矩阵**上计算（绝对一致构念）；95% CI 用**按章（subject）重抽的 percentile bootstrap 5000 次**（评人固定）——不得用章×评人双层重抽（k=2 时评人层仅 2 个 cluster，CI 上限≈1，面板无效闸永不点火）；z 标准化矩阵仅用于面板均值的相对排序披露，不作绝对构念、不支撑 #115 `quality_floor_abs` 绝对下限。
- **T2 rater 角色映射**：执行包新增 `roles.csv`（`rater_id,role`：author / main_rater / third_rater），README 与 `analyze.py` 读取；作者评人机械排除主分析、单列敏感性；无角色映射不得进入主分析。
- **T2 文本版本钉**：面板启动前对 12 章正文生成 SHA256 清单，与审计时点文本逐字核对（审计报告引文为锚；审计 mtime 早于章文的章如 ch19/ch2 必核）；不一致章标 `text_drift`，评分前按预注册规则处置（改用审计时点版本/排除/重评分），规则先于评分定死；prereg §3 的 void 条件扩到「评分时文本 ≠ 面板文本」。
- **T3 N15 悬空引用删除**：删除原「配额上限（≤1/3）＋锚点血统代数登记（防「锚点的后代」自繁殖）保留」句——#103 与全仓均无此条款（§5 反查），属误引；§3 风险措辞改「四缺陷＋门控」，不再宣称「防自繁殖」。
- **T3 N16 shadow 落点钉死**：判官偏好源（shadow）产出落 `style/judge_preference_shadow.md`；drafting contract **不读**该文件、style-learning anchors 候选池**不消费**；B/C 档候选不进 `style/anchors.md`；「注入/路由零接线」判据＝drafting reads 清单不含该文件；未来接线须另立 spec（#115 T2/T3 通过后用户裁定）。
- **T3 N17 holdout 窗口与零候选**：「同窗口」＝#115 T2 定义的 holdout 评分窗（非生产弧窗）；holdout 分支下第四源禁用、playbook 候选排除该窗内被同一判官版本评过的章；排除后候选为零 → `highlight_selection_starved` WARN＋本窗不产出（沿用旧卡），不得回退纳入已评章；per-card 分支的卡级机制归 #115 plan；分支选择仍按 #115:41「二选一，plan 期定，预注册」——本件只钉两分支下的行为（r1.3 修订语「二择一写死」更正为「两分支行为分别写死，分支选择归 #115 plan」）。
- **证据卫生**：§5 `max(5,` 反查摘要补 `gates.md:61`；T3 证据补 v2 归档 trend 用 `档位` 列（v1 用 `confidence`）——复用解析器须按 header-name 绑定，不绑列位。

**r1.6 修订（2026-12-03 · 用户裁定五项全落＋专家团三席亲验；T2/T3 定稿）**：
- **T2 判据表恢复 A 档效应量合取项**：A = `CI_low > 0.2` **且 `ρ̂ ≥ 0.5`**（恢复 prereg r2:37；r1.4 删合取项无 supersession 记录——实测真 ρ=0.35 时约 6.6% 落 A，会被误读「可作读者代理」）。附 supersession：r1.4 的 CI-only A 作废。
- **T2 解析附表口径明确化**：**Fisher-z 空间**（`z=atanh(ρ̂)`，`SE_z=1.06/√(n−3)`，n=12）：A 需 ρ̂≳0.714、B 需 ρ̂∈(≳0.600, ≳0.714]、C 需 ρ̂∈[≳−0.600, ≳0.600]、D 需 ρ̂≲−0.600；判定一律以 bootstrap CI 为准，附表仅参考下界。**该口径不许按「ρ 空间线性 SE」误读（那会得到 0.892/−0.692 的错误阈值——第四轮亲验已驳回该读法）。**
- **T2 读数序改配平（C5）**：rater1 章号升序、rater2 章号降序；删除 r1.4 的「双评人同自然序」。依据：样本内 position×overall Pearson 0.515/Spearman 0.629（**r1.7 更正：全样本 Spearman 应为 0.575；0.630 为剔 ch19 值**）；真 ρ=0.5 时 ±0.5 SD 场次趋势可把 E[ρ̂] 移到 0.225–0.628（A 档 1.9%–33.3%），配平后 0.478–0.484。报告须给 ±d 敏感界（d=±0.25/±0.5），禁把带级差异作因果解释。
- **T2 estimand 预注册**：主分析＝12 章样本内 ρ（不外推）；prereg:64 的「全 32 章外推说明」降级为 exploratory；选择偏差量化（sd 比 1.357；真 0.5/0.6/0.7 → E[样本 ρ̂] +0.09~+0.12；真 0 无偏）入报告。
- **T2 ICC 矩阵层级与双构念**：ICC 输入＝12×2、每格＝5 题原始分算术平均；ICC(2,2)（绝对一致）与 ICC(3,2)（一致性）并报；z 矩阵仅作排序披露；B3 点估计<0.5 敏感性附录；闸功效数披露（CI 上限规则 真 ICC 0.2→18.2%、0.3→15.8%、0.4→11.0%、0.5→6.3%、0.7→1.2%；点估计规则 0.7→19.5%）。
- **T2 文本版本钉改三档＋A3 替换**：删除「改用审计时点版本」；**mtime 不作判据**（ch19 pre-rev 与正文 SHA256 全同；9 个有审计样本章文 mtime 全部晚于审计）；三档规则与替换规则见头部用户裁定 1；面板文本＝`reports/external-anchor-20261115/chapters/item-*.md`（已入库 `7a3bcace`），SHA256 归一化（CRLF/尾空白/尾换行；ch31 仅差尾换行，raw 会假阳）。
- **T2 作者角色**：按 prereg:46 作废规则，作者评分**不入主分析、不入任何推断性附表**；`roles.csv` 只登记 main_rater/third_rater；author 行整行排除（不单列敏感性——构念污染不入结论）。
- **T2 执行包**：order/template 按配平序重生成；README 更新（k=2、roles.csv、文本版本清单、scores-snapshot、预算 6 人时）；analyze.py 参数化 k、双层 bootstrap、ICC CI（原始矩阵＋subject 重抽）、first-match 档位映射、scores-snapshot 读取；**scores-snapshot.csv 冻结预测变量**（分析不读实时 trend）。
- **T2 模拟表（Item 5）**：先落文字注记（A≈28% 带配置标签、至多不否决入 prereg）；精确表待 analyze.py r3 定稿后生成（n∈{10,11,12}、四维标注、脚本入库）。
- **T3 接口补钉**：见头部用户裁定 4（窗口定义/判官版本/零接线双面/冷启动/资格集来源）。
- **证据更正（三席亲验）**：ch12/ch16 硬漂移（证据引文 0/4，场景级重写）；ch19 仅 1 句改写（证据列 6/6 存活）；ch49 1/7 证据行改写；ch1/2/3 无 resonance 审计（低带 2/2 无锚）；面板包 11/12 与现章字节同、ch31 差 1 尾换行；执行包 16 项接口缺口（roles.csv/k/ICC CI/原始矩阵/档位映射/配平序/SHA256/void/四维/双层 bootstrap/表头绑定/冻结 checksum/匿名副本/隔离/gitignore/预算）。

**r1.7 修订（2026-12-03 · 价值门第 5 轮 fresh-context 驳斥后；8 项 must-fix＋Important 全落）**：
- **判据表划分修复（M2）**：A=`CI_low>0.2 且 ρ̂≥0.5`；**B=`CI_low>0 且非 A`**（覆盖 0<CI_low≤0.2 与 CI_low>0.2 且 ρ̂<0.5）；C=`CI_low≤0 且 CI_high≥0`；D=`CI_high<0`。first-match A→B→C→D 穷举无空洞（bootstrap 非对称 CI 下 `CI_low>0.2 且 ρ̂<0.5` 可达）。
- **阅读序相关值更正**：全 12 章 position×overall **Pearson 0.515 / Spearman 0.575**（scipy 并列秩修正）；0.630 是剔 ch19 的 Spearman——r1.6 误把剔章值写成全样本值，本版更正（模拟结论不变：±0.5 SD 趋势仍可把 E[ρ̂] 移到 0.225–0.628）。
- **盲评包去盲化修复（M1）**：reader-facing 副本剥 `# 第N章` 标题与 PRE/POST/META 自检块（框架工件，非读者交付形态；原 prereg「不剥」以交付形态为由，事实错误——交付形态不含自检块）；`key.csv` 移出 rater 包（分析者目录）；rater 包只含 reader 副本/order/template；加 grep 负测（无 `# 第`、无 META、无 key）。
- **ICC 低信度接线（M3）**：ICC 点估计<0.5 → 档位仅披露、第四源**封顶 shadow**（不进 armed）；CI 上限<0.5 → 面板无效、不输出档位、第四源 **off**。
- **T3 资格集加文本版本谓词（M4）**：加「审计证据引文在当前章归一化存活（含省略号/／分段）」；**ch12 必须排除**（window 1-12 top-1、overall 81、verdict 通过，但证据引文 0/4）。
- **四谓词来源钉死（M5）**：审计通过＝`match_verdict_scoped=="通过"`（`src/shenbi/gates/g4/verdict_fence.py`）＋`check_audit_starve_verdict` 无饿死；去重＝`bundle_chapters`（`chapter_loop.py:1528`）；结构门过＝`ChapterStatus.COMPLETE`＋`steps_done` 含必检步骤（**禁拿 per-skill G4 marker 当章级门**——`gate-markers/` 是 per-skill 文件；ch41 status=pending 须回填）；非修订中＝`IN_PROGRESS`＋`pending_re_dispatches`/`revision_count` 组合披露。
- **第四源三态统一（M6）**：`off`（面板前/无档位/D）→ `shadow`（有档位且 #115 T2 未落地；产出可落盘、零接线）→ `armed`（#115 T2 落地＋A 档＋用户令）；删除「默认 off」与「默认 shadow」并列矛盾。
- **层级条更正（M7）**：shadow/playbook 格式不变（非 anchors.md）；第四源从 style-learning anchors 移出（候选池不消费）；playbook 卡新增 `归因层级` 字段（结构/节奏/语言三层）。
- **阅读序威胁补强（M8）**：rater2 倒序 = 逆叙事语境（q1「继续读意愿」语义受损、场次趋势与叙事语境交换）；报告须给每评人描述统计、q1 单列警示、±d 敏感界。
- **Important 落实**：预算改「2 名主评人×12 章×10 分钟（4h）＋组织/清洗 2h＝6h」（作者不参与评分，不再计 3 人）；A 档落档率配置澄清（本设计 2/5/5 stratified double 含选择膨胀＝**27.8%**；direct double 13.2% 是 SRS 配置；direct chapter 28.5%）；替换样本（预计 ch16→ch15、ch12→ch21）的 sd 比/E[ρ̂] 在 r3 重算并披露（禁沿用原样本 1.357）；替换候选池扩为 mid ch15/ch17、high ch21/ch39（均证据 100% 存活）。
- **⑤ 既有机制补列**：`tools/judge_reliability.py:215 anchor_position_counts`（92 分母实测，可直接复用）、`match_verdict_scoped`、`bundle_chapters`、`ChapterStatus.COMPLETE`/`steps_done`（四项均 ≥60% 覆盖，升格既有而非新建）。

---

## 0. 根因

三个工件都定型于 v8.1 测量语义 lens 之前（PR #383，2026-11-22），且各自缺一道当时不存在的机制：T1——「单源」义务在 #119 T2 被执行为**常量级**，谓词与输入不在义务面（v8.1 L1「单源须覆盖谓词与输入」正是补此）；T2——预注册判据表未经「分支互斥穷尽＋给定 n 每档可达」检查（v8.1 L4）；T3——选章/入池/门控设计未经活性/闭环/层级检查（v8.1 L1/L2/L3）。本件＝lens 的**首批消费与清偿**：把盲测实证缺陷修在各自不可逆动作之前（T2 面板跑前、T3 spec 执行前、T1 行为面扩散前）。

r1.2/r1.3 补充根因（价值门复核）：T1 的「单源」若不覆盖**谓词表达本身**（而非只覆盖常量与预算公式），就会允许门/评审/散文三处各自沿 ±1 边界漂移——#119 T2 的保守向差一（整千严一词）是**有意裁定**，不能被「共享单一谓词」抹平，只能被「同源两表达式＋关系测试」钉住。T2 的判据表缺陷在**推断口径未先于表格钉死**（Pearson 近似冒充 Spearman）、**档界按 ρ̂ 区间写而非按 CI 维度写**（字面重叠）与**执行工具不编码判据**（analyze.py 无档位映射）。T3 的缺陷在**选章信号来自被测判官且无外部门控/无零候选告警**，且与 #115 T2 holdout 的既有约束未对账。

## 1. 任务分解

### T1 · 谓词级单源＋门↔评审对齐性质测试（已拆出 → #127；以下仅历史，本文件不再施工）
- 单源模块（落点 `src/shenbi/gates/g4/chapter_drafting.py`，与 `TRANSITION_CAP_PER_1000` 同址、最小 import 面；plan 期若出现循环依赖改 `gates/shared.py`）导出**两个同源表达式**：
  - `transition_first_fail_count(wc: int) -> int = floor(CAP × max(wc, 1) / 1000) + 1`——门侧首个失败计数；与现行 `_density > CAP` **逐点等价**（含 wc=0 护栏：tc≥1 即失败）；
  - `transition_review_budget(wc: int) -> int = ceil(CAP × max(wc, 1) / 1000)`——评审侧预算（现行行为；整千 wc 处比门首个失败计数小 1 = #119 保守向裁定）。
  - **行为零变化是硬约束**：不接受把门侧改为 `ceil` 谓词（那会把 `density == CAP` 从 PASS 改为 FAIL），也不接受把评审预算改为 `floor+1`（撤销整千保守向——floor+1 全区间替代案仍登记在 §3，不混入本件）。
- `review_checklist.py:391` 改为消费 `transition_review_budget(wc)`、删本地 `math.ceil` 与常量 import；`:388-390` 注释同步改指新函数；门侧 `_check_transitions` 判定改为 `tc >= transition_first_fail_count(ctx.wc)`（`_density` 仅保留用于 mf 报文与 density 显示；mf 报文形与密度显示不变）。
- **缓存传导**：缓存 JSON 增 `word_count` 字段；加载时用**当前函数**重算 `transition_budget`（CAP/公式变更自动生效，不依赖人工 bump）；`version` 2→3（schema 变更）；**v3 缓存缺 `word_count` → 视为旧格式重算（fail closed，禁止默认 0 静默算出 budget=1）**；既有断言 `version == 2` 的测试同步改 3（至多改常量面）。
- 性质/边界测试（r1.4：复用既有文件，不新起独立性质文件）：在 `tests/unit/pipeline/test_review_checklist_precompute.py` 上扩写——保留既有 999/1000/4999/6000/9000 边界表（含 wc=6000→budget 6、tc=6 review ERROR vs gate PASS 的保守向注记）与 `version == 2` 断言（改 3），新增 **wc=0 显式用例**（budget=1、first_fail=1——`max(wc,1)` 护栏被误删时此用例必红）与 wc∈0..30000（hypothesis）的 `transition_review_budget(wc) ≤ transition_first_fail_count(wc)` 关系断言。**test_kind=regression_guard**——现行实现已满足不等式，无红相可烧，禁止伪装 tdd_red_green。`tests/property/gates/test_gate_invariants.py` 仅在既有文件不适合时启用。
- 门侧 exact-cap PASS 测试（落既有 `tests/unit/gates/g4/test_transition_cap_single_source.py`，与 `test_density_caliber_recaptured` 同文件扩写）：wc=3000、tc=3（density 恰等 CAP）→ PASS；tc=4 → FAIL（杀 `>`→`>=` 变异）。
- 源码面 pin 扩面（`tests/unit/gates/g4/test_transition_cap_single_source.py`）：
  - `X = 数值` 赋值副本仅允许单源模块；
  - **不引常量的字面公式**：`src/` 内 `ceil(` 行含 `/ ?1000`、或 `max(5,` 与 `// ?1000` 同式（白名单：单源模块与新函数；已退役注释按 plan 白名单显式登记）→ 判红。
- 散文/文档同步（不带可漂移数值）：`skills/shenbi-review-group-craft/SKILL.md:237`、`skills/shenbi-chapter-drafting/anti-ai-reference.md:22` 改为「预算由框架注入（评审侧首个失败计数）；门侧首个失败计数在整千 wc 处比预算大 1（保守向）；勿自行计算」；`docs/framework/gates.md:61`、`docs/framework/style-directives.md:34`、`docs/framework/gate-calibration-proposals.md:64`（其「现状」栏标注已退役/改指密度单源）同步。
- 判据：`git grep -n "TRANSITION_CAP_PER_1000" src/` 仅命中单源模块及其消费方；扩面 grep 测试绿；性质测试（含 wc=0）绿；exact-cap PASS 测试绿；缓存缺字段重算测试绿；既有 re-pin/边界表零行为变化（至多改 import/version 面）；`just check` 全绿。
  - 已知边界：SKILL 散文不可机器执行——单源义务到「注入预算＋措辞不携带可漂移数值」为止；更强约束（散文 lint）另立项。

### T2 · prereg 判据表 r3 修复（跑前窗口）（r1.2 重写，r1.3 钉接口，r1.4 证据规则/ICC/roles/版本钉，r1.6 用户裁定五项落地）
- `docs/research/2026-11-15-quality-external-anchor-prereg.md` 增 **r3 修正**节（评分仍未开始——与 r2 同一合法性前提：冻结前修正）：
  - **推断口径先钉死**：主分析 Spearman ρ＋**章×评人双层 bootstrap** 5000 次（k=2 时评人层 cluster 仅 2 个、重抽组合 4 种——如实标注 CI 粗糙性）；解析可达域附表用 **Fisher-z 空间**（`z=atanh(ρ̂)`，`SE_z=1.06/√(n−3)`，n=12）：A 需 ρ̂≳0.714、B 需 ρ̂∈(≳0.600, ≳0.714]、C 需 ρ̂∈[≳−0.600, ≳0.600]、D 需 ρ̂≲−0.600（解析参考值，非判定）；**附表是「所需 ρ̂ 的参考下界（bootstrap 通常更高、非必然）」而非接受阈值——判定一律以 bootstrap CI 为准**；**禁止按 ρ 空间线性 SE 复算（会得到 0.892/−0.692 的错误阈值）**；
  - **判据表（固定行序，first-match，逐情形恰落一档）**：记 **`CI_low`/`CI_high` ＝主分析 Spearman ρ 的 95% 置信区间下限/上限（章×评人双层 bootstrap）**，**`ρ̂` ＝ Spearman 点估计（披露＋A 档效应量门槛）**；下表只按 CI 两界取值（ICC 前置按 ICC(2,2) 的 95% bootstrap CI）：
    0. **ICC 前置**：ICC(2,2) 的 95% bootstrap **CI 上限 <0.5** → 面板无效（点估计仅披露；`analyze.py` 补 ICC CI）；**点估计 <0.5 → 低信度敏感性附录（不作废、结论降级为仅披露）**；**闸功效数须披露**：CI 上限规则 真 ICC 0.2→18.2%、0.3→15.8%、0.4→11.0%、0.5→6.3%、0.7→1.2%；点估计规则 真 0.7→19.5%；
    1. **可作读者代理**：CI_low > 0.2 **且 ρ̂ ≥ 0.5**（恢复 prereg r2:37 效应量合取项；r1.4 CI-only 表删除未记录——记 supersession）；
    2. **弱代理（只作 rank）**：**CI_low > 0 且非 A**（覆盖 0<CI_low≤0.2 与 CI_low>0.2 且 ρ̂<0.5；r1.7 补划分空洞）；
    3. **证据不足/维持 shadow**：CI_low ≤ 0 且 CI_high ≥ 0（**不撤定位**——未确认 ≠ 证伪）；
    4. **不可作读者代理（撤定位）**：CI_high < 0（证据为**负相关**）。
    （档界只按 CI 两界；删除 r1.3 的 `ρ̂ ≥ 0.60` 档界——该界在解析 CI 下使 C 不可达且把「未确认」误判为「证伪」（独立复算：ρ̂=0.60→CI_low≈+0.0006 落 B；真 ρ=0.6 时 r1.3 表判 D 约 50-65%）。A 档的 ρ̂≥0.5 是**效应量门槛**，与 CI 双界并用。）
  - **主面板＝2 名未读过本书且未见判据表的读者**；作者按 README:18 纪律＋README:42 作废规则**不入主分析、不入任何推断性附表**（不单列敏感性——构念污染不入结论）；执行包新增 `roles.csv`（`rater_id,role`：main_rater / third_rater；author 行存在即整行排除）；ICC(2,2) 在**原始评分矩阵**上计算（12×2，每格＝该评人对该章 5 题原始分的算术平均；非单题、非 z 标准化），95% CI 用**按章（subject）重抽**的 percentile bootstrap 5000 次（评人固定；禁章×评人双层——k=2 时上限≈1 永不点火）；**ICC(2,2)（绝对一致）与 ICC(3,2)（一致性）并报**；z 标准化矩阵仅用于面板均值的相对排序披露；k=2 的含义写明；若用户组织第三名读者（+2 人时），k=3 须评分前定死并重述 ICC(2,3)——**k=3 对 A 档功效仅 +1.3pp，不建议为此加人时**；
  - **阅读顺序＝配平读数序（C5，r1.6）**：rater1 章号升序、rater2 章号降序（样品 1,2,3,9,12,16,19,29,31,41,45,49；若 k=3 第三评人顺序评分前定死）；**场次趋势在面板均值中一阶抵消**。依据：样本内 position×overall Pearson 0.515/Spearman 0.575（全 12 章，scipy 并列秩修正；0.630 为剔 ch19 值）；真 ρ=0.5 时 ±0.5 SD 场次趋势可把 E[ρ̂] 移到 0.225–0.628（A 档 1.9%–33.3%），配平后 0.478–0.484。**威胁声明**：章位/分数带混杂仍在，报告如实报每带 n 与章号，不做带级推断、不声称无顺序效应；报告须给 ±d 敏感界（d=±0.25/±0.5）；
  - **estimand 预注册（r1.6）**：主分析＝**12 章样本内 ρ**（不外推至全书）；prereg:64 的「全 32 章外推说明」降级为 exploratory；选择偏差量化入报告（样本/总体 sd 比 1.357；真 ρ=0.5/0.6/0.7 → E[样本 ρ̂]=0.581/0.676/0.766，偏高 +0.09~+0.12；真 0 无偏）；加权估计量仅作敏感性；
  - **「92 次锚点比较」口径标注**：分母＝锚点判定行非章行；执行期以 #110 动机节原始口径核实，并记录与「32 条已评分行」叙述的差异（r1.2 复核实测含比较词 ~97 行/27 文件）；
  - **文本版本与漂移三档（r1.6）**：以 resonance 审计「证据」列引文逐句覆核（归一化：去空白/标点，『』=「」）；**mtime 不作判据**（实证：ch19 pre-rev 与正文 SHA256 全同、mtime 差 16 天；9 个有审计样本章文 mtime 全部晚于审计——按 mtime 字面规则会一次作废 9 章）。三档：`drift_material`（被判分维度的审计证据段缺失/场景级重写：ch12/ch16 证据引文 0/4）→ 排除并按替换规则补章；`drift_minor`（个别句改写、证据段仍在：ch19 1 句、ch49 1/7 证据行）→ 保留＋披露；`unverifiable`（无 resonance 审计：ch1/2/3，含低带 2/2）→ 保留＋披露（排除会使低带消失、ρ 膨胀 +0.12）。**替换规则（A3）**：同带、有 resonance 审计、证据引文归一化存活（含省略号/／分段）、章号最近者（距离相同取较小章号）；已验证候选：中带 ch15（4/4）/ch17（6/6）、高带 ch21（3/3）/ch39（10/10）；预计替换 ch16→ch15、ch12→ch21；替换集与三档判定在面板启动前定死并入 r3；**替换后 sd 比/E[ρ̂] 重算**（禁沿用原样本 1.357）。面板文本＝`reports/external-anchor-20261115/chapters/item-*.md`（已入库 `7a3bcace`）；SHA256 **归一化**（CRLF→LF、去尾随空白/尾换行；ch31 仅差尾换行，raw 会假阳）；**void 条件**：评分时面板文本 ≠ 启动时快照 → 该章作废；作废 ≥3 或 n<10 → 研究暂停（r3 写死）；
  - **scores-snapshot（r1.6）**：面板启动时冻结 `scores-snapshot.csv`（chapter, overall, confidence, human_overridden, 快照时间）；`analyze.py` 只读快照，不读实时 `truth/resonance_trend.md`（防取数后重评静默改变预测变量）；
  - **执行包同步**：`reports/external-anchor-20261115/` 的 order/template 按配平序重生成、README 更新（纪律引用、k=2、`roles.csv`、文本版本清单、scores-snapshot、预算 6 人时＝2 名主评人×12 章×10 分钟（4h）＋组织/清洗 2h）；**reader 副本剥 `# 第N章` 标题与 PRE/POST/META**（框架工件非交付形态）；**`key.csv` 移出 rater 包**（分析者目录）；rater 包只含 reader 副本/order/template，加 grep 负测（无 `# 第`、无 META、无 key）；`analyze.py` 参数化 k（现硬编码 3）、双层 bootstrap、ICC CI（原始矩阵＋subject 重抽）、first-match 档位映射（面板产出**机械落档**）、scores-snapshot 读取；
  - **#115 L4 注记（r1.6）**：`#115:14` 的 0.575 数字按 r3 新阈值失效，引用以本表为准；**「面板结论至多是『不否决』」文案纪律入 prereg**；**A≈28% 必须带配置标签**（真 ρ=0.6：**本设计＝2/5/5 stratified double 含选择膨胀 27.8%**；direct double 13.2% 为 SRS 配置；direct chapter 28.5%；引用必须带配置）；**四维钉死**（bootstrap 变体＝主分析双层、ICC 单层；抽样设计＝2/5/5＋A3 替换；ICC 矩阵层级＝12×2 五题复合原始分；A 档合取项＝ρ̂≥0.5）在 r3 写死，评分后不得切换；
  - `#115:49` 的 r3 指针已在（#115 r2），本件只核验、不重写。
- 判据：机械划分检查——ρ̂∈{-1..1 步长 0.01}×(CI_low,CI_high) 形态枚举（CI_low≤CI_high；覆盖 A: 下限>0.2 且 ρ̂≥0.5／B: 下限>0 且非 A／C: 下限≤0 且上限≥0／D: 上限<0）验证每情形恰落一档，且 ICC 前置先判（一次性脚本，不入 tests）；四档均可达（A/D 需真效应较大：真 ρ=0.6 的 A 档 13.2–28.5% 视配置）；作者不在主分析路径（`roles.csv` 机械排除）；配平序/ICC CI（原始矩阵＋subject 重抽）/文本版本三档清单/scores-snapshot/近似「参考下界」标注/执行包同步在案；`just check` docs 面绿。

### T3 · #103 执行前补面（spec 修订 r2）（r1.2 重写，r1.3 钉接口，r1.4 钉 shadow 落点/窗口/删除悬空引用）
- `2026-11-15-spec103-highlight-distill.md` 修订（`Status:` 加 `Revised 2026-12-02`）：
  - **选章合取项（完整保留）**：资格集（审计通过 ∧ 非修订中 ∧ 结构门过 ∧ 与当前草写章去重）∧ **非 `human_overridden`** ∧ **`confidence=high`**（按 `#103:25` 基率规则可降为参考列）∧ overall ≥ **截至当前窗的全书 running median**（绝对下限，不得用 +5 悬于上界）→ 窗内 top-1 by overall；**卷界卷 top-1 路径保留（同合取项）**；下限精确值由 #103 plan 在 [median, median+2] 内按当前分布附可达性算术定形；**零候选显式告警＋回退**：`highlight_selection_starved` WARN（带窗口/资格计数）＋本窗不选（沿用旧锚点），红测覆盖零候选路径；v2 零命中实证入动机；
  - **第四源**：改名「判官偏好源（shadow）」；**三态（r1.7）**：`off`（面板前/无档位/D）→ `shadow`（有档位且 #115 T2 未落地；产出可落盘、零接线）→ `armed`（#115 T2 落地＋A 档＋用户令）；**档位→启停映射**（以 prereg r3 档为准）：A 可代理 → armed 候选（用户令＋#115 T2 约束）；B 弱代理 → shadow/rank-only（可作排序参考，不路由进 drafting）；C 证据不足 → shadow；D 不可代理 → off（kill 停用）；**shadow 落点＝`style/judge_preference_shadow.md`**——drafting contract 不读、style-learning anchors 候选池不消费（B/C 候选不进 `style/anchors.md`）；**「注入/路由零接线」判据＝`drafting reads` 清单与 `dispatch_helper.OPTIONAL_READS["shenbi-chapter-drafting"]` 双面均不含该文件**（r1.6：`OPTIONAL_READS` 是第二注入路径，须加负向测试）；未来接线须另立 spec（#115 T2/T3 通过后用户裁定）；
  - **`#103:25` 处置定死**：**删除**其「ρ<0.3 → confidence 降为参考列」的放松条款；confidence 合取项仅保留 judge-reliability 基率 >50% 触发；外部锚失败只处置第四源；**显式记录 supersession：本处置取代 #110 T3 第二闸**；基率 ≤50% 项目的行为变化（外部锚失败不再降 confidence）如实登记；
  - **与 `#115 T2` holdout 的统一语义**：`highlight_playbook` 与第四源**同受 #115 T2 约束**（其约束面本就覆盖 `highlight_playbook` 与 `style/anchors.md`）：**「同窗口」＝#115 plan 预注册的 holdout 评分窗（非生产弧窗）；#115 plan 落地前 holdout 分支不激活（两者均 shadow）**；holdout 分支下第四源（定义即同窗评分选章）不得启用、playbook 候选须排除该窗内被同一判官版本评过的章；**排除后候选为零 → `highlight_selection_starved` WARN＋本窗不产出（沿用旧卡），不得回退纳入已评章**；per-card T3 确认分支的**卡级机制归 #115 plan 定义**——不得把 12 章章级 T3 研究当卡级确认；#115 T2 落地前两者均默认 shadow（有档位时；无档位即 off；产出可落盘、注入/路由零接线）；分支选择仍按 #115:41「二选一，plan 期定，预注册」——本件只钉两分支下的行为（r1.3 修订语「二择一写死」更正为「两分支行为分别写死，分支选择归 #115 plan」）；
  - **资格集**：审计通过 ∧ 非修订中 ∧ 结构门过 ∧ 与当前草写章去重；**其 G4 红测属 #103 执行面，不在本件施工**——本件只写入义务与判据；**四谓词来源逐一点名（r1.7）**：审计通过＝`match_verdict_scoped=="通过"`（`src/shenbi/gates/g4/verdict_fence.py`）＋`check_audit_starve_verdict` 无饿死（`src/shenbi/pipeline/llm_output_integrity.py:405`）；**另加文本版本谓词**：审计证据引文在当前章归一化存活（含省略号/／分段）——ch12 必须排除（window 1-12 top-1、81/通过，但证据 0/4）；非修订中＝章状态非 `IN_PROGRESS`，且 `pending_re_dispatches` 为空、`revision_count` 稳定（组合判定并披露）；结构门过＝`ChapterStatus.COMPLETE`＋`steps_done` 含必检步骤（**禁拿 per-skill G4 marker 当章级门**——`gate-markers/` 是 per-skill 文件；ch41 status=pending 须回填）；与当前草写章去重＝`bundle_chapters`（`chapter_loop.py:1528`）；
  - **接口补钉（r1.6）**：**判官版本**——`truth/resonance_trend.md` 无版本列、审计无模型字段（`grep model` 0），「同一判官版本」当前不可计算；#115 T2 落地前 holdout 排除集退化为「该窗内所有已评分章」并披露，落地时补 `judge_version`（发布批次＋#123 T1 边界）；**冷启动零候选**——首窗零候选不读旧卡（不存在），写空 shadow＋`highlight_selection_starved` WARN，红测覆盖首次运行；
  - **（r1.4 删除）原「配额上限（≤1/3）＋锚点血统代数登记（防「锚点的后代」自繁殖）保留」句**——`#103` 与全仓均无此条款（§5 反查），属误引；不再宣称「防自繁殖」；§3 风险措辞同步改「四缺陷＋门控」；
  - **层级**：段级入池需段级可归因证据；否则降「**章级取证、段级摘录**」——仍输出 ≤300 字摘录，但归因证据只到章级（不声称段级可归因；**shadow/playbook 格式不变**——第四源从 style-learning anchors 移出、候选池不消费；playbook 卡新增 `归因层级` 字段（结构/节奏/语言三层））；
  - 修订处以 v8.1 L1-L5 逐问格式记录（lens 首批消费者示范）。
- INDEX 行状态同步（#103 → Design r2）＋依赖列加 `#120 T3`。
- 判据：每处修订可追溯盲测发现编号（①②③④）；`Status:` Revised 标记；INDEX 计数/状态同步；`tools/lint_invariant_coverage.py` 过；shadow 文件不在 `drafting reads` 清单与 `OPTIONAL_READS["shenbi-chapter-drafting"]`（双面负向测试）；holdout 零候选回退有事件名与红测义务；窗口定义/判官版本/冷启动/文本版本谓词四补钉在案；分支选择归 #115 plan（#115:41）在案。

## 2. 验收
1. T2/T3 判据全绿（T1 已拆至 #127，PR #413+#414 完结，不在本件验收面）；
2. ~~T1 行为差分＝零~~（已由 #127 交付）；
3. T2 修复在人工面板启动前落地——若用户已组织面板，T2 改道为「跑后敏感性分析补节」并回价值门重裁；主面板人数/配平读数序/estimand/推断口径/ICC 矩阵层级与双构念/`roles.csv` 角色映射/文本版本三档清单/scores-snapshot/reader 副本去盲与 key 隔离在评分开始前定死；
4. T3 修订入账后 #103 方可被取队执行（INDEX 依赖标注；分支选择仍归 #115 plan）。

## 3. 风险与备选
- **T1 floor+1 替代案**（全区间精确对齐、消灭一字翻转）仍不混入——改变 #119 整千保守向裁定；本件以「同一模块两个同源表达式＋性质测试钉关系」实现单源；如做替代案须独立差分＋真实章回放验收；
- **T1 散文面边界**：SKILL/anti-ai-reference 的派生公式文本不可机器执行，只能靠措辞更新＋源码 grep 测试防副本；更强约束（散文/AST lint）登记后续候选；
- **T1 缓存 schema 变更**：version 2→3 使在飞缓存全部重算一次（36 个 v1 缓存本就会被 v2 门重算，成本一次）；缺 `word_count` 一律 fail closed 重算；
- **T2 与预注册冻结的张力**：r3 仍属「评分开始前」修正（与 r2 同前提），合法性成立；面板已启动则触发验收 3 改道；**四维（bootstrap 变体＝主分析双层/ICC 单层；抽样设计＝2/5/5＋A3 替换；ICC 矩阵层级＝12×2 五题复合原始分；A 档合取项＝ρ̂≥0.5）与推断口径（Spearman＋双层 bootstrap）、配平序在评分前定死，不允许跑后挑选**；
- **T2 配平读数序与 k=2（r1.6）**：两评人一升一降，场次趋势一阶抵消；仍接受「章位/分数带混杂」威胁（不做带级推断）。ICC(2,2) 假作废风险用 CI 上限规则＋**subject 重抽（原始评分矩阵 12×2 五题复合）**压住（禁双层重抽——k=2 时上限≈1 永不点火）；ICC 闸功效数如实披露（真 ICC 0.2→18.2%）；组织第三名读者可选（+2 人时，对 A 档仅 +1.3pp）；**rater2 倒序＝逆叙事语境（q1「继续读意愿」语义受损）**——报告须给每评人描述统计、q1 单列警示、±d 敏感界；
- **T2 漂移三档与 A3 替换（r1.6）**：硬漂移仅 ch12/ch16（证据引文 0/4）；ch19/ch49 为一句改写（保留＋披露）；ch1/2/3 无审计锚（保留＋披露）。替换只选「同带＋有审计＋证据引文存活」的 ch15/ch43/ch39，替换集须在面板启动前定死；若用户不接受替换，回退 A1（n=10，2/4/4，A 档功效下降：真 ρ=0.7 时 52.8%→33.2%）；**替换样本的 sd 比/E[ρ̂] 在 r3 重算**（禁沿用原样本 1.357）；
- **T2 D 档证据规则（r1.4）**：撤定位仅在 `CI_high < 0`（负相关）时触发；`CI_low ≤ 0 且 CI_high ≥ 0` 落 C（证据不足/维持 shadow，不撤定位）——避免 n=12 下把真 ρ=0.6 误杀（r1.3 表判 D 约 50-65%，两套复算）；
- **T3 修订面**：盲测四缺陷＋门控，不再扩（r1.4 删除「防自繁殖/配额/血统」——#103 与全仓无此条款，属误引）；#103 其余面维持 r1 裁定；**#103 若在 #115 T2 落地前执行，playbook/第四源以 shadow 运行（AC 的「消费可证」改为 shadow 产出可证）**；
- 执行顺序：T2（时间窗）→ T3（无窗口）；T1 已拆出（#127 完结）；T2/T3 无相互依赖，单 PR 或分 PR 由 plan 期定；**A 档合取项恢复（r1.6）**：A 需 `CI_low>0.2` 且 `ρ̂≥0.5`，r1.4 的 CI-only A 作废（supersession）；**scores-snapshot**：面板启动时冻结预测变量，分析不读实时 trend（防取数后重评静默改变预测变量）。

## 4. 立项预答（价值门 ④⑤ 前置 · r1.4 同步）

**④ 博弈路径清单（假设修法全部实施，根因能否复发）**：
- T1：①第三处消费方再手写公式 → 源码面扩面 grep（含不引常量的 `ceil(…/1000)`/`max(5,…//1000)`）＋散文措辞改「注入值，勿自算」；散文仍可能被 LLM 重算 → 已知边界（无可执行面，登记后续 lint）；②门侧绕开函数直改（`>`→`>=`）→ exact-cap PASS 测试；③缓存公式/CAP 传导断点 → 缓存存 wc、加载重算，缺字段 fail closed；④性质测试恒真（`ceil ≤ floor+1` 数学恒等）→ 降级为 regression_guard，红相由 exact-cap 与 wc=0/边界用例承担；⑤`docs/framework/gates.md:61`/`style-directives.md:34`/`gate-calibration-proposals.md:64` 文档漂移 → 同批清偿。
- T2：①判据表事后改写适配 → 预注册冻结纪律＋r3 日期戳＋`analyze.py` 机械落档；②主面板被作者污染 → 作者按 prereg:46 完全 void（不入主分析/附表）＋`roles.csv` 整行排除＋README:18/:42 纪律对齐（k=2 的重述）；③低带 n=2 与章位混杂 → **配平读数序（C5）**＋威胁声明＋estimand 预注册＋±d 敏感界；④档界字面重叠 → 按 CI 双界 keyed 固定行序（A/B/C/D）＋A 档 ρ̂≥0.5 效应量门槛，逐情形恰落一档；⑤ICC 假作废 → CI 上限规则＋subject 重抽（原始矩阵 12×2 五题复合）＋ICC(2,2)/(3,2) 并报＋B3 敏感性附录；⑥解析近似被当接受阈值 → 明确 Fisher-z 口径与「参考下界（通常更高、非必然）」，判定以 bootstrap CI 为准；⑦同评人双臂不可识别 → 每评人单臂、跨评人配平；⑧D 档把未确认当证伪 → D 仅在 `CI_high<0` 撤定位，C＝下限≤0 且上限≥0 维持 shadow；⑨评分文本≠面板文本 → 三档（material/minor/unverifiable）＋审计引文归一化覆核＋A3 替换＋归一化 SHA256；⑩作者角色无映射 → `roles.csv`；⑪A 档效应量合取项误删 → 恢复 ρ̂≥0.5＋supersession；⑫预测变量取数后漂移 → `scores-snapshot.csv` 冻结；⑬场次趋势混杂 → 配平读数序＋报告敏感界；⑭判据表划分空洞（A 合取项使 `CI_low>0.2 且 ρ̂<0.5` 无档）→ B 改「CI_low>0 且非 A」；⑮盲评包不盲（12/12 含 `# 第N章`＋META、key 与模板同目录）→ reader 副本剥离＋key 移出 rater 包＋grep 负测；⑯ICC 低信度未接线 → 点估计<0.5 档位仅披露/第四源封顶 shadow，CI 上限<0.5 面板无效/第四源 off。
- T3：①#103 执行期绕过资格集 → 资格集写入 #103 判据＋其 G4 红测属执行面；②shadow 消费面零路由（#106 先例）＋默认 off＋**落点独立文件 `style/judge_preference_shadow.md`（drafting 不读）**；③`#103:25` 与新门控方向相反 → 删除放松条款并记录 #110 supersession；④与 #115 T2 holdout 冲突 → playbook 与第四源同受约束、holdout 下第四源禁用、卡级机制归 #115 plan；⑤零候选回退缺失 → `highlight_selection_starved` 事件＋回退红测；⑥「未触及」敷衍逐问回执 → v8.1 已定无逐问回执＝无效复核；⑦选章漏合取项 → 非 overridden/confidence/卷界 top-1 逐项写回；⑧章级回退歧义 → 「章级取证、段级摘录」定义；⑨shadow 落 anchors.md 即真注入 → 独立文件＋anchors 候选池不消费；⑩holdout「同窗」未定义/候选归零 → 定义评分窗＋starved 回退；⑪「配额/血统保留」悬空 → 删除并改 §3 措辞。

**⑤ 候选机制清单（buy-before-build）**：
- T1：`gates/shared.py` 既有 helper 位（章体口径单源，备选落点）；`tests/property/gates/test_gate_invariants.py` hypothesis 框架（复用）；`test_transition_cap_single_source.py` 既有 pin 范式（扩面）；`lint_threshold_reconciliation`（仅裕度对账，不覆盖谓词面——#119 已证，非替代）。
- T2：`reports/external-anchor-20261115/analyze.py`（既有分析脚本，升格编入判定映射/双层 bootstrap/ICC CI/scores-snapshot 读取）；#115 r2 L4 功率回执（已在，0.575 数字按 r3 注记失效）；#115:49 r3 指针（已在）；`scores-snapshot.csv` 为新增最小机制（只读快照，无既有等价物——不建新框架）；**r1.7 补列既有机制**：`tools/judge_reliability.py:215 anchor_position_counts`（92 分母实测）、`match_verdict_scoped`（verdict 解析）、`bundle_chapters`（去重）、`ChapterStatus.COMPLETE`/`steps_done`（结构门过）——四项均 ≥60% 覆盖，优先复用。
- T3：#115 已含 holdout/外部锚定面——复用其约束作门控而非新建验证机制；告警先例＝`resonance_window_starved` WARN（#106）；资格集挂在既有 anchors 半操作化规则上而非并列新增第四源。

## 5. 价值门复核记录（r1.2-r1.6 · 2026-12-02/03）

- 缺位主张反查（仓库根目录可直接执行；「空」=无输出）：
  - `grep -rn "first_failing" src/ tests/ tools/` → 空
  - `grep -rEn "range\([^)]*30000|for wc in" tests/` → 空
  - `comm -12 <(grep -rl "g4_chapter_drafting" tests/ | sort) <(grep -rl "review_checklist" tests/ | sort)` → 空（无同文件对齐测试）
  - `grep -nE "零候选|starved" docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md` → 空
  - `grep -nE "资格集|eligib" docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md` → 空（无资格集；「结构门」仅风险节 `:53`/`:55` 提及）
  - `grep -nE "分母|判定数|92" docs/research/2026-11-15-quality-external-anchor-prereg.md` → 空（分母口径全文未写；相关措辞仅 `:42`「多重比较」行）
- 面板未运行：`find reports/external-anchor-20261115 -type f -name "ratings-rater*.csv" ! -name "*template*"` 与 `-name "analysis.md"` 均空；目录仅 README/analyze.py/12 章/key/3×order/3×template；git 仅入库一次（`7a3bcace`）。
- v2 零命中：磁盘复核 `novel-xinghuo-vol1-v2-archived/truth/resonance_trend.md` n=10、median 84、max 88、sd 3.27 → median+5=89 零命中（v2 schema 用 `档位` 列，v1 用 `confidence`——#103 复用解析器须按 header-name 绑定，不绑列位）。
- v1 窗计数（全书 running median 口径）：0/1/1/1/0（命中 ch19/33/39）。
- 缓存：`find . -name "review-checklist-*.json"` = 36（活跃项目 26＋v2 归档 10），均 version=1。
- `ls src/shenbi/gates/g4/` 无 `style_learning.py`；`grep -rn "self_reinforcement_suspect\|holdout" src/` → 空。
- `grep -nE "0\.3|0\.5|档|tier|decision" reports/external-anchor-20261115/analyze.py` → 仅 `:134` ICC 门槛行（0.5），无四档判定映射。
- 散文副本：`grep -rn "max(5," src/ docs/framework/ skills/` → src 三处注释（chapter_drafting:965/:998 退役注记、review_checklist:389 待改）＋style-directives:34＋gate-calibration-proposals:64＋gates.md:61；T1 同批清偿。
- 第三轮驳斥（2026-12-03，记录在 progress.md）：T1/T2/T3 问题主张存活、解法修正见 r1.4 块；N15 悬空引用反查：`grep -n "配额\|血统\|1/3\|谱系\|后代" docs/superpowers/specs/2026-11-15-spec103-highlight-distill.md` → 空；全仓（除本 spec）→ 空；`git log --all -S "配额上限" -- docs/` → 仅本 spec 立项提交（#384）。
- 误引更正：`grep -rn "不同轴\|谓词多源" docs/` → 仅命中本 spec；`grep -n "残余" docs/superpowers/specs/archive/2026-11-21-spec119-post118-calibration-cleanup.md` → `:18` 仅变体名文件检测。
- ICC(2,2) n=12 模拟（r1.3 轮点估计假作废；r1.6 协调者与 E1 席两套独立实现复算）：点估计 <0.5 在真 ICC 0.7 时 19.5%（账本 13-20% 复现）、真 0.6 36.7%、真 0.5 49.2%；**CI 上限<0.5（r1.4 规则）在真 ICC 0.2 时 18.2%、0.3→15.8%、0.4→11.0%、0.5→6.3%、0.7→1.2%**；double bootstrap 对 ICC 0% 点火（禁双层正确）；单题 ICC 0.30–0.40 → 5 题复合 0.68–0.77（矩阵层级须钉 12×2 五题复合）。
- r1.6 亲验（专家团 E1/E2/E3 三席＋协调者 100% 亲验）：文本漂移图——ch12/ch16 证据引文 0/4（场景级重写），ch19 6/6 存活（仅 1 句改写）、ch49 6/7，ch1/2/3 无 resonance 审计；面板包 11/12 与现章字节同（ch31 差 1 尾换行）；ch19 三副本 SHA256 全同 `94dc20ee…`；样本/总体 sd 比 1.357（精确复算）；样本内 position×overall Pearson 0.515/Spearman 0.575（0.630 为剔 ch19 值）；真 ρ=0.6 的 A 档落档率：direct chapter 28.5%／direct double 13.2%／2/5/5 stratified double 27.8%；A 档合取项缺失实证：prereg:37 有「ρ≥0.5」、spec r1.4 无——本版恢复。
- 第 5 轮驳斥（2026-12-03，fresh-context）：T2/T3 问题主张存活；解法判改道——8 must-fix 全采纳（M1 盲评包去盲／M2 划分空洞／M3 ICC 接线／M4 资格集文本版本谓词／M5 四谓词来源／M6 三态统一／M7 层级条／M8 倒序威胁）＋Important（预算 2 评人、A 档配置澄清、替换样本重算、Spearman 更正）；⑤ 补列四项既有机制；协调者逐条亲验（ch12 窗 1-12 top-1/81/通过但证据 0/4；scipy 全样本 Spearman 0.575；`match_verdict_scoped`/`bundle_chapters`/`ChapterStatus.COMPLETE`/`anchor_position_counts` 均在盘）。
