---
name: shenbi-chapter-planning
description: Use when planning the next chapter, generating chapter memo, or deciding
  what should happen in an upcoming chapter
contract:
  kind: artifact
  reads:
  # #76: protagonist 全卡读（voice_profile 是 frontmatter，字段级切片不可用）
  - characters/protagonist.md
  - novel.json
  - {file: genre-config.json, extractor: volume_opening_protocol}
  - {file: truth/current_state.md, extractor: recent_increments}
  - {file: truth/pending_hooks.md, extractor: hooks_overview}
  - {file: truth/chapter_summaries.md, extractor: recent_increments}
  - file: outline/volume_map.md
    extractor: volume_chapter
  - {file: outline/thread_map.md, extractor: threads_overview}
  - outline/story_frame.md
  - truth/current_focus.md
  - truth/author_intent.md
  - {file: characters/relationships.md, extractor: relationships_overview}
  - file: foundation/review_report.md
    fields:
    - 建议修复
  # spec #80：facts store 三维文件本体（P1 读法——R2-M8：planning 直读 JSON，
  # canonical 层；markdown registry 行是投影面）
  - truth/facts/props.json
  - truth/facts/counters.json
  - truth/facts/identity.json
  writes:
  - file: plans/chapter-N-plan.md
    mode: create_or_overwrite
  - file: plans/chapter-N-plan-decisions.json
    mode: create_or_overwrite
  - file: plans/chapter-{N+1}-plan.md
    mode: create_or_overwrite
  - file: plans/chapter-{N+1}-plan-decisions.json
    mode: create_or_overwrite
  updates: []
---
<!-- AUTO-CHECK-START -->

## auto-check (generated -- do not edit)

### invariants

- defer silence warning
- hook ops valid
- typed change when ch3

<!-- AUTO-CHECK-END -->

<!-- AUTO-GENERATED from frontmatter — do not edit -->

## 数据契约

- **Reads:** characters/protagonist.md, novel.json, genre-config.json, truth/current_state.md, truth/pending_hooks.md, truth/chapter_summaries.md, outline/volume_map.md, outline/thread_map.md, outline/story_frame.md, truth/current_focus.md, truth/author_intent.md, characters/relationships.md, foundation/review_report.md, truth/facts/props.json, truth/facts/counters.json, truth/facts/identity.json
- **Writes:** plans/chapter-N-plan.md, plans/chapter-N-plan-decisions.json, plans/chapter-{N+1}-plan.md, plans/chapter-{N+1}-plan-decisions.json
- **Updates:** none

<!-- END AUTO-GENERATED -->

## 双章 bundle 协议（spec #72 粒度契约）

一次派发 = 一个场景簇 = **连续 2 章**（卷末奇数章退化为单章备忘——簇不跨卷界）。
产出两份**完全独立**的备忘，各自包含：

- 章尾张力拍（两章各自独立收束，不得写成一条长弧）
- **场景预算与收束钩块**（两型规则，机器可解析——逐字按下述格式）：

```
### 场景预算与收束钩（#72 粒度契约）
- 场景1: 1900字｜独立型｜收束钩：<钩原文一行>
- 场景2: 1900字｜独立型｜收束钩：<钩原文一行>
（3 场景章示例：场景1: 1100字｜配对型｜…；场景2: 1150字｜配对型｜…；场景3: 1050字｜配对型｜…）
- 章尾钩：<章末句原文>
- 时间锚: <本章末中文日期锚（如 腊月初十）；回拨章写作 [回拨] 前缀形「- 时间锚: [回拨] 二月初五」——[回拨] 紧跟冒号、置于日期之前（行尾/尾注式机器不识别）；本章正文任一日期（含引语/账目里的早期日期）早于前章末锚即回拨章>
- 余额: <本章末钱袋余额（如 一百九十二文）>
- POV: <本章叙述人称（我|他|她|混称）——默认取 truth/name_registry.md 代词白名单（本项目=他）；与前章不同才需变更声明>
- 事件: 收入|三文|来源（可选行——余额跳变 ≥10 文时每笔必写；对账口径：声明净额须覆盖跳变，容差 max(10文, 20%)）
- 物象: 实体名|经手（可选行——卷纲物象发生经手/易主时必写，如 `- 物象: 实体名|甲→乙`（→ 左端须与 registry owner 相符）；纯提及（owner 未变）不必写。G4.xc 只认成说转移形态（递给/塞给/交给/送给/还给/还了/给了/留给/转手/递了/送了/交到/递到/递还 或 还他X 式）为经手语境——«X还在/还有X» 属纯提及；«X给了她底气/安全感/温暖» 类隐喻授与（标记后 ≤4 字接 气/感/力/望/意/神/训/戒/胆/魂/暖/慰/命 尾字）不算经手；已知残余（暂不检/未覆盖，后续批收敛）：以物易物（«X换了两斗米»）与配件更换（«换了根新表链»）正则不可分故不检；13 尾字外低频抽象宾语（念想/交代/体面/颜色/方便 类）仍会误报——遇此改写为「把X给了某人」直陈形态；后缀字撞收受方/物象名首字（神医/神婆/魂婆/意儿/暖玉/气死风灯 类）会漏报；多行/多跳声明按序链接，起点须与「registry 当前 owner + 前章备忘推进」相符；转移语境无声明 = FAIL）
```

