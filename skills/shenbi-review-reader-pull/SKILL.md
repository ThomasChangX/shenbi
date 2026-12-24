---
name: shenbi-review-reader-pull
description: Use when a finished chapter needs a reader-pull audit (opening hook,
  chapter-end suspense, expectation management)
requires_independent_agent: true
contract:
  kind: report
  reads:
  - chapters/chapter-N.md
  - plans/chapter-N-plan.md
  - truth/pending_hooks.md
  writes:
  - file: audits/chapter-N-reader-pull.md
    mode: create_or_overwrite
  - file: audits/chapter-{N+1}-reader-pull.md
    mode: create_or_overwrite
  updates: []
---
<!-- DEPRECATED: Superseded by shenbi-review-group-craft (2026-07-19). -->
> **RETIRED**: This skill is no longer routed or dispatched. Its coverage moved to
> `shenbi-review-group-craft` (see that skill's SKILL.md). This body is retained for
> reference only — do not follow its instructions in current pipelines.

<!-- This skill is retained for reference. Do not dispatch. -->

<!-- AUTO-CHECK-START -->

## auto-check (generated -- do not edit)

<!-- AUTO-CHECK-END -->

<!-- AUTO-GENERATED from frontmatter — do not edit -->

## 数据契约

- **Reads:** chapters/chapter-N.md, plans/chapter-N-plan.md, truth/pending_hooks.md
- **Writes:** audits/chapter-N-reader-pull.md, audits/chapter-{N+1}-reader-pull.md
- **Updates:** none

<!-- END AUTO-GENERATED -->

# 读者牵引力审计

**已退役正文**（历史描述，现行职责由 shenbi-review-group-craft 承接）：历史上面向检查章节开头钩子强度、章尾悬念、读者期待管理。

> 激活条件：由 `genre-config.json` 的 `audit_dimensions` 包含维度 32 时激活。

> 与 `shenbi-review-foreshadowing` 区别：伏笔审计检查"伏笔池中伏笔的兑现与培育"，本审计检查"读者追读冲动的即时刺激"。

## 流程

```dot
digraph review_reader_pull {
    "Read chapter content" -> "Read plans/chapter-N-plan.md (memo section 2: reader wait)";
    "Read plans/chapter-N-plan.md" -> "Read truth/pending_hooks.md (active hook pressure)";
    "Read truth/pending_hooks.md" -> "Check opening hook strength";
    "Check opening hook strength" -> "Check chapter-end suspense";
    "Check chapter-end suspense" -> "Check expectation management (mid-chapter)";
    "Check expectation management" -> "Compile results";
    "Compile results" -> "Passed?";
    "Passed?" -> "Report PASS" [label="yes"];
    "Passed?" -> "Report issues with severity" [label="no"];
    "Report issues with severity" -> "Suggest specific fixes";
}
```

## 铁律

1. **独立评分** — 本 skill 产出评分/审核判断，必须在 context-cleaned 独立 subagent 执行；drafting/planning agent 不得执行本 skill（spec §8.1）
2. **章头 200 字 = 生死线** — 章节开头无钩子 / 拖沓 / 信息密度低 = error（除非本章承接上章紧急事件）
3. **章尾必须留悬念** — 章尾无悬念 / 无信息落差 / 无改变 = error
4. **期待必须被回应或被管理** — 备忘第 2 段"读者此刻在等什么"在正文中必须有明确回应（兑现/延迟/转方向），缺失 = error
5. **中段必须有牵引点** — 章中每 800-1200 字需有牵引点（冲突/揭示/转折），否则 = warning

## 检查执行

### 1. 开头钩子强度
- 读取章节前 200 字
- 检测钩子类型：
  - 紧急情境（"刀已架在颈上"类）
  - 信息落差（读者已知 + 角色未知 / 反之）
  - 直接冲突（章首即打/即争）
  - 反常情境（违反预期的开场）
  - 回忆/梦境/异常感官（强气氛）
- 钩子强度 = 强（3 项以上）/ 中（1-2 项）/ 弱（0 项）
- 弱钩子 + 非紧急承接 = error

### 2. 章尾悬念
- 读取章节最后 300 字
- 检测悬念类型：
  - 揭示未完（"X 突然发现..."+ 章断）
  - 决策未决（角色面对重大选择 + 章断）
  - 威胁升级（新敌人/危机出现）
  - 信息缺口（关键信息被揭示一半）
  - 反转钩（章末颠覆读者预期）
- 悬念强度 = 强/中/弱
- 弱悬念 = error

### 3. 期待管理
- 读取备忘第 2 段"读者此刻在等什么"
- 在正文中追踪该期待的处理：
  - 兑现：找到对应情节
  - 延迟：找到延后处理的合理段
  - 转方向：期待被引向新焦点
- 完全忽略 = error

### 4. 中段牵引点
- 将章分为段落块（每 800-1200 字一块）
- 每块需有至少一个牵引点：
  - 冲突推进
  - 信息揭示
  - 角色关系变化
  - 伏笔操作（open/advance）
  - 反转或转折
- 连续 2 块无牵引点 = warning

### 5. 钩子池压力平衡
- 读取 `pending_hooks.md` 当前活跃伏笔
- 本章对钩子池的"施加压力 vs 释放压力"对比
- 钩子池持续只施加不释放 > 5 章 = warning（读者疲惫）

## 输出格式

审计报告写出至 `audits/chapter-N-reader-pull.md`：

```markdown
## 读者牵引力审计报告

**章节**: 第N章
**判定**: 通过 / 有瑕疵 / 不通过

### 开头钩子
- 钩子类型: 紧急情境 + 信息落差
- 强度: 强
- 判定: PASS

### 章尾悬念
- 悬念类型: 揭示未完
- 强度: 强
- 判定: PASS

### 期待管理
| 备忘承诺 | 实际处理 | 状态 |
|---------|---------|------|
| 读者等林轩表态 | P18 明确表态 | MATCH |
| 读者等神秘人身份 | 仍未揭示 | HELD（合理）|

### 中段牵引点
| 段落块 | 牵引类型 | 状态 |
|--------|---------|------|
| 0-1000 | 冲突 | OK |
| 1000-2000 | 信息揭示 | OK |
| 2000-3000 | 无 | warning |

### 钩子池压力
- 施加 (open/advance): 3
- 释放 (resolve): 1
- 净压力: +2
- 累计: 第 5 章连续 +

### 评分: X/100 通过

### 建议修复
- [BLOCKING/CRITICAL] [位置] [钩子/悬念/期待问题]：[修复方案]
- [MINOR] [段落块] [牵引点缺失]：[补足方案]
```

## Anti-Rationalization

| Excuse | Reality |
|--------|---------|
| "开篇可以从背景讲起" | 背景 = 读者跳读窗口。网文读者给每章 30 秒判断去留 |
| "章尾可以平静收束" | 平静章尾 = 没有下一章理由。读者合上书 = 弃书 |
| "中段不需要每段都有钩子" | 没有钩子的中段 = 读者跳读。跳读惯性 = 弃书 |
| "期待可以下章再回应" | 期待延后必须在本章有"延后信号"，无信号 = 期待丢失 |

## 缺陷证据格式

每条缺陷/发现报告必须遵循四要素格式：

1. **位置** — `文件路径` L行号-行号（如 `chapters/chapter-5.md` L23-27）
2. **原文引述** — 用 `>` 标记引述原文，≥20 字上下文
3. **违反规则** — 引用 SKILL.md 中的精确规则名（逐字匹配）
4. **严重度** — BLOCKING | CRITICAL | MINOR

缺少任一要素的缺陷报告视为不合格。
