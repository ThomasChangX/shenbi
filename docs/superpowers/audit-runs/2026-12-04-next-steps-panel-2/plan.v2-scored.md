# panel-2 综合方案 v2 · PR #423 合并之后的下一步 · 2026-12-04

> **性质**：协调者综合 Stage A 两席发现后的裁决与排序，**并按第一轮独立评分（DS 7.75／AR 7.38，均未达标）的已核实必须修修订**。评分记录见 [`scoring-round1.md`](scoring-round1.md)；被评分的 v1 原文保留为 [`plan.v1-scored.md`](plan.v1-scored.md)。
> **修订依据**：两席 10 条必须修去重为 6 个落点（M1–M6）＋ 5 条事实校正，经 `sdd-verifier` 批验证（10 条全部证实，含 3 处两席冲突/分歧的裁定）。逐条变更见 §10。
> **已核事实基线**：PR #423 已 squash 合入 `origin/main`（`a779c1ca`，2026-12-04 22:56:23）；分支树与 `origin/main` 零差异；本地 `main` 落后 1；非 bot open PR＝0；安装件 8/8 逐字节一致；队头＝#101；`sdd-next.md` 共 **111** 行。

## 1. 范围与前提

- **做**：合并后收尾、`/tmp` 抢救与探针目录自足、过期材料更正、协议可机械项、开跑队头 spec、shadow 记账。
- **不做**：见 §8。
- **前提闸**：任何写操作前 `git status --porcelain` 的 tracked 面必须干净（本轮基线：tracked 干净，仅 ignored 产物）。
- **不可逆动作清单**（每项都要有闸或用户确认）：删本地分支（S0.4）、删用户级备份（I9）、终止用户会话（I10）、改 `main`（一律分支＋PR，`sdd-next.md:103`）。

## 2. Phase 0 — 机械收尾（可逆、零用户介入、**最先做**）

| 步 | 动作 | 验收（可判） | 闸 |
|---|---|---|---|
| S0.1 | `git fetch origin refs/pull/423/head:refs/archive/pr-423` | `git for-each-ref --contains b7c4bf04 --format='%(refname)'` 含 `refs/archive/pr-423`；**且** `git branch -a --no-merged origin/main`（排除 `dependabot/`、`gh-pages`）**不含** `pr-423` | 失败即停，不执行 S0.4 |
| S0.2 | `git checkout main` | `git rev-parse --abbrev-ref HEAD` ＝ `main` | HEAD 现在分支上，不 checkout 无法 ff、也不能删当前分支 |
| S0.3 | `git merge --ff-only origin/main` | `git rev-parse HEAD` ＝ `a779c1ca` | 非 ff（分叉）即停并报告 |
| S0.4 | `git branch -D docs/sdd-v8.2-seats` | `git branch -a --no-merged origin/main`（排除 `dependabot/`、`gh-pages`）**为空** | 依据 `sdd-next.md:109`（v1 误引 `:113`，该行不存在） |
| S0.5 | `git remote prune origin` | `git for-each-ref refs/remotes/origin/docs/sdd-v8.2-seats` **无输出** | v1 的「`git status -sb` 无 `[gone]`」在 main 上空转，已换 |
| S0.6 | **复验留档 ref 存活** | `git for-each-ref --contains b7c4bf04 --format='%(refname)'` 仍含 `refs/archive/pr-423` | `refs/archive/*` 不在 `refs/remotes/<remote>/` 下 → `git remote prune` 与 `/sdd-next` 每次启动的 `git fetch --prune origin`（`sdd-next.md:26`）都不清它 |

- **为什么用 `refs/archive/` 而不是 `refs/remotes/origin/`**（M1，两席都判）：tracking ref 的 tip `e1982e91` 不是 `origin/main` 祖先 → `git branch -a --no-merged origin/main` 必列出它（S0.4 验收恒假、探针 2 恒命中）；且无对应远端分支的 tracking ref 会被 S0.5 的 `prune` 与 `/sdd-next` 启动时的 `fetch --prune` 清掉 → 保险自毁。
- **留档仍值得做**：验证席证实 `b7c4bf04` 当前**只**被 `refs/heads/docs/sdd-v8.2-seats` 包含；`sdd-next.md:88` 把「分支提交里的旧正本」列为回退路径之一。**更正**：两席原判「删后回退源只剩 reflog」被证伪——远端 `refs/pull/423/head`＝`e1982e91` 仍在且含 `b7c4bf04`，故 S0.1 是低成本保险而非抢修。
- **瘦指针读当前检出**：`.zcode/commands/sdd-next.md:5`「版本以该文件首行为准」。S0.2–S0.3 之后 `/sdd-next` 才读到 v8.2 正本。

