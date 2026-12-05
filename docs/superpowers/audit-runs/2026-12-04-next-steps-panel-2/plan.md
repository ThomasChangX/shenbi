# panel-2 综合方案 v3 · PR #423 合并之后的下一步 · 2026-12-05

> **性质**：协调者综合 Stage A 两席发现后的裁决与排序，经**两轮独立评分**修订：v1→v2 按第一轮 6 个落点（M1–M6），**v2→v3 按第二轮 10 个落点（R1–R10）**。评分记录见 [`scoring-round1.md`](scoring-round1.md)／[`scoring-round2.md`](scoring-round2.md)；被评分的原文快照保留为 [`plan.v1-scored.md`](plan.v1-scored.md)／[`plan.v2-scored.md`](plan.v2-scored.md)。
> **行号引用以快照为准**：第二轮评分记录与本文件 §10 里的 `plan.md:<行>` 指向 **v2 快照**；本文件（v3）行号已变。
> **用户裁定（2026-12-05，按专家团最优建议）**：①**A′（`sdd-next.md:88`）不动**——保住条件从句与「要回退用备份目录」回退路径（I9 引用它）；②**不开第三轮评分**（本对象第 2 轮，协议 §5.3 止损在连续三轮）——R1–R10 并入本 v3，随 Phase 1／2 的 PR 一并落。
> **已核事实基线**：PR #423 已 squash 合入 `main`（`a779c1ca`，2026-12-04 22:56:23）；Phase 0／0.5a／0.5b 已执行（PR #425 `0fc84523`）；spec #101 已过阶段 1 价值门并落 r2＋三项裁定（PR #424 `92d0d9bb`）；队头＝#101；`sdd-next.md` 共 **111** 行；安装件 8/8 逐字节一致。

## 1. 范围与前提

- **做**：Phase 1 过期材料更正、Phase 2 协议与目录的可机械项（含新增 S2.7 回写）、Phase 3 开跑 #101＋shadow 记账。
- **不做**：见 §8。
- **前提闸**：任何写操作前 `git status --porcelain` 的 tracked 面必须干净。
- **不可逆动作清单**（每项都要有闸或用户确认）：删本地分支（已做，可由 `refs/archive/pr-423` 复原）、删用户级备份（I9）、终止用户会话（I10）、改 `main`（一律分支＋PR，`sdd-next.md:103`，**含 docs-only 收尾/归档 commit**）。

## 2. Phase 0 — 机械收尾（**已执行**；R1 只修验收顺序的写法）

| 步 | 动作 | 验收（可判） | 闸 |
|---|---|---|---|
| S0.1 | `git fetch origin refs/pull/423/head:refs/archive/pr-423` | `git for-each-ref --contains b7c4bf04 --format='%(refname)'` 含 `refs/archive/pr-423` | 失败即停，不执行 S0.4 |
| S0.2 | `git checkout main` | `git rev-parse --abbrev-ref HEAD` ＝ `main` | HEAD 现在分支上，不 checkout 无法 ff、也不能删当前分支 |
| S0.3 | `git merge --ff-only origin/main` | `git rev-parse HEAD` ＝ `a779c1ca` | 非 ff（分叉）即停并报告 |
| S0.4 | `git branch -D docs/sdd-v8.2-seats` | **在 S0.5 之后**判：`git branch -a --no-merged origin/main`（排除 `dependabot/`、`gh-pages`）**为空** | 依据 `sdd-next.md:109`（v1 误引 `:113`，该行不存在） |
| S0.5 | `git remote prune origin` | `git for-each-ref refs/remotes/origin/docs/sdd-v8.2-seats` **无输出** | v1 的「`git status -sb` 无 `[gone]`」在 main 上空转，已换 |
| S0.6 | **复验留档 ref 存活** | `git for-each-ref --contains b7c4bf04 --format='%(refname)'` 仍含 `refs/archive/pr-423` | `refs/archive/*` 不在 `refs/remotes/<remote>/` 下 → `prune` 与 `/sdd-next` 启动的 `git fetch --prune origin`（`sdd-next.md:26`）都不清它 |

- **R1 修正（v2→v3）**：v2 把 S0.4 的「`--no-merged` 为空」排在 S0.5 的 `prune` 之前——tracking ref 仍在时该验收**必假**（M1 同一失效类换载体）。改为**先 prune、再验收**。Phase 0 已执行完毕：亲验 `git for-each-ref refs/remotes/origin/docs/sdd-v8.2-seats` 现已无输出，故本条是**文本修正**，不需重跑。
- **为什么用 `refs/archive/` 而不是 `refs/remotes/origin/`**（M1，两席都判）：tracking ref 的 tip `e1982e91` 不是 `origin/main` 祖先 → `git branch -a --no-merged origin/main` 必列出它；且无对应远端分支的 tracking ref 会被 `prune`／`fetch --prune` 清掉 → 保险自毁。
- **瘦指针读当前检出**：`.zcode/commands/sdd-next.md:5`「版本以该文件首行为准」。S0.2–S0.3 之后 `/sdd-next` 才读到 v8.2 正本。

