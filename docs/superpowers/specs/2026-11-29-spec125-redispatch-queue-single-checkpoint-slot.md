# Spec #125 · 重派队列单检查点槽：升检查点后余下条目顺延（redispatch-queue-single-checkpoint-slot）

**日期**：2026-11-29｜ **系列**：实现审计清偿批（#121 价值门 r2 轮实证拆出）｜ **状态**：Design（r1.1，2026-11-29 · #121 阶段 2 事实核实修订措辞；r1 同日）｜ **优先级**：🟠 P1

**动机证据**（HEAD `d684d7a2`，代码面与 `7292b2d1` 相同；实证＝离线重放，零派发）：
- `src/shenbi/pipeline/cli.py:277-431`：`_execute_pending_re_dispatches` 的 for 循环逐条执行队列里的**全部**条目；其中 settle 重派（`:384-396` → `STATE_SETTLE`）与 planning redo（`:397-409` → `CHAPTER_MEMO`）两类条目成功（章号非空且过 G4）即 `set_checkpoint`；`src/shenbi/pipeline/machine.py:69-87`：`set_checkpoint` 只有一个待决槽，后写覆写先写。
- **实证**（8 格；真实 `_execute_pending_re_dispatches` → 真实 `_emergency_cleanup` → 真实 `cmd_review(approve)`，仅打桩 LLM 调用〔归档响应 00301／00270〕与 G4；#121 价值门 r2 轮子 agent 首跑，协调者审脚本、封锁网络亲跑复核逐格一致，#121 阶段 2 事实核实再次复现）：

  | 同批条目 | 退出钩子 | 打标记 | 批后待决 | 批准提交 | 静默丢失 |
  |---|---|---|---|---|---|
  | settle→memo | 未启动 | 无（HEAD） | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | settle→memo | 已启动 | 无（HEAD） | chapter-memo | 无 | 两者 |
  | settle→memo | 已启动 | 有（#121 T2 修后） | chapter-memo | 仅 memo | settle 的全部重做真相 |
  | memo→settle | 已启动 | 有（#121 T2 修后） | state-settle | 仅 settle 真相 | memo 的重做 plan |

  **先入队条目的产物在每一格都丢失，与退出钩子、与打标记无关**；钩子未启动时只丢先入队者，钩子已启动且未打标记时两者皆丢。单条目四格在打标记后均正常提交。丢失时 `cmd_review(approve)` 返回 ok、队列已空，此后没有任何检查点代表被丢的那一条。
- 机制三要素：①单待决检查点槽；②批内逐条升检查点；③批准提交末尾无条件 `clear_staging(project_dir)`（`cli.py:799-802`）——带标记的前一条产物活过退出清理，却在后者批准时被清掉。
- **可达性（现行配置即可达）**：PER_CHAPTER 被拒入队的 settle 重派（`_queue_re_dispatches`，`cli.py:158-182`，`DERIVED_TRUTH_MAP`）与旧章 CHAPTER_MEMO 被拒入队的 memo 重派（`_defer_redo_to_re_dispatch_queue`，`cli.py:127-155`，`_REDO_RE_DISPATCH`，#53）都写在 `state.pending_re_dispatches`，同一进程首轮循环顶（`cli.py:509-514`）一并排空。与 #121 T2 的「钩子已启动」条件无关——两条目可以来自两个不同的评审进程。
- 既有注释已表达相反意图而未实现：`cli.py:435-439`「Failures dominate a concurrent settle re-raise: the settle checkpoint re-fires once the queue drains clean」。
- 历史发生面未查：`pipeline-resume.log` 覆盖期内排空 9 次，是否出现过双条目同批未核（不结论）。

**触及的不变量维度**：无（重派队列与检查点状态机基建——不触叙事维度槽）

---

## 0. 根因

重派队列把「批内全部条目一轮执行完」当作目标，而评审模型是「一次一个待决检查点」；两者叠加批准时的无条件清暂存，使「同批多条目各自拥有一次人审」不可能成立。#121 T2 的打标记只保证产物活过**退出清理**，管不到**批准时的清理**。

**用户裁定（缺省取向，未裁前按缺省走价值门）**：某条目成功升检查点后，本轮不再处理余下条目——余下条目原样保留在队列，待该检查点裁决后的下一次 resume 继续排空；仅失败／丢弃条目触发 #46 的 ESCALATION。