三声明行（时间锚/余额/POV）为跨章不变量门（#75）的机器消费字段：新格式备忘
缺任一行 = G4.cp FAIL。

- 场景两型域：独立型 [1800,2000]（单场景成更）/ 配对型 [900,1400]（相邻场景
  配对成更）；**禁 [1400,1800) 灰域**（既不能独立 ≥1800 又不能配对 ≤2800）
- 章组合约束：2 场景章 = 两独立型（和 [3600,4000]）；3 场景章 = 三配对型
  （和 ≥2800）或一独两配；场景数 2-3/章
- 章预算-场景数耦合（上式直接推出，G4.cp.scene_budget 按此预检）：目标字数
  <3600 的章**只能**三配对型（和落 [2800,4000]）；两独立型/一独两配仅当章
  字数 ≥3600——目标字数行与场景数必须同调，「~3200 字＋2 场景」是非法组合
- 跨章相邻对（打包按簇流：前章实际场景+本章声明+邻章声明）：本章首场景与
  前章末场景可能被组成同一更——**首场景保守取配对型 [900,1350]**（与前章
  末场之和 ≤2700 必安全）；独立型场景只放序列中部。最稳形态=全簇配对型
  [900,1350]，任何相邻组合法
- 收束钩原文将被 drafting 逐字落款于场景末行、G4 精确匹配——写定稿句，不写概述
- 共享一次上下文读取；跨章可衔接但两章备忘互不依赖

## Input: Plan Skeleton

You will receive a pre-generated "Plan Skeleton" derived from the volume_map.md
blueprint. Sections marked `[LLM]` require your creative completion. Sections
with concrete content are EDITABLE CONTEXT derived from the blueprint -- you may
modify, override, or deviate from them as the story requires.

Do NOT regenerate pre-filled sections from scratch unless you are deliberately
deviating. Polish them if needed, and preserve the volume_map intent where it
serves the story. Section 5 (Key Decisions) is fully yours to create -- the
skeleton provides no constraints there.

# 章节规划

HARD-GATE: 不得在没有章节备忘的情况下起草正文。

## 流程

```dot
digraph chapter_planning {
    "Read truth files" -> "Read volume_map (current volume)";
    "Read volume_map (current volume)" -> "Check thread_map line progression";
    "Check thread_map line progression" -> "Locate outline node for this chapter";
    "Locate outline node for this chapter" -> "Derive goal (priority chain)";
    "Derive goal (priority chain)" -> "Collect hook debts [Phase 3]";
    "Collect hook debts [Phase 3]" -> "Read recent 2 chapter summaries";
    "Read recent 2 chapter summaries" -> "Generate chapter memo (8 sections)";
    "Generate chapter memo (8 sections)" -> "Human reviews";
    "Human reviews" -> "Revise" [label="rejected"];
    "Human reviews" -> "Write plans/chapter-N-plan.md" [label="approved"];
}
```

## 铁律

1. **NO CHAPTER WITHOUT A MEMO** — 没有章节备忘就动笔 = 删除重来
2. **目标推导必须走优先级链** — 外部指令 > 局部覆盖 > 卷纲 Key Result > current_focus > author_intent
3. **黄金三章不降级** — 前 N 章的特殊纪律不可跳过
4. **每个备忘必须声明 chapter_role** — 驱动 review-resonance 校准阈值（spec §5.1）
5. **商业三声明缺一即返工** — `emotion_tone`（抑扬排程）＋ `payoff 拍`（爽点兑现声明）＋ 留存锚（前 30 章）——G4.cp 强校验；review-highpoint 按 payoff 拍验收

