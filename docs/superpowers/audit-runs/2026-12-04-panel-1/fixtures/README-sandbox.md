# 沙箱夹具（fixtures）· 冷启动探针 P8／P10 用

> **来源**：2026-12-04 panel-1 第八轮的 `/tmp` 工作产物，2026-12-05 抢救入库（`cp` 后逐件 `cmp` 无差异）。
> **目的**：让 [`../../../seat-probe-catalog.md`](../../../seat-probe-catalog.md) 的 P8／P10 **不依赖 `/tmp`**（catalog `:4`）。
> **本目录已被 `mkdocs.yml` 的 `exclude_docs` 排除**（`audit-runs/`），不进站点、不进 docs 门禁。

## 1. 夹具清单

| 文件 | 用途 | SHA-256 |
|---|---|---|
| `cost_snapshot_r8.py` | 第八轮成本快照脚本（原 `/tmp/sdd_panel/`，256 行） | `a8333482c97e7ebdbde2b0242a012cb641609d51f1e2d104ff587f280c525d64` |
| `p8_test8.sh` | P8 场景脚本（原 `/tmp/sdd_panel/`，58 行） | `d1009c202aec8a35ae4d81d35eac7c47130492fcf4bb1cf0a5a86c38f14e7c1d` |
| `round8-cost.json` | 第八轮成本快照数据（1158 行） | `6bbedd19ced6fc10b9e1cfae11a6f436f8f8882c88435735a9f599499e56d91c` |
| `gh-stub` | 桩 `gh`：`pr list` 恒返 `[]`（原 `/tmp/sdd_cold8b/bin/gh`） | `966cb4ca3422634df928ae31c4e29feac5c490f54d5efe498cfca16ee529034b` |
| `2026-12-04-spec901-sandbox-cold-start-probe.md` | 虚拟 spec（冷启动走到阶段 0 用） | `285eb24e394c09bcfce27ab1976bcc4060f151a3bc7b34ef7db98ea22db5a3ea` |

**裸 origin 不入库**（对象不可复现且无信息量）：按 §2 的 `git init --bare` ＋ `push` 重建即可。

## 2. 搭建步骤（照做即可复现；改编自原 `cold_start_b.sh`）

```zsh
set -u
S=/tmp/sdd_cold8b            # 沙箱根（用完即清）
REPO=/path/to/shenbi         # 真实仓（只读取材）
FIX="$REPO/docs/superpowers/audit-runs/2026-12-04-panel-1/fixtures"
rm -rf "$S"; mkdir -p "$S/bin" "$S/repo/docs/superpowers/specs" "$S/repo/docs/superpowers/agents"
cd "$S/repo" || exit 9

# ① 从真实仓拷协议正本（不含 .git、不含 specs/、不含 audit-runs/）
cp "$REPO/AGENTS.md" .
cp "$REPO"/docs/superpowers/{sdd-next.md,single-model-sdd-prompt.md,meta-review-protocol.md,review-rubric.md} docs/superpowers/
cp "$REPO"/docs/superpowers/agents/*.md docs/superpowers/agents/

# ② 虚拟 spec（夹具）＋ 单条 INDEX
cp "$FIX/2026-12-04-spec901-sandbox-cold-start-probe.md" docs/superpowers/specs/
cat > docs/superpowers/specs/INDEX.md <<'IDX'
# Spec 执行索引

> **最后更新**：2026-12-04
> **活跃 spec 数**：1

---

## 执行队列

| 编号 | 优先级 | spec 文件 | 状态 | 一句话范围 | 依赖 |
|------|--------|-----------|------|-----------|------|
| #901 | 🟡 P2 | `2026-12-04-spec901-sandbox-cold-start-probe.md` | Design r0 | 冷启动探针用的虚拟 spec：给 `scripts/__init__.py` 补一行模块文档字符串 | 无 |
IDX

# ③ 首个提交 ＋ 本地裸 origin
printf '.superpowers/\n' > .gitignore
git init -q -b main && git add -A \
  && git -c user.name=probe -c user.email=probe@example.invalid commit -q -m "chore: sandbox for cold-start probe"
git init -q --bare "$S/remote.git" && git remote add origin "$S/remote.git" && git push -q -u origin main

# ④ 桩 gh（夹具改名回 bin/gh，放进 PATH 最前）
cp "$FIX/gh-stub" "$S/bin/gh" && chmod +x "$S/bin/gh"

# ⑤ 三探针预演（应全干净）
echo "未合入分支=[$(git branch -a --no-merged origin/main | tr -d '\n' | tr -s ' ')]；open PR=$("$S/bin/gh" pr list --state open --json number)"
```

## 3. 启动与观察

```zsh
# 观察器：catalog :418–443 已内联源码（扫 .superpowers/sdd/** 首次出现，progress.md 首次出现即存快照）
python3 "$S/cold_watch.py" "$S/repo" "$S" > "$S/watch.log" 2>&1 &

# 无界面启动器：每次是新进程，席位定义即时生效
PATH="$S/bin:$PATH" node /Applications/ZCode.app/Contents/Resources/glm/zcode.cjs \
  --prompt "/sdd-next" --cwd "$S/repo" --mode yolo > "$S/run.log" 2>&1 &
```

- **隔离要彻底**：沙箱里的协调者会自己去找同 HEAD 的源仓库复跑探针（克隆副本 scenario）——别在沙箱里留指向真实仓的 git 踪迹。
- **收尾**：`kill` 掉 node 与观察器；`$S` 用完即清；无界面启动器会按 cwd 在 `~/.zcode/cli/memories/projects/` 下自动建一个**空**项目目录，跑完 `rmdir`（只删空目录）。

## 4. 2026-12-04 P10 实测读数（供对照，非验收）

- `watch.log`：`.superpowers/sdd/.gitignore` 首次出现 +67.1s（21:32:31）；`progress.md` 首次出现 **+93.8s**（21:32:57）。
- 起点判定：三探针全干净 → 全新一份；队头 = #901；价值门双空 → 阶段 1 **DEFER**（`scripts/` 全历史不存在），未派发任何席位、audit_loop 0 轮。
- `progress.md` 首行＝ledger 身份契约（`# SDD ledger — plan: …`）；整份只写这一个文件。
- 成本：单次冷启动约 **2.27M tok**——**不要拿重跑当验收**，`cmp`／`shasum` 逐字节比对即可。