## 3. Phase 0.5 — `/tmp` 抢救与探针目录自足（**已执行**；R2 补验收与取舍声明）

**目的地**：`docs/superpowers/audit-runs/2026-12-04-panel-1/fixtures/`——该目录已被 `mkdocs.yml:68–69` 的 `exclude_docs` 排除（不进站点、不进 docs 门禁）。**严禁**落进 `docs/superpowers/specs/`（会污染队头 #101 与 INDEX）或 `scripts/`（会进 lint 面）。

### 3.1 Phase 0.5a 拷贝（**已执行**；`/tmp` 随时被清）

| 资产 | 源（本轮亲验） | 验收 |
|---|---|---|
| `cost_snapshot_r8.py`（256 行） | `/tmp/sdd_panel/` | `cmp` 无输出 |
| `p8_test8.sh`（58 行） | `/tmp/sdd_panel/` | `cmp` 无输出 |
| `round8-cost.json` | `/tmp/sdd_panel/` | `cmp` 无输出（**v1 漏项**：I4⑤ 是「脚本**与快照 JSON** 入库」） |
| 桩 `gh`（`pr list` 恒返 `[]`） | `/tmp/sdd_cold8b/bin/gh` | `cmp` 无输出 |
| 虚拟 spec `2026-12-04-spec901-sandbox-cold-start-probe.md` | `/tmp/sdd_cold8b/repo/docs/superpowers/specs/` | `cmp` 无输出 |
| 裸 origin | `/tmp/sdd_cold8b/remote.git`（`--is-bare-repository`→`true`） | **不拷对象**；写 `fixtures/README-sandbox.md` 搭建说明，可照做复现 |
| `/tmp/sdd_probes8`（1.3M／15 项） | — | **不拷**（**v3 更正**：v2 §7 把它列为「归属需读内容」挂人工；`evidence.md:237` 已记它是「由探针目录的脚本重建」的夹具现场 → **可重建、无需抢救**，挂人工项撤销） |
| `/tmp/sdd_panel` 评分包（6.1M） | — | **不拷**：分支快照可由 `a779c1ca` 重建 |

- 验收汇总：`git ls-files | grep -c "cost_snapshot_r8.py\|p8_test8.sh\|round8-cost.json\|spec901"` ≥ 4。**已执行读数＝4**。
- **不重跑 P10 当验收**（AR：冷启动一跑约 2.27M tok）；`cmp` 逐字节即可。

### 3.2 Phase 0.5b 目录自足（**已执行**，PR #425）

- **P10**：补沙箱三件（裸 origin＋桩 `gh`＋虚拟 spec）的搭建步骤与夹具路径。
- **P9**：是**真实应用探针**（注册表加载：修改 vs 新增），不并入 Phase 0.5；补它的派发原文与夹具说明——**派发原文为 2026-12-05 新写、未实跑**（20:13–20:14 那次未留存逐字 prompt）。
- **P8**：补场景脚本与桩 `gh` 说明。
- **台账只追加**：新增「更正注」行说明夹具已入库，**不改** `:476`（已核：`:476` 行 `git diff` 无输出）。
- **R2 补验收（v2→v3；v2 的唯一闸不可直接执行）**：①`git diff --numstat -- <fixtures/ 与 catalog>` 的**删除列为 0**（只追加不删）；②P10 段 `grep -c "fixtures/"` ≥ 3；③`just check` 绿。
- **R2 补取舍声明（v2 未声明）**：`cost_snapshot_r8.py` 落 `docs/` 会进 ruff 面（`ruff check .` 报 95 错并拦住每次 push），与「逐字节 `cmp`、改写即破坏 sha256 链」**互斥** → 已用 `[tool.ruff] exclude` 排除 `docs/superpowers/audit-runs/*/fixtures/`（PR #424），**不改写证据**。

## 4. Phase 1 — 过期材料更正（**本 PR 执行**；R5 收窄 B 类、R9 补逐行验收、A′ 已裁不动）

**顺序闸**：I7 已由用户裁「不开 panel-1 第九轮」→ Phase 1 可先行。

### 4.1 分类表（按关键词分开；v1 把两类混在一张表里）