## 3. Phase 0.5 — `/tmp` 抢救与探针目录自足（**不可延后**；拷贝与提交解耦）

**目的地**：`docs/superpowers/audit-runs/2026-12-04-panel-1/fixtures/`——该目录已被 `mkdocs.yml:68–69` 的 `exclude_docs` 排除（不进站点、不进 docs 门禁）。**严禁**落进 `docs/superpowers/specs/`（会污染队头 #101 与 INDEX）或 `scripts/`（会进 lint 面）。

### 3.1 Phase 0.5a 拷贝（立即执行，不依赖 git 收尾；`/tmp` 随时被清）

| 资产 | 源（本轮亲验） | 验收 |
|---|---|---|
| `cost_snapshot_r8.py`（256 行） | `/tmp/sdd_panel/` | `cmp` 无输出 |
| `p8_test8.sh`（58 行） | `/tmp/sdd_panel/` | `cmp` 无输出 |
| `round8-cost.json` | `/tmp/sdd_panel/` | `cmp` 无输出（**v1 漏项**：I4⑤ 是「脚本**与快照 JSON** 入库」） |
| 桩 `gh`（`pr list` 恒返 `[]`） | `/tmp/sdd_cold8b/bin/gh` | `cmp` 无输出 |
| 虚拟 spec `2026-12-04-spec901-sandbox-cold-start-probe.md` | `/tmp/sdd_cold8b/repo/docs/superpowers/specs/` | `cmp` 无输出 |
| 裸 origin | `/tmp/sdd_cold8b/remote.git`（`--is-bare-repository`→`true`） | **不拷对象**；写 `fixtures/README-sandbox.md` 搭建说明（`git init --bare`＋push 步骤），可照做复现 |
| `/tmp/sdd_probes8`（1.3M／15 项） | — | **本轮不拷**：无 P9 命名文件，归属需读内容才能判 → 挂人工（见 §7 挂起项） |
| `/tmp/sdd_panel` 评分包（6.1M） | — | **不拷**：分支快照可由 `a779c1ca` 重建，`diff-main-to-branch.patch` 现已为空 |

- 验收汇总：`git ls-files | grep -c "cost_snapshot_r8.py\|p8_test8.sh\|round8-cost.json\|spec901"` ≥ 4。
- **不重跑 P10 当验收**（AR：冷启动一跑约 2.27M tok）；`cmp` 逐字节即可。

### 3.2 Phase 0.5b 目录自足（I4④ 的真交付；提交走分支＋PR）

I4④ 要的是**探针目录不依赖 `/tmp`**（`seat-probe-catalog.md:4`），不只拷文件：

- **P10**（`:411–414`）：现只有 `git clone --no-hardlinks … && git remote remove origin` → 补沙箱三件（裸 origin＋桩 `gh`＋虚拟 spec）的搭建步骤与夹具路径。
- **P9**（`:395–410`）：是**真实应用探针**（注册表加载：修改 vs 新增），**不并入 Phase 0.5**（v1 误并）；补它的派发原文与夹具说明。
- **P8**：补场景脚本与桩 `gh` 说明。
- **台账只追加**：新增一行「更正注」说明夹具已入库，**不改** `:476`（`:484`「台账只追加不改写」；`:486` 已有更正注惯例）。
- 路线：`sdd-next.md:103`「禁止直推 main（**含 docs-only 收尾/归档 commit**）」→ 走分支＋PR。

## 4. Phase 1 — 过期材料更正（**受 I7 顺序闸约束**）

**顺序闸**：若用户裁定开 panel-1 第九轮评分（I7），**Phase 1 必须排在其后**——本步改的正是评分所读材料。

### 4.1 分类表（按关键词分开；v1 把两类混在一张表里）

