# panel-2 综合方案 · PR #423 合并之后的下一步 · 2026-12-04

> **性质**：协调者综合 Stage A 两席发现（[`stage-a-findings.md`](stage-a-findings.md)）后的**裁决与排序**。席位只产可证伪清单，排序与取舍在此处由协调者作出，交用户裁定的项单列在 §7。
> **依据**：两席 15 条发现 → 去重后 10 条经 `sdd-verifier` 批验证（9 条证实、1 条主断言证实而括注证伪）＋ 协调者亲验 4 项（标注「亲验·未独立」）。
> **已核事实基线**：PR #423 已 squash 合入 `origin/main`（`a779c1ca`，2026-12-04 22:56:23）；分支树与 `origin/main` 零差异；本地 `main` 落后 1；非 bot open PR＝0；安装件 8/8 逐字节一致；队头＝#101。

## 1. 范围与前提

- **做**：合并后收尾、过期材料更正、协议与探针目录的可机械项、开跑队头 spec、shadow 记账。
- **不做**：见 §8。
- **前提闸**：本方案任何写操作前，`git status --porcelain` 的 tracked 面必须干净（本轮基线：tracked 干净，仅 ignored 产物）。
- **不可逆动作清单**（每项都要有闸或用户确认）：删本地分支（S0.4）、删用户级备份（I9）、终止用户会话（I10）、改 `main`（一律走分支＋PR）。

## 2. Phase 0 — 机械收尾（可逆、零用户介入、**最先做**）

| 步 | 动作 | 验收（可判） | 闸 |
|---|---|---|---|
| S0.1 | `git fetch origin refs/pull/423/head:refs/remotes/origin/pr-423` | `git for-each-ref --contains b7c4bf04 --format='%(refname)'` 含 `refs/remotes/origin/pr-423` | **失败即停**，不执行 S0.4 |
| S0.2 | `git checkout main` | `git rev-parse --abbrev-ref HEAD` ＝ `main` | HEAD 现在分支上，不 checkout 无法 ff、也不能删当前分支（DS3） |
| S0.3 | `git merge --ff-only origin/main` | `git rev-parse HEAD` ＝ `a779c1ca` | 非 ff（分叉）即停并报告 |
| S0.4 | `git branch -D docs/sdd-v8.2-seats` | `git branch -a --no-merged origin/main`（排除 `dependabot/`、`gh-pages`）为空 | squash → `-d` 必拒（`sdd-next.md:113`）；须先 S0.1 |
| S0.5 | `git remote prune origin` | `git status -sb` 无 `[gone]`；`git branch -r` 无幽灵引用 | — |

- **为什么先留档再删**：验证席证实 `b7c4bf04` 当前**只**被 `refs/heads/docs/sdd-v8.2-seats` 包含；`sdd-next.md:88` 把「分支提交里的旧正本」列为回退路径之一。**更正**：两席原判「删后回退源只剩 reflog」被证伪——远端 `refs/pull/423/head`＝`e1982e91` 仍在且含 `b7c4bf04`。故 S0.1 是**低成本保险**而非抢修。
- **瘦指针读当前检出**（AR1，V3 证实）：`.zcode/commands/sdd-next.md:5`「版本以该文件首行为准」。S0.2–S0.3 之后 `/sdd-next` 才读到 v8.2 正本。

## 3. Phase 0.5 — 抢救 `/tmp` 落盘（**紧跟 Phase 0；`/tmp` 会被清**）

依据 AR5（V6 证实）：协议 §4.3「报告落盘」只搬了报告，没搬脚本与夹具。本轮亲验 `/tmp` 现状：

| 资产 | 位置（亲验） | 处置 |
|---|---|---|
| `cost_snapshot_r8.py`（256 行） | `/tmp/sdd_panel/` | 原样拷入仓内持久路径（I4⑤） |
| `p8_test8.sh`（58 行） | `/tmp/sdd_panel/` | 同上（I4④） |
| 桩 `gh`（`pr list` 恒返 `[]`） | `/tmp/sdd_cold8b/bin/gh` | 同上（沙箱三件之一） |
| 裸 origin | `/tmp/sdd_cold8b/remote.git` | 写**搭建说明**＋可复跑脚本，不拷裸仓对象 |
| 虚拟 spec `spec901` | `/tmp/sdd_cold8b/repo/docs/superpowers/specs/` | 拷 spec 文件（沙箱三件之一） |
| `cold_watch.py`（观察器） | `/tmp/sdd_cold8/`、`/tmp/sdd_cold8b/` | 已在 `seat-probe-catalog.md:418–443` 内嵌，**不重复入库**（DS8，V7 证实） |
| `/tmp/sdd_panel/` 整个评分包（6.1M） | — | **不拷**：分支快照可由 `a779c1ca` 重建，`diff-main-to-branch.patch` 现已为空 |