## 目标推导优先级链

```
外部指令 > 局部覆盖 > 卷纲 Key Result > current_focus.md > author_intent.md
```

高优先级覆盖低优先级。如果人类合作者给了具体指示，以指示为准。

## 章节备忘 8 段式

1. **当前任务** — 本章主角要完成的具体动作，并显式声明目标来源优先级：
   - 输出中必须注明目标由哪个优先级层驱动（外部指令 / 局部覆盖 / 卷纲 Key Result / current_focus / author_intent）
   - 如果高层级给出的指令与低层级冲突，必须说明为何选择当前层级（如"外部指令要求本章引入新角色X，但与 current_focus 的'主角独自探索'冲突，以外部指令为准"）
   - 未注明优先级来源的备忘视为不完整
   - 首行必须声明 `chapter_role`，**只许单值**（禁斜杠/组合形——G4 拒 `G4.cp.invalid_chapter_role`），合法值逐行列出：
     - `高潮`
     - `兑现`
     - `推进`
     - `转折`
     - `过渡`
     - `铺垫`
     - 正例：`chapter_role: 推进`。驱动 review-resonance 校准阈值（spec §5.1）
     - 反例警示：卷纲『章节节点』表**节点角色**列的用词（开篇/承接/收束…）**不是** chapter_role——那是卷纲节奏词；写 chapter_role 必须从上面六值中选最贴近者，禁止照抄节点角色词（如『承接』——G4.cp.invalid_chapter_role 必拒）
     - defer 行锚模板：`至第N卷·KRn（N=卷号, n=KR 号，须在 volume_map 在盘）`；**数据形正例**：`→ defer 至第2卷·KR3`（完整 defer 行实值形——照此形态写）
2. **读者此刻在等什么** — 制造/延迟/兑现读者期待
3. **该兑现的 / 暂不掀的** — 伏笔兑现清单 + 压住不掀的底牌；对照 thread_map 的「章节线索推进表」与「线索详情」：本章区间内主推/副推线索的推进点必须逐一落实（含 P0 线在本章区间的首次露面约束），落不进备忘的推进点视为备忘不完整
4. **日常/过渡承担什么任务** — 非冲突段落的功能映射
5. **关键抉择过三连问** — Why / Interest / Persona
6. **章尾必须发生的改变** — 1-3条具体改变（信息/关系/物理/权力）
7. **本章 hook 账** — open / advance / resolve / defer 四种操作
8. **不要做** — 本章必须避免的事项（"无" / "N/A" 合法）

## 黄金三章纪律

前 N 章适用额外约束，N = `novel.json.golden_opening_chapters`（默认 3）：
- 第1章：三面墙（建立世界观约束）+ 信息钩子（结尾给出读者必须知道的答案的线索）
- 第2章：验证主角特殊性 + 建立第一个对手
- 第3章：第一次小高潮 + 打开大主线钩子
- 若 N > 3: Ch4+ 延续特殊纪律，直到第 N 章后转入常规流程

## 留存窗口纪律（黄金三章的延长线）

前 30 章（固定留存窗口）为留存窗口：窗口内每份备忘的段 2 必含 `留存锚` 行（锚章写锚类型、非锚章写「非锚章」），锚点排布对齐 seed 的留存漏斗。对标教训：《诡秘之主》公认"50-60 章才渐入佳境"，靠完结期口碑续命；《炮火弧线》第 1 章即有读者流失。长跑管线没有口碑修正机会——锚在规划期，不在运气里。

## Hook 账本硬规则

> **Phase 1 限制（条件分支，按伏笔池实况二选一，禁止两者混出）**: 若 `truth/pending_hooks.md` 不存在或伏笔池为空（Phase 1），hook 账各段输出占位符、context-composing 跳过 P3 伏笔简报、state-settling 不推进 hook 状态。**若伏笔池非空（创世已跑 foreshadowing-lifecycle，池中有 MH 钩），本说明不适用且禁止输出——hook 账必须按池实况逐钩填写，严禁输出「尚未实现/占位声明」类字样**（probe14 ch1：池有 14 钩仍照抄占位声明，属虚假自证）。