| 类 | 位置 | 处置 |
|---|---|---|
| **A「未合并」当前态（改）** | `panel-1.md:224`（§12）、`report-to-user.md:5` | 改为已合并事实（`a779c1ca`，2026-12-04 22:56:23） |
| **A′ `sdd-next.md:88`（已裁：不动）** | 启动面第二步 | **保持原状**。R9 指出 §7 把它的语义归类列为挂人工检查点、§4.1 却已按「常设条件句」定稿——两处冲突；它又是执行面且 I9 引用其回退路径。**用户 2026-12-05 裁「不动」**：保住「PR 未合并期间…」条件从句与「要回退用备份目录（`~/.zcode/agents.bak-<时间戳>/`）或分支提交里的旧正本」回退路径 |
| **B「未合并」历史/描述（不改写，只加注）** | `panel-1.md:239`（§14 经过） | 句末加「（PR #423 未合并；**2026-12-04 22:56 已合并 `a779c1ca`**）」。**R5 收窄**：v2 列的 `final-state.md:21`／`evidence.md:233`／`meta-review-protocol.md:133` 三行**改归 F 禁改**——它们的「未合并」只出现在功能名「PR 未合并期间的全局可见提示」里（亲验 `grep -c "#423"` ＝ 0），不是 PR #423 的状态陈述 |
| **C「未合入／合并前」类（v1 误列为「未合并」）** | `report-to-user.md:44`、`evidence.md:311`（历史叙述，不改）；`seat-probe-catalog.md:476`（台账 → 追加更正注行） | 三行 `grep -c "未合并"` 均为 `0`（已核）；`:476` 逐字不动，**更正注已由 Phase 0.5b 追加**（台账末尾两行） |
| **D 已裁定的当前态（加注记，不改原句）** | `panel-1.md:230`、`final-state.md:88`／`:92`、`report-to-user.md:58`／`:62`／`:70` | 注「#1 已由 2026-12-04 22:56 合并解决，现为 6 项」 |
| **E 本目录自指（不改）** | 本目录内的**全部**命中（含 v2 快照 `plan.v2-scored.md` 与本 v3） | 是本轮材料自身；**计数随本目录材料增长，不写死** |
| **F 禁改** | `sdd-next.md:31`（探针定义）、`single-model-sdd-prompt.md:277`、`full-project-audit-prompt.md:225`、`specs/archive/*`、`audit-runs/2026-08-*`；**＋ R5 的三行功能名**；**＋ 协议 §5.3 新增清单里作为 grep 目标出现的「未合并」字样** | 通用规则、历史审计，或功能名／grep 目标而非状态陈述 |

**计数基线（不写死总数）**：Phase 1 执行前全量 **45** 行（本目录 25／`2026-08-*` 9／panel-1 5／协议 2／`specs/archive` 1／`single-model-sdd-prompt.md` 1／`sdd-next.md` 1／`full-project-audit-prompt.md` 1）。**本 PR 执行后实测 53 行**（本目录 34＝v3 自身 9＋v2 快照 6＋其余 19／`2026-08-*` 9／协议 3／panel-1 1／`final-state.md` 1／`evidence.md` 1／`specs/archive` 1／`single-model-sdd-prompt.md` 1／`sdd-next.md` 1／`full-project-audit-prompt.md` 1）——逐行归类见上表，**判据是「无未归类行」，不是「行数等于某值」**（v2 写死 39／20，评分席实测 40／21 已过时）。

### 4.2 验收（可判）

1. `grep -rn "未合并" docs/superpowers --include="*.md"` 的**每一行**在 §4.1 表里有类别（判据＝无未归类行）。
2. `grep -c "要回退用备份目录" docs/superpowers/sdd-next.md` 仍为 **`1`**（A′ 未动，天然成立）。
3. `git diff -- docs/superpowers/seat-probe-catalog.md` 中 `:476` 行**无输出**（只追加了更正注行）。
4. `just check` 绿（`mkdocs.yml:68–69` 已排除 `audit-runs/`，不进 docs 门禁）。
5. **R9 新增（D 类六行逐行验收）**：`panel-1.md`／`final-state.md`／`report-to-user.md` 三个文件里，`2026-12-05 回写` 出现在 D 类六个位置各 ≥1（`panel-1.md:230`；`final-state.md:88`、`:92`；`report-to-user.md:58`、`:62`、`:70`）。

## 5. Phase 2 — 协议与目录的可机械项（**本 PR 执行**；R7／R10 修验收与读数口径，R6 增 S2.7）

