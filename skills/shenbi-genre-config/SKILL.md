---
name: shenbi-genre-config
description: Use when configuring or updating genre rules, modifying fatigue word
  lists, calibrating pacing rules, defining chapter types, activating audit dimensions,
  or adding custom rules for a novel
contract:
  kind: artifact
  reads:
  - novel.json
  - genre-config.json
  writes:
  - file: genre-config-decisions.json
    mode: create_or_overwrite
  updates:
  - file: genre-config.json
    mode: create_or_overwrite
---
<!-- AUTO-CHECK-START -->

## auto-check (generated -- do not edit)

### invariants

- approval decision valid
- audit dimension count
- banned words have replacements
- cautioned words have replacements
- chapter type count
- disabled dimensions have rules
- fatigue word count
- top level keyset

<!-- AUTO-CHECK-END -->

<!-- AUTO-GENERATED from frontmatter — do not edit -->

## 数据契约

- **Reads:** novel.json, genre-config.json
- **Writes:** genre-config-decisions.json
- **Updates:** genre-config.json

<!-- END AUTO-GENERATED -->

# 题材配置管理

**职责边界**：worldbuilding 创建 `genre-config.json` 的初始 stub（仅含题材/语言/基本审计维度）。本 skill 负责细化为完整配置：疲劳词列表、节奏规则、章节类型、审计维度激活、自定义禁忌词、每章字数基线（chapter_word，章数数学与字数地板的同源值）。如果 `genre-config.json` 已由 worldbuilding 创建，本 skill 读取并细化；如果不存在，本 skill 创建。

管理 `genre-config.json`。负责疲劳词、节奏规则、章节类型、审计维度、自定义规则。

## 流程

```dot
digraph genre_config {
    "Read novel.json" -> "Read existing genre-config.json (if any)";
    "Read existing config" -> "Identify config change need";
    "Identify config change need" -> "Backup genre-config.json to genre-config.json.bak";
    "Backup genre-config.json to genre-config.json.bak" -> "Modify target section";
    "Modify target section" -> "Validate no conflict with other sections";
    "Validate" -> "Human reviews";
    "Human reviews" -> "Revise" [label="rejected"];
    "Human reviews" -> "Write to genre-config.json" [label="approved"];
}
```

## 决策留痕（decisions sidecar）

每次配置变更输出 `genre-config-decisions.json`（schema `shenbi-decisions-v1`，
非章节型：无 chapter 字段）。禁用/删除 critical 审计维度（texture/antiAi/continuity）
时，必须包含一条 `selections[]` 条目：`basis: manual_override`，rationale 为
50-100 字的合并变更理由（说明替代检测机制）——治理层据此放行，缺失或不足
50 字整次更新被拒绝回滚。

## 铁律

1. **改前必读** — 修改前必须读完整文件，避免冲突
2. **改后必验** — 修改后必须与已有 audit_drift 对比，避免覆盖已确认的纠偏
3. **人类必批** — 配置变更需人类合作者确认
4. **可回滚** — 修改前必须先备份（cp genre-config.json genre-config.json.bak）
5. **格式一致** — 修改必须保持 JSON 格式与字段结构
6. **审批留痕** — 每次配置变更输出必须包含审批决定区块，列出：(a) 变更内容、(b) 变更原因、(c) 冲突检查结果、(d) 明确的批准/驳回复选框。缺少审批区块的输出视为无效

## 配置文件结构

`genre-config.json` 通常包含以下 section：