- **验收**：从仓内路径能按 `seat-probe-catalog.md` 的 P8／P10 条目复跑（台账行可复现）；`git status --porcelain` 除新增文件外无变化。
- **闸**：`/tmp` 清理不可预测 → 本步**优先于材料更正**（材料不会消失，`/tmp` 会）。

## 4. Phase 1 — 过期材料更正（**受 I7 顺序闸约束**）

**顺序闸**：若用户裁定开 panel-1 第九轮评分（I7），**Phase 1 必须排在其后**——本步改的正是评分所读材料（AR3）。

| 类 | 位置 | 处置 |
|---|---|---|
| **当前态（改）** | `sdd-next.md:88`、`panel-1.md:224`（§12）、`report-to-user.md:5` | 改为已合并事实（`a779c1ca`，2026-12-04 22:56:23） |
| **历史/描述性（不改写原句，只加注记）** | `panel-1.md:239`（§14 经过）、`final-state.md:21`、`evidence.md:233`、`meta-review-protocol.md:133`（§9 **append-only → 只能追加一行**）、`report-to-user.md:44`、`evidence.md:311`、`seat-probe-catalog.md:476` | 句末加「（2026-12-04 22:56 已合并 `a779c1ca`）」；§9 那条**追加**新行而非改旧行 |
| **禁改** | `sdd-next.md:31`（探针定义本身）、`single-model-sdd-prompt.md:277`、`full-project-audit-prompt.md:225`、`specs/archive/*`、`audit-runs/2026-08-*` | 与本事项无关或属通用规则 |

- **验收**：`grep -rn "未合并" docs/superpowers --include="*.md"` 的输出与上表逐行对应；`just check` 绿；mkdocs `exclude_docs` 已排除整个 `audit-runs/`（不进 docs 门禁）。
- **路线**：分支＋PR，不直推 `main`（`AGENTS.md`）。

## 5. Phase 2 — 协议与目录的可机械项（不需用户裁定）

| 步 | 内容 | 验收 |
|---|---|---|
| S2.1 | I4①「派发前机械核对」写成可执行清单进协议 §5.3 | 清单每条可判（跨文件同一数字／指向已被取代的快照时点／head 与提交数） |
| S2.2 | I4② 简报 §4 与协议 §4.3 的「必须修」字段对齐（补「若我错了会看到什么」） | 两处字段逐字一致 |
| S2.3 | AR6 两项补进「等命令必须修」清单：`final-state.md:212`「桶内空闲按原因拆分」、`panel-1.md:214` 的 P9（并入 Phase 0.5） | 清单条目数与材料逐条对得上 |
| S2.4 | **I4③ plan 层读数：先复跑、再改协议** | 见下 |
| S2.5 | **I4⑥ 移出本批**：它在核心区（`single-model-sdd-prompt.md:39`，`sdd-core:start/end`＝1–358），且 `:383` 记 a-stock CI 抓本仓 raw 逐字节执法 → 归 I5，排在 I5② 之后（AR4，V5 证实） | 本批 PR 不含核心区改动 |

**S2.4 的三方读数冲突**（只记录、不裁决）：协议 §2 实测①「yolo＋cwd＝本仓 → `git status --porcelain --ignored` 放行」；本轮两个 plan 席报「所有 `git` 命令被拦」（`gh`／`grep` 放行）；验证席（继承 yolo）`git status`／`merge-base`／`rev-parse`／`branch`／`for-each-ref`／`ls-remote` 全部放行；`evidence.md:374` 记上一轮 DeepSeek 全拦／MiniMax 放行。

- **动作**：派**一个** plan 权限层席跑最小探针集（`git status --porcelain --ignored`、`git log --oneline -1`、`cd <仓> && git status`、`cd <仓> && grep -n x <文件>`、`echo`、`shasum`、`python3 -c 'print(1)'`），按三态表记「放行／被拦」，**再**改 §2 措辞。
- **闸**：不把单次未复跑的读数写进协议；DS6 指出的原措辞（「`cd <路径> &&` 复合命令被拦」）在本轮已被证伪为「被拦的是 `git`／`python3` 本身」，**不得照抄进协议**。

## 6. 成本与读数

| 项 | 读数（应用库 `model_usage`，非席位自报） |
|---|---|
| Stage A `sdd-seat-deepseek`（deepseek-v4-flash） | 24 请求／1,053,150 tok／cache_read 966,144／46 工具调用 |
| Stage A `architect`（GLM-5.4） | 18 请求／1,349,452 tok／cache_read 1,142,720／53 工具调用 |
| Stage A 席位合计 | 42 请求／**2,402,602** tok／99 工具调用 |
| 批验证 `sdd-verifier`（MiniMax-M4·继承会话） | **189,017** tok／20 工具调用 |
| 主会话（同期） | 36 请求／3,828,875 tok／cache_read 3,578,280 |