- `pressured` 或 `near_payoff` 状态且沉默 ≥5 章的 hook 必须 advance 或 resolve
- `core_hook=true` 且过期 >10 章升级为 critical
- 每章 hook 操作总量建议 ≤8（密度预算）
- **假兑现垫场（P3-8）**: core_hook/跨卷钩在真回收前的一个培育周期内，至少安排一次「假兑现」advance——表面解决、实则更深（推进方式列注明「假兑现」）；连续 defer 直上 resolve = 早泄，review-arc-payoff 面查
- **沉默推进铁律**: 如果存在处于沉默状态（连续 N>3 章仅执行 defer 操作）的活跃伏笔，本章必须对其中至少 1 条执行 advance（而非继续 defer）。连续 defer 超过 3 章的伏笔视为"僵尸伏笔"，应在 hook 账中标注并给出激活方案或 ABANDON 审批请求

## Anti-Rationalization

| Excuse | Reality |
|--------|---------|
| "这章不需要备忘，直接写" | 没有备忘的章节 = 随意漂移的章节 |
| "备忘太死板了" | 备忘是地图，不是牢笼。有地图的旅程更快 |
| "读者不会注意到备忘偏离" | 备忘偏离 = 承诺未兑现 = 读者信任下降 |
| "hook 账本太麻烦" | 不追踪伏笔 = 伏笔遗忘 = Chase Power 债务暴增 |

## 输出格式

输出到 `plans/chapter-N-plan.md`，使用以下 EXACT 8 段式结构。缺任意一段即为不合格输出。

**段标题校验规则**：输出必须包含以下 8 个段，且标题精确匹配：
1. `## 1. 当前任务`
2. `## 2. 读者此刻在等什么`
3. `## 3. 该兑现的 / 暂不掀的`
4. `## 4. 日常/过渡承担什么任务`
5. `## 5. 关键抉择过三连问`
6. `## 6. 章尾必须发生的改变`
7. `## 7. 本章 hook 账`
8. `## 8. 不要做`

### 段 1 模板：当前任务（必含优先级来源声明）

