---
name: shenbi-chapter-revision
description: "Use when audit found issues in a chapter, fixing review feedback, or revising chapter content based on review results"
contract:
  kind: artifact
  reads:
    - chapters/chapter-N.md
    - chapters/chapter-N-decisions.json
    - audits/chapter-N.aggregate.md
    - file: plans/chapter-N-plan.md
      fields: ["1. 当前任务", "6. 章尾必须发生的改变", "8. 不要做"]
  writes:
    - file: truth/state_snapshot-pre-rev.md
      mode: create_or_overwrite
    - file: chapters/chapter-N-revision-decisions.json
      mode: create_or_overwrite
  updates:
    - file: chapters/chapter-N.md
      mode: merge_prose
---
<!-- AUTO-CHECK-START -->

## auto-check (generated -- do not edit)

<!-- AUTO-CHECK-END -->

<!-- AUTO-GENERATED from frontmatter — do not edit -->

## 数据契约

- **Reads:** chapters/chapter-N.md, chapters/chapter-N-decisions.json, audits/chapter-N.aggregate.md, plans/chapter-N-plan.md
- **Writes:** truth/state_snapshot-pre-rev.md, chapters/chapter-N-revision-decisions.json
- **Updates:** chapters/chapter-N.md

<!-- END AUTO-GENERATED -->

## 场景标记保护条款（spec #72）

修订（merge_prose）不得删除或挪动 `<!--SCENE-->` 标记行与各场景末钩行——
修订后复验将 diff 修订前备份（pipeline 侧 pre-rev 备份文件）的标记行序并重跑场景
检查（场景数/钩声明-实际匹配/字数带）。需要改写场景内部散文时，保持标记
行与钩行原位不动。

# 章节修订

## 流程

```dot
digraph chapter_revision {
    "Receive audit issues" -> "Classify issues by type";
    "Classify issues by type" -> "Select revision mode (auto route)";
    "Select revision mode (auto route)" -> "spot-fix?" [label="local issues"];
    "Select revision mode (auto route)" -> "rewrite/rework?" [label="structural issues"];
    "spot-fix?" -> "Generate PATCHES";
    "rewrite/rework?" -> "Generate REVISED_CONTENT";
    "Generate PATCHES" -> "Apply fixes";
    "Generate REVISED_CONTENT" -> "Apply fixes";
    "Apply fixes" -> "Re-run audit";
    "Re-run audit" -> "Passed?" [label="check acceptance"];
    "Passed?" -> "Done" [label="yes"];
    "Passed?" -> "Reject revision (use best snapshot)" [label="no - worsened"];
    "Passed?" -> "Revise again" [label="no - improved but not passing"];
}
```

## 铁律

1. **只修审计发现的问题** — 不顺手改进无关内容
2. **修订不能恶化** — blocking/critical/AI痕迹三项均不能增加
3. **不超过 ±15% 长度变化** — 修订不是重写整章
4. **最多重试 3 次** — 3次修订后仍未通过，回退到最佳版本
5. **内容保留铁律** — 修订后必须逐项核验：原章节中的关键对话、已兑现伏笔、角色状态变更、场景转换标记不得丢失或改变语义。每次修订输出必须包含"保留核验"区块，列出所有保留项及其原文/修订文对照

## 修订模式选择

参考 `revision-modes.md` 获取完整的模式说明和路由规则。

默认使用 `auto` 模式，自动根据问题类型路由：
- 局部问题 → spot-fix（PATCHES）
- 结构问题 → rewrite（REVISED_CONTENT）
- 混合 → rewrite（保守策略）

## 与专项改章 skill 的委派边界

chapter-revision 是**通用修订入口**，但以下三类问题应优先委派给专项 skill——chapter-revision 仅在这些问题成为修订链路上的阻塞项时才一并处理：

| 问题类型 | 委派目标 skill | 触发判定 |
|---------|--------------|---------|
| 表达层质感（疲劳词、句长、段落呼吸、修辞） | `shenbi-style-polishing` | 审计发现为表达层问题、无情节/角色影响 |
| AI 可检测性标记（structural tells、句式规律） | `shenbi-anti-detect` | anti-ai 审计有 critical/blocking 级标记 |
| 字数越界（< 3000 或 > 10000） | `shenbi-length-normalizing` | 字数 hard-gate 未过 |

**分工原则**：polishing/anti-detect/length-normalizing 只做表面变换（不动情节/角色/伏笔），chapter-revision 处理需要改写叙事内容的 blocking/结构问题。表面问题交给专项 skill，不在本 skill 内重复实现。

## 修订接受条件

```markdown
## Acceptance Criteria

- [ ] blocking_count ≤ 修前值
- [ ] critical_count ≤ 修前值
- [ ] ai_tell_count ≤ 修前值
- [ ] 至少一项有改善
- [ ] 内容保留核验: 关键对话/已兑现伏笔/角色状态变更/场景转换标记全部保留
```

## 回退到最佳版本

3 次修订后仍未通过审计，按以下优先级选择最佳版本回退：
1. **审计分数最高** — blocking + critical + ai_tell 加权总和最低的版本
2. **分数相同时选最新** — 同等分数下选最近一次修订（更贴近人类合作者的最新意图）
3. **标记为 manual** — 回退后在章节文件中追加 `<!-- REVISION_FAILED: 3次修订未通过，已回退至最佳版本 -->`，通知人类合作者手动介入

## 输出格式