- 读数方法：`~/.zcode/cli/db/db.sqlite` 的 `model_usage`，按 `session.parent_id`＝本会话取子会话行；主会话按 `session_id` 直取。
- Stage B 预算目标见 [`scoring-brief.md`](scoring-brief.md)（派发前写死）。
- 协议 §5.3 的常设授权是「不设上限、只计量」——本表的用途是**计量与止损**，不是限额。

## 7. 交用户裁定（协调者不自行决定）

| # | 事项 | 协调者建议 | 关键事实 |
|---|---|---|---|
| I7 | 是否开 panel-1 第九轮评分 | **不开** | 八轮无一达标（最新 8.53／8.55）；三轮优化已用完；协议 §5.3 止损；单轮成本约 5M tok；且 Phase 1 会改评分所读材料——若要评，须先定住材料 |
| I3② | xdist 竞态是否另开 PR | 先受控复现再修 | 根因定位已核实（`xdist_scheduler_fix.py:247`／`:253` 调上游 `_reschedule`，V10）；未复现 |
| I3③ | 评审席是否去掉 `plan` | 暂不动权限层 | 本轮 plan 席 `git` 全被拦（与协议 §2 实测①冲突），发现面收窄为静态阅读 |
| I3④ | 验证席是否钉 `model` | 不钉 | 钉了换机器／公开仓用户都要改一行 |
| I3⑤ | 席位成本是否设上限 | 维持不设（已裁定） | 只计量，见 §6 |
| I3⑥ | 是否新增 `sdd-seat-glm` | 暂不加，等 shadow 数据 | 协调者＝MiniMax 时唯一异血统标准席是 deepseek |
| I3⑦／I10 | 是否授权受控重启测试 | 选你在场的时间做 | **执行者＝用户在场**；`sdd-next.md:89` 明禁协调者用脚本重启；**不得与 I8／I6 的 SDD 会话重叠**（AR7）；前置固化进程树与日志 |
| I5 | PR-2（核心区 v9.0 瘦身）＋ a-stock 成对 PR 是否启动 | 待 I5② 读完再定 | 前置①已由合并满足；②需读 a-stock `scripts/sdd-core-drift.sh`（**本仓外，本轮未核**）；③验收口径预注册；④三席接入阶段 6 契约；⑤阶段 0 `sdd-workspace` 依赖 plan 先存在的矛盾 |
| I9 | 用户级备份清理（`agents-pre-panel-20261204`＋4 个 `agents.bak-*`） | **最后做**，且需你确认 | 它是 `sdd-next.md:88` 的第二条回退路径；I3③–⑥ 未裁期间仍可能改定义（DS4）；删前把 `cmp` 8/8 与 `shasum` 入账 |

## 8. 明确不做

- 不开第九轮评分（除非用户下令）。
- 不改写历史读数原句；不改 `sdd-next.md:31` 的探针定义；不动 `specs/archive/*` 与 2026-08-* 历史审计。
- 不改核心区（`single-model-sdd-prompt.md` 1–358）——I4⑥ 归 I5。
- 不动 a-stock 仓（本仓外）。
- 不删用户级备份（I9 条件未满足）；不用脚本重启应用（`sdd-next.md:89`）。
- 不把未复跑的 plan 层读数写进协议（S2.4 闸）。

## 9. 顺序总表（依赖与闸）

| 序 | 步 | 依赖 | 不可逆 | 闸 |
|---|---|---|---|---|
| 1 | Phase 0 S0.1–S0.5 | — | S0.4 删分支（可由 `refs/pull/423/head` 复原） | S0.1 失败即停 |
| 2 | Phase 0.5 `/tmp` 抢救 | Phase 0（工作树干净） | `/tmp` 随时被清 → **不可延后** | 亲验 `/tmp` 现状已核 |
| 3 | **I7 裁定** | — | — | 用户裁定；决定 Phase 1 是否可先行 |
| 4 | Phase 1 材料更正 | I7 已裁（若开第九轮则排其后） | 改历史读数**不可逆** → 只加注记 | 分类表逐行核 |
| 5 | Phase 2 S2.1–S2.5 | Phase 1（同批 PR 可合并） | S2.4 改协议措辞 → 须先复跑 | 复跑三态表齐 |
| 6 | Phase 3 开跑 #101（I8）＋ shadow 记账（I6） | **Phase 0 完成**（探针 2 才干净） | — | 或显式走 `sdd-next.md:37` 第 3 类记 deviation（本轮已核：`.superpowers/sdd/` 只剩 #120、终态 merged、无本分支记载，V4） |
| 7 | I10 受控重启测试 | 用户在场；**不与 6 重叠** | 终止当前会话 | 固化进程树与日志后再做 |
| 8 | I9 备份清理 | 全部席位定义改动裁定并验证之后 | 删用户文件 | 用户确认＋`cmp`/`shasum` 入账 |

**挂人工检查点（本轮无法验证）**：I5② a-stock `sdd-core-drift.sh`（本仓外）；I9／I10 的用户级目录与进程树（工作区外）；`git branch -d` 的实际拒删行为（写操作，验证席按规则拒绝执行）。