```markdown
## 1. 当前任务

plan_format: v4

> 版本令牌（#76/#78/#82）：段1 首行；合法值 v1/v2/v3/v4，缺席 = v1。v2 义务：声口要求行 + 金句位行（`金句位: 静/燃｜写法｜落点`——三点同型照抄）。**v3 ⊇ v2** 另加（#78）：`章尾张力拍: [微|章|大]＋形态` 分级行（微钩连续上限=genre-config `hook_grading.max_consecutive_micro`，超限 G4.cd FAIL）+ payoff 行扩 `类型｜轴(<轴名>)｜量`（轴表由 genre-config `pacing.payoff_axes` 配置；未配置时接受任意非空轴名——轴登记为兑现唯一口径）+ 回触拍行（有死者回触义务时 `回触拍: 死者名｜形态`）。**v4 ⊇ v3** 另加（#82）：`章尾钩型: <悬念钩|危机钩|情感钩|反转钩|账目钩|信物钩|对位钩>` 七型词表行（G4.cp 存在性+词表校验；默认七型与 `chapter_loop` v4 声明集合一致，可由可选 `pacing.hook_types` 覆写；种子七型「轮换使用，连续两章不得同型」的声明基座）+ 章尾张力拍升级引句锚定形态 `章尾张力拍: [微|章|大]｜『<章尾句原文引句>』`（引句须逐字来自本章正文章尾句——G4.cd 引句锚定门回查）。

chapter_role: 高潮

> 合法值（只许单值，逐行列出；禁斜杠/组合形——G4 拒）：
> - `高潮`
> - `兑现`
> - `推进`
> - `转折`
> - `过渡`
> - `铺垫`
> defer 行锚模板：`至第N卷·KRn（N=卷号, n=KR 号，须在 volume_map 在盘）`；数据形正例：`→ defer 至第2卷·KR3`

chapter_type: battle

> 选填。内容型取 `genre-config.json → chapter_types` 词表（battle/dialogue/political_intrigue/training/memorial 等——memorial 为铭记章专用档，调制规则见 drafting 创作原则 7）；drafting 的章型调制以此行 + chapter_role 为键（见 drafting 创作原则 7）。缺省 = 仅按 chapter_role 调制。

emotion_tone: 悲

> 合法值：悲/喜/怒/惧/平（对齐 rhythm_principles「单调性检测规则」词表）。规划时对照近 3 章基调（近章备忘/摘要可得时引之；不可得时按本章自评声明）——连续 ≥3 章同基调，本章必须变调（一抑一扬）；跨章排程由 chapter-pattern 单调性检测事后把关（N=4 报警）。

**payoff 拍**: 类型｜轴(<轴名>)｜量（v3 全量形态，「轴(」前缀逐字保留——例：`扮猪吃虎｜轴(<轴名>)｜小兑现`；轴名取自 genre-config `pacing.payoff_axes`，未配置时任意非空轴名合法；v1/v2「类型｜强度」旧形态已废弃）

章尾张力拍: [微|章|大]＋[钩形态]（v3 必含——分级声明制；**v4 起升级引句锚定形态**：`章尾张力拍: [微|章|大]｜『章尾句原文引句』`）

章尾钩型: [悬念钩|危机钩|情感钩|反转钩|账目钩|信物钩|对位钩]（v4 必含——默认七型词表逐字选用，禁自造；可由 genre-config `pacing.hook_types` 覆写，默认与 chapter_loop v4 七型集合一致）

回触拍: [死者名｜物象/小调/台词]（v3 有回触义务时必含）

声口要求: [protagonist 口癖/句式要点一行——从 characters/protagonist.md 的 voice_profile 提炼（口癖串＋语气与句式特点＋自嘲反问收尾各取其要）；v2 必含]

金句位: [静/燃｜写法三选一｜落点场景]（v2 必含——「静」=冷/准/收敛，「燃」=可传播的狠/燃；类型轴与写法轴正交）

**金句位**: [对比/反差/口诀化｜落点场景]（v1 形态——已被上方 v2 `金句位: 静/燃｜写法｜落点` 行取代；v2 备忘填上行，本行仅 v1 备忘使用；对齐卷纲排期，drafting PRE 照抄）

**母题物象**: [卷纲物象 + 本章变奏]（卷纲物象每章 ≥1 次变奏复现、语境须不同；drafting PRE_WRITE_CHECK 照抄本行）

> 类型对齐本卷爽点主型（volume_map 卷区段「**爽点主型**」行；该行不可得时从题材词表自填一词：扮猪吃虎/基建/经商/无间道/战争/悬疑/军旅/求生/赎罪/权谋等）；纯蓄压章填「无＋一句理由」（合法）。强度取 小兑现/中兑现/大兑现。review-highpoint 按本声明验收蓄压-释放比；drafting PRE_WRITE_CHECK 照抄本行。

**目标字数**: [genre-config.json 的 chapter_word.default 值，原样数字]（= chapter_word.default；drafting 篇幅契约铁律与本行同源，缺失即断链）

**优先级来源**: [外部指令 / 局部覆盖 / 卷纲 Key Result / current_focus / author_intent]

**冲突说明**: [若高层级指令与低层级冲突，说明为何选择当前层级。无冲突则填"无"]

**本章主角要完成的具体动作**:
- [动作 1]
- [动作 2]
```

**不合格条件**: 未注明优先级来源；段1 缺「**目标字数**」行（probe13/probe14 两探针均靠裁决补行）；缺 `emotion_tone` 行或值非法（G4.cp.missing_emotion_tone）；缺 `payoff 拍` 行或冒号后为空（G4.cp.missing_payoff_beat）。

> 注：未声明 `chapter_role` 视为不合格（G4.cp.missing_chapter_role）；**在场非合法值**（斜杠/多值等）视为不合格（G4.cp.invalid_chapter_role）。文件必须以中文章节备忘标题行开头（如 `# 第N章 章节备忘`），禁止输出 `# Chapter N:` 形式的孤立英文标题行（probe13/14 均现此残留）。

### 段 2 模板：读者此刻在等什么