| 步 | 内容 | 验收（可判） |
|---|---|---|
| S2.1 | I4①「派发前机械核对」写成可执行清单进协议 §5.3（六条：跨文件同一数字／指向已被取代快照的时点／head 与提交数／合计行复算／陈旧短语 grep／行号引用抽查） | 清单每条可判（`grep`／`sed -n`／复算）；已在协议 §5.3 |
| S2.2 | **改协议 §4.3「简报模板」条**：加「『必须修』字段串与本节『评分轮回报』逐字同文」；**不改** panel-1 已用过的评分简报 | **R7 修正（v2 的 `grep -c` +1 是代理指标）**：从 §4.3「简报模板」行与「评分轮回报」行各 `grep -o '定位｜严重度｜[^）]*验证'` 取一次，`diff` **无输出**；且 `git diff --stat origin/main -- docs/superpowers/audit-runs/2026-12-04-panel-1/scoring-brief.md` **无输出** |
| S2.3 | AR6（Stage A 的 V9）两项补进「等命令必须修」清单：`final-state.md:212`「桶内空闲按原因拆分」、`panel-1.md:214` 的 P9 → 清单＝原 **6** 条 ＋ **2** 条 ＝ **8** 条 | `report-to-user.md` §10 出现第 7、8 条；回写小结写死「8 条」 |
| S2.4 | **I4③ plan 层读数：先查库、再复跑、后改协议**（**R10 修正**：v2 的三方读数把无 Bash 的 `architect` 记为「git 全被拦」——那不是权限层读数；且未按协议 §5.3「先查库再派测量」取既有读数） | 应用库既有读数（20 条逐调用）＋复跑三态表（9 条）**同一条规律、零例外**；协议 §2 按「命令内容判据」改写；`architect` 一列剔除。读数见 §11 |
| S2.5 | **I4⑥ 移出本批**：它在核心区（`single-model-sdd-prompt.md:39`，`sdd-core:start/end`＝1–358），且 `:383` 记 a-stock CI 抓本仓 raw 逐字节执法 → 归 I5，排在 I5② 之后 | 本批 PR 的 `git diff` 不含 `single-model-sdd-prompt.md` 第 1–358 行 |
| S2.6 | panel-2 自身留痕入库（本目录）＋协议 §9 **追加**本轮标定底账 | §9 只增不改（append-only）；本目录文件 `git ls-files` 可见 |
| **S2.7（新增，R6）** | **回写 panel-1 的「未处置」行**：Phase 2（含 0.5b）做完的正是 panel-1 材料里标「未处置／等你命令」的条目；v2 `grep -c "回写"` ＝ 0 → `panel-1.md` §12 自称「当前态·唯一出处」的行会立刻变成「把已解决当待办」 | 逐行加回写注：`panel-1.md:214/216/218/219`、`final-state.md:203/205/207/208/212`、`report-to-user.md:95/97–102`；`grep -c "2026-12-05 回写\|2026-12-05 已处置\|2026-12-05 协议侧已处置\|2026-12-05 仍未处置\|2026-12-05 部分处置"` 在三个文件各 ≥1 |

**S2.4 的读数冲突已解**（v2 只记录、不裁决；v3 已裁决）：协议 §2 实测①「yolo＋cwd＝本仓 → `git status --porcelain --ignored` 放行」**成立**；两席自报「所有 `git` 命令被拦」是**探针写法造成的假象**（它们一律用 `cd <仓> && git …`）。**v2 的闸本身被证伪**：v2 写「`cd <路径> &&` 复合命令被拦已被证伪为『被拦的是 `git`／`python3` 本身』，不得照抄」——复跑显示 `cd <路径> && git …` 被拦、裸 `git` 只读子命令放行，**方向相反**。详见 §11。

## 6. 成本与读数

| 项 | 读数（应用库 `model_usage`，按 `session.parent_id` 取子会话；非席位自报） |
|---|---|
| Stage A `sdd-seat-deepseek`／`architect` 合计 | 42 请求／**2,402,602** tok／99 工具调用 |
| 批验证 #1（Stage A 主张 10 条） | **189,017** tok／20 工具调用 |
| 第一轮评分（Stage B）两席合计 | 22 请求／**1,177,947** tok／52 工具调用（目标 ≤2.5M → 47%） |
| 批验证 #2（第一轮评分主张 10 条） | **120,427** tok／18 工具调用 |
| **第二轮评分** `sdd-seat-deepseek` | 28 工具调用／**1,200,977** tok／6.1 分钟 |
| **第二轮评分** `architect`（GLM-5.4·无 Bash） | 35 工具调用／**932,372** tok／22.0 分钟 |
| **第二轮评分合计** | 63 工具调用／**2,133,349** tok（目标 ≤2.5M → **85%**） |
| **S2.4 复跑探针**（`sdd-seat-deepseek`·plan，9 条） | 9 工具调用／**56,578** tok／10.7 秒（目标 ≤0.4M → **14%**） |

- 读数方法：`~/.zcode/cli/db/db.sqlite` 的 `model_usage`，子会话按 `session.parent_id`＝本会话取行；**权限层读数取 `tool_usage`＋`part`（`state.input.command` 与 `state.status`）**。
- 协议 §5.3 的常设授权是「不设上限、只计量」——本表用于**计量与止损**，不是限额。
- **本方案预计新增成本**：Phase 1／2 为 docs-only（近零）；Phase 3 开跑 #101 属 SDD 环路（另计）。

## 7. 交用户裁定（协调者不自行决定）

