# spec #121 T1 一次性回放报告：结算预算「不扩大弃面则保留本章声明审计」

> 只读重组 vol1 九次 settle 派发（ch43–49）的归档原始读快照，经公开缝 `build_skill_prompt` 过修后执法；零派发。
> 本报告只作披露，判据以哈希钉死的回放测试 `tests/unit/pipeline/test_settle_budget_pin_replay.py` 为准。
> 生成脚本：`.superpowers/sdd/2026-11-24-spec121-resume-unblock-batch/pin_replay_report.py`（工作区，不入库）。

| seq | 章 | 路径 | raw chars | final chars | 离 72K 余量 | 保留 | 仍弃面 |
|---|---|---|---|---|---|---|---|
| 218 | 43 | first/in-step | 79,634 | 64,480 | 7,520 | kept | truth/prop_registry.md |
| 233 | 45 | first/in-step | 79,811 | 64,549 | 7,451 | kept | truth/prop_registry.md |
| 255 | 47 | first/in-step | 80,977 | 65,498 | 6,502 | kept | truth/prop_registry.md |
| 264 | 47 | re-dispatch | 77,894 | 62,322 | 9,678 | kept | truth/prop_registry.md |
| 265 | 47 | re-dispatch | 80,364 | 64,776 | 7,224 | kept | staging/truth/prop_registry.md |
| 266 | 47 | re-dispatch | 80,688 | 65,110 | 6,890 | kept | staging/truth/prop_registry.md |
| 291 | 49 | first/in-step | 80,582 | 65,010 | 6,990 | kept | truth/prop_registry.md |
| 293 | 49 | first/in-step | 86,613 | 70,619 | 1,381 | kept | staging/truth/prop_registry.md |
| 301 | 49 | re-dispatch | 81,893 | 65,893 | 6,107 | kept | truth/prop_registry.md |