```markdown
## 2. 读者此刻在等什么

**制造期待**: [本章新建的读者期待]
**延迟期待**: [本章故意不满足的期待]
**兑现期待**: [本章应兑现的已有期待]
**留存锚**: [锚章类型｜非锚章]

> 前 30 章（留存窗口，缺省 30）必填：锚章写锚类型（开篇双钩/宿敌定约/智识小胜/组织钩/情感锤/智力爽点/悬念入卷……对齐 seed 留存漏斗）；非锚章填「非锚章」。第 31 章起本行省略（G4.cp 对 N≤30 强校验，窗口为固定 30 章）。
```

### 段 3 模板：该兑现的 / 暂不掀的

```markdown
## 3. 该兑现的 / 暂不掀的

**兑现清单**:
- [伏笔/线索]: [兑现方式]

**压住的底牌**:
- [底牌]: [为何继续压住]
```

### 段 4 模板：日常/过渡承担什么任务

```markdown
## 4. 日常/过渡承担什么任务

- [任务]: [功能映射（信息铺设/角色塑造/气氛调节/节奏缓冲）]
```

### 段 5 模板：关键抉择过三连问

```markdown
## 5. 关键抉择过三连问

- **Why**: [角色为什么做这个选择？]
- **Interest**: [这个选择背后展现了什么利益/情感？]
- **Persona**: [这个选择是否符合角色人格？若偏离，为何偏离？]
```

### 段 6 模板：章尾必须发生的改变

```markdown
## 6. 章尾必须发生的改变

**至少列出 1 条，理想 2-3 条。第 3 章起至少包含 1 条 advance（推进）型改变**：

- [改变 1]: [类型: 信息/关系/物理/权力] [具体变化]
- [改变 2]: [类型: 信息/关系/物理/权力] [具体变化]

**必填一行（章尾张力拍——drafting PRE_WRITE_CHECK 与 G4.cd 硬闸的上游对接口径，裁决 199 落地）**：

- 章尾张力拍: [未答之问／未说破之瞒／未合拢之缝 + 具体指向对象（谁/什么，指向须具体到可写进收束拍）]

**物象/计数结构化声明（spec #80 F16/F17——drafting 三方对账与 settle `facts_ops` 的上游口径；本章涉及物象经手或计数变化时必填）。声明行**逐字替换占位符后**必须形如（方括号占位符原样泄漏即格式错）**：

- [实体全键]@transfer: [当前owner]→[新owner]
- [实体全键]@acquire: [首次持有者]
- [实体全键]@hold: [持有者]
- 计数: [计数器名] [现值] +1

中性占位示例（信物现由甲持有、交予乙；计数器现值 12）：

- 信物@transfer: 甲→乙
- 计数: 计数器 12 +1
```

**可自动检查规则**：章号 > 3 时，至少 1 条改变的类型在 {信息, 关系, 物理, 权力} 中且非空。声明面分级：备忘全无 `物件@op` 行 ⇒ G4.cp `legacy_memo` WARN（下游 drafting `cd.prop_handoff` 才是缺/坏声明的硬网）；**已知名单**的经手起点或持有者与 facts store 现态不符 ⇒ `cp.prop_decl` 硬闸；计数声明的现值+1 与 drafting 后 prose 计数、facts counters 三方对账（F17，`cd.counter` 硬闸）。

### 段 7 模板：本章 hook 账（EXACT 表格列名）

使用以下 EXACT 列名。列名不匹配即为不合格：

```markdown
## 7. 本章 hook 账

| ID | 操作 | 推进方式 | 沉默章数 |
|----|------|---------|---------|
| H01 | advance | [本章如何推进此伏笔] | 0 |
| H02 | defer | [为何延迟] | 3 |
| H03 | resolve | [本章如何收束此伏笔] | 5 |
| H04 | open | [新种植伏笔] | — |
```

**列校验规则**:
- `操作` 仅允许：open / advance / resolve / defer
- `沉默章数` 为数字，open 操作填 "—"
- 全表至少 1 行，建议 ≤ 8 行（密度预算）

**可自动检查的沉默规则**：若存在 `操作=defer` 且 `沉默章数 ≥ 4` 的行，段 7 末尾必须附激活方案或 ABANDON 标注。

### 段 8 模板：不要做

```markdown
## 8. 不要做

- [事项 1]
- [事项 2]

若无则填"无"（"无" 和 "N/A" 为合法值）
```