```json
{
  "version": "1.0",
  "updated": "YYYY-MM-DD",
  "fatigue_words": {
    "forbidden": ["心中暗道", "不由得想到", "..."],
    "caution": ["眼中闪过一丝", "不禁感慨", "..."],
    "replacements": {
      "微微一笑": ["嘴角轻扬", "唇角微勾"]
    }
  },
  "pacing": {
    "soft_range": 0.15,
    "hard_range": 0.30,
    "min_chapters_per_cycle": 8,
    "max_chapters_per_cycle": 15
  },
  "trope_inventory": {
    "overuse_threshold": 3,
    "tropes": [
      {
        "name": " trope 名（如 穿越者金手指）",
        "role": "该 trope 承担的结构职能",
        "plan": "使用计划与代价约束",
        "signatures": ["该 trope 的文本指纹（命中即计入使用）"],
        "rewrite_hint": "超阈值时的改写方向"
      }
    ]
  },
  "chapter_types": {
    "battle": { "max_consecutive": 2, "warning_threshold": 3 },
    "dialogue": { "max_consecutive": 3, "warning_threshold": 4 },
    "memorial": { "max_consecutive": 1, "warning_threshold": 2 },
    "...": "..."
  },
  "primary_platform": "qidian",
  "market_params": {
    "payoff_density": { "window": 3, "min": 1 },
    "hook_grading": { "max_consecutive_micro": 2 },
    "voice_density_min": { "min_per_chapter": 2 },
    "meme_quota": { "per_volume": 3 },
    "cold_streak_cap": { "max": 3, "shadow": true },
    "hot_hook_floor": { "window": 10, "min": 1, "shadow": true },
    "payoff_magnitude_floor": { "window": 6, "min": "中", "shadow": true },
    "temperature_profile": { "window": 10, "hot_ratio_min": 0.2 },
    "hook_max_age": { "max": 8, "shadow": true },
    "hook_defer_budget": { "per_volume": 3 },
    "hook_rotation": { "shadow": true },
    "volume_opening_protocol": { "热开篇": "危机/对手动作开场，卷首前三章任一不中须整章重排", "倒计时": "每章尾锚一个不可逆倒数事件", "shadow": true },
    "quote_anchor": { "shadow": true },
    "retention_anchor": { "from_ch": 1, "to_ch": null, "shadow": true }
  },
  "domain_lexicon": {
    "voice_verbs": ["示例动词"],
    "simile_domains": { "示例域": ["示例词"] },
    "opening_verb_families": { "示例族": ["示例动作"] },
    "monotonous_opener_families": ["示例族"],
    "counter_anchors": [
      { "counter": "示例计数名", "family": ["示例量词"], "anchors": ["示例锚词"] }
    ],
    "ending_archetypes": [{ "name": "示例收束形", "pattern": "示例.*收束" }],
    "currency_units": ["示例币"],
    "drift_system_terms": ["示例系统词"],
    "drift_pattern_fingerprints": ["示例指纹"],
    "reserved_names": ["示例禁用名"],
    "known_orgs": ["示例机构"]
  },
  "chapter_word": {
    "default": 3200,
    "min": 2800,
    "max": 4000,
    "fanqie_update": { "min": 1800, "max": 2800 },
    "chapter_header_style": "english",
    "note": "每章目标字数（total_chars 口径，剥 SCENE 标记行）。#72 双平台：起点粒度原生生成（primary_platform=qidian，2800-4000 带，default=3200）；番茄发布层以场景为原子组更（fanqie_update 1800-2800，见 release_split v2）——1800 更下限为 #72 用户决策（旧检索的 2000 红线系 2200 单档时代口径，双平台决策取代）。这是章数数学的唯一基线：G0.3 用 ceil(target_word_count / default) 推章数；G2/G4 每章硬地板读 min、天花板读 max（#72 口径统一，大章概念退役——战役/审判大节拍由发布层场景组更承接）。从 novel.json 的 target_word_count 与 target_total_chapters（预算章数）共同推导，保量校验：default × 0.95 ≥ target/target_total_chapters（分母=预算章数；禁止卷间缓冲章等任何虚增章数充当分母——probe8 实测幽灵章教训）。"
  },
  "audit_dimensions": {
    "antiAi": true,
    "character": true,
    "motivation": true,
    "pacing": true,
    "continuity": true,
    "...": "..."
  },
  "custom_rules": [
    {
      "id": "rule-001",
      "description": "...",
      "enforcement": "warning | blocking",
      "example": "..."
    }
  ]
}
```

## 配置操作

### 1. 疲劳词管理

#### 禁用词

出现即报错。规则：
- 每条禁用词必须可定位
- 禁用词总数建议 ≤ 50（过多 = 写作束缚）
- 禁用词来源于审计累积，非凭空添加

#### 慎用词

每章超 3 次报警。规则：
- 慎用词应给出 1-3 个替换建议
- 慎用词可累积（不轻易删）
- 慎用词数量无上限

#### 替换建议

每条替换建议必须可被作者接受（即"自然得不像替换"）。

### 2. 节奏规则

