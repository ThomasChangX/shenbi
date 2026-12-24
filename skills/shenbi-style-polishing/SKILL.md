---
name: shenbi-style-polishing
description: Use when a chapter has been drafted and audit-passed, and surface-level
  prose quality needs improvement without altering plot or character
contract:
  kind: artifact
  reads:
  - chapters/chapter-N.md
  - file: genre-config.json
    fields:
    - fatigue_words
  - file: style/style_profile.md
    fields:
    - 11. 综合画像
    - 6. 修辞模式
    - 1. 句长分布
    - 2. 段长分布
  writes: []
  updates:
  - file: chapters/chapter-N.md
    mode: merge_prose
---
<!-- AUTO-CHECK-START -->

## auto-check (generated -- do not edit)

<!-- AUTO-CHECK-END -->

<!-- AUTO-GENERATED from frontmatter — do not edit -->

## 数据契约

- **Reads:** chapters/chapter-N.md, genre-config.json, style/style_profile.md
- **Writes:** none
- **Updates:** chapters/chapter-N.md

<!-- END AUTO-GENERATED -->

# 文字层润色

润色章节的文字表达、节奏和段落呼吸感。禁止增删情节、改变人设、调整主线。

## 流程

```dot
digraph style_polishing {
    "Read chapter content" -> "Read style/style_profile.md (if exists)";
    "Read style/style_profile.md" -> "Read genre-config.json (fatigue_words)";
    "Read genre-config.json" -> "Polish: sentence rhythm";
    "Polish: sentence rhythm" -> "Polish: paragraph breathing";
    "Polish: paragraph breathing" -> "Polish: word choice (replace fatigue words)";
    "Polish: word choice" -> "Check: no plot/character/motivation changes";
    "Check: no plot/character/motivation changes" -> "Verify constraints (word count +-15%, no new events)";
    "Verify constraints (word count +-15%, no new events)" -> "Output scene replacement list + 润色说明(回复内)";
}
```

## 铁律

1. **只改表达，不动情节** — 不能增删事件、不能改变角色行为、不能调整情感基调
2. **只改善，不恶化** — 字数变化 ≤ ±15%，不能引入 AI 味
3. **发现结构问题只标记** — 如果发现需要结构调整的段落，用 `[polisher-note]` 标记，不自行修改
4. **保持风格指纹** — 如果 `style/style_profile.md` 存在，必须遵循风格指纹
5. **边界：仅处理 warning 级表达问题** — 本 skill 处理疲劳词替换、句长/段长节奏调整等表达层优化。若 anti-AI 审计出现 **critical/blocking 级 structural tells（句式规律、结构特征）**，委派给 `shenbi-anti-detect`（靶向改写）。polishing 做"优化"，anti-detect 做"消痕"，不互相替代。

## 润色维度

### 1. 句长控制
- 过长的句子（> 50字）考虑拆分为2-3句
- 过短的连续短句考虑合并以改善节奏
- 目标：句长变异系数 > 0.25

### 2. 段落呼吸
- 过长的段落（> 8句）考虑拆分
- 检查段落首句多样性
- 检查段落间过渡

### 3. 用词替换
- 替换疲劳词（从 `genre-config.json` 的 `fatigue_words` 读取）
- 替换重复高频词
- 避免连续段落使用相同句式

### 4. 修辞优化
- 标记不自然的比喻
- 标记重复的修辞模式
- 不做大的修辞重写

## 输出格式

**管线写面（updates mode `merge_prose`——spec #95 T6a）**：`chapters/chapter-N.md` 走**场景级替换清单**——只重发**需要润色的场景**，未列场景原样保留；写面只认此格式，其它形态（含整章重写）将被 fail-loud 拒收。润色不得删除或挪动 `<!--SCENE-->` 标记行与各场景末钩行（spec #72 场景标记保护条款）。

```
场景2：
<场景 2 润色后的完整全文（含场景钩行）>

场景3：
<场景 3 润色后的完整全文>
```

场景序号=章内 `<!--SCENE-->` 分隔序（1 起）；确定性 applier 按序号整体替换，未匹配序号整清单拒收。

**润色说明**（下方模板，含 `[polisher-note]`）在**回复中呈现**（监控面）——不写盘、不进场景段（写进场景段会被 applier 吸收为章正文污染）：

```markdown
## 润色说明

### 修改统计
- 句子拆分: N处
- 段落重组: N处
- 用词替换: N处
- 总字数变化: +N/-N (X%)

### [polisher-note] (如需)
- [段落位置] 描述: 注意到的结构问题
```

## Anti-Rationalization

| Excuse | Reality |
|--------|---------|
| "顺手把这段情节也改了吧" | plot/motivation 修改属于 revision，不属于 polishing |
| "改得越多越好" | 过度润色 = 抹去作者风格 = AI 味 |
| "这段表达有问题我重写一下" | 重写 = 改变叙事视角 = 超出润色范围 |
| "修辞统一一下更好看" | 修辞多样性是避免 AI 味的关键 |
