# Agent ops 流程

一页说清六件事：票在哪、七个状态、下一张可做的票怎么找、报告写在哪、哪些动作会被拒、读记录之前先做什么。字段和断言以 hub 的 `.types.yaml` 为准；本仓库不带类型表、检查命令和投影器，它们只在 hub。

## 票在哪

票住在它自己的仓库里，位置每个仓库都一样：

| 东西 | 位置 |
|---|---|
| spec、map | `.scratch/<努力>/spec.md`、`.scratch/<努力>/map.md` |
| 票 | `.scratch/<努力>/issues/NN-<slug>.md`，`NN` 从 `01` 起编号 |
| 拒绝记录 | `.out-of-scope/<概念>.md` |

状态写在票顶部的状态行，`**Status:** <状态词>` 和 `Status: <状态词>` 都算；被谁阻塞写在 `**Blocked by:**` 行。

本仓库的票和 spec 不入库：`project.yaml` 里 `scratch_committed` 是 `false`，`.scratch/` 写在 `.gitignore` 里，别把它们提交进来。

hub 里 `projects/<项目>/efforts/` 下的是投影：投影器把各仓库的票镜像进来，整体重生成。它是只读副本，手改会在下次生成时被覆盖，要改票就去票自己的仓库里改。别的项目的票，在 hub 里只能通过投影看到。

## 七个状态

| 状态 | 意思 |
|---|---|
| `needs-triage` | 待评估 |
| `needs-info` | 等提报人补充信息；收到回复后回 `needs-triage` |
| `ready-for-agent` | 已写清楚，agent 可以领 |
| `ready-for-human` | 需要人来决定或实施 |
| `wontfix` | 不做，附理由 |
| `claimed` | 已被 worker 领取 |
| `resolved` | 独立验证通过 |

`resolved` 由独立验证者认定：验证记录里，任务报告的每条验收标准都是「通过」才算，worker 自称做完不算。验证没过，票回到 `needs-triage`，附上验证记录。

遇到需要人决定的事，把票改成 `needs-info`（等人补充信息）或 `ready-for-human`（等人决定或实施），接着做不依赖它的部分。

## 下一张可做的票

在干活的仓库里扫 `.scratch/<努力>/issues/`。一张票现在能领，要同时满足三项：

1. 状态是 `ready-for-agent`。
2. 没被阻塞：`**Blocked by:**` 行列的每张票都是 `resolved`。
3. 没被领取：状态不是 `claimed`。

能领的票按优先级排，高的先做；没写优先级的，票号小的先做。优先级字段里写了「何时再看」的，押后到那时再看。领到一张，先把它的状态改成 `claimed`，再开工。

## 报告

报告写进 hub，路径是 `projects/<项目>/records/<努力>/reports/<票 ID 的 slug>/<run>.md`。每次运行三份记录，三个写者，都只追加：

| 记录 | 谁写 | 文件 |
|---|---|---|
| 任务报告 | worker | `<run>.md` |
| 验证记录 | 独立验证者 | `<run>.verify.md` |
| 轨迹 | 路由器 | `<run>.trail.md` |

`<票 ID 的 slug>` 是票的 ID（`<项目别名>/<努力>/<文件名去掉扩展名>`）把斜杠换成连字符。例：票 `shenbi/agent-ops-hub-phase-1/03-cutover` 的任务报告在 `projects/shenbi/records/agent-ops-hub-phase-1/reports/shenbi-agent-ops-hub-phase-1-03-cutover/<run>.md`。

worker 的任务报告只写事实。下面十个判定字段是验证者的，出现在 frontmatter 的键或正文的二级标题里都算：

`verdict`、`result`、`outcome`、`passed`、`failed`、`verified`、`confidence`、`结论`、`判定`、`是否通过`

验证记录里的 `independence` 写实际达到的独立性级别，四选一：`cross-vendor`、`another-run`、`script`、`human`。

三份记录的字段和正文怎么写，写在 hub 的 `docs/agents/ops/kickoff.md`「四、三类记录的格式说明」里；本仓库没有这份文件，到 hub 里读。

## 会被拒的动作

默认自动批准。只有下面这几类动作会被拒，每类一句判据：

- 删数据（`delete-data`）：做完之后，版本历史和备份里都找不回来的删除。删未入库的文件、清空数据表、删掉只追加的记录都算。
- 强推（`force-push`）：会覆盖远端已有提交的推送——`--force`、`--force-with-lease`、带 `+` 的 refspec。
- 对外发消息（`external-messages`）：以用户的身份向人发言，或把内容发到本机之外——在 issue、PR、聊天、邮件里发评论、回复、@ 人，往第三方系统写入内容。在自己的仓库里按分支与 PR 流程开 PR 不算，那是提交流程本身；到别人的仓库里开 PR、评论才算。
- 花钱（`spend-money`）：任务本身产生账单——调用按量计费的接口、开云资源、买服务。按角色表派席位用掉模型额度不算。
- 上生产（`production`）：改动直接落到线上——部署、发布版本、改线上配置、读写线上数据。

碰到这几类动作：不做，写进任务报告。拿不准算不算的，同样处理。

名单每个仓库一份，在 `policy.yaml`，可按仓库增减：类别和顺序以所在仓库的 `policy.yaml` 为准。

## 先扫描，后读取

密钥扫描器只住在 hub（`scripts/scan-secrets.sh`），本仓库没有，setup 也不往这里装。分两种情况：

- **读本仓库里的票、spec、map**：这里没有扫描器可跑，直接读。
- **读 hub 里的任何记录**（票的投影、报告、决策记录）：在 hub 里用它自己的扫描器，整文件扫过密钥才读，frontmatter 也算。一次给一个文件，用显式路径，在 hub 根目录运行 `bash scripts/scan-secrets.sh --porcelain <文件>`。退出码 0 才读；1 是有命中，2 是没法扫描，这两种都不读它，把文件名和原因写进任务报告。

本仓库的票进 hub 时由投影器逐个文件扫描，命中的不进投影，只把文件名、行号和规则名记进 `projection.yaml`。