| 字段 | 默认 | 说明 |
|------|------|------|
| soft_range | 0.15 | 字数软区间 ±15% |
| hard_range | 0.30 | 字数硬上限 ±30% |
| min_chapters_per_cycle | 8 | 节奏循环最小章节数 |
| max_chapters_per_cycle | 15 | 节奏循环最大章节数 |

### 3. 章节类型

每个章节类型定义：
- `max_consecutive`: 连续出现该类型章节的最大数
- `warning_threshold`: 触发警告的连续数

### 4. 审计维度

每个维度可启用/禁用：

| 维度 | 启用后影响 |
|------|----------|
| antiAi | 反 AI 检测审计 |
| character | 角色 OOC 审计 |
| motivation | 主角动机审计（固定组步承接，键保留合法） |
| pacing | 节奏审计 |
| continuity | 跨章连续性审计 |
| foreshadowing | 伏笔审计 |
| sensitivity | 敏感内容审计（固定组步承接，键保留合法） |
| worldRules | 世界规则审计（固定组步承接，键保留合法） |
| dialogue | 对话质量审计（固定组步承接，键保留合法） |
| texture | 文字质感审计（固定组步承接，键保留合法） |

### 5. 自定义规则

项目级规则：
- `id`: 唯一标识
- `description`: 规则描述
- `enforcement`: warning / blocking
- `example`: 违规示例

## 修改流程

### 1. 备份

```bash
cp genre-config.json genre-config.json.bak
```

### 2. 修改

按目标 section 修改，保留其他 section 不变。

### 3. 验证

- JSON 格式合法
- 与已有 audit_drift 不冲突
- 字段结构正确

### 4. 人工审批

- 列出修改点（diff）
- 说明修改原因
- 人类批准后写入

### 5. 写入

写入 `genre-config.json`，更新 `updated` 字段为当前日期。

## 输出格式

修改时输出 diff：

```markdown
## 配置修改建议

**修改时间**: YYYY-MM-DD
**备份**: genre-config.json.bak

### 变更 diff

```json
{
  "fatigue_words": {
    "forbidden": {
      "before": ["心中暗道"],
      "after": ["心中暗道", "眸光一闪"]
    }
  },
  "audit_dimensions": {
    "foreshadowing": {
      "before": false,
      "after": true
    }
  }
}
```

### 修改原因

- 禁用词: [来源 audit_drift 第N章，X 词出现 Y 次]
- 审计维度: [新增伏笔审计以匹配 Phase 3 引入]

### 冲突检查

- [ ] 不与 audit_drift 中已确认纠偏矛盾
- [ ] 不破坏已有自定义规则
- [ ] 不与 novel.json 的题材标记矛盾

### 人类审批（铁律 6 强制要求）

**变更内容**:
- 禁用词: [具体列出增/删/改项]
- 审计维度: [具体列出启用/禁用项]
- 自定义规则: [具体列出增/删/改项]
- 其他: [节奏阈值/章节类型等]

**变更原因**: [每条变更的理由，如"来源于 audit_drift 第N章反馈"]

**冲突检查通过项**:
- [ ] 不与 audit_drift 中已确认纠偏矛盾
- [ ] 不破坏已有自定义规则
- [ ] 不与 novel.json 的题材标记矛盾

**审批决定**（必须勾选其一）:
- [ ] **批准** — 应用全部变更，写入 genre-config.json
- [ ] **驳回** — 不应用，需要修改以下项: _______
```

### genre-config.json 字段规范

输出文件必须通过以下自动化检查。不通过 = 不合格。

| 字段 | 类型 | 必填 | 约束 |
|------|------|------|------|
| version | string | 是 | 格式 `"N.N"` |
| updated | string | 是 | 格式 `"YYYY-MM-DD"` |
| fatigue_words.forbidden | string[] | 是 | ≤ 50 项，每项在 replacements 中有 ≥ 1 替换 |
| fatigue_words.caution | string[] | 是 | 每项在 replacements 中有 ≥ 1 替换 |
| fatigue_words.replacements | object | 是 | key 对应禁用/慎用词，value 为 string[] |
| pacing.soft_range | number | 是 | 0-1 |
| pacing.hard_range | number | 是 | 0-1 |
| pacing.min_chapters_per_cycle | integer | 是 | ≥ 1 |
| pacing.max_chapters_per_cycle | integer | 是 | ≥ min_chapters_per_cycle |
| chapter_types | object | 是 | 6-10 个类型，每个含 max_consecutive + warning_threshold |
| audit_dimensions | object | 是 | 5-10 个维度，值均为 boolean |
| custom_rules | array | 否 | 每项含 id/description/enforcement/example，enforcement ∈ {warning, blocking} |
| approval | object | 是 | **REQUIRED**。含 reviewer/decision/date，decision ∈ {approved, rejected}。缺失即不合格 |

