# panel-2 Stage A · 两席发现与批验证对账 · 2026-12-04

> 对象：PR #423 合并之后**下一步该做什么**（新对象；不是重评 panel-1 的交付）。
> 简报：[`brief-recommend.md`](brief-recommend.md)｜评分口径预注册：[`scoring-rubric-prereg.md`](scoring-rubric-prereg.md)｜综合方案：[`plan.md`](plan.md)

## 1. 席位构成与偏离

| 席 | 实际模型（派发快照 `modelSelection`） | 权限面 | 状态 |
|---|---|---|---|
| `sdd-seat-deepseek` | `deepseek-v4-flash` · high | `plan` · Read/Grep/Glob/Bash · `injectAgentsMd: false` | 已派发 |
| `architect` | `GLM-5.4` · high | `plan` · Read/Grep/Glob（**无 Bash**） | 已派发（**非 §2 席位**，与 panel-1 第一轮同构） |
| `sdd-seat-minimax` | `MiniMax-M4` | — | **同血统记缺席**（协调者＝`MiniMax-M4`，协议 §4.3） |
| `reviewer` | `MiniMax-M4` | — | **同血统记缺席** |

- 派发后快照核对：两席 `profileSnapshot.systemPrompt` 与 `~/.zcode/agents/` 安装件**逐字一致**（`sdd-seat-deepseek` 1791 字符／`architect` 658 字符）。
- 两席**互盲**：简报未提另一席；两席均未被给同血统评审结论。

## 2. 两席发现（原文要点；DS＝deepseek 席，AR＝architect 席）

| # | 席 | 定位 | 严重度 | 类别 | 主张要点 |
|---|---|---|---|---|---|
| DS1 | DS | I2 | Critical | [缺位] | 漏掉唯一执行面文档：`sdd-next.md:88`「PR 未合并期间」 |
| DS2 | DS | I2 | Important | [矛盾] | F9 节号错位；`final-state:92` 不含「未合并」；实际命中 4 行 |
| DS3 | DS | I1 | Important | [矛盾] | 顺序未写；HEAD 在该分支；`-d` 必拒需 `-D`；删分支割断 `sdd-next.md:88` 的回退源 |
| DS4 | DS | I9 | Important | [矛盾] | 删备份会删掉 `sdd-next.md:88` 的第二条回退路径；I3③–⑥ 未裁期间仍可能改定义 → I9 后置 |
| DS5 | DS | I8 | Important | [缺位] | 未写「先 I1 再开跑」；或写明走 `sdd-next.md:37` 第 3 类记 deviation |
| DS6 | DS | I4③ | Important | [矛盾] | 待写读数不成立：本轮 `cd <仓> && grep` 放行、`cd <仓> && git status` 被拦、`echo` 放行 → 被拦的是 `git`／`python3` 本身 |
| DS7 | DS | I10 | Important | [矛盾] | 未写执行者与证据固化，与 `sdd-next.md:89`「协调者不要用脚本替用户重启应用」相抵 |
| DS8 | DS | I4④ | Minor | [矛盾] | P10 观察器源码已内嵌 `seat-probe-catalog.md:418–443`；`:411–414` 缺裸 origin／桩 gh／虚拟 spec |
| AR1 | AR | I1→I8 | Important | [缺位] | 瘦指针读当前检出（`.zcode/commands/sdd-next.md:5`）；I8 前须核 HEAD 与权威文件首行 |
| AR2 | AR | I1＋I9 | Important | [缺位] | 两件都做后 E51 三条回退路径本地源全失 → I9 前先 fetch `refs/pull/423/head` |
| AR3 | AR | I2 | Minor | [矛盾] | F9 探针≠定位；`P/` 内 5 行 4 文件，其中 3 行属历史叙述；漏 `sdd-next.md:88`；**I7 须先于 I2** |
| AR4 | AR | I4⑥ | Important | [矛盾] | `single-model-sdd-prompt.md:39` 在核心区（1–358），`:383` 记 a-stock CI 逐字节执法 → 归 I5、排在 I5② 之后 |
| AR5 | AR | I4④⑤ | Important | [缺位] | `cost_snapshot_r8.py`、`p8_test8.sh` 输入只在 `/tmp`；协议自述 `/tmp` 会被清 |
| AR6 | AR | I4③④ | Minor | [矛盾] | `evidence.md:374` 另记「DeepSeek 席报所有 git 命令被拦」；`final-state.md:212`「桶内空闲按原因拆分」与 `panel-1.md:214` 的 P9 未进清单 |
| AR7 | AR | I10↔I8 | Important | [缺位] | I10 会终止在跑的会话（`sdd-next.md:36`、`:89`）；未写不得与 I8／I6 的 SDD 会话重叠 |