| 类 | 位置 | 处置 |
|---|---|---|
| **A「未合并」当前态（改）** | `panel-1.md:224`（§12）、`report-to-user.md:5` | 改为已合并事实（`a779c1ca`，2026-12-04 22:56:23） |
| **A′ `sdd-next.md:88`（特殊处理）** | 启动面第二步 | **改为常设条件句**：保留「PR 未合并期间…」条件从句与「要回退用备份目录（`~/.zcode/agents.bak-<时间戳>/`）或分支提交里的旧正本」回退路径说明；删掉「当前 PR 未合并」的暗示；**不写日期事实**（避免把一次性状态写进执行面，§2 与 I9 正引用该回退路径） |
| **B「未合并」历史/描述（不改写）** | `panel-1.md:239`（§14 经过）、`final-state.md:21`、`evidence.md:233`、`meta-review-protocol.md:133`（§9 **append-only → 追加一行**） | 句末加「（2026-12-04 22:56 已合并 `a779c1ca`）」；§9 那条**追加**新行 |
| **C「未合入／合并前」类（v1 误列为「未合并」）** | `report-to-user.md:44`、`evidence.md:311`（历史叙述，不改）；`seat-probe-catalog.md:476`（**台账 → 追加更正注行**） | 三行 `grep -c "未合并"` 均为 `0`（已核）；`:476` 逐字不动 |
| **D 已裁定的当前态（加注记，不改原句）** | `panel-1.md:230`（待裁定 7 项）、`final-state.md:88`／`:92`、`report-to-user.md:58`／`:62`／`:70` | 注「#1 已由 2026-12-04 22:56 合并解决，现为 6 项」 |
| **E 本目录自指（不改）** | `2026-12-04-next-steps-panel-2/` 内的**全部**命中（评分时 9 行；写入 v2 与评分记录后为 **20** 行：`brief-recommend.md` 3／`stage-a-findings.md` 5／`plan.v1-scored.md` 1／`plan.md` 6／`scoring-round1.md` 5） | 是本轮材料自身；**计数随本目录材料增长，不写死** |
| **F 禁改** | `sdd-next.md:31`（探针定义）、`single-model-sdd-prompt.md:277`、`full-project-audit-prompt.md:225`、`specs/archive/*`、`audit-runs/2026-08-*` | 通用规则或历史审计 |

### 4.2 验收（可判）

1. `grep -rn "未合并" docs/superpowers --include="*.md"` 的**每一行**在 §4.1 表里有类别。**不写死总行数**——本目录自指类（E）会随 panel-2 材料增长（评分时全量 28 行／本目录 9 行；v2 写入后为 39／20）。判据是「无未归类行」，不是「行数等于某值」。
2. `grep -c "要回退用备份目录" docs/superpowers/sdd-next.md` 仍为 **`1`**（A′ 没把回退路径删掉）。
3. `git diff -- docs/superpowers/seat-probe-catalog.md` 中 `:476` 行**无输出**（只追加了更正注行）。
4. `just check` 绿（`mkdocs.yml:68–69` 已排除 `audit-runs/`，不进 docs 门禁）。

## 5. Phase 2 — 协议与目录的可机械项（不需用户裁定）

| 步 | 内容 | 验收（可判） |
|---|---|---|
| S2.1 | I4①「派发前机械核对」写成可执行清单进协议 §5.3 | 清单每条可判（跨文件同一数字／指向已被取代的快照时点／head 与提交数） |
| S2.2 | **改协议 §4.3「简报模板」条（`:64`）**：加一句「简报的『必须修』字段与评分轮回报逐字同文」；**不改** panel-1 已用过的评分简报（`panel-1.md:219`／`final-state.md:208` 明写不回改）；记 I4② 已由 panel-2 简报满足 | `grep -c "若我错了会看到什么" docs/superpowers/meta-review-protocol.md` 较改前 **+1**；`git diff --stat origin/main -- docs/superpowers/audit-runs/2026-12-04-panel-1/scoring-brief.md` **无输出** |
| S2.3 | AR6 两项补进「等命令必须修」清单：`final-state.md:212`「桶内空闲按原因拆分」、`panel-1.md:214` 的 P9 → 清单＝原 **6** 条 ＋ **2** 条 ＝ **8** 条 | 逐条对 `final-state.md:212`／`panel-1.md:214`；条数写死为 8 |
| S2.4 | **I4③ plan 层读数：先复跑、再改协议** | §2 新增读数与复跑三态表**逐项一致** |
| S2.5 | **I4⑥ 移出本批**：它在核心区（`single-model-sdd-prompt.md:39`，`sdd-core:start/end`＝1–358），且 `:383` 记 a-stock CI 抓本仓 raw 逐字节执法 → 归 I5，排在 I5② 之后 | 本批 PR 的 `git diff` 不含 `single-model-sdd-prompt.md` 第 1–358 行 |
| S2.6 | panel-2 自身留痕入库（本目录）＋协议 §9 **追加**一行本轮标定底账 | §9 只增不改（append-only）；本目录文件 `git ls-files` 可见 |