**顶层字段**：8 必填（version, updated, fatigue_words, pacing, chapter_types, audit_dimensions, custom_rules, approval——trope_inventory 为可选基线块而非必填）+ 5 可选（trope_inventory——每条 trope 必含 name/role/plan/signatures/rewrite_hint，块内必含 overuse_threshold 数值；chapter_word——章数数学/字数地板的同源基线块，见上文模板；可选子键 chapter_header_style：english（缺省，z11 F1301 契约头形不变）|two_line_zh（spec #84——章文件两行式中文章头，dispatch_helper 注入器按首个字面 META-END 感知判据）；primary_platform——#72 双平台发布层键 qidian|fanqie，缺省时消费方回退 v1 默认；market_params——#73 市场参数块：payoff_density（window∈[1,10]/min≥1）/hook_grading（max_consecutive_micro∈[1,3]）两键块在场必齐（spec #82 起 emotion_band 退役——死键，存量容忍新项目勿写；新增九键 spec #82：cold_streak_cap max∈[1,12]/hot_hook_floor window∈[1,50] min≥1/payoff_magnitude_floor window∈[1,50] min 小中大或数值/temperature_profile window∈[1,50] hot_ratio_min∈(0,1]/hook_max_age max∈[1,50]/hook_defer_budget per_volume∈[0,20]/hook_rotation·quote_anchor shadow 位/retention_anchor from_ch≥1 to_ch null 或 ≥from_ch——全部可选、shadow 默认 true 首束 WARN 试运行；spec #83 §10 shadow 位键 post_transition_cross（POST 转折词交叉门 cd.post_transition_cross 的转正旗标，束4 后入枚举）；spec #95 T2 新增 volume_opening_protocol——卷期开卷热协议（扁平标量子键，热开篇/倒计时等；planning/drafting 经 volume_opening_protocol extractor 常驻注入，冷三连 cp.cold_opening_triple shadow WARN 挂此键）——全部可选、shadow 默认 true），voice_density_min/meme_quota 数值域随 #76 定档；domain_lexicon——题材中性词表块（voice_verbs 每项 ≥2 字 / simile_domains / opening_verb_families / monotonous_opener_families / counter_anchors（counter+family+anchors）/ ending_archetypes（name+可编译 pattern）/ currency_units / drift_system_terms / drift_pattern_fingerprints / reserved_names / known_orgs，全部默认空表、块内 extra=forbid；块缺席即中性空词表，**写侧锚点：本文件模板与键集说明是 domain_lexicon 的权威写入声明**，供 schema validator 与写审计消费）——顶层缺块合法（存量兼容），块内缺子键或越域 FAIL）。

### 可自动检查的计数规则

| 检查项 | 规则 | 不合格条件 |
|--------|------|----------|
| 顶层键集 | 8 必填 + 可选 trope_inventory/chapter_word/primary_platform/market_params/domain_lexicon，不得有未知键 | 缺必填键或出现未知键 |
| approval 字段存在 | 必须 | 缺失 |
| approval.decision | approved 或 rejected | 其他值 |
| 禁用词数 | ≤ 50 | > 50 |
| 禁用词替换全覆盖 | 每条禁用词在 replacements 中有 ≥ 1 替换项 | 存在无替换的禁用词 |
| 慎用词替换全覆盖 | 每条慎用词在 replacements 中有 ≥ 1 替换项 | 存在无替换的慎用词 |
| 章节类型数 | 6-10 | < 6 或 > 10 |
| 审计维度数 | 5-10 | < 5 或 > 10 |
| 禁用维度理由 | audit_dimensions 中每个设为 false 的维度必须在 custom_rules 中有对应的禁用理由规则 | 存在 false 维度无对应规则 |

## 汇总

