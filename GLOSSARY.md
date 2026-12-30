# 术语表

> Matt Pocock 领域术语表（单一真源）。所有 skill、契约、文档与代码均应使用本表定义的规范术语，禁止漂移到「避免：」列出的同义词。机器门禁只读消费本表「避免：」条目，绝不自动覆盖本文件。

## 核心协作与工件

### 真值文件（truth files）

存放小说项目持久状态的规范文件集合（位于 `truth/`、`outline/`、`world/`、`characters/` 等目录，清单唯一源为 `docs/framework/truth-files.yaml`）。避免：truth-files。

### 伏笔账本（hook ledger）

追踪伏笔埋设、推进、触发与回收的台账（`truth/pending_hooks.md`）。避免：hook pool。

### 人类合作者（your human partner）

对创作方向、检查点与人工覆写做最终裁决的作者本人。避免：the author。

### 章备忘录（chapter memo）

章节规划产物 `plans/chapter-N-plan.md`，用于驱动正文起草与合规审核。

### 决策伴生文件（decisions sidecar）

与自然语言主产物配对的结构化 JSON 决策摘要：通用型使用 `shenbi-decisions-v1`（`DecisionsDoc`）；章节修订专用的 `chapter-N-revision-decisions.json` 使用 `shenbi-revision-decisions-v1`（`RevisionDecisionsDoc`）。所有 `*-decisions.json` 均启用 `extra="forbid"`。

### 事实库（facts store）

`truth/facts/` 下的三维结构化 JSON（`props.json`、`counters.json`、`identity.json`），记录道具归属、单调计数器与身份别名事件。

## 门禁与质量体系

### 门禁 G0–G7

流水线分阶段质量闸门：G0 环境与契约、G1 快照与安全、G2 产物基础校验（含字数与 decisions schema）、G3 独立评分、G4 技能结构校验、G5 阶段门槛、G6 流水线收敛、G7 终审与审计闭环。

### 章节字数口径（total_chars_md_text）

衡量章节长度并与 `chapter_word` / `target_word_count` 阈值比较的唯一口径：**Markdown 正文非空白总字符数**（含中文标点，由 `gates.shared.total_chars_md_text` 计算）。禁止拿纯汉字计数 `word_count_md` 与 `chapter_word` 或 `target_word_count` 阈值比较。

### 评分与阈值刻度

框架与审核报告采用 0–100 分制：阶层晋级 `>= 94`，单项通过 `>= 90`，有条件通过 `75–89`，边缘 `60–74`，收敛目标 `100`；`scoring.py` 维度权重为 `0–100` 百分整数（合计 100）。`ScoreReport` 等模型如用小数比例须显式命名并区分量程。

### 共鸣分动态地板

基于最近窗口滚动 P25 计算并钳位在 `[50, 80]` 的共鸣分路由阈值，来源枚举为 `FloorSource`（`p25` / `config_fallback` / `window_starved`）。

## 状态、严重度与修订

### 状态词表（status-vocab）

全框架所有枚举与状态字面量的唯一裁决登记表在 `docs/framework/status-vocab.md`，由 `tools/lint_status_strings.py` 与 `src/shenbi/contracts/enums.py` 双向对账。

### 审计严重度（Severity）

审计产物问题等级三档：`BLOCKING` / `CRITICAL` / `MINOR`。旧词映射唯一源为 `shenbi.contracts.severity.LEGACY_SEVERITY_MAP`。

### 修订模式（RevisionMode）

章节修订的唯一五值枚举：`spot-fix` / `regenerate` / `constrained-regenerate` / `reconstruction` / `no-revision`（读侧兼容旧值 `no_op → no-revision`）。禁止在 SKILL 提示词或契约中另造未登记模式词。

### 弧兑现裁决（ArcPayoffVerdict）

弧兑现审核的唯一三值裁决：`放行` / `阻断` / `暂缓`。

### 跨卷桥状态（BridgeStatus）

`truth/bridge_tracker.md` 的唯一三值状态：`PENDING` / `ACTIVATED` / `DEFERRED`。

## 命名、字段与时间规范

### 配置键命名规范

`genre-config.json` 与所有新 JSON schema 一律使用 `snake_case` 英文键名，禁止混用 camelCase 与中文键；目标字数字段唯一规范名为 `target_word_count`（避免：target_words）。

### UTC 时间戳（now_iso）

框架内所有机器写入的 ISO 8601 时间戳必须由 `shenbi.safe_write.now_iso()` 统一生成（UTC 带时区偏移），禁止散落调用 `datetime.now()` 或手拼 `strftime`。