**S2.4 的三方读数冲突**（只记录、不裁决）：协议 §2 实测①「yolo＋cwd＝本仓 → `git status --porcelain --ignored` 放行」；本轮两个 plan 席（Stage A 与评分轮**两次**）报「所有 `git` 命令被拦」（`gh`／`grep` 放行）；两次验证席（继承 yolo）`git status`／`merge-base`／`rev-parse`／`branch`／`for-each-ref`／`ls-remote` 全部放行；`evidence.md:374` 记上一轮 DeepSeek 全拦／MiniMax 放行。

- **动作**：派**一个** plan 权限层席跑最小探针集（`git status --porcelain --ignored`、`git log --oneline -1`、`cd <仓> && git status`、`cd <仓> && grep -n x <文件>`、`echo`、`shasum`、`python3 -c 'print(1)'`），按三态表记「放行／被拦」，**再**改 §2 措辞。
- **闸**：不把单次未复跑的读数写进协议；DS6 指出的原措辞（「`cd <路径> &&` 复合命令被拦」）已被本轮读数证伪为「被拦的是 `git`／`python3` 本身」，**不得照抄**。

## 6. 成本与读数

| 项 | 读数（应用库 `model_usage`，按 `session.parent_id` 取子会话；非席位自报） |
|---|---|
| Stage A `sdd-seat-deepseek`（deepseek-v4-flash） | 24 请求／1,053,150 tok／cache_read 966,144／46 工具调用 |
| Stage A `architect`（GLM-5.4） | 18 请求／1,349,452 tok／cache_read 1,142,720／53 工具调用 |
| Stage A 席位合计 | 42 请求／**2,402,602** tok／99 工具调用 |
| 批验证 #1（Stage A 主张 10 条） | **189,017** tok／20 工具调用 |
| Stage B `sdd-seat-deepseek` | 12 请求／467,299 tok／19 工具调用 |
| Stage B `architect` | 10 请求／710,648 tok／33 工具调用 |
| **Stage B 合计** | 22 请求／**1,177,947** tok／52 工具调用（预算目标 ≤2.5M → **47%**） |
| 批验证 #2（评分轮主张 10 条） | **120,427** tok／18 工具调用 |
| 主会话（同期） | 50 请求／6,359,206 tok |

- 读数方法：`~/.zcode/cli/db/db.sqlite` 的 `model_usage`，子会话按 `session.parent_id`＝本会话取行。
- 协议 §5.3 的常设授权是「不设上限、只计量」——本表用于**计量与止损**，不是限额。
- **本方案预计新增成本**：Phase 0.5a 拷贝与 `cmp`（近零）；S2.4 复跑一次 plan 席（估 <0.5M）；若开第二轮评分（+1.2M 级）。第九轮 panel-1 评分（I7）单轮约 5M——**不在本方案内**。

## 7. 交用户裁定（协调者不自行决定）