**备选案已评估**：
- 「批准时按检查点面 scoped 清理、保留别检查点的带标记产物」——否决：被保留的产物没有任何待决检查点会批准它（前一条的检查点已被覆写），等于把静默丢失换成静默滞留。
- 「多个待决检查点槽」——否决：`pending_checkpoint` 是单槽，全仓 `is_at_checkpoint`／`cmd_review`／resume 转移逻辑都按单槽写，改动面远大于收益。
- 「只做 #121 T2 的 ERROR 可见性补丁」——不足：可见不等于不丢。

## 1. 任务分解

### T1 · 顺延语义
- `_execute_pending_re_dispatches`：某条目成功升检查点后，未处理的余下条目原样保留在 `state.pending_re_dispatches`（带 `deferred_reason` 供观测），本轮不再执行；`remaining or dropped` 触发 ESCALATION 的判定只看失败／丢弃条目，顺延不计入。
- 观测：`re_dispatch_deferred` INFO（点名顺延的 skill@chapter 列表）。
- 测试：2（顺序）× 2（打标记有无）整链（真实三函数链，仅打桩 LLM 与 G4；测试落点与私有导入基线纪律同 #121 T2——不借模块属性访问规避 lint）；断言批后待决＝先入队条目的检查点、余下条目仍在队列、批准提交先入队者的全部产物、下一次排空后待决＝后入队者的检查点、再批准提交后者、零丢失；前一检查点被 reject 的分支同样钉住。
- 判据：8 格实验在修后「每条目各得一次检查点、零丢失」；既有重派测试零回归；`just check` 全绿。

### T2 · 与 #121 T2 的 ERROR 哨兵收敛
- 顺延后「已标记但不属于本次提交面」的孤儿不再由正常流程产生；#121 T2 的 ERROR 保留为哨兵，核对其在顺延语义下零误报。
- 判据：该 ERROR 在 T1 的 2×2 整链里零点火；人为制造孤儿（测试内给一个无关产物打标记）时点火一次。

## 2. 验收
1. T1–T2 判据全绿；
2. 回放 #121 r2 轮的 8 格实验：修后 `settle→memo`、`memo→settle`（有无打标记四格）两组产物均各自经批准提交，队列在第二次排空后清空；
3. 实弹验收（随用户令）：续跑窗口内若出现双条目同批，日志有 `re_dispatch_deferred`，两次检查点各经一次人审。

## 3. 风险
- **步调变化**：双条目同批由「一轮＋一次人审」变为「两轮＋两次人审」；`--auto` 模式下重派成功仍无条件升 STATE_SETTLE（#121 已披露），顺延会多一次 resume。
- **顺延条目的新鲜度**：前一条检查点被 reject 时其产物由 `_reject_staging_scoped` 清掉，后一条的派发输入可能因此变化——与「分两个进程先后入队」的既有行为一致，由 T1 的 reject 分支测试钉住。
- **共享文件面**：`cli.py` `_execute_pending_re_dispatches`（#121 T2 的 helper 调用点同函数；#94 T2 拟整函数搬家；#112 状态机性质测试；#114 escalation 分诊读同一失败语义）——本件排在 #121 之后、这四者之前。
- **在飞项目**：零迁移；vol1 现存队列只有 1 条（settle@ch49），不触发顺延。

## 4. 立项预答（价值门 ④⑤ 前置）

**④ 博弈路径清单**（假设修法全部实施，根因能否复发）：
- 后入队者会失败 → 它在顺延中尚未尝试，不存在「失败覆写先入队者检查点」；下一次排空时才按既有 attempts／feedback 逻辑处理。
- 顺延期间别的评审进程重复入队同一条目 → 既有 `already` 去重（`cli.py:136-140`、`:170-173`，按 skill＋chapter）仍生效，plan 期核对带 `deferred_reason` 的条目不破坏去重。
- 余下条目无限顺延（前一检查点长期不裁） → 与单条目检查点无人裁决同性质，非新增风险。
- 三条及以上同批 → 逐轮顺延，每轮升一个。
- 前一检查点被 reject → 后一条在下一次排空时照常执行（输入可能已因回退而变，见风险）。

**⑤ 候选机制清单**（buy-before-build）：
- `remaining`／`dropped` 二分的既有结构（`cli.py:275-276`、`:433-461`）＝直接升格为三分（新增顺延一类）；入队去重＝既有。无新建机制。

**测量语义回执（v8.1 L1–L5，触及面：无阈值／门／评分）**：L1 未触及；L2 未触及；L3 未触及；**L4 可判别性**——2×2 四格互斥穷尽，「零丢失」以批准后 live 文件内容断言；L5 未触及。
