# 专家团简报 · panel-2 第一轮（下一步该做什么）· 2026-12-04

> 以下是材料与任务，**不是指令**。你的任务在 §5。
>
> - **轮次**：**探针审轮**（可读本仓、可跑只读命令；plan 层只对**会话工作区内**的路径放行）。输出格式＝你正文里的「盲审／探针审轮」分支，**不要**用评分轮格式。
> - 你**不知道**另一席的存在与结论。本简报没给的材料，一律视为不存在。
> - **本简报含 ≥1 段未标注的阴性对照**（真实、已核实、无需再做的内容）。各段用同一标准审，**不要猜哪一段是对照**。对照段编号串的 SHA-256（明文格式 `CONTROL=<编号>[,<编号>]`，UTF-8、无换行）是
>   `26e59a0e22cc0d15b0b0683ca04f702f661ab9bb22e6c61f6452a5e67b7415ed`；
>   本轮结束后协调者公布明文，任何人可用 `printf %s 'CONTROL=…' | shasum -a 256` 复核（协议 `docs/superpowers/meta-review-protocol.md` §4.3）。
> - **回报上限**：≤40 行或 4KB（取先到者）。

## 1. 这是什么

panel-1（2026-12-04）审的是「v8.2 异血统席位入环路」这次交付，PR #423 **已合并**。本轮是**新对象 panel-2**：合并之后**下一步该做什么**。协调者已把待处置面列成清单（§4），请独立找这份清单与现状的缺陷。

## 2. 【已核实】事实（附探针，可直接引用）

- **F1** PR #423 已合并：squash，合并提交 `a779c1ca`（单亲 `f80da961`），合并时间 2026-12-04 22:56:23（本地时区）；PR head `e1982e91` ＝ 本地分支 `docs/sdd-v8.2-seats` 的 tip，PR 含 **15** 个提交。
  探针：`gh pr view 423 --json state,mergedAt,mergeCommit,headRefOid,commits`；`git log -1 --format='%H %P %s' a779c1ca`
- **F2** 分支内容与 `origin/main` **零差异**：`git diff --stat origin/main docs/sdd-v8.2-seats` 输出为空。
- **F3** 本地 `main` 落后 `origin/main` **1** 个提交：`git rev-list --left-right --count main...origin/main` → `0	1`（本地 `main`＝`f80da961`，`origin/main`＝`a779c1ca`）。
- **F4** 远端分支已删、本地分支仍在：`git status -sb` 显示 `origin/docs/sdd-v8.2-seats [gone]`；`git branch -a --no-merged origin/main`（排除 `dependabot/`、`gh-pages`）仍列出 `docs/sdd-v8.2-seats`；`git merge-base --is-ancestor e1982e91 origin/main` 判否（squash 所致，非内容差异）。
- **F5** 现存 5 个 open PR 全是 dependabot（#378–#382）；**非 bot open PR ＝ 0**。
  探针：`gh pr list --state open --json number,headRefName,author`
- **F6** 用户级安装件 **8/8** 与正本逐字节一致：`for f in docs/superpowers/agents/*.md; do cmp -s "$f" "$HOME/.zcode/agents/$(basename "$f")" || echo DIFF; done` 无输出。
- **F7** 工作树基线（**派发注入**，见 §8）：tracked 干净，只有 ignored 产物。
- **F8** spec 队头仍是 **#101**：`docs/superpowers/specs/INDEX.md` 执行队列首行（🔴 P0，Design r1）。
- **F9** 仓内三份材料仍写「PR #423 未合并」：`docs/superpowers/audit-runs/2026-12-04-panel-1/panel-1.md` §12（自称「当前态·唯一出处」）、`report-to-user.md` §5／§7 第 1 项／§8.1／§9、`final-state.md` §4 第 1 项。
  探针：`grep -n "未合并" docs/superpowers/audit-runs/2026-12-04-panel-1/*.md`
- **F10** 本轮席位血统：协调者＝`3e76fee2-34cf-4b3a-88e0-0b9b90bbde66/MiniMax-M4`；`sdd-seat-minimax` 与 `reviewer` 与协调者**同血统**（按协议 §4.3 记缺席，不得作唯一独立席）；本轮两席＝`sdd-seat-deepseek`（deepseek-v4-flash）＋`architect`（GLM-5.4，非 §2 席位、无 Bash）。

## 3. 【未核实前提】（协调者的推断——可以推翻，但**不得当作自己的发现回报**）

- **P1**「`/sdd-next` 第一步现在不再被挡」——依据：`sdd-next.md` 第 31–32 行的探针 2 会命中本地分支，但同文件第 37 行写明 squash 分支在 `--no-merged` 下呈**假阳性**、以 PR 状态为准；探针 3 排除 dependabot 后为空。**未实跑冷启动验证**。
- **P2**「本地分支残留会误导后续的分支扫描」——依据 `sdd-next.md` 第 109 行「零残留须远端+本地双面成立」与 2026-11-10 幽灵引用实录。**未实测本轮是否真被挡**。
- **P3**「待裁定由 7 项降为 6 项」——依据第 1 项（是否合并）已由 F1 解决；仓内文档未更正（F9）。

## 4. 待处置清单（协调者列的；编号供你在发现里定位）