**管线派发（自动写面）**：`chapters/chapter-N.md`（updates mode `merge_prose`——spec #95 T6a）走**场景级替换清单**主格式（见下）——写面只认此格式，其它形态将被 fail-loud 拒收：

- **场景级替换清单**（主格式）：只重发**需要修改的场景**，未列场景原样保留——修 3 行不再重掷全章骰。格式（`场景n：` 行后跟该场景全文，直到下一个 `场景k：` 或文末）：

  ```
  场景1：
  <场景 1 修改后的完整全文（含场景钩行，PRE/POST 不在此列）>

  场景3：
  <场景 3 修改后的完整全文>
  ```

  场景序号=章内 `<!--SCENE-->` 分隔序（1 起）。确定性 applier 按序号定位整体替换；未匹配序号整清单拒收（fail-loud）。
- **保留核验区块**（铁律 5）写入 `chapters/chapter-N-revision-decisions.json`（使用 `shenbi-revision-decisions-v1` schema，启用 `extra="forbid"`）——**不进章正文、不进场景段**（进场景段会被 applier 吸收为场景文本）。
  - 所有 `adjustments[]` 条目**必须**包含 `rationale`（≥20 chars，≤100 chars），无论 severity 高低。
- 如果是 `spot-fix`：输出 PATCHES 格式，**人类批准后由监控侧应用**（不经管线自动写面——管线写面对 PATCHES 形态会拒收）。
- 如果是 `regenerate` / `constrained-regenerate` / `reconstruction`：输出完整修订正文，**人类批准后由监控侧替换**（同上；管线自动写面走场景清单——逐场景全列即可达成同效）。


## 重生路由（spec §5.2, §11.3-11.5）

chapter-revision 支持的五种模式与 `shenbi.contracts.enums.RevisionMode` 严格一一对应：

`spot-fix` / `regenerate` / `constrained-regenerate` / `reconstruction` / `no-revision`（读侧兼容旧值 `no_op → no-revision`）。修订路由的三类诊断出口对应：
1. **spot-fix** — 纯工艺问题，生成 PATCHES（现有行为）
2. **regenerate / reconstruction** — 目标未达成（route C 硬二元 BLOCKING），重生对应段落/整章
3. **constrained-regenerate** — 目标未达成 + 工艺问题，带工艺约束的重生调整（**no-revision** 表示无需修改）

### 五步闭环（spec §11.3）

```dot
digraph chapter_revision_loop {
    "Read chapter + audits + resonance diagnosis" -> "Call route_revision(diagnosis)";
    "Call route_revision" -> "Mode?";
    "Mode?" -> "spot-fix: PATCHES" [label="spot-fix"];
    "Mode?" -> "Assemble original items" [label="regenerate/constrained"];
    "Assemble original items" -> "Save state_snapshot-pre-rev.md";
    "Save snapshot" -> "Execute regeneration";
    "Execute regeneration" -> "Rerun state-settling";
    "Rerun state-settling" -> "verify_preservation(original, new_truth)";
    "verify_preservation" -> "Accept" [label="preserved"];
    "verify_preservation" -> "Retry (max 3)" [label="violations"];
}
```

### 铁律（补充）

6. **重生不是润色** — 目标未达成不能用 spot-fix
7. **重生保留已兑现项** — verify_preservation 必须通过
8. **重生后强制 state-settling 重跑** — 否则 truth 文件过时
9. **重生上限 3 次** — 超限触发 `run_escalation_check`

## Anti-Rationalization

| Excuse | Reality |
|--------|---------|
| "修订会让文章更差" | 修订有严格的接受条件，恶化会被拒绝 |
| "直接全部重写更快" | 全部重写 = ±15% 限制失效 = 可能引入新问题 |
| "3次修不好就放弃" | 回退到最佳版本比继续恶化好 |
| "修订太慢了" | 修1章30分钟 vs 读者弃书无价 |

## decisions sidecar 必填字段

每次执行后**必须写出** `chapters/chapter-N-revision-decisions.json`（decisions sidecar，schema `shenbi-revision-decisions-v1`）。必填字段：
- `$schema`: `shenbi-revision-decisions-v1`（固定值）
- `skill`: `shenbi-chapter-revision`
- `chapter`: 章节号（非章节产物用 `null`）
- `produced_at`: UTC ISO-8601 时间戳
- `selections`/`adjustments` 遵循 P2.5：medium/high severity、manual_override、adjustments 必附 ≤100 字 `rationale`；routine+low 禁附
- 可选字段：`severity`、`mode`、`status`、`budget`、`preservation_check`、`acceptance`

> **铁律：所有 adjustments[].rationale 必填 ≥20 字符、≤100 字符，无视 severity 等级。** G4 `chapter_revision` 校验 `len(rationale) >= 20`，空字符串/字段缺失均触发 `thin_rationale` 硬 FAIL。低严重度（low）adjustment 不可省略 rationale——可用一句话指向 defer 目标或 accept_open 理由（如「本章无 Y 描写，留待 ch6 Y 节点补完」）。本铁律自 probe26/27 两轮复现后固化，sessions 20-21 已交叉验证。
- `severity` 取值必须是 `low` / `medium` / `high` 三值之一（词表主域见 docs/framework/status-vocab.md#域清单 的 RevisionSeverity 行；G4 对越表值判 FAIL）；顶层 `status` 必须 ∈ `preserved|skipped|delegated|reconstructed_from_cross_source_evidence`，`mode` 必须 ∈ `spot-fix|regenerate|constrained-regenerate|reconstruction|no-revision`（G4 值域校验，spec #34）