```markdown
## 题材配置修改汇总

**更新时间**: YYYY-MM-DD
**修改项数**: X

| Section | 字段 | 变更类型 | 原因 |
|---------|------|---------|------|
| fatigue_words | forbidden | 新增 | audit_drift X |
| audit_dimensions | foreshadowing | 启用 | Phase 3 |
| ... | ... | ... | ... |

### 配置一致性

- [ ] JSON 格式合法
- [ ] 字段结构一致
- [ ] 备份文件存在
- [ ] 人类批准已确认

### 后续影响

- 启用新审计维度 → 下次审计自动包含
- 新增禁用词 → 下次写作实时检测
- 修改节奏阈值 → 影响 length-normalizing 与 chapter-pattern
```

## Anti-Rationalization

| Excuse | Reality |
|--------|---------|
| "改配置前不用备份" | 备份 = 回滚的最后手段；不备份 = 改坏无法恢复 |
| "禁用词越多越好" | 过多禁用词 = 写作束缚 = 创作质量下降 |
| "审计全开" | 全开 = 误报率上升 + 审计耗时 = 写作流程被淹没 |
| "自定义规则随便加" | 自定义规则 = 项目级硬约束；滥用 = 规则相互冲突 |

## decisions sidecar 必填字段（字段级闭集 —— G4.dec 逐字段校验，多余/缺失/自造值即 FAIL）

每次执行后**必须写出** `genre-config-decisions.json`（decisions sidecar，schema `shenbi-decisions-v1`）。

### 顶层：仅此六键，禁止自造（probe4/pro5 实测曾多出 conflict_check/apply/approval 而被拒）

- `$schema`: `shenbi-decisions-v1`（固定值）
- `skill`: 本技能名
- `chapter`: 非章节产物用 `null`
- `produced_at`: 本轮 ISO-8601 时间戳
- `selections`: 数组（本 skill 必填）
- `adjustments`: 数组（无真实 threshold override / drift 冲突时用 `[]`——合法且诚实，禁止为凑数伪造条目）

### selections[] 条目：仅此六字段（extra: forbid）

- `target`: 字符串（如 `"genre-config.json#chapter_word"`）
- `selected`: **字符串数组**（禁止写成单个字符串）
- `basis`: 仅四枚举字面值之一 `adjacent_to_target_chapter` / `arc_relevance` / `volume_scope` / `manual_override`
- `severity`: `low` / `medium` / `high`
- `omitted`: 字符串数组（缺省 `[]`）
- `rationale`: **≤100 字**（中文按字符计）；仅 `manual_override` 或 `medium`/`high` 必附，routine+low 禁附

### adjustments[] 条目：仅此四字段（extra: forbid）

- `issue_id`: 字符串
- `severity`: `low` / `medium` / `high`（必填）
- `handling`: 仅四枚举字面值之一 `compensate_via_pacing` / `explicit_callout` / `defer_to_next_chapter` / `ignore`（**禁止自由文本**）
- `rationale`: 必填、非空、**≤100 字**——说明性长文禁入 handling/rationale，写入主文件 approval 审批区块

### 完整合法示例（结构照抄，数值换成本轮实际取值）

```json
{
  "$schema": "shenbi-decisions-v1",
  "skill": "shenbi-genre-config",
  "chapter": null,
  "produced_at": "<本轮时间戳>",
  "selections": [
    {"target": "genre-config.json#chapter_word", "selected": ["default=<本轮值>", "min=<本轮值>", "max=<本轮值>"], "basis": "volume_scope", "severity": "medium", "omitted": [], "rationale": "对齐 G0.3 章数数学：ceil(target/default)=总章数，与 G2/G4 每章字数地板同源；保量校验通过。（≤100 字）"}
  ],
  "adjustments": []
}
```

### 主文件 genre-config.json 键集（write-audit 越权红线）

顶层仅十三键（snake_case）：`version` / `updated` / `fatigue_words` / `pacing` / `chapter_types` / `audit_dimensions` / `custom_rules` / `trope_inventory` / `chapter_word` / `primary_platform` / `market_params` / `domain_lexicon` / `approval`（后五者为可选）。修改变更走既有键内更新，**不得自造顶层键、不得改键名大小写风格**；变更说明长文写入 `approval` 审批区块，不进 sidecar。