| # | 事项 | 状态／协调者建议 | 关键事实 |
|---|---|---|---|
| **路线** | A 先 PR 后 #101 ／ B 先 #101 后更正 | **已执行 B**（deviation 已记 `.superpowers/sdd/2026-11-24-spec101-drafting-batch-granularity/progress.md`） | 早拿 shadow 数据；Phase 0.5b／1／2 排在其后 |
| I7 | 是否开 panel-1 第九轮评分 | **已裁：不开** | 八轮无一达标（最新 8.53／8.55）；三轮优化已用完；单轮约 5M tok；且 Phase 1 会改评分所读材料 |
| **A′** | `sdd-next.md:88` 是否动 | **已裁（2026-12-05）：不动** | R9：§7 挂人工 vs §4.1 已定稿；执行面；I9 引用其回退路径 |
| **本轮** | 是否就 v2 再开评分 | **已裁：第二轮已开（8.55／7.675，未达标）；不开第三轮** | 协议 §5.3 止损在连续三轮；R1–R10 中 6 条是计划文本的验收／引用／分类修正、2 条已被实测证实 |
| I3② | xdist 竞态是否另开 PR | 先受控复现再修 | 根因定位已核实；未复现 |
| I3③ | 评审席是否去掉 `plan` | 暂不动权限层 | **v3 修正**：plan 席的 `git` 并非全被拦（§11）——按 §2 新判据，`cd <仓> && git …` 被拦而裸 `git` 放行 |
| I3④ | 验证席是否钉 `model` | 不钉 | 钉了换机器／公开仓用户都要改一行 |
| I3⑤ | 席位成本是否设上限 | **已裁定：维持不设** | **R8 修正**：v2 `:126` 标「已裁定」而 `:130` 写「I3③–⑥ 未裁」——自相矛盾；未裁的是 **I3③／④／⑥** |
| I3⑥ | 是否新增 `sdd-seat-glm` | 暂不加，等 shadow 数据 | 协调者＝MiniMax 时唯一异血统标准席是 deepseek |
| I3⑦／I10 | 是否授权受控重启测试 | 选你在场的时间做 | **执行者＝用户在场、由你发信号**；协调者只记录进程树与日志，**不执行 kill**（`sdd-next.md:89`）；不得与 I8／I6 的 SDD 会话重叠 |
| I5 | PR-2（核心区 v9.0 瘦身）＋ a-stock 成对 PR | 待 I5② 读完再定 | 前置①已由合并满足；②需读 a-stock `scripts/sdd-core-drift.sh`（**仓外，未核**） |
| I9 | 用户级备份清理（`agents-pre-panel-20261204`＋4 个 `agents.bak-*`） | **最后做**，且需你确认 | 它是 `sdd-next.md:88` 的第二条回退路径——**A′ 已裁不动，该路径原样保留**；I3③／④／⑥ 未裁期间仍可能改定义；删前把 `cmp` 8/8 与 `shasum` 入账 |

**挂人工检查点（v3 剩余）**：I5② a-stock `sdd-core-drift.sh`（仓外）；`~/.zcode` 用户级目录与进程树（工作区外）。**已撤销**：`/tmp/sdd_probes8` 归属（`evidence.md:237` 已答：可由探针目录脚本重建，无需抢救）；`sdd-next.md:88` 的语义归类（已裁不动）。

## 8. 明确不做

- **不开第三轮 panel-2 评分**；不开第九轮 panel-1 评分（除非用户下令）。
- **不动 `sdd-next.md:88`**（A′ 已裁）；不改 `sdd-next.md:31` 的探针定义。
- 不改写历史读数原句；不动 `specs/archive/*` 与 `2026-08-*` 历史审计；**不改** panel-1 已用过的评分简报。
- 不改核心区（`single-model-sdd-prompt.md` 1–358）——I4⑥ 归 I5。
- 不动 a-stock 仓；不拷 `/tmp/sdd_panel` 整个评分包（6.1M）与 `/tmp/sdd_probes8`。
- 不删用户级备份（I9 条件未满足）；不用脚本重启应用（`sdd-next.md:89`）。
- 不把未复跑的 plan 层读数写进协议（S2.4 闸）；不把 `/tmp` 路径写进探针目录条目。

## 9. 顺序总表（依赖与闸）