**可自动检查的计数规则**：
| 检查项 | 规则 | 不合格条件 |
|--------|------|----------|
| 段完整性 | 8/8 段全部存在 | 缺任意段 |
| 段标题精确性 | 8 个段标题精确匹配规定字符串 | 标题偏差 |
| 优先级来源声明 | 段 1 含"优先级来源"字段且非空 | 缺失或为空 |
| chapter_role 声明 | 段含 `chapter_role:` + 合法单值（高潮、兑现、推进、转折、过渡、铺垫——六值各为独立单值，禁斜杠复合） | 缺失或值非法 |
| 章尾改变数 | ≥ 1 条（第 3 章起 ≥ 1 条 advance 型） | 无改变或全为其他型 |
| hook 账列名 | ID/操作/推进方式/沉默章数 四列 | 列名不匹配 |
| hook 操作有效性 | 仅使用 open/advance/resolve/defer | 使用不允许值 |
| 沉默检测 | 无 defer + 沉默 ≥ 4 章的行（或已附激活方案） | 存在僵尸伏笔 |
| hook ID 真实性 | §7 中 `MH\d+` 编号须已在 truth/book_spine.md 或 truth/pending_hooks.md 注册（MH 命名属 genesis/lifecycle 职权；确需新钩走 CP-NNN，memo 不得自造 MH 号） | 引用未注册 MH 编号 |
| emotion_tone 声明 | 段含 `emotion_tone:` + 合法值（悲/喜/怒/惧/平） | 缺失或值非法 |
| payoff 拍声明 | 段1 含 `payoff 拍` 行且冒号后非空（「无＋理由」合法） | 缺失或空值 |
| 留存锚声明（N≤30） | 段2 含 `留存锚` 行且冒号后非空（「非锚章」合法） | 章号 ≤30 且缺失 |

## decisions sidecar 必填字段

每次执行后**必须写出** `plans/chapter-N-plan-decisions.json`（decisions sidecar，schema `shenbi-decisions-v1`）。**该文件的 ### FILE 块内容必须是纯 JSON（块内首字符即 `{`，禁止 markdown 标题与围栏代码块）；`### FILE:` 标记行本身照常输出，且不得以「纯 JSON」为由省略 plan 文件块或同响应中的其他文件块。** 必填字段：
- `$schema`: `shenbi-decisions-v1`（固定值）
- `skill`: 本技能名
- `chapter`: 章节号（非章节产物用 `null`）
- `produced_at`: ISO-8601 时间戳
- `selections`/`adjustments` 遵循 P2.5：medium/high severity、manual_override、adjustments 必附 ≤100 字 `rationale`；routine+low 禁附
**P2.5 二分支自查（写每条 selection 前过一遍，G4 逐项强校验）**：
- 常规取舍 → `"severity": "low"` 且**不写** rationale 键；
- 有实重取舍（驱动 adjustments／响应漂移滑点／卷级口径裁剪）→ `"severity": "medium"` + **必写** ≤100 字 rationale（说清取了什么、为何这个分量）；
- 两种禁组（各实证 3 试被闸）：`low`+rationale、`medium`+无 rationale；rationale **写完数字数 ≤90 字留余量**（Python len 计、中文每字 1 含标点——ch92 实证贴边计数失误 3 试被闸）。

**字段级规格（G4 逐项强校验，形态错误即闸门失败）**：
- `selections[]`: `target`（str，被选取的文件路径）、`selected`（**list[str]**，如 `["arc1","beat_2"]`——禁止写成字符串）、`basis`（**仅限四枚举之一**：`adjacent_to_target_chapter` / `arc_relevance` / `volume_scope` / `manual_override`——禁止自造值）、`severity`（`low`/`medium`/`high`）、`omitted`（list[str]）
- `adjustments[]`: `issue_id`（str）、`severity`、`handling`（**仅限四枚举之一**：`compensate_via_pacing` / `explicit_callout` / `defer_to_next_chapter` / `ignore`——禁止自造值）、`rationale`（必填，≤100 字）

**可仿写示例**：

```json
{
  "$schema": "shenbi-decisions-v1",
  "skill": "shenbi-chapter-planning",
  "chapter": 1,
  "produced_at": "2026-09-28T12:00:00Z",
  "selections": [
    {
      "target": "outline/volume_map.md",
      "selected": ["arc1", "beat_2"],
      "basis": "arc_relevance",
      "severity": "low",
      "omitted": []
    }
  ],
  "adjustments": []
}
```
