# 外部读者锚定盲评包（spec #115 T3 · prereg r3 执行包，2026-12-04）

**用途**：检验 `shenbi-review-resonance` 的 `overall` 分是否能预测真实读者的阅读反应。
**执行**：2 名主评人（作者按纪律不参与），每人独立评 12 章，每章 5 项 1-7 分；$0 API；4h 阅读＋2h 组织＝6 人时。

## 0. 样本（r3，评分前定稿）

- 低分带 ≤76：ch2、ch3（全取 2 章）
- 中分带 77-80：ch1、ch9、**ch15**、ch29、ch45（ch16→ch15 替换）
- 高分带 ≥81：**ch21**、ch19、ch31、ch41、ch49（ch12→ch21 替换）

分层 2/5/5；替换规则（同带、有审计、证据引文归一化存活、章号最近）与三档见 prereg r3。

## 1. 盲评纪律（必须遵守）

1. 只读 `rater-bundle/chapters/item-*.md`，按 `rater-bundle/order-raterN.csv` 顺序；不要在文件名/备注里写章号。
2. 不得打开 `key.csv`（不在 rater-bundle）；不得读 `novel-xinghuo-vol1/truth/resonance_trend.md`、任何 `audits/*resonance*`、或预注册全文判据表（§2 已作废，以 r3 节为准）。
3. reader 副本已剥 PRE/POST/META/SCENE 与章号；只评故事本身。
4. 5 项均用 1-7 分（1=非常低，4=中性，7=非常高）；可写 `notes`，不强制。
5. 填 `rater-bundle/ratings-raterN-template.csv`（item_id 已按阅读序预填），另存为 `rater-bundle/ratings-raterN.csv`。

## 2. 五项 rubric

| q | 维度 | 问题 |
|---|---|---|
| q1 | 继续读意愿 | 读完这章，你想不想立刻读下一章？ |
| q2 | 情绪冲击 | 这章有没有让你产生明确的情绪反应（揪心/爽/好笑/压抑等）？ |
| q3 | 记忆点 | 合上页面后，你能记住至少一个具体画面/句子/动作吗？ |
| q4 | 代入感 | 你是否感到「在场」而非在听概述？ |
| q5 | 推荐意愿 | 你会不会把这一章推荐给同好？ |

## 3. 交付

- 评分文件放回 `rater-bundle/`；
- 运行 `uv run python reports/external-anchor-20261115/analyze.py --ratings reports/external-anchor-20261115/rater-bundle`；
- 输出 `analysis.json`（tier/rho/CI/ICC/void/labels）与 `analysis.md`（四维/q1/每评人/bands/void）。

## 4. 作废/停机（r3）

- 任一评人事前看到 resonance 报告/trend/判据表 → 该评人全部评分作废；
- 评分时 rater-bundle 副本归一化 SHA（NFKC＋去空白与标点）≠ 启动快照 → 该章作废；作废 ≥3 或 n<10 → 研究暂停；
- 评人报告「无法理解 rubric」→ 记录并暂停，修订指导语后重来（不得中途改判据）。

## 5. 文件

- `rater-bundle/`：唯一 rater 包（chapters/order/template/RATER_README；无 key）；
- 分析者面：`key.csv`、`scores-snapshot.csv`（四维＋snapshot_at）、`roles.csv`、`items-sha256.json`、`analyze.py`、`analysis.json/md`；
- 根 `order-rater*.csv`/`ratings-rater*-template.csv` 已删除（r3 起 bundle 唯一）。

## 6. r3 包结构（2026-12-04）

- 唯一 rater 包：`rater-bundle/`（reader 副本/order/template/RATER_README；无 key）。
- 分析者面：`key.csv`、`scores-snapshot.csv`（四维＋snapshot_at）、`roles.csv`、`items-sha256.json`、`analysis.json`。
- 文本版本：三档（material/minor/unverifiable）见 prereg r3。