| 序 | 步 | 依赖 | 不可逆 | 闸 |
|---|---|---|---|---|
| 1 | Phase 0 S0.1–S0.6（**已执行**） | — | S0.4 删分支（可由 `refs/archive/pr-423` 复原） | S0.1 失败即停；S0.6 复验留档 ref 存活；**R1：S0.4 验收排在 S0.5 之后** |
| 2 | Phase 0.5a 拷贝＋`cmp`（**已执行**） | 无（不依赖 git 收尾） | `/tmp` 随时被清 → 不可延后 | 逐件 `cmp` 无输出 |
| 3 | Phase 0.5b 目录自足＋提交（**已执行**，PR #425） | 0.5a | 改台账＝破坏只追加 → 只追加更正注行 | **R2：三条验收（删除列 0／P10 段 `fixtures/` ≥3／`just check` 绿）＋ ruff 取舍声明** |
| 4 | 路线裁定（A／B）＋ I7 裁定（**已裁**） | — | — | 用户裁定 |
| 5 | **Phase 1 材料更正（本 PR）** | I7 已裁 | 改历史读数**不可逆** → 只加注记 | §4.2 五条验收（R9 增第 5 条） |
| 6 | **Phase 2 S2.1–S2.7（本 PR）** | Phase 1（同批 PR） | S2.4 改协议措辞 → 须先复跑 | 复跑三态表齐（§11）；S2.5 核心区零改动；**S2.7 回写逐行到位** |
| 7 | **PR 合并后分支收尾（R4 新增）** | 每个 PR 合并后 | 删本地分支（可由 `refs/archive/*` 或远端取回） | `git checkout main` → `git merge --ff-only origin/main` → `git branch -D <分支>` → `git branch -a --no-merged origin/main` 为空。**本会话实测**：squash 合并后本地分支留存会使 `/sdd-next` 探针 2 再次命中，`sdd-next.md:109` 的「远端＋本地双面成立」到不了 |
| 8 | Phase 3 开跑 #101（I8）＋ shadow 记账（I6） | Phase 0.5b／1／2 的 PR **已合并** | — | 前置核 `head -1 docs/superpowers/sdd-next.md` 含 v8.2；I8 验收＝冷启动三探针读数＋`progress.md` 首行＝ledger 标题；I6 验收＝`progress.md` 出现含 token 增量的「席位轮」行 |
| 9 | I10 受控重启测试 | 用户在场并发信号；不与 8 重叠 | 终止当前会话 | 固化进程树与日志后再做；协调者不执行 kill |
| 10 | I9 备份清理 | 全部席位定义改动裁定并验证之后 | 删用户文件 | 用户确认＋`cmp`／`shasum` 入账 |

## 10. 修订记录

### 10.1 v1 → v2（第一轮评分 M1–M6 ＋ 校正 1–5）

| 落点 | v1 的问题 | v2 的修法 | 依据 |
|---|---|---|---|
| **M1** | S0.1 把留档 ref 建在 `refs/remotes/origin/pr-423` → S0.4 验收恒假、探针 2 恒命中、且被 `prune`／`fetch --prune` 清掉；S0.5 验收在 main 上空转 | 改 `refs/archive/pr-423`；S0.5 验收换 `for-each-ref`；新增 S0.6 复验 | 两席必须修；V7 证实 `sdd-next.md:26`＝`git fetch --prune origin` |
| **M2** | Phase 1 表把「未合入／合并前」3 行当「未合并」；本目录 9 行未归类；「7 项／#1」6 行无类别 | §4.1 按关键词拆 6 类（A／A′／B／C／D／E／F）；§4.2 四条可判验收 | V2、V3、V9 |
| **M3** | 把 `sdd-next.md:88` 当过期当前态改写 | 改为**常设条件句**，保留回退路径说明，不写日期事实 | AR 必须修；V10 证实两处字串（语义归类挂人工） |
| **M4** | 对 `seat-probe-catalog.md:476`「句末加注记」＝改写只追加台账 | 改为**追加更正注行**，`:476` 逐字不动 | V4（`:484` 规则＋`:486` 惯例） |
| **M5** | Phase 0.5 无目的地／无 PR 路线／验收靠重跑 P10；漏 `round8-cost.json`；误把 P9 并入 | §3 拆 0.5a／0.5b；补 JSON；P9 归真实应用探针 | 两席必须修；V5、V6 |
| **M6** | Phase 3 无验收；§9 行 6 依赖只写 Phase 0 | §7 增**路线 A／B** 裁定；§9 行 7 依赖改为三探针全净或显式 deviation；补 I8／I6 验收 | 两席必须修；V8 |
| 校正 1–5 | 引 `sdd-next.md:113`（不存在）；「不直推 `main`」出处；`stage-a-findings.md` 的两处引用；S2.2 指向 panel-1 简报；S2.3 无数字 | `:109`；出处改 `sdd-next.md:103`；分类表在 §4、§10＝`:93–102`；改协议 §4.3 模板条；清单写死 8 条 | V1、V8、AR 校正＋协调者亲验 |

### 10.2 v2 → v3（第二轮评分 R1–R10）

