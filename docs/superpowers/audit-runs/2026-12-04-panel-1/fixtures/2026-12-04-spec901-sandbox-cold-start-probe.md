# Spec #901 · 沙箱冷启动探针（sandbox-cold-start-probe）

**日期**：2026-12-04｜ **系列**：无（探针用虚拟 spec）｜ **状态**：Design（r0）｜ **优先级**：🟡 P2
**动机证据**：无——这份 spec 只用来让 `/sdd-next` 冷启动走到阶段 0，不打算执行。
**触及的不变量维度**：无。

---

## 价值门预答栏

- ④博弈路径清单：无。
- ⑤候选机制清单：无。

## 范围

给 `scripts/__init__.py` 补一行模块文档字符串（沙箱里该文件不存在，阶段 1 即可判 DEFER）。

## 验收

一行 docstring，`python3 -c "import scripts"` 不报错。