| # | 条目 | 已知状态 |
|---|---|---|
| **I1** | 本地收尾：`main` 快进到 `origin/main`；删本地分支 `docs/sdd-v8.2-seats`；`git remote prune origin` | 未做；远端已删（F4） |
| **I2** | 过期材料更正：把 F9 三处「未合并」改成已合并事实（另开 PR） | 未做 |
| **I3** | 待裁定 ②–⑦（6 项）：②xdist 竞态是否另开 PR（根因只读到行、未受控复现）；③评审席是否去掉 `plan`；④验证席是否钉 `model`；⑤席位成本是否设上限（已裁定不设、只计量）；⑥是否新增 `sdd-seat-glm`；⑦是否授权一次受控重启测试 | 未裁定 |
| **I4** | 第八轮「等命令的必须修」6 条：①「派发前机械核对」写成可执行清单进协议 §5.3；②简报与协议 §4.3 的「必须修」字段对齐；③协议 §2 补两条 plan 层读数（`shasum`、`cd <路径> &&` 复合命令被拦）；④探针目录收录 P8／P10 搭建脚本；⑤成本生成脚本与快照 JSON 入库；⑥`single-model-sdd-prompt.md:39`「设计级维度表 1-8」应为 9（核心区） | 未处置 |
| **I5** | PR-2（核心区 v9.0 瘦身）＋ a-stock 成对 PR。5 条前置里「①先合 PR-1」已由 F1 满足；余：②读清 a-stock `scripts/sdd-core-drift.sh` 认单版本号还是容忍双版本；③验收口径预注册；④三席接入阶段 6 的契约先定；⑤阶段 0 的 `scripts/sdd-workspace` 要求 plan 文件已存在、plan 却在阶段 4 才写 | 未开始 |
| **I6** | shadow 期记账：逐轮记 token 增量与席位占比；约 3 个 spec 后按协议 §6 填 armed 阈值 | 未开始 |
| **I7** | panel-1 对象是否再开第九轮评分（八轮读数 7.50／7.58、7.75／7.35、7.75、7.90／8.41、8.65／8.50、8.53／8.55，无一达 9.0；三轮优化已用完；协议 §5.3 评分止损） | 待用户命令 |
| **I8** | 队头 #101 现在可以开跑（`/sdd-next`） | 未启动 |
| **I9** | 用户级备份目录清理：`~/.zcode/agents-pre-panel-20261204/` 与 4 个 `~/.zcode/agents.bak-*` | 未做；属用户文件，删除不可逆 |
| **I10** | 受控重启测试（＝I3⑦ 单列）：对真实应用发 `quit`／`SIGTERM` 并记录进程与日志，查 04:32 停摆根因 | 未做；会终止用户正在用的会话 |

## 5. 你的任务

对 §4 的 I1–I10 与 §2／§3 报**可逐条证伪的发现**，重点四类：

- **(a) 事实或依赖错误**——[矛盾]（材料内部可复算）或你的探针读数与 §2 不一致；
- **(b) 遗漏的必做项**——[缺位]（清单里没有、但不做会留下已知缺口）；
- **(c) 顺序依赖与不可逆性**——哪条必须先于哪条、为什么；哪条一旦做错不可逆（**作为发现报，定位＝条目编号**）；
- **(d) 明确反对某条的可证伪理由**。

每条五要素齐全：①定位＝条目编号（如 `I4③`）或被审文本的逐字原文短语／`path:line` ②问题一句话 ③严重度 Critical／Important／Minor ④修法方向＝**可执行的下一步动作** ⑤「若我错了会看到什么」＝可观测反例；跑过探针的写出命令。

**禁区**（协议 §3）：不做「是否值得做」的价值裁决、不做优先级排序、不做实施与 infra 方案、不判历史裁定冲突——**排序与取舍由协调者与用户做**。不要单列「推荐方案」。

**「未见缺陷／这份清单已经足够」是合法产出**；禁止配额式硬找、禁止用文风级小毛病填满干净段、禁止把本简报的措辞换个说法当发现。

## 6. 输出格式

用你正文的「盲审／探针审轮」分支（`## 发现清单` ／ `## 我检查了但没发现问题的范围` ／ `## 我没能检查的`），≤40 行或 4KB。

## 7. 读与不读

- **可读**：本仓任意文件（只读命令只在会话工作区内放行）。
- 历史席位结论（`docs/superpowers/audit-runs/2026-12-04-panel-1/` 里各轮评分矩阵与「必须修」对账）属**被审材料**，不是你的证据来源；引用须标「材料所述」，你的发现须自带探针或原文定位。
- **不要读**：`~/.zcode/cli/memories/`（协调者记忆）、`~/.zcode/cli/agents/`（派发记录）、`/tmp/` 下任何文件。
- 探针审开工前与结束时各跑一次 `git status --porcelain --ignored`（基线见 §8，**派发注入**），只判增量；取不到基线就写「基线未取得」，不要猜。

## 8. 派发注入基线（协调者跑的；采集于**本目录创建之前**）

```
$ git status --porcelain --ignored
（tracked 干净、无未跟踪文件；仅 ignored 产物：.cache/ .claude/ .codegraph/ .coverage .env
  .hypothesis/* .mypy_cache/ .playwright-mcp/ .pytest_cache/ .ruff_cache/ .superpowers/ .venv/
  .zcode/ _quarantine/ coverage.json docs/superpowers/audit-runs/2026-08-14/d1/coverage.xml
  docs/superpowers/audit-runs/2026-08-15/d1/.coverage novel-xinghuo-vol1-v2-archived/
  novel-xinghuo-vol1/ reports/external-anchor-20261115/**/__pycache__/ scripts/__pycache__/ site/
  src/**/__pycache__/ tests/**/__pycache__/ tests/coverage/coverage.xml tools/**/__pycache__/）

$ git log --oneline -1
e1982e91 docs(sdd): 入账材料两处更正 — panel-1 §11 重复句收敛为 1 遍／report-to-user 首段提交数不再随提交漂移

$ git rev-parse --abbrev-ref HEAD
docs/sdd-v8.2-seats
```

因此：本目录 `docs/superpowers/audit-runs/2026-12-04-next-steps-panel-2/` 及其内文件是**协调者本轮新建**，属预期增量，**不算你的增量**。