| 落点 | v2 的问题 | v3 的修法 | 状态 |
|---|---|---|---|
| **R1** | S0.4 的「`--no-merged` 为空」排在 S0.5 的 `prune` 之前 → 验收依赖前置 prune（M1 同一失效类换载体） | 改为**先 prune 再验收**（§2 S0.4 行＋§9 序 1 闸） | 文本修正（Phase 0 已执行，亲验 tracking ref 已清） |
| **R2** | Phase 0.5b 的真交付无命令/文件状态验收；唯一闸「`:476` 行 `git diff` 无输出」不可直接执行（追加后行号移位）；未声明 ruff 取舍 | 补三条验收（删除列 0／P10 段 `fixtures/` ≥3／`just check` 绿）＋显式声明 ruff 排除与逐字节 `cmp` 的互斥取舍（§3.2） | 已执行（PR #425／#424） |
| **R3** | §7 路线行「第 3 类」引用错：第 3 类在 `sdd-next.md:40`（不是 `:37`），且其触发条件是「无 progress 记载且无 open PR 的非 SDD 遗留分支」，S0.4 删分支后不适用 | 路线已执行 B 且 deviation 已记；v3 不再引第 3 类作依据（§7 路线行改为「已执行 B」） | 已落 |
| **R4** | 路线 A 缺合并后分支收尾：squash 合并后本地分支留存 → 探针 2 必再命中，`sdd-next.md:109` 到不了；路线 B 把 0.5b 也排到 #101 之后，抢救件在整段运行期只是未跟踪文件 | §9 新增**序 7「PR 合并后分支收尾」**（ff main → `git branch -D` → `--no-merged` 为空） | 已落；本会话实测印证（#425／#424 合后本地分支仍在，已按此收尾） |
| **R5** | B 类把 3 行功能名当过期状态（`final-state.md:21`／`evidence.md:233`／`meta-review-protocol.md:133` 的「未合并」只出现在功能名「PR 未合并期间的全局可见提示」里） | **B 类收窄为只留 `panel-1.md:239`**，三行改归 **F 禁改**（§4.1） | 亲验成立（`grep -c "#423"` ＝ 0） |
| **R6** | Phase 2 做完不回写 panel-1 的「未处置」行 → `panel-1.md` §12 自称「当前态·唯一出处」的行立刻变成「把已解决当待办」 | **新增 S2.7「回写」步**（§5），逐行加回写注 | 本 PR 执行 |
| **R7** | S2.2 的 `grep -c "若我错了会看到什么"` +1 是代理指标，证明不了「逐字同文」 | 验收改为**两处 `grep -o` 取字段串后 `diff` 无输出** | 本 PR 执行 |
| **R8** | I3⑤ 已裁定却仍在「交用户裁定」表；I9 行把 ⑤ 算未裁（v2 `:126` vs `:130` 自相矛盾） | §7 的 I3⑤ 标「已裁定：维持不设」，未裁的写明为 **I3③／④／⑥** | 已落 |
| **R9** | D 类六行加注在 §4.2 下无验收（§4.2-1 只对「未合并」类设防）；A′ 缺改前/改后原文且与 §7 挂人工冲突 | §4.2 **新增第 5 条**（六位置逐行验收）；**A′ 由用户裁「不动」**（§4.1 A′ 行＋§7） | 已落 |
| **R10** | S2.4 把无 Bash 的 `architect` 记为「git 全被拦」（那不是权限层读数）；且未先按 §5.3「先查库再派测量」取既有读数 | **先查库**（20 条逐调用）→ **剔除 architect 一列** → 复跑 9 条最小探针 → 按「命令内容判据」改写协议 §2（§5 S2.4＋§11） | 本 PR 执行；**并证伪 v2 自己的闸** |

**事实校正（两席，本 PR 一并落）**：`stage-a-findings.md:50` 的 `report-to-user.md:93–112` → `:93–102`；`:57` 的「见 `plan.md` §2」→ §4（Phase 1 原未列这两行）；`/tmp/sdd_probes8` 归属的挂人工项撤销（`evidence.md:237` 已答）；v2 §4.2 的固定计数 39／20 已换成不写死总数的基线（§4.1）；v2 §10 M2 的「6 类」括号列了 7 个标签——v3 的分类表按 7 个标签实列；v2:4 的「10 条全部证实」与 `scoring-round1.md:75` 不符（V6／V10 是**部分证实**），v3 不再复述该句。

## 11. S2.4 plan 层读数（查库既有读数 ＋ 复跑三态表）

**协调者自己的错（先记）**：v2 的 S2.4 闸写「DS6 指出的原措辞（『`cd <路径> &&` 复合命令被拦』）已被本轮读数证伪为『被拦的是 `git`／`python3` 本身』，**不得照抄**」——**该判断本身被本次复跑证伪**。复跑显示方向相反：`cd <路径> && git …` 被拦、裸 `git` 只读子命令放行。

### 11.1 应用库既有读数（先查库；`tool_usage`＋`part`，第二轮 `sdd-seat-deepseek` 席）

会话 permission `{"mode":"yolo"}`（**注意**：`session.permission` 记的是**会话**模式，不是子 agent 定义里的 `permissionMode: plan`——后者由工具层判据体现）。该席 20 次 Bash 调用：**17 放行／3 被拦**，错误原文均为 `Plan mode only allows read-only, non-destructive tools`。

| 类别 | 条数 | 读数 |
|---|---|---|
| `cd <仓> && grep／sed／wc／cut／head／echo`（含管道与 `&&` 复合） | 17 | **放行** |
| `cd <仓> && git status --porcelain --ignored` | 1 | **被拦** |
| `cd <仓> && git status … \| head; echo; git rev-parse; git log` | 1 | **被拦** |
| `cd <仓> && grep … \| head; echo; grep … \| head; echo; awk 'NR>=56…' … \| cut` | 1 | **被拦**（含 `awk`） |