| # | 事项 | 协调者建议 | 关键事实 |
|---|---|---|---|
| **路线** | **A 先 PR 后 #101** ／ **B 先 #101 后更正** | **B**（早拿 shadow 数据，deviation 可记） | A 串行合规但 #101 与 shadow 数据被 I7 裁定＋两个 PR 周期卡住；B 须显式走 `sdd-next.md:37` 第 3 类记 deviation（本轮已核：`.superpowers/sdd/` 只剩 #120、终态 merged、无本分支记载） |
| I7 | 是否开 panel-1 第九轮评分 | **不开** | 八轮无一达标（最新 8.53／8.55）；三轮优化已用完；协议 §5.3 止损；单轮约 5M tok；且 Phase 1 会改评分所读材料 |
| **本轮** | **是否就本 v2 再开第二轮评分** | **建议开**（成本 ~1.2M） | v1 未达标（7.75／7.38）；6 个落点已全部修订且经批验证；协议 §5.3 允许本对象最多三轮 |
| I3② | xdist 竞态是否另开 PR | 先受控复现再修 | 根因定位已核实（`xdist_scheduler_fix.py:247`／`:253` 调上游 `_reschedule`）；未复现 |
| I3③ | 评审席是否去掉 `plan` | 暂不动权限层 | 本轮 plan 席 `git` 两次全被拦（与协议 §2 实测①冲突） |
| I3④ | 验证席是否钉 `model` | 不钉 | 钉了换机器／公开仓用户都要改一行 |
| I3⑤ | 席位成本是否设上限 | 维持不设（已裁定） | 只计量，见 §6 |
| I3⑥ | 是否新增 `sdd-seat-glm` | 暂不加，等 shadow 数据 | 协调者＝MiniMax 时唯一异血统标准席是 deepseek |
| I3⑦／I10 | 是否授权受控重启测试 | 选你在场的时间做 | **执行者＝用户在场、由你发信号**；协调者只记录进程树与日志，**不执行 kill**（`sdd-next.md:89`）；**不得与 I8／I6 的 SDD 会话重叠**；前置固化进程树与日志 |
| I5 | PR-2（核心区 v9.0 瘦身）＋ a-stock 成对 PR | 待 I5② 读完再定 | 前置①已由合并满足；②需读 a-stock `scripts/sdd-core-drift.sh`（**仓外，未核**）；③验收口径预注册；④三席接入阶段 6 契约；⑤阶段 0 `sdd-workspace` 依赖 plan 先存在的矛盾 |
| I9 | 用户级备份清理（`agents-pre-panel-20261204`＋4 个 `agents.bak-*`） | **最后做**，且需你确认 | 它是 `sdd-next.md:88` 的第二条回退路径；I3③–⑥ 未裁期间仍可能改定义；删前把 `cmp` 8/8 与 `shasum` 入账 |

**挂人工检查点（本轮无法验证）**：I5② a-stock `sdd-core-drift.sh`（仓外）；`/tmp/sdd_probes8` 15 项的归属（需读内容）；`git branch -d` 实际拒删与 `prune` 对 tracking ref 的实际清除（写操作，两次验证均按规则拒绝执行）；`sdd-next.md:88` 的语义归类（常设规则 vs 当前态陈述，V10 已证两处字串但分类非探针可判）；`~/.zcode` 用户级目录与进程树（工作区外）。

## 8. 明确不做

- 不开第九轮 panel-1 评分（除非用户下令）。
- 不改写历史读数原句；不改 `sdd-next.md:31` 的探针定义；不动 `specs/archive/*` 与 2026-08-* 历史审计；**不改** panel-1 已用过的评分简报。
- 不改核心区（`single-model-sdd-prompt.md` 1–358）——I4⑥ 归 I5。
- 不动 a-stock 仓；不拷 `/tmp/sdd_panel` 整个评分包（6.1M）与 `/tmp/sdd_probes8`（本轮）。
- 不删用户级备份（I9 条件未满足）；不用脚本重启应用（`sdd-next.md:89`）。
- 不把未复跑的 plan 层读数写进协议（S2.4 闸）；不把 `/tmp` 路径写进探针目录条目（Phase 0.5b 的目的就是消除这种依赖）。

## 9. 顺序总表（依赖与闸）

