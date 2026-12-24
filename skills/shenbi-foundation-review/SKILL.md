---
name: shenbi-foundation-review
description: Use when reviewing the complete worldbuilding + character + story architecture
  foundation before writing begins, or when a human partner asks for a quality assessment
  of story fundamentals
requires_independent_agent: true
contract:
  kind: report
  reads:
  - world/*.md
  - characters/**/*.md
  - outline/*.md
  - truth/current_state.md
  - truth/chapter_summaries.md
  - genre-config.json
  - truth/book_spine.md
  writes:
  - file: foundation/review_report.md
    mode: create_or_overwrite
  updates: []
---
<!-- AUTO-CHECK-START -->

## auto-check (generated -- do not edit)

<!-- AUTO-CHECK-END -->

<!-- AUTO-GENERATED from frontmatter — do not edit -->

## 数据契约

- **Reads:** world/*.md, characters/**/*.md, outline/*.md, truth/current_state.md, truth/chapter_summaries.md, genre-config.json, truth/book_spine.md
- **Writes:** foundation/review_report.md
- **Updates:** none

<!-- END AUTO-GENERATED -->

# 基础设定审核

HARD-GATE: 在基础设定未通过审核（总分 ≥ 80）前，不得进入逐章写作。

**前置文件验证**：审核前必须验证以下文件全部存在。任一缺失 = 创世层未完成 = 拒绝审核：
- `world/story_bible.md`（worldbuilding）
- `world/rules.md`（worldbuilding）
- `world/locations.md`（location-builder / worldbuilding）
- `world/factions.md`（faction-builder）
- `world/power_system.md`（power-system）
- `characters/protagonist.md`（character-design）
- `characters/relationships.md`（relationship-map）
- `outline/story_frame.md`（story-architecture）
- `outline/volume_map.md`（volume-outlining）
- `genre-config.json`（genre-config）
- `truth/book_spine.md`（book-spine-init）

审核创世层输出（worldbuilding + character-design + story-architecture），对六个维度打分。
> **再平衡说明（spec §7.2）：** 第六维「反套路/原创性」的 10 分从核心冲突 −5 与角色区分度 −5 拆出。核心冲突仍为最高权重维度（25 分），其通过门槛按比例从 18 调至 15（占比 60% 不变）；角色区分度 20→15 是因为反套路维度已部分覆盖角色层面的原创性。六维合计仍为 100。

## 流程

```dot
digraph foundation_review {
    "Read all world/ files" -> "Read all character/ files";
    "Read all character/ files" -> "Read outline/story_frame.md";
    "Read outline/story_frame.md" -> "Score: core conflict (25pts)";
    "Score: core conflict (25pts)" -> "Score: opening rhythm (20pts)";
    "Score: opening rhythm (20pts)" -> "Score: world consistency (20pts)";
    "Score: world consistency (20pts)" -> "Score: character distinction (15pts)";
    "Score: character distinction (15pts)" -> "Score: foreshadowing potential (10pts)";
    "Score: foreshadowing potential (10pts)" -> "Score: anti-trope/originality (10pts)";
    "Score: anti-trope/originality (10pts)" -> "Total ≥ 80?";
    "Total ≥ 80?" -> "APPROVED — proceed to writing" [label="yes"];
    "Total ≥ 80?" -> "List failing dimensions with fix guidance" [label="no"];
    "List failing dimensions with fix guidance" -> "Suggest specific fixes per dimension";
    "Suggest specific fixes per dimension" -> "RETURN — concrete fix suggestions";
}
```

## 铁律

1. **独立评分** — 本 skill 产出评分/审核判断，必须在 context-cleaned 独立 subagent 执行；drafting/planning agent 不得执行本 skill（spec §8.1）
2. **总分 80 = 最低门槛** — < 80 必须返回修改，不商量
3. **核心冲突 < 15 = 自动不通过** — 无论其他维度多高
4. **只审核已生成的内容** — 不为缺失的内容假设分数
5. **每个扣分必须附带具体改进建议** — 不让人类合作者猜测如何改进
6. **分值与结论联动（零 [ERROR] 才可「通过」）** — 报告存在任一 [ERROR] 行（P0 级缺陷）时，「判定」必须为「不通过 (XX分)」，且含 ERROR 的维度得分必须压低到使总分 < 80——分数是缺陷的函数，不得一边列 P0 一边给通过结论（probe15：90 分「通过」的报告同时携带两条 P0 年份互斥，创世检查点无法据此把关）

## 审核清单

参见 `scoring-rubric.md` 获取详细评分标准。

执行顺序：
1. 读完 `world/`（规则、地理、势力、设定集）
2. 读完 `characters/`（主角档案 + 主要配角 + 关系矩阵）
3. 读完 `outline/story_frame.md`（故事框架 / 三幕结构 / 主线节拍）
4. 按 6 个维度逐项打分（每维度单独读，再写分数）
5. 世界一致性逐事件对章号：power_system 章节里程碑表、relationships 演化轨迹与待兑现表、locations 功能事件表、factions 历史关键事件，逐一与 `outline/volume_map.md` 对表；story_frame 无章号层，不得作为章号对照源接受（probe8：power_system 曾以「story_frame 章节里程碑」作假自证）；发现两套以上互斥编年即世界一致性维度判不通过。**年份锚单源核对**：若 `world/story_bible.md` 含「世界史时间线」表，以下十三个 producer 文件的绝对年数必须逐一枚举核对到该表（其余文件复述年数即计 ERROR——同一锚两套年数必互斥）：`outline/story_frame.md`、`outline/volume_map.md`、`outline/rhythm_principles.md`、`outline/thread_map.md`、`world/factions.md`、`world/power_system.md`、`world/locations.md`、`characters/protagonist.md`、`characters/relationships.md`、`truth/pending_hooks.md`、`truth/book_spine.md`、`truth/author_intent.md`、`world/story_bible.md` 自身（表外段落复述年数同罪）；无该表则先报 ERROR（年代锚无单源登记处）
6. 案由事件时序核验：各章「案由/事件」所引用的事件必须**不晚于该章发生**且有人物动线支撑——「章号锚点全对但事件集体不可能」（probe14：第3章案由引用第11章塌方、而主角第6章才首次下矿）不被对表捕获，须逐案由核对首提及事件的时间位置与相关人物的入场/到场章
7. 汇总总分，对照铁律判断通过/不通过

## 输出格式

审核报告写出至 `foundation/review_report.md`：

```markdown
## 基础设定审核报告

**项目**: 《XXX》
**日期**: YYYY-MM-DD
**判定**: 通过 (XX分) / 不通过 (XX分)

### 评分明细

| 维度 | 得分 | 满分 | 评价 |
|------|------|------|------|
| 核心冲突 | XX | 25 | ... |
| 开篇节奏 | XX | 20 | ... |
| 世界一致性 | XX | 20 | ... |
| 角色区分度 | XX | 15 | ... |
| 伏笔潜力 | XX | 10 | ... |
| 反套路/原创性 | XX | 10 | ... |
| **总分** | **XX** | **100** | |

### 不通过维度改进建议

[具体建议，每条指向具体文件/段落]

### 建议修复

- [ERROR] [维度名] [问题描述]：[修复方案 — 改哪个文件哪个段落、修改什么]
```

## 证据引用格式

所有评分扣分和修改建议必须使用精确证据引用格式：

```
文件:段落:具体问题 → 修改建议
```

**引用规范**:
- 文件：相对于项目根目录的路径，如 `world/magic-system.md`
- 段落：章节标题（如 `## 灵能修炼机制`）或行号范围（如 `L45-52`）或关键标识短语（如 `第3段"庶民不能..."`）
- 具体问题：一句客观描述（不评价，只说缺失/矛盾/模糊）
- 修改建议：一句可执行的指令（动词开头：改为/补充/删除/在X与Y之间建立连接）

**引用示例**:

```markdown
### 核心冲突扣分明细

- [扣-5] `outline/story_frame.md:## 第二幕:L120-145:反派目标为"扩张势力"→过于泛化，缺乏与主角的私人关联` → 补充：反派扩张的具体行动中至少一项直接威胁主角已建立的羁绊（如 [具体角色/地点] 位于扩张路径上）

- [扣-3] `characters/villain.md:## 动机:"追求力量"未解释为何追求` → 补充：用 ≤3 句话说明反派追求力量的根本原因（恐惧/创伤/信念），并建立与世界观中某个具体设定的关联

- [扣-2] `world/world-rules.md:## 灵能代价:缺少资源极限` → 补充：灵能消耗的物理/精神极限上限（每日最大使用次数/量）及超额使用的惩罚机制
```

### 评分工作表

每位审核员必须填写完整评分工作表：

```markdown
## 基础设定审核评分工作表

**项目**: 《XXX》
**审核日期**: YYYY-MM-DD
**审核员**: [agent name]

### 一、核心冲突（满分25，最低门槛15）

| 评分项 | 满分 | 得分 | 证据引用 | 裁判理由 |
|--------|------|------|---------|---------|
| 冲突清晰度（对抗双方+赌注明确） | 8 | X | [文件:段落] | [≤1句] |
| 冲突推动力（冲突驱动主角行动而非被动卷入） | 7 | X | [文件:段落] | [≤1句] |
| 私人关联（冲突与主角有个人层面的利害关系） | 6 | X | [文件:段落] | [≤1句] |
| 三级递进（显性→潜在→哲学三层冲突均已定义） | 4 | X | [文件:段落] | [≤1句] |
| **小计** | **25** | **XX** | | |

### 二、开篇节奏（满分20）

| 评分项 | 满分 | 得分 | 证据引用 | 裁判理由 |
|--------|------|------|---------|---------|
| 钩子强度（前500字建立好奇心） | 8 | X | [文件:段落] | [≤1句] |
| 信息密度（前3章必要世界观信息分布合理不倾泻） | 7 | X | [文件:段落] | [≤1句] |
| 进度速度（前3章事件驱动而非设定驱动） | 5 | X | [文件:段落] | [≤1句] |
| **小计** | **20** | **XX** | | |

### 三、世界一致性（满分20）

| 评分项 | 满分 | 得分 | 证据引用 | 裁判理由 |
|--------|------|------|---------|---------|
| 规则内部一致性（A规则不违反B规则） | 8 | X | [文件:段落] | [≤1句] |
| 经济合理性（资源/货币/权力分布可自洽运转） | 6 | X | [文件:段落] | [≤1句] |
| 技术/魔法边界（能力上限+代价已定义） | 6 | X | [文件:段落] | [≤1句] |
| **小计** | **20** | **XX** | | |

### 四、角色区分度（满分15）

| 评分项 | 满分 | 得分 | 证据引用 | 裁判理由 |
|--------|------|------|---------|---------|
| 声音区分（≥3主要角色语音/措辞/节奏可互盲辨） | 6 | X | [文件:段落] | [≤1句] |
| 动机独立性（每个主要角色有独立于主角的目标） | 5 | X | [文件:段落] | [≤1句] |
| 缺陷真实（每个主要角色有影响决策的真实缺陷） | 4 | X | [文件:段落] | [≤1句] |
| **小计** | **15** | **XX** | | |

### 五、伏笔潜力（满分10）

| 评分项 | 满分 | 得分 | 证据引用 | 裁判理由 |
|--------|------|------|---------|---------|
| 可种植空间（设定中≥3处可发展长线伏笔的模糊点） | 5 | X | [文件:段落] | [≤1句] |
| 呼应可能性（设定元素存在跨卷呼应潜力） | 5 | X | [文件:段落] | [≤1句] |
| **小计** | **10** | **XX** | | |

### 六、反套路/原创性（满分10）

| 评分项 | 满分 | 得分 | 证据引用 | 裁判理由 |
|--------|------|------|---------|---------|
| 套路依赖度（单条 trope 的 signatures 命中次数 ≤ overuse_threshold，逐条计数） | 5 | X | [文件:段落] | [≤1句] |
| 反转/新颖度（核心设定存在 ≥1 处对题材套路的颠覆或新颖组合） | 5 | X | [文件:段落] | [≤1句] |
| **小计** | **10** | **XX** | | |

**评分程序：** 读取 `genre-config.json` 的 `trope_inventory`，将 `outline/story_frame.md` 的弧节拍对照每个套路的 `signatures`；**违规的唯一口径是「单条 trope」的 signatures 命中次数 > `overuse_threshold`（per-trope 计数）**——「出现了多少条 trope 类型」不是违规口径（类型可以全部出现而每条命中都很低，probe15 曾在同一报告里两处口径互斥）。命中超阈 → 套路依赖度扣分，缺陷表逐条列出：trope 名 + 命中次数 + 命中的节拍/文件段落 + `rewrite_hint` 指名改哪个文件哪个小节（无定位的「至少改写一处」建议只会让修订循环空转）。维度明细与缺陷表必须用同一份计数。

### 总评

| 维度 | 得分 | 满分 | 占比 |
|------|------|------|------|
| 核心冲突 | XX | 25 | XX% |
| 开篇节奏 | XX | 20 | XX% |
| 世界一致性 | XX | 20 | XX% |
| 角色区分度 | XX | 15 | XX% |
| 伏笔潜力 | XX | 10 | XX% |
| 反套路/原创性 | XX | 10 | XX% |
| **总分** | **XX** | **100** | **XX%** |

### 铁律检查

- [ ] 总分 ≥ 80（通过门槛）
- [ ] 核心冲突 ≥ 15（自动通过子条件）

**判定**: 通过 / 不通过

### 不通过维度修复处方

_（如通过则此节留空）_

| 优先级 | 维度 | 问题 | 修复处方 | 预期提分 |
|--------|------|------|---------|---------|
| P0 | [维度] | [文件:段落:问题] | [具体修改步骤+目标状态] | +X |
| P1 | [维度] | [文件:段落:问题] | [具体修改步骤+目标状态] | +Y |
```

## Anti-Rationalization

| Excuse | Reality |
|--------|---------|
| "60分也差不多可以开始写了" | 基础不牢，写到20章必崩 |
| "核心冲突以后补上" | 没有核心冲突的故事没有灵魂，读者能感受到 |
| "角色区分度不重要，故事好就行" | 同质化角色 = 读者分不清谁是谁 = 弃书 |
| "这些维度太严格了" | 6维度 ×简单评分 = 最简单的系统性质量把控 |
| "证据引用太费事，大致说一下就行" | 无精确引用的扣分 = 不可验证 = human partner 无法定位修复 |