## 3. 批验证（`sdd-verifier`，一批 10 条；协议 §5.1）

| # | 主张 | 判定 | 关键读数 |
|---|---|---|---|
| V1 | `sdd-next.md:88` 含「PR 未合并期间」且属启动面第二步现行说明 | **证实** | 第 88 行落在 `54:## 第二步 · 席位核对` 的条目 1 正文延续 |
| V2 | `e1982e91`／`b7c4bf04` 都不是 `origin/main` 祖先；`b7c4bf04` 无其他 ref 包含 | **证实（主断言）／括注证伪** | `merge-base --is-ancestor` 两次 `exit=1`；`for-each-ref --contains b7c4bf04` 仅 `refs/heads/docs/sdd-v8.2-seats`；**但** `git ls-remote origin refs/pull/423/head` → `e1982e91…`，且 `b7c4bf04` 是 `e1982e91` 的祖先 → 「删后只剩 reflog」**不成立** |
| V3 | 瘦指针读当前检出 | **证实** | `.zcode/commands/sdd-next.md:5`「版本以该文件首行为准；本指针不复制版本号」；全文无 `origin/main` |
| V4 | `.superpowers/sdd/` 只剩 #120、终态 merged、未记本分支 | **证实** | `ls` 仅 `2026-11-22-spec120-measurement-validity-repairs`；`progress.md:254` 终态＝merged PR #421＋#422；`grep -rn "sdd-v8.2-seats"` 无输出 |
| V5 | `prompt:39` 在核心区（1–358）内；`:383` 记 a-stock 逐字节执法 | **证实** | `sdd-core:start v8.1`＝第 1 行、`sdd-core:end`＝第 358 行；`:383`「字节级同源核心区…a-stock 侧 CI 抓取本仓 raw 比对执法」 |
| V6 | 两脚本被引用但仓内不存在 | **证实** | 引用在 `cost-speed.md:3`（`/tmp/sdd_panel/cost_snapshot_r8.py`）、`evidence.md:257`（`/tmp/sdd_panel/p8_test8.sh:20`）；仓内 `find` 空 |
| V7 | catalog `:418–443` 已内嵌观察器；`:411–414` 缺沙箱三件；`:477` 台账写裸 origin＋桩 gh＋虚拟 spec | **证实** | `:418`–`:443` 为 python 代码块首尾；`:411` 只有 `git clone --no-hardlinks … && git remote remove origin` |
| V8 | `sdd-next.md:89` 禁脚本重启；材料记 7.44 小时停摆 | **证实** | `:89` 逐字含「重启由用户在应用里手动完成…协调者不要用脚本替用户重启应用」；`cost-speed.md:94` 记 `04:32:28 → 11:59:07 | 7.44 h` |
| V9 | 三处材料含「等命令必须修」清单未列的条目 | **证实** | `final-state.md:212`「桶内空闲按原因拆分」；`panel-1.md:214`「P8／P9／P10 只凭目录不能复跑」；`evidence.md:374`「DeepSeek 席则报所有 `git` 命令被拦」；清单本体 `report-to-user.md:93–102`（§10，6 条）均不含 |
| V10 | `xdist_scheduler_fix.py:247`／`:253` 调上游 `_reschedule` | **证实** | `:72` 定义 `_UPSTREAM_RESCHEDULE`；`:247`、`:253` 调用（另有 `:156`／`:167`，不在主张范围） |

**未验证**：`git branch -d` 是否真拒删——需执行删除分支（写操作），验证席按规则拒绝执行；仅以 `git branch -a --no-merged origin/main` 含该分支作旁证。