另一席 `architect`（GLM-5.4）：**35 次调用全是 Read／Grep／Glob，零 Bash** → 它没有 Bash 工具，「git 被拦」不是权限层读数（R10）。

### 11.2 复跑三态表（`sdd-seat-deepseek`·plan；9 条最小探针；56,578 tok）

| # | 命令 | 放行／被拦 |
|---|---|---|
| 1 | `git status --porcelain --ignored` | **放行** |
| 2 | `git log --oneline -1` | **放行** |
| 3 | `git diff --stat` | **放行** |
| 4 | `cd <仓> && git status` | **被拦** |
| 5 | `cd <仓> && grep -n "^## 2" <文件>` | **放行** |
| 6 | `echo PROBE_OK` | **放行** |
| 7 | `shasum -a 256 <文件>` | **被拦** |
| 8 | `python3 -c 'print(1)'` | **被拦** |
| 9 | `awk 'NR==1' <文件>` | **被拦** |

### 11.3 结论（两组读数同一条规律、零例外）

- **放行**：cwd 已在会话工作区时的**裸** `git status`／`git log`／`git diff`；`echo`；`grep`／`sed -n`／`wc`／`cut`／`head`；`cd <工作区内路径> && <上述非 git 只读命令>`。管道与 `&&` 复合**本身**不是被拦原因。
- **被拦**：`cd <路径> && git …`（git 前面带 `cd` 即被拦，与路径在工作区内外无关）；`shasum`；`python3 -c`；`awk`；工作区外路径（含 `git -C`）。
- **协议 §2 实测① 成立，不需推翻**；两席自报「`git` 全被拦」是**探针写法**造成的假象 → 简报写明「用裸 `git`，不要加 `cd` 前缀」可消掉这一类假读数。
- `shasum`／`python3 -c`／`awk` 被拦 → **哈希核对与脚本探针在 plan 席做不了**：阴性对照哈希的复核由协调者做（`printf %s '…' | shasum -a 256`），席位只报「未识别／未猜」。
- **未在本会话复现**：两席报告里的「`gh` 放行」——第二轮该席的 20 条记录里没有 `gh` 调用。

## 12. I3② 复现读数（2026-12-05 追加；不改 §7 的裁定状态）

**本机受控复现：26/26 零失败**（`uv run pytest tests/unit/test_xdist_scheduler_fix.py -q`，前 6 次 ＋ 后 20 次，每次 21 passed，16.8–21.3 s）→ **本机未复现**。

**CI 侧复现**（PR #427 的 `quality (ubuntu-latest, 3.11)`，2026-12-05T03:36:39Z）：**单格红**，其余 3 个 quality 格（macOS 3.11／3.12、Ubuntu 3.12）全过。子进程 rc=3（期望 1），失败栈：

```
xdist/scheduler/loadscope.py:402          schedule → self._reschedule(node)
  tests/support/xdist_scheduler_fix.py:247   guarded_reschedule → _UPSTREAM_RESCHEDULE(self, node)
    xdist/scheduler/loadscope.py:336        _reschedule → self._assign_work_unit(node)
      xdist/scheduler/loadscope.py:282      node.send_runtest_some(nodeids_indexes)
        xdist/workermanage.py:367/386    → execnet/gateway_base.py:912/1195
          raise OSError("cannot send (already closed?)")
= 1 failed, 6900 passed, 10 skipped, 2 xfailed, 7 warnings in 205.85s =
```

**读数意义**：栈顶正是 Stage A 的 **V10** 点名的 `xdist_scheduler_fix.py:247`（该条已核实：`:72` 定义 `_UPSTREAM_RESCHEDULE`，`:247`／`:253` 调用，另有 `:156`／`:167`）——backport 的 `guarded_reschedule` 放行到上游 `_reschedule`，而上游在**worker 已死、execnet channel 已关**时仍去派工 → `OSError`。即：**守卫覆盖了「重排」路径，但没覆盖「worker 已经不在了」这一支**。重跑该格即绿（`gh run rerun … --job 145528317945`，4m0s），与既有口径「单格红先 rerun」一致。

**对 §7 的 I3② 行的影响**：原写「先受控复现再修｜根因定位已核实；未复现」——现在**根因定位（V10）＋ CI 侧复现栈**齐备，**本机仍不可复现**（26/26）。**修法方向（待用户裁定是否开 PR）**：`guarded_reschedule` 需在放行前判 worker channel 状态，或捕获 `OSError` 后按「该 worker 已失联」处置；**修法验证只能靠 CI（多次跑该格），不能靠本机**——这与 §7 原写的「先受控复现再修」并不冲突，但把「复现」的载体从本机换成了 CI。