| 序 | 步 | 依赖 | 不可逆 | 闸 |
|---|---|---|---|---|
| 1 | Phase 0 S0.1–S0.6 | — | S0.4 删分支（可由 `refs/archive/pr-423` 复原） | S0.1 失败即停；S0.6 复验留档 ref 存活 |
| 2 | **Phase 0.5a 拷贝＋`cmp`** | 无（**不依赖 git 收尾**） | `/tmp` 随时被清 → 不可延后 | 逐件 `cmp` 无输出 |
| 3 | Phase 0.5b 目录自足＋提交 | 0.5a | 改台账＝破坏只追加 → 只追加更正注行 | `:476` 行 `git diff` 无输出 |
| 4 | **路线裁定（A／B）＋ I7 裁定** | — | — | 用户裁定；决定 Phase 1 是否可先行、#101 何时开跑 |
| 5 | Phase 1 材料更正 | I7 已裁（若开第九轮则排其后） | 改历史读数**不可逆** → 只加注记 | §4.2 四条验收 |
| 6 | Phase 2 S2.1–S2.6 | Phase 1（同批 PR 可合并） | S2.4 改协议措辞 → 须先复跑 | 复跑三态表齐；S2.5 核心区零改动 |
| 7 | Phase 3 开跑 #101（I8）＋ shadow 记账（I6） | **路线 A**：Phase 0.5b／1／2 的 PR **已合并**（三探针全净）；**路线 B**：Phase 0 完成即可，Phase 0.5b／1／2 排到其后并记 deviation | — | 前置核 `head -1 docs/superpowers/sdd-next.md` 含 v8.2；I8 验收＝冷启动三探针读数＋`progress.md` 首行＝ledger 标题；I6 验收＝`progress.md` 出现含 token 增量的「席位轮」行 |
| 8 | I10 受控重启测试 | 用户在场并发信号；**不与 7 重叠** | 终止当前会话 | 固化进程树与日志后再做；协调者不执行 kill |
| 9 | I9 备份清理 | 全部席位定义改动裁定并验证之后 | 删用户文件 | 用户确认＋`cmp`／`shasum` 入账 |

## 10. 评分后修订记录（v1 → v2）

| 落点 | v1 的问题 | v2 的修法 | 依据 |
|---|---|---|---|
| **M1** | S0.1 把留档 ref 建在 `refs/remotes/origin/pr-423` → S0.4 验收恒假、探针 2 恒命中、且被 `prune`／`fetch --prune` 清掉；S0.5 验收在 main 上空转 | 改 `refs/archive/pr-423`；S0.5 验收换 `for-each-ref`；新增 S0.6 复验 | 两席必须修；V7 证实 `sdd-next.md:26`＝`git fetch --prune origin` |
| **M2** | Phase 1 表把「未合入／合并前」3 行当「未合并」；本目录 9 行未归类；「7 项／#1」6 行无类别 | §4.1 按关键词拆 6 类（A／A′／B／C／D／E／F）；§4.2 四条可判验收 | V2、V3、V9 |
| **M3** | 把 `sdd-next.md:88` 当过期当前态改写 | 改为**常设条件句**，保留回退路径说明，不写日期事实 | AR 必须修；V10 证实两处字串（语义归类挂人工） |
| **M4** | 对 `seat-probe-catalog.md:476`「句末加注记」＝改写只追加台账 | 改为**追加更正注行**，`:476` 逐字不动 | V4（`:484` 规则＋`:486` 惯例） |
| **M5** | Phase 0.5 无目的地／无 PR 路线／验收靠重跑 P10；漏 `round8-cost.json`；误把 P9 并入 | §3 拆 0.5a（拷贝＋`cmp`）／0.5b（目录自足＋分支 PR）；补 JSON；P9 归真实应用探针；`/tmp/sdd_probes8` 挂人工 | 两席必须修；V5、V6 |
| **M6** | Phase 3 无验收；§9 行 6 依赖只写 Phase 0（漏「PR 未合时探针 2、3 即停」） | §7 增**路线 A／B** 裁定；§9 行 7 依赖改为三探针全净或显式 deviation；补 I8／I6 验收 | 两席必须修；V8（`:39` 第 2 类、`:98` 串行） |
| 校正 1 | 引 `sdd-next.md:113`（不存在） | 改 `:109` | V1（111 行；grep 唯一命中 `109:`） |
| 校正 2 | 「不直推 `main`（`AGENTS.md`）」 | 出处改 `sdd-next.md:103`（含 docs-only 收尾） | V8＋协调者亲验（AGENTS.md 无此规则） |
| 校正 3 | `stage-a-findings.md` §3 写「分类表见 `plan.md` §2」；§10 行范围 `:93–112` | 分类表在 §4；§10＝`:93–102`（6 条） | AR 校正＋协调者亲验 |
| 校正 4 | S2.2 指向改 panel-1 已用过的简报 | 改协议 §4.3 简报模板条；panel-1 简报不动 | AR Minor；`panel-1.md:219`／`final-state.md:208` |
| 校正 5 | S2.3 无数字 | 清单写死 8 条 | AR Minor |