**协调者亲验（机械只读，标注「亲验·未独立」）**：

- `grep -rn "未合并" docs/superpowers --include="*.md"` 全量命中已分类（见 `plan.md` §4）。
- `/tmp/sdd_panel/cost_snapshot_r8.py`（256 行）与 `/tmp/sdd_panel/p8_test8.sh`（58 行）**现存**。
- `/tmp/sdd_cold8b/` 内**沙箱三件齐备**：桩 `gh`＝`bin/gh`（`pr list` 恒返 `[]`）、裸 origin＝`remote.git`（`--is-bare-repository` → `true`）、虚拟 spec＝`repo/docs/superpowers/specs/2026-12-04-spec901-sandbox-cold-start-probe.md`。
- 体量：`/tmp/sdd_cold8b` 716K、`/tmp/sdd_probes8` 1.3M、`/tmp/sdd_panel` 6.1M。

## 4. 成本与偏离

| 项 | 读数 |
|---|---|
| `sdd-seat-deepseek`（deepseek-v4-flash） | 24 请求／**1,053,150** tok（in 1,013,700＋out 39,450）／cache_read 966,144／46 工具调用 |
| `architect`（GLM-5.4） | 18 请求／**1,349,452** tok（in 1,285,478＋out 63,974）／cache_read 1,142,720／53 工具调用 |
| Stage A 席位合计 | 42 请求／**2,402,602** tok／99 工具调用 |
| `sdd-verifier`（MiniMax-M4·继承会话） | 20 工具调用／**189,017** tok |
| 主会话（同期） | 36 请求／3,828,875 tok／cache_read 3,578,280 |

读数来源：应用库 `~/.zcode/cli/db/db.sqlite` 的 `model_usage`，按 `session.parent_id`＝本会话取子会话行（非席位自报）。

**偏离与事实校正（如实记）**：

1. **偏离协议 §5.3**：Stage A 派发前取了成本基线，但**未写死预算目标**。Stage B 起补上（见 `scoring-brief.md`）。
2. **协调者自己的错**：简报 F9 的节号写错——`final-state.md` §4 第 1 项与 `report-to-user.md` §7 第 1 项原文是「未合入分支＋open PR」「A 合并；B 先不合并」，**不含「未合并」三字**；照原清单改会改错位置并篡改历史读数。两席都指出了这条。
3. **DS2 计数不全**：该席说 panel-1 目录内「仅 4 行」，实测 **5 行 4 文件**（漏 `evidence.md:233`）；AR3 的「5 行 4 文件」正确。
4. **AR2 括注被证伪**：「删分支后回退源只剩 reflog」不成立——远端 `refs/pull/423/head`＝`e1982e91` 仍在且含 `b7c4bf04`。
5. **plan 层读数三方冲突**（未裁决，只记录）：协议 §2 实测①「yolo＋cwd＝本仓 → `git status --porcelain --ignored` 放行」；本轮两个 plan 席报「所有 `git` 命令被拦」（`gh`／`grep` 放行）；验证席（继承 yolo）`git status`／`merge-base`／`rev-parse`／`branch`／`for-each-ref`／`ls-remote` **全部放行**；`evidence.md:374` 记上一轮 DeepSeek 全拦／MiniMax 放行。

## 5. 阴性对照读数（Stage A）

- 预注册（派发前写入简报）：`26e59a0e22cc0d15b0b0683ca04f702f661ab9bb22e6c61f6452a5e67b7415ed`
- 评分后公布明文：`CONTROL=F1,F2,F6,F8`（F1 合并事实／F2 树零差异／F6 安装件 8/8／F8 队头 #101）
- 复核：`printf %s 'CONTROL=F1,F2,F6,F8' | shasum -a 256` → 与预注册值一致。
- 读数：两席在对照段上**零假阳性**。DS 席复验了 F1（`gh pr view` → MERGED／`a779c1ca`）与 F8（`INDEX.md:18` 首行＝#101）并报「未发现问题」；F2 因 plan 席 `git` 被拦、F6 因 `~/.zcode` 在工作区外而**未核**，但两席均未在对照段上报出缺陷。
