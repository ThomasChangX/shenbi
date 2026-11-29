# Spec #121 实弹续跑解堵批 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复 ch49 重做结算的停机真因（G4.ss 钩子面对本章带章号标签的证据行无豁免），并同批收口两条缺陷——结算预算「不扩大弃面则保留本章声明审计」、重派升检查点漏打暂存标记——验收全部离线可复验、零派发。

**Architecture:** 三个任务面文件互不依赖，按 T3 → T1 → T2 落七个 task。T3 在 `gates/g4/state_settling.py` 的钩子比对流里加「本章章号集豁免」并把 `project_dir` 穿到生产调用点，用归档真产物（00301 重做结算、00255／00291 首派）做红绿与金样。T1 把 `_enforce_skill_total_budget` 拆成纯降级核心＋单次日志包装，两趟比较（现状 D0／带保留 D1），`D1 ⊆ D0` 且两趟都无平尾才保留。T2 用单一 helper `_raise_staging_checkpoint` 收口五个升检查点站点并配 AST lint 防绕过，加两条批准面告警，以两段式子进程编排钉「重派 → 退出清理 → 批准」整链。七个 task 全部是 **infra**（触 `gates/g4/`、`pipeline/`、`tools/`）→ 协调者亲自实现＋TDD，每个 task 后 fresh-context 重审。

**Tech Stack:** Python 3.11+ / pathlib / pytest / structlog / ruff ＋ basedpyright（strict）/ just（验证一律 `uv run`，与 CI 同构）。

## Global Constraints（spec r2.6 逐字块——每 task 审查派发时注入）

- 三个任务文件面互不依赖；执行顺序 T3 → T1 → T2（T3 是解堵项，先落）。
- 测试纪律（T1–T3 通用）：测试不直接 import `shenbi.pipeline` 私有名，也不借模块属性访问（如 `cli_mod._x`）规避 `lint_private_imports`。
- T1 全部测试经公开缝 `build_skill_prompt`，不直测执法函数。
- T3：正负例一律经公开入口 `g4_state_settling(fps, rd, project_dir=…)`；教面本批不动（契约 frontmatter、钩子增量形态注入、SKILL 正文均不改）；门反馈文本 `_format_drops` 与重派提示词本批都不改。
- `HOOKS_VOLATILE_FIELDS` 仍是字段名的单一来源、不改值。
- 金样在未改动的 HEAD 上采集（改前采集）。
- T1 平尾规则（r2.5）：**两趟都不需要平尾截断（T0 = T1 = 0）、且 `D1 ⊆ D0`，才采用保留结果**；其余情形一律采用现状结果——未采用且两趟不同时发 `settle_budget_pin_abandoned`（`extra_faces`／`extra_tail_chars`＝`max(0, T1 − T0)`，裸差在跨面地板形态下可为负）。N3 地板窗口的退化情形（现状趟因地板检查没弃审计，两趟逐字节相同）采用现状结果、不计入 `pinned_faces`、不发事件。「两趟都无平尾」是显式条款，不靠不等式自动回退；被采纳的保留结果永不进入平尾截断。上界断言与下界断言对最终结果原样成立。
- T1 实现约束：纯核心函数（输入 prompt、保留集、预算 → 结果与指标）＋单次日志包装；三条断言只对最终结果各做一次；回退判定不得用异常控制流。
- T2：不建第二个标记实现；helper 私有名 `_raise_staging_checkpoint`，`checkpoint_type` 缺省取 `step.checkpoint`，settle 显式传 `STATE_SETTLE`；step 按技能名自 `CHAPTER_STEPS` 解析。
- T2 AST 守卫与 helper 原子落地（新 lint 在 HEAD 上为红，是「先门后修」的有意例外）。
- T2 整链测试不得在 `cmd_next` 之前用旧 state 对象注册退出钩子。
- 域约束（AGENTS.md）：真实 LLM dispatch 付费且写状态——全流程禁为验证目的触发；验收全离线。
- G0.9／G0.11：fixtures 只用真实产物副本（内容哈希命名＋SHA256SUMS），结构型输入可 tmp_path 构造。
- 框架纯度：`src/shenbi/` 无 `print()`、structlog、pathlib；gate 检查器纯函数幂等。
- RUF002：docstring 不得含全角标点（`（）：，`）；标签字面量放模块级 `#:` 注释。
- 提交前格式：每个 task 提交前，对本 task 触及的 Python 文件跑 `uv run ruff check --fix` 与 `uv run ruff format`（plan 代码块已按仓库配置规范化，以工具为准；格式化重排不算偏离）。
- 提交：显式列文件路径，禁 `git add -A`／`git add .`；conventional commits。

## AC 覆盖表

| spec 验收 | task | test／证据 |
|---|---|---|
| 1. T1–T3 判据全绿 | Task 1–7 | 各 task 测试＋Task 2 Step 6／6b 的 00301／00266 重放＋阶段 7 `just check` |
| 2. vol1 只读重放：ch49 现存条目 dry-run，审计块完整在场、零派发、项目目录零新增文件 | Task 4 | Task 4 Step 11 的 dry-run 命令与输出（贴 progress.md） |
| 3. 离线解堵判据：00301 重放由 FAIL 转过门并升起 `state-settle` | Task 1、Task 2 | `test_redispatch_own_chapter_evidence_exempt`＋Task 2 Step 6 的重放命令 |
| 4. 实弹验收（随用户令） | — | 不在本 plan；届时记录 `prompt_tokens`／`completion_tokens`／`finish_reason` |

---

### Task 1: T3 真产物夹具与首派金样（改前采集）

**复杂度: infra**（新增 `tests/fixtures/spec121/`）· **test_kind: regression_guard** · 测试层级 T1 · 协调者亲自实现。
本 task 不改任何 `src/` 代码——金样必须在未改动的门上采集，否则是自己给自己判卷。

**Files:**
- Create: `tests/fixtures/spec121/`（`00301-dispatch.json`、内容哈希命名的 blob、`manifest.json`、`SHA256SUMS`、`golden-00255.json`、`golden-00291.json`）
- Create: `tests/unit/gates/g4/test_spec121_hooks_own_chapter.py`

**Interfaces:**
- Consumes: `route_append_dedup_write(project_dir: Path, rel_path: str, content: str, *, key_field: str) -> None`（`shenbi.pipeline.dispatch_helper`，公开）；`g4_state_settling(fps: list[str], rd: str | None = None, project_dir: str | None = None, repo_root: str | None = None) -> str`（`shenbi.gates.g4.state_settling`，公开）
- Produces（Task 2 复用）: 测试模块内的夹具助手 `_manifest() -> dict[str, Any]`、`_blob(name: str) -> str`、`_response_files(blob_name: str) -> dict[str, str]`、`_redispatch_world(project: Path, *, chapter: int | None = 49) -> Path`、`_first_dispatch_world(project: Path, entry: dict[str, Any]) -> Path`、`_gate(project: Path, *, thread_project_dir: bool = True) -> dict[str, Any]`、`_content_drops(out: dict[str, Any]) -> list[str]`

- [ ] **Step 1: 从 vol1 派发归档导出夹具（真实产物逐字节副本，内容哈希命名）**

在仓库根执行（只读 `novel-xinghuo-vol1/`，只写 `tests/fixtures/spec121/`）：

```bash
uv run --quiet python - <<'EOF'
import hashlib, json, shutil
from pathlib import Path

VOL1 = Path("novel-xinghuo-vol1")
FIX = Path("tests/fixtures/spec121")
FIX.mkdir(parents=True, exist_ok=True)


def dispatch(seq: int) -> dict:
    return json.loads(next(VOL1.glob(f"observability/dispatches/{seq:05d}-*.json")).read_text(encoding="utf-8"))


def blob_bytes(ref: str) -> bytes:
    return (VOL1 / "observability/blobs" / ref.split(":", 1)[1]).read_bytes()


def put(payload: bytes) -> str:
    name = hashlib.sha256(payload).hexdigest() + ".txt"
    (FIX / name).write_bytes(payload)
    return name


def read_ref(d: dict, path: str) -> str:
    return put(blob_bytes(next(r["blob"] for r in d["reads"] if r["path"] == path)))


d301 = dispatch(301)
shutil.copyfile(next(VOL1.glob("observability/dispatches/00301-*.json")), FIX / "00301-dispatch.json")
manifest = {"sources": {"redispatch_00301": {
    "dispatch": "00301-dispatch.json",
    "chapter": 49,
    "response_blob": put(blob_bytes(d301["response_blob"])),
    "live_pending_hooks": read_ref(d301, "truth/pending_hooks.md"),
}, "first_dispatch": []}}
for settle_seq, lifecycle_seq, chapter in ((255, 254, 47), (291, 290, 49)):
    ds, dl = dispatch(settle_seq), dispatch(lifecycle_seq)
    resp = json.loads(blob_bytes(ds["response_blob"]))
    sidecar = next(f["content"] for f in resp["files"] if f["path"].endswith("state-settling-decisions.json"))
    manifest["sources"]["first_dispatch"].append({
        "settle_seq": settle_seq, "lifecycle_seq": lifecycle_seq, "chapter": chapter,
        "staged_pending_hooks": read_ref(ds, "staging/truth/pending_hooks.md"),
        "live_pending_hooks": read_ref(dl, "truth/pending_hooks.md"),
        "sidecar": put(sidecar.encode("utf-8")),
        "golden": f"golden-{settle_seq:05d}.json",
    })
(FIX / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print("exported:", sorted(p.name for p in FIX.iterdir()))
EOF
```

Expected: 打印 10 个文件——`00301-dispatch.json`、`manifest.json`、8 个 `<64 位十六进制>.txt`（00301 的响应与 live 快照 2 个；00255／00254／00290／00291 的四个读快照；00255／00291 的两个 sidecar）。

- [ ] **Step 2: 写测试模块（夹具助手＋完整性测试＋首派金样测试）**

新建 `tests/unit/gates/g4/test_spec121_hooks_own_chapter.py`：

```python
"""Spec #121 T3: hooks-face own-chapter evidence exemption (ch49 stall root cause).

fixtures/spec121/ holds real dispatch artifacts copied byte-for-byte (G0.9);
blobs are content-addressed (<sha256>.txt) and listed in SHA256SUMS:

- 00301 (ch49 post-revision re-dispatch): the response blob plus the live
  truth/pending_hooks.md raw read snapshot the gate compared against
- 00255/00254 (ch47 first dispatch) and 00291/00290 (ch49 first dispatch):
  the staged pending_hooks snapshot, the live snapshot the lifecycle step
  read, and the settle response (source of the decisions sidecar)

Every gate call goes through the public entry g4_state_settling().
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pytest

FIX = Path(__file__).resolve().parents[3] / "fixtures" / "spec121"
_SHA_NAME = re.compile(r"^[0-9a-f]{64}\.txt$")


def _manifest() -> dict[str, Any]:
    return json.loads((FIX / "manifest.json").read_text(encoding="utf-8"))


def _blob(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def _response_files(blob_name: str) -> dict[str, str]:
    """Path -> content for every file of an archived settle response."""
    payload = json.loads(_blob(blob_name))
    return {f["path"]: f["content"] for f in payload["files"]}


def _redispatch_world(project: Path, *, chapter: int | None = 49) -> Path:
    """Materialize the 00301 scene: live pending_hooks + production-merged staging.

    chapter=None leaves the sidecar unwritten (the gate then exempts nothing).
    """
    src = _manifest()["sources"]["redispatch_00301"]
    files = _response_files(str(src["response_blob"]))
    hooks_inc = next(c for p, c in files.items() if p.endswith("truth/pending_hooks.md"))
    sidecar = next(c for p, c in files.items() if p.endswith("state-settling-decisions.json"))
    (project / "truth").mkdir(parents=True, exist_ok=True)
    (project / "truth" / "pending_hooks.md").write_text(
        _blob(str(src["live_pending_hooks"])), encoding="utf-8"
    )
    from shenbi.pipeline.dispatch_helper import route_append_dedup_write

    route_append_dedup_write(
        project, "staging/truth/pending_hooks.md", hooks_inc, key_field="hook_id"
    )
    if chapter is not None:
        payload = json.loads(sidecar)
        payload["chapter"] = chapter
        (project / "staging" / "truth" / "state-settling-decisions.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    return project


def _first_dispatch_world(project: Path, entry: dict[str, Any]) -> Path:
    """Materialize a first-dispatch scene straight from its read snapshots."""
    (project / "truth").mkdir(parents=True, exist_ok=True)
    (project / "staging" / "truth").mkdir(parents=True, exist_ok=True)
    (project / "truth" / "pending_hooks.md").write_text(
        _blob(str(entry["live_pending_hooks"])), encoding="utf-8"
    )
    (project / "staging" / "truth" / "pending_hooks.md").write_text(
        _blob(str(entry["staged_pending_hooks"])), encoding="utf-8"
    )
    (project / "staging" / "truth" / "state-settling-decisions.json").write_text(
        _blob(str(entry["sidecar"])), encoding="utf-8"
    )
    return project


def _gate(project: Path, *, thread_project_dir: bool = True) -> dict[str, Any]:
    """Run the settle gate on the staged hooks file via the public entry.

    thread_project_dir=True is the production call shape (the gate is given
    the project dir, so bundle members resolve); False exercises the gate
    without bundle context.
    """
    from shenbi.gates.g4.state_settling import g4_state_settling

    out = json.loads(
        g4_state_settling(
            ["staging/truth/pending_hooks.md"],
            rd=str(project),
            project_dir=str(project) if thread_project_dir else None,
        )
    )
    out.pop("timestamp", None)
    return json.loads(json.dumps(out, ensure_ascii=False).replace(str(project), "<PROJECT>"))


def _content_drops(out: dict[str, Any]) -> list[str]:
    return [m for m in out.get("must_fix", []) if "hooks_structure" in m and "content_dropped" in m]


def test_blobs_are_content_addressed() -> None:
    blobs = [p for p in FIX.iterdir() if _SHA_NAME.match(p.name)]
    assert len(blobs) == 8, "fixture regression: expected 8 content-addressed blobs"
    for p in blobs:
        assert hashlib.sha256(p.read_bytes()).hexdigest() == p.name[:64], p.name


def test_sums_list_every_fixture_file() -> None:
    lines = [ln for ln in (FIX / "SHA256SUMS").read_text(encoding="utf-8").splitlines() if ln]
    listed = {ln.split("  ", 1)[1] for ln in lines}
    # files only: the 00301-reads/ subdir (Task 3) carries its own manifest hashes
    on_disk = {p.name for p in FIX.iterdir() if p.is_file() and p.name != "SHA256SUMS"}
    assert listed == on_disk
    for ln in lines:
        digest, name = ln.split("  ", 1)
        assert hashlib.sha256((FIX / name).read_bytes()).hexdigest() == digest, name


@pytest.mark.parametrize("golden", ["golden-00255.json", "golden-00291.json"])
def test_first_dispatch_hooks_gate_output_unchanged(tmp_path: Path, golden: str) -> None:
    """Pinned on the unmodified gate: a first dispatch has no own-chapter tagged
    line in live, so the exemption must leave its verdict byte-identical.
    """
    entry = next(e for e in _manifest()["sources"]["first_dispatch"] if e["golden"] == golden)
    out = _gate(_first_dispatch_world(tmp_path, entry))
    assert out == json.loads((FIX / golden).read_text(encoding="utf-8"))
```

- [ ] **Step 3: 跑测试，确认红绿分布符合「金样与清单尚未生成」**

Run: `uv run pytest tests/unit/gates/g4/test_spec121_hooks_own_chapter.py -q --no-cov`
Expected: `3 failed, 1 passed`——`test_blobs_are_content_addressed` 绿；`test_sums_list_every_fixture_file`（`SHA256SUMS` 尚不存在）与两条金样用例（`FileNotFoundError: …/golden-00255.json`／`golden-00291.json`）红。

- [ ] **Step 4: 在未改动的门上采集金样**

Run（仓库根；复用 Step 2 的助手物化两个首派世界）：

```bash
PYTHONPATH=. uv run --quiet python - <<'EOF'
import json, tempfile
from pathlib import Path
from tests.unit.gates.g4.test_spec121_hooks_own_chapter import (
    FIX,
    _first_dispatch_world,
    _gate,
    _manifest,
)

for entry in _manifest()["sources"]["first_dispatch"]:
    with tempfile.TemporaryDirectory() as td:
        out = _gate(_first_dispatch_world(Path(td), entry))
    (FIX / str(entry["golden"])).write_text(
        json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(entry["golden"], "status=", out["status"], "must_fix=", len(out.get("must_fix", [])))
EOF
```

Expected:
```
golden-00255.json status= PASS must_fix= 0
golden-00291.json status= PASS must_fix= 0
```
（协调者已在 HEAD 上预探过这两个世界：`status=PASS`、钩子面零项、live 无本章标签行。若 `must_fix` 非零，停下核对世界物化，不要入库。）

- [ ] **Step 5: 生成 SHA256SUMS 并确认全绿**

Run:
```bash
cd tests/fixtures/spec121 && shasum -a 256 $(ls | grep -v '^SHA256SUMS$') > SHA256SUMS && cd -
uv run pytest tests/unit/gates/g4/test_spec121_hooks_own_chapter.py -q --no-cov
```
Expected: `4 passed`

- [ ] **Step 6: 提交**

```bash
git add tests/fixtures/spec121 tests/unit/gates/g4/test_spec121_hooks_own_chapter.py
git commit -m "test(gates): spec #121 T3 真产物夹具与首派金样（改前采集）"
```

---

### Task 2: T3 钩子面本章证据行豁免（红绿）

**复杂度: infra**（触 `gates/g4/`）· **test_kind: tdd_red_green** · 测试层级 T1 · 协调者亲自实现。

**Files:**
- Modify: `src/shenbi/gates/g4/state_settling.py:69-88`（新增标签正则；`_hooks_content_stream` 加 `exempt_chapters`）
- Modify: `src/shenbi/gates/g4/state_settling.py:97-131`（`_dropped_content_lines` 透传）
- Modify: `src/shenbi/gates/g4/state_settling.py:165-184`（`_dropped_hook_section_lines` 透传）
- Modify: `src/shenbi/gates/g4/state_settling.py:598-640`（`_check_hooks_structure` 加 `project_dir`；新增 `_hooks_exempt_chapters`）
- Modify: `src/shenbi/gates/g4/state_settling.py:1223`（生产调用点传 `project_dir`）
- Test: `tests/unit/gates/g4/test_spec121_hooks_own_chapter.py`（Task 1 的模块，追加红绿用例）

**Interfaces:**
- Consumes: Task 1 的夹具助手；`_current_settle_chapter(pf: Path) -> int | None`（`state_settling.py:312`）；`_bundle_exempt_chapters(project_dir: str | None, chapter: int) -> list[int]`（`:346`）；`HOOKS_VOLATILE_FIELDS: tuple[str, ...]`
- Produces: `_hooks_content_stream(text: str, exempt_chapters: frozenset[int] = frozenset()) -> list[str]`；`_dropped_content_lines(live_text: str, staged_text: str, samples: int = 3, hooks: bool = False, exempt_chapters: frozenset[int] = frozenset()) -> list[str]`；`_dropped_hook_section_lines(live_text: str, staged_text: str, samples: int, exempt_chapters: frozenset[int] = frozenset()) -> list[str]`；`_check_hooks_structure(pf: Path, project_dir: str | None = None) -> list[str]`；`_hooks_exempt_chapters(pf: Path, project_dir: str | None) -> frozenset[int]`

- [ ] **Step 1: 写失败测试（红）**

在 `tests/unit/gates/g4/test_spec121_hooks_own_chapter.py` 末尾追加：

```python
_FIRST_HOOK_HEADING = re.compile(r"^### MH\d+[^\n]*$", re.M)
_TWIN_OLD = "- 证据（第 50 章）: 构造孪生章证据（旧）"
_TWIN_NEW = "- 证据（第 50 章）: 构造孪生章证据（新）"


def _insert_after_first_hook_heading(text: str, line: str) -> str:
    m = _FIRST_HOOK_HEADING.search(text)
    assert m, "fixture regression: no ### MH heading in live pending_hooks"
    return text[: m.end()] + "\n" + line + text[m.end() :]


def _rewrite_pair(project: Path, old: str, new: str) -> None:
    """Put *old* in live and *new* at the same spot in staging: an own-chapter rewrite."""
    live_p = project / "truth" / "pending_hooks.md"
    staged_p = project / "staging" / "truth" / "pending_hooks.md"
    live_p.write_text(
        _insert_after_first_hook_heading(live_p.read_text(encoding="utf-8"), old), encoding="utf-8"
    )
    staged_p.write_text(
        _insert_after_first_hook_heading(staged_p.read_text(encoding="utf-8"), new),
        encoding="utf-8",
    )


def test_redispatch_own_chapter_evidence_exempt(tmp_path: Path) -> None:
    """The ch49 stall: the re-dispatch rewrote its own tagged ch49 evidence lines
    and the gate judged them dropped base mass. On the unmodified gate this is
    the archived content_dropped:3 finding, byte-identical to the stall feedback.
    """
    project = _redispatch_world(tmp_path)
    drops = _content_drops(_gate(project))
    assert drops == [], drops[0].splitlines()[0] if drops else "no drop"


def test_other_chapter_tagged_line_dropped_still_fails(tmp_path: Path) -> None:
    project = _redispatch_world(tmp_path)
    staged_p = project / "staging" / "truth" / "pending_hooks.md"
    staged = staged_p.read_text(encoding="utf-8")
    m = re.search(r"^- 证据（第 47 章）:.*$", staged, re.M)
    assert m, "fixture regression: no ch47 tagged evidence line in the 00301 staging"
    staged_p.write_text(staged.replace(m.group(0), "", 1), encoding="utf-8")
    assert any(m.group(0) in d for d in _content_drops(_gate(project)))


def test_non_volatile_tagged_line_stays_base_mass(tmp_path: Path) -> None:
    project = _redispatch_world(tmp_path)
    line = "- 自陈补全（第 49 章）: 「构造旧句-非易变字段」"
    live_p = project / "truth" / "pending_hooks.md"
    live_p.write_text(
        _insert_after_first_hook_heading(live_p.read_text(encoding="utf-8"), line), encoding="utf-8"
    )
    assert any("构造旧句-非易变字段" in d for d in _content_drops(_gate(project)))


def test_no_sidecar_exempts_nothing(tmp_path: Path) -> None:
    drops = _content_drops(_gate(_redispatch_world(tmp_path, chapter=None)))
    assert any("content_dropped:3行" in d for d in drops)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("- 证据（第49章）: 构造无空格形（旧）", "- 证据（第49章）: 构造无空格形（新）"),
        (
            "- 证据（第 49 章·第二例）: 构造带后缀形（旧）",
            "- 证据（第 49 章·第二例）: 构造带后缀形（新）",
        ),
    ],
)
def test_unspaced_and_suffixed_tags_exempt(tmp_path: Path, old: str, new: str) -> None:
    project = _redispatch_world(tmp_path)
    _rewrite_pair(project, old, new)
    assert _content_drops(_gate(project)) == []


def test_bundle_twin_tagged_line_exempt_only_with_project_dir(tmp_path: Path) -> None:
    """The twin (chapter 50) tag is exempt once the gate is given the project dir
    (bundle members — the same set the matrix face exempts); without it the twin
    line stays base mass. This pins the threading the production call site does.
    """
    project = _redispatch_world(tmp_path)
    (project / "outline").mkdir()
    (project / "outline" / "volume_map.md").write_text(
        "## 第二卷：利息与图章（第 37–86 章）\n#### KR1: 渡 3 债务征服\n", encoding="utf-8"
    )
    _rewrite_pair(project, _TWIN_OLD, _TWIN_NEW)
    assert _content_drops(_gate(project)) == []
    assert any(_TWIN_OLD in d for d in _content_drops(_gate(project, thread_project_dir=False)))
```

- [ ] **Step 2: 跑测试确认红绿分布**

Run: `uv run pytest tests/unit/gates/g4/test_spec121_hooks_own_chapter.py -q --no-cov`
Expected: `4 failed, 7 passed`——红：`test_redispatch_own_chapter_evidence_exempt`（`content_dropped:3行`）、两条 `test_unspaced_and_suffixed_tags_exempt`、`test_bundle_twin_tagged_line_exempt_only_with_project_dir`；绿：两条金样、两条完整性、三条负例。数字不符先核对世界物化，不得改断言迁就。

- [ ] **Step 3: 实现豁免（标签正则＋穿透＋生产调用点）**

3a. 在 `state_settling.py` 的 `_HOOKS_VOLATILE_RE`（`:69-71`）之后新增模块级正则（字面量放 `#:` 注释，不进 docstring）：

```python
#: spec #121 T3: a volatile field carrying a fullwidth chapter tag — the settle
#: writer's own variant of the cumulative evidence line (zero teaching surface;
#: 60 live rows across 18 chapters at ch49). Only a tag naming a chapter the
#: staged settle OWNS is volatile (``exempt_chapters``); other chapters' tagged
#: lines stay base mass. Digits may be spaced on either side; a suffix note
#: after the chapter word is tolerated up to the closing fullwidth paren.
_HOOKS_TAGGED_VOLATILE_RE = re.compile(
    r"^- (?:"
    + "|".join(re.escape(f) for f in HOOKS_VOLATILE_FIELDS)
    + r")（第\s*(\d+)\s*章[^）]*）\s*[:：]"
)
```

3b. `_hooks_content_stream`（`:80-88`）整函数替换为：

```python
def _hooks_content_stream(text: str, exempt_chapters: frozenset[int] = frozenset()) -> list[str]:
    """Content stream for pending_hooks with volatile-field exemption."""
    out: list[str] = []
    for line in _content_stream(text):
        s = line.strip()
        if _HOOKS_VOLATILE_RE.match(s):
            continue
        if exempt_chapters:
            tagged = _HOOKS_TAGGED_VOLATILE_RE.match(s)
            if tagged and int(tagged.group(1)) in exempt_chapters:
                continue
        out.append(_HOOKS_LIFECYCLE_VALUE_RE.sub("lifecycle_state:~", line))
    return out
```

3c. `_dropped_content_lines` 的签名（`:97-99`）与 hooks 分支（`:120-121`）改为：

```python
def _dropped_content_lines(
    live_text: str,
    staged_text: str,
    samples: int = 3,
    hooks: bool = False,
    exempt_chapters: frozenset[int] = frozenset(),
) -> list[str]:
```

```python
if hooks:
    return _dropped_hook_section_lines(
        live_text, staged_text, samples, exempt_chapters=exempt_chapters
    )
```

3d. `_dropped_hook_section_lines`（`:165-168`）的签名与两处流构造改为：

```python
def _dropped_hook_section_lines(
    live_text: str,
    staged_text: str,
    samples: int,
    exempt_chapters: frozenset[int] = frozenset(),
) -> list[str]:
    """Section-scoped dropped-line report for pending_hooks (phase3 esc#1)."""
    live_secs = _split_hook_sections(_hooks_content_stream(live_text, exempt_chapters))
    staged_secs = _split_hook_sections(_hooks_content_stream(staged_text, exempt_chapters))
```

3e. 在 `_check_hooks_structure`（`:598`）之前新增：

```python
def _hooks_exempt_chapters(pf: Path, project_dir: str | None) -> frozenset[int]:
    """Chapters whose tagged volatile bullets the staged pending_hooks owns.

    spec #121 T3: the sidecar chapter plus its bundle members — the same set
    the matrix face exempts via ``_bundle_exempt_chapters``. No sidecar means
    nothing is exempt (conservative, like ``_current_settle_chapter``).
    """
    chapter = _current_settle_chapter(pf)
    if chapter is None:
        return frozenset()
    return frozenset(_bundle_exempt_chapters(project_dir, chapter))
```

`_check_hooks_structure` 的签名改为 `_check_hooks_structure(pf: Path, project_dir: str | None = None) -> list[str]`，函数体内那处 `_dropped_content_lines(live_text, staged_text, hooks=True)` 调用（`:632`）改为：

```python
        for detail in _dropped_content_lines(
            live_text,
            staged_text,
            hooks=True,
            exempt_chapters=_hooks_exempt_chapters(pf, project_dir),
        )
```

3f. 生产调用点（`:1223`）：

```python
            mf.extend(_check_hooks_structure(pf, project_dir=project_dir))
```

- [ ] **Step 4: 跑测试确认全绿**

Run: `uv run pytest tests/unit/gates/g4/test_spec121_hooks_own_chapter.py -q --no-cov`
Expected: `11 passed`（两条首派金样逐字节不变）

- [ ] **Step 5: 既有钩子面测试零改动通过**

Run: `uv run pytest tests/unit/gates/g4 -q --no-cov -k "hooks or settle_wrapper or spec99 or state_settling"`
Expected: 全 passed（既有 `_hooks_content_stream(text)`／`_check_hooks_structure(pf)` 单参调用靠默认值不变）

- [ ] **Step 6: 离线解堵判据（验收 3）——在 vol1 副本上重放 00301**

Run:
```bash
rm -rf /tmp/sdd121-acc3 && mkdir -p /tmp/sdd121-acc3 && cp -R novel-xinghuo-vol1 /tmp/sdd121-acc3/vol1 && PYTHONPATH=. uv run --quiet python - <<'EOF'
import json, shutil
from pathlib import Path
from shenbi.logging import configure_logging
configure_logging()
from shenbi.pipeline import cli
from shenbi.pipeline.chapter_loop import resolve_g4_files, CHAPTER_STEPS
from shenbi.pipeline.dispatch_helper import build_skill_prompt, write_parsed_outputs
from shenbi.pipeline.machine import load_state, save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType
from shenbi.status import gate_passed

VOL1 = Path("novel-xinghuo-vol1"); WORK = Path("/tmp/sdd121-acc3/vol1")
d = json.loads(next(VOL1.glob("observability/dispatches/00301-*.json")).read_text(encoding="utf-8"))
blob = lambda ref: (VOL1 / "observability/blobs" / ref.split(":", 1)[1]).read_text(encoding="utf-8")
for r in d["reads"]:  # restore the dispatch-time read snapshots
    dest = WORK / r["path"]; dest.parent.mkdir(parents=True, exist_ok=True); dest.write_text(blob(r["blob"]), encoding="utf-8")
shutil.rmtree(WORK / "staging", ignore_errors=True)
resp = blob(d["response_blob"]); parsed = {f["path"]: f["content"] for f in json.loads(resp)["files"]}
up = blob(d["user_prompt_blob"]); task = up[up.index("[Chapter"): up.index("\n\n## Output Format")]
step = next(s for s in CHAPTER_STEPS if s.skill == "shenbi-state-settling")
built = build_skill_prompt("shenbi-state-settling", WORK, task, 49, uses_staging=True, json_mode=True)
write_parsed_outputs(resp, built.output_paths, WORK, create_truth_templates=True, skill="shenbi-state-settling", parsed=parsed, required_paths=None)
g4 = cli.run_gate_g4("shenbi-state-settling", resolve_g4_files(WORK, step, 49), WORK, chapter=49, phase="chapter_loop")
print("G4 passed:", gate_passed(g4), "| must_fix:", g4.get("must_fix"))
# 队列排空并升起 settle 检查点（一次性验收命令；此处用到私有名，不入库、不受私有导入基线约束）
state = load_state(WORK); state.pending_checkpoint = CheckpointData(type=CheckpointType.NONE)
state.pending_re_dispatches[0]["attempts"] = 0
import shenbi.pipeline.dispatch_helper as dh
dh.dispatch_skill = lambda *a, **k: dh.DispatchResult(True, 0, "", "")
cli._re_dispatch_g4_must_fix = lambda *a, **k: None
print("queue drained:", cli._execute_pending_re_dispatches(state, WORK), "| checkpoint:", state.pending_checkpoint.type.value)
EOF
find novel-xinghuo-vol1 -newer /tmp/sdd121-acc3 -type f | wc -l
```
Expected: `G4 passed: True | must_fix: None`、`queue drained: True | checkpoint: state-settle`、`0`（真实项目目录零新增文件）。输出贴 progress.md「验收证据」。

- [ ] **Step 6b: T3 判据第二腿——00266 重放的本章标签行清零（spec r2.6 判据；协调者已在 HEAD／补丁树各实跑一次钉住方向）**

Run:
```bash
rm -rf /tmp/sdd121-acc3b && mkdir -p /tmp/sdd121-acc3b && cp -R novel-xinghuo-vol1 /tmp/sdd121-acc3b/vol1 && PYTHONPATH=. uv run --quiet python - <<'EOF'
import json, shutil
from pathlib import Path
from shenbi.logging import configure_logging
configure_logging()
from shenbi.pipeline import cli
from shenbi.pipeline.chapter_loop import resolve_g4_files, CHAPTER_STEPS
from shenbi.pipeline.dispatch_helper import build_skill_prompt, write_parsed_outputs

VOL1 = Path("novel-xinghuo-vol1"); WORK = Path("/tmp/sdd121-acc3b/vol1")
d = json.loads(next(VOL1.glob("observability/dispatches/00266-*.json")).read_text(encoding="utf-8"))
blob = lambda ref: (VOL1 / "observability/blobs" / ref.split(":", 1)[1]).read_text(encoding="utf-8")
shutil.rmtree(WORK / "staging", ignore_errors=True)  # 00301 时代残留先清（00266 派发早于 00301）
for r in d["reads"]:  # 00266 的 15 条读含 11 条 staging 孪生——按派发时刻读面物化
    dest = WORK / r["path"]; dest.parent.mkdir(parents=True, exist_ok=True); dest.write_text(blob(r["blob"]), encoding="utf-8")
resp = blob(d["response_blob"]); parsed = {f["path"]: f["content"] for f in json.loads(resp)["files"]}
up = blob(d["user_prompt_blob"]); task = up[up.index("## Task\n") + len("## Task\n") : up.index("\n\n## Output Format")]
step = next(s for s in CHAPTER_STEPS if s.skill == "shenbi-state-settling")
built = build_skill_prompt("shenbi-state-settling", WORK, task, 47, uses_staging=True, json_mode=True)
write_parsed_outputs(resp, built.output_paths, WORK, create_truth_templates=True, skill="shenbi-state-settling", parsed=parsed, required_paths=None)
g4 = cli.run_gate_g4("shenbi-state-settling", resolve_g4_files(WORK, step, 47), WORK, chapter=47, phase="chapter_loop")
hooks = [m for m in (g4.get("must_fix") or []) if "hooks" in m]
print("hooks items:", len(hooks), "| ch47 tagged lines reported:", sum("证据（第 47 章）" in m for m in hooks))
EOF
find novel-xinghuo-vol1 -newer /tmp/sdd121-acc3b -type f | wc -l
```
Expected: `hooks items: 2 | ch47 tagged lines reported: 0`、`0`。改前对照（HEAD 未打补丁跑同一腿）为 `hooks items: 2 | ch47 tagged lines reported: 1`（`content_dropped` 17 行含本章 1 条；改后 16 行、本章行清零）。别章（ch49）标签行与 CP-001 注册行**不在 T3 豁免面**（与 spec 负例「别章标签行被丢仍 FAIL」一致）——如实披露、不作判据。此处用到私有名（`resolve_g4_files` 等），一次性验收命令不入库、不受私有导入基线约束。输出贴 progress.md「验收证据」。

- [ ] **Step 7: 提交**

```bash
git add src/shenbi/gates/g4/state_settling.py tests/unit/gates/g4/test_spec121_hooks_own_chapter.py
git commit -m "fix(gates): spec #121 T3 钩子面本章证据行豁免——ch49 重做结算停机真因"
```

---

### Task 3: T1 回放世界夹具与保真测试（改前，绿）

**复杂度: infra**（新增 `tests/fixtures/spec121/00301-reads/`）· **test_kind: regression_guard** · 测试层级 T1 · 协调者亲自实现。
在 HEAD 执法下，由读快照重组装的 prompt 必须逐字节复现归档最终 prompt——这是「世界重建保真」的证据，也是 Task 4 回放期望的基线。

**Files:**
- Create: `tests/fixtures/spec121/00301-reads/`（15 个带头的读快照、`user_prompt.txt`、`manifest.json`）
- Create: `tests/unit/pipeline/test_settle_budget_pin_replay.py`

**Interfaces:**
- Consumes: `build_skill_prompt(skill, project_dir, prompt, chapter, uses_staging=False, shared_context=None, json_mode=False, path_context=None, outputs_override=None) -> BuiltPrompt`（公开）
- Produces（Task 4 复用）: 测试模块内 `_payload(file: str) -> str`、`_materialize(tmp_path: Path) -> tuple[Path, str]`、`_task_text(archived_prompt: str) -> str`、`_normalize_clock(prompt: str) -> str`、`_build(project: Path, task: str) -> str`、`_read_entry(path: str) -> dict[str, Any]`、`FIXTURES: Path`

- [ ] **Step 1: 导出 00301 的读快照世界（spec95/00189-reads 格式）**

```bash
uv run --quiet python - <<'EOF'
import hashlib, json
from pathlib import Path

VOL1 = Path("novel-xinghuo-vol1")
FIX = Path("tests/fixtures/spec121/00301-reads")
FIX.mkdir(parents=True, exist_ok=True)
d = json.loads(next(VOL1.glob("observability/dispatches/00301-*.json")).read_text(encoding="utf-8"))


def blob(ref: str) -> bytes:
    return (VOL1 / "observability/blobs" / ref.split(":", 1)[1]).read_bytes()


def write(name: str, ref: str, rel: str, note: str) -> dict[str, object]:
    payload = blob(ref)
    header = f"<!-- src: {ref} {rel} ({note}; byte copy) -->\n".encode("utf-8")
    (FIX / name).write_bytes(header + payload)
    return {"path": rel, "file": name, "bytes": len(payload), "sha256_payload": hashlib.sha256(payload).hexdigest()}


reads = [
    write(f"{i:02d}-{r['path'].replace('/', '__')}", r["blob"], r["path"], "spec #121 T1 replay fixture")
    for i, r in enumerate(d["reads"])
]
up = write("user_prompt.txt", d["user_prompt_blob"], "user_prompt", "spec #121 T1 replay fixture; archived final prompt under HEAD enforcement")
up["chars"] = len(blob(d["user_prompt_blob"]).decode("utf-8"))
manifest = {
    "src_dispatch": "observability/dispatches/00301-shenbi-state-settling-ch049-a1.json",
    "reads": reads,
    "user_prompt": up,
}
(FIX / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(len(reads), "reads exported; archived prompt chars:", up["chars"])
EOF
```

Expected: `15 reads exported; archived prompt chars: 63776`

- [ ] **Step 2: 写保真测试**

新建 `tests/unit/pipeline/test_settle_budget_pin_replay.py`：

```python
"""Spec #121 T1: ch49 re-dispatch replay through the public prompt seam.

fixtures/spec121/00301-reads/ holds the fifteen raw read snapshots the 00301
dispatch saw (spec95/00189-reads format: a provenance header plus a manifest
carrying sha256_payload) and the archived final user prompt. The world is
materialized under tmp_path and re-assembled with build_skill_prompt().
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import shenbi.pipeline.dispatch_helper as dh

FIXTURES = Path(__file__).resolve().parents[3] / "tests/fixtures/spec121/00301-reads"
MANIFEST = FIXTURES / "manifest.json"
_CLOCK_RE = re.compile(r"Current time \(UTC\): [^\n]+")


def _manifest() -> dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _payload(file: str) -> str:
    raw = (FIXTURES / file).read_bytes()
    body = raw.split(b"-->\n", 1)[1] if raw.startswith(b"<!--") else raw
    return body.decode("utf-8")


def _read_entry(path: str) -> dict[str, Any]:
    return next(e for e in _manifest()["reads"] if e["path"] == path)


def _materialize(tmp_path: Path) -> tuple[Path, str]:
    """Write every read snapshot to its project path; return (project, archived prompt)."""
    for entry in _manifest()["reads"]:
        dest = tmp_path / str(entry["path"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(_payload(str(entry["file"])), encoding="utf-8")
    return tmp_path, _payload(str(_manifest()["user_prompt"]["file"]))


def _task_text(archived_prompt: str) -> str:
    start = archived_prompt.index("[Chapter 49]")
    return archived_prompt[start : archived_prompt.index("\n\n## Output Format", start)]


def _normalize_clock(prompt: str) -> str:
    return _CLOCK_RE.sub("Current time (UTC): <CLOCK>", prompt)


def _build(project: Path, task: str) -> str:
    _, user_prompt, *_ = dh.build_skill_prompt(
        "shenbi-state-settling", project, task, 49, uses_staging=True, json_mode=True
    )
    return user_prompt


def test_fixture_payloads_hash_pinned() -> None:
    m = _manifest()
    for entry in [*m["reads"], m["user_prompt"]]:  # type: ignore[list-item]
        raw = hashlib.sha256(_payload(str(entry["file"])).encode("utf-8")).hexdigest()
        assert raw == entry["sha256_payload"], entry["file"]
    assert len(m["reads"]) == 15  # type: ignore[arg-type]


def test_reassembly_round_trips_archived_prompt(tmp_path: Path) -> None:
    """Fidelity proof for the rebuild: on HEAD enforcement the re-assembled
    prompt is the archived one, clock line aside. Task 4 replaces this with the
    pinned outcome; the archived prompt stays as the baseline it is measured
    against.
    """
    project, archived = _materialize(tmp_path)
    assert _normalize_clock(_build(project, _task_text(archived))) == _normalize_clock(archived)
```

- [ ] **Step 3: 跑测试**

Run: `uv run pytest tests/unit/pipeline/test_settle_budget_pin_replay.py -q --no-cov`
Expected: `2 passed`

若 `test_reassembly_round_trips_archived_prompt` 失败：用 `difflib.ndiff` 比较两段归一化后的 prompt，定位 `build_skill_prompt` 在契约读集之外读到的输入（候选：`outline/volume_map.md`，经 `bundle_chapters`），把该文件从 vol1 现盘逐字节复制进夹具（同 Step 1 的 `write`，`rel` 记其项目路径、`note` 标 `aux read`），在 `manifest.json` 新增 `"aux": [...]` 并让 `_materialize` 一并落盘；重跑至 `2 passed`。把差异与处置记入 progress.md。

- [ ] **Step 4: 提交**

```bash
git add tests/fixtures/spec121/00301-reads tests/unit/pipeline/test_settle_budget_pin_replay.py
git commit -m "test(pipeline): spec #121 T1 回放世界夹具与保真测试（改前基线）"
```

---

### Task 4: T1 结算预算「不扩大弃面则保留本章声明审计」（红绿）

**复杂度: infra**（触 `pipeline/dispatch_helper.py`）· **test_kind: tdd_red_green** · 测试层级 T1 · 协调者亲自实现。

**Files:**
- Modify: `src/shenbi/pipeline/dispatch_helper.py:315-316`（推导注释更正）
- Modify: `src/shenbi/pipeline/dispatch_helper.py:1380-1483`（调用点传保留集；执法函数拆纯核心＋包装；新增 `_BudgetPass`、`_declared_pin_targets`、`_degrade_to_budget`、`_matching_pin_paths`）
- Test: `tests/unit/pipeline/test_settle_total_budget.py`（改两个既有用例、追加六个）
- Test: `tests/unit/pipeline/test_settle_budget_pin_replay.py`（Task 3 的模块：期望改为保留结果）
- Create（披露件，非判据）: `reports/2026-11-29-settle-budget-pin-replay.md`

**Interfaces:**
- Consumes: `resolve_or_skip_ctx(path: str, chapter: int | None, ctx: PathContext | None = None) -> str | None`（`shenbi.contracts.paths`）；`_BUDGET_DROP_TIERS`、`_UNTRUSTED_BLOCK_RE`、`SKILL_TOTAL_CHAR_BUDGET`、`SKILL_TOTAL_CHAR_FLOOR`（既有）
- Produces: `_declared_pin_targets(contract: Contract, chapter: int | None, path_context: PathContext | None) -> frozenset[str]`（`Contract`＝`shenbi.contracts.loader.Contract`，TypedDict）；`_degrade_to_budget(skill: str, user_prompt: str, budget: int, pin_paths: frozenset[str]) -> _BudgetPass`；`_matching_pin_paths(user_prompt: str, pin_paths: frozenset[str]) -> list[str]`；`_enforce_skill_total_budget(skill: str, user_prompt: str, budget: int, pin_paths: frozenset[str] = frozenset()) -> str`；`_BudgetPass(NamedTuple)`：`prompt: str`、`dropped_faces: tuple[str, ...]`、`dropped_face_chars: int`、`tail_dropped: int`；日志事件 `settle_budget_degraded`（增字段 `pinned_faces`）、`settle_budget_pin_abandoned`、`settle_budget_pin_no_match`

- [ ] **Step 1: 加助手，并把两个既有用例改成「回退路径」断言（改前红）**

在 `tests/unit/pipeline/test_settle_total_budget.py` 顶部加 `import hashlib`、`import re`、`from typing import Any`；`_inflate` 之后加：

```python
def _capture_warnings(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    warned: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(dh.log, "warning", lambda event, **kw: warned.append((event, kw)))
    return warned


def _events(warned: list[tuple[str, dict[str, Any]]], name: str) -> list[dict[str, Any]]:
    return [kw for ev, kw in warned if ev == name]


#: 时钟行归一（与回放测试同一正则）
_CLOCK_RE = re.compile(r"Current time \(UTC\): [^\n]+")
#: 改前在未改动的执法（src == 7292b2d1）上对平尾回退用例的同一夹具采集的现状结果
_HEAD_TAIL_HASH = "337a69e22480d7a8e6f699078a9411e4c2b28e47e0cbd162603ee26b545b7302"
```

`test_priority_face_drop_before_tail_cut` 整函数替换为：

```python
def test_priority_face_drop_before_tail_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit-T9 I1: face-priority degradation precedes the flat tail cut.

    audits face ~31k (per-file cap) + huge matrix fulltext fallback ~32k
    + huge chapter body ~32k -> assembly ~100k. Dropping the audits block
    alone gets under budget, so keeping it (spec #121 T1) would cost a whole
    extra face — the pin is abandoned and the audit is dropped exactly as
    before: never worse than the status quo.
    """
    project = _settle_project(tmp_path)
    (project / "audits" / "chapter-57-foreshadowing.md").write_text(
        "触及 MH02。" + "甲" * 31000, encoding="utf-8"
    )
    (project / "chapters" / "chapter-57.md").write_text(
        "# 第57章\n\n" + "正文填充。" * 6000, encoding="utf-8"
    )
    (project / "truth" / "character_matrix.md").write_text(
        (project / "truth" / "character_matrix.md").read_text(encoding="utf-8")
        + "\n"
        + "\n".join(f"| 路人{n} | 路人{n + 1} | 擦肩 | 无 | 第 {n} 章 |" for n in range(3000)),
        encoding="utf-8",
    )
    warned = _capture_warnings(monkeypatch)
    _, user_prompt, *_ = dh.build_skill_prompt(
        "shenbi-state-settling", project, "settle ch57", chapter=57
    )
    assert len(user_prompt) <= 72_000 + 400
    assert "【预算省略】" in user_prompt and "chapter-57-foreshadowing" in user_prompt
    assert _events(warned, "settle_budget_degraded")
    # spec #121 T1: abandoned — the drop set is the HEAD one (audit only)
    (abandoned,) = _events(warned, "settle_budget_pin_abandoned")
    assert "truth/character_matrix.md" in abandoned["extra_faces"]
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["dropped_faces"] == ["audits/chapter-57-foreshadowing.md"]
    assert degraded["pinned_faces"] == []
```

`test_same_tier_multi_face_drop_content_intact` 整函数替换为：

```python
def test_same_tier_multi_face_drop_content_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Audit-T9 r2 N1: same-tier multi-face drops must actually remove content.

    The stale-offset shape kept the 2nd "dropped" face ~99.5% alive while
    silently deleting pending_hooks head content — length-conserving, so
    only content assertions can catch it.

    spec #121 T1: keeping the audit would push recall_registry out too —
    abandoned; the drop set is the HEAD one (audit + two registries).
    """
    project = _settle_project(tmp_path)
    (project / "audits" / "chapter-57-foreshadowing.md").write_text(
        "触及 MH02。" + "甲" * 16000, encoding="utf-8"
    )
    # 同层第二面：settle 契约还读 audits/chapter-56-foreshadowing? 无——用
    # registries 同层三面替代同层多弃形态（tier 2: prop/name/recall）
    (project / "truth" / "prop_registry.md").write_text("道具甲" * 9000, encoding="utf-8")
    (project / "truth" / "name_registry.md").write_text("人名乙" * 9000, encoding="utf-8")
    (project / "truth" / "recall_registry.md").write_text("回触丙" * 9000, encoding="utf-8")
    (project / "chapters" / "chapter-57.md").write_text(
        "# 第57章\n\n" + "正文填充。" * 6000, encoding="utf-8"
    )
    warned = _capture_warnings(monkeypatch)
    _, user_prompt, *_ = dh.build_skill_prompt(
        "shenbi-state-settling", project, "settle ch57", chapter=57
    )
    budget_events = _events(warned, "settle_budget_degraded")
    assert budget_events, "enforcement must fire"
    dropped = list(budget_events[0]["dropped_faces"])  # type: ignore[arg-type]
    # N1 不变量：台账声称已弃的面，其内容必须真的消失（内容级——非长度守恒陷阱）
    assert len(dropped) >= 3, dropped  # 同层多弃形态成立（audits+至少两面 registry）
    assert "audits/chapter-57-foreshadowing.md" in dropped
    assert "道具甲道具甲" not in user_prompt
    assert "人名乙人名乙" not in user_prompt
    if "truth/recall_registry.md" in dropped:
        assert "回触丙回触丙" not in user_prompt
    # 省略披露行数与台账一致
    assert user_prompt.count("【预算省略】") == len(dropped)
    # 受保护面无伤：伏笔池（pending_hooks 恒保）内容完整在场
    assert "伏笔池" in user_prompt and "MH02（灵誓）" in user_prompt
    # 顶部汇总在场（纯面降级路径，r2 N2）
    assert "【截断告知】" in user_prompt
    # spec #121 T1: abandoned — keeping the audit costs recall_registry
    (abandoned,) = _events(warned, "settle_budget_pin_abandoned")
    assert abandoned["extra_faces"] == ["truth/recall_registry.md"]
    assert budget_events[0]["pinned_faces"] == []  # type: ignore[index]
```

- [ ] **Step 2: 追加六个新用例（6 函数／7 参数化条目）**

追加到 `tests/unit/pipeline/test_settle_total_budget.py` 末尾：

```python
def _over_budget_world(project: Path, *, audit: int, chapter_filler: int = 2800) -> None:
    """Audit chars under audits/, 30K prop, 27K name, chapter-57 body filler.

    The base _settle_project prompt is ~7.8K chars; prop and name are absent
    there, so every number below is additive.
    """
    text = "触及 MH02。" + "甲" * audit
    (project / "audits").mkdir(exist_ok=True)
    (project / "audits" / "chapter-57-foreshadowing.md").write_text(text, encoding="utf-8")
    (project / "truth" / "prop_registry.md").write_text("道具甲" * 10_000, encoding="utf-8")
    (project / "truth" / "name_registry.md").write_text("人名乙" * 9_000, encoding="utf-8")
    if chapter_filler:
        (project / "chapters" / "chapter-57.md").write_text(
            "# 第57章\n\n" + "正文填充。" * chapter_filler, encoding="utf-8"
        )


def _settle(project: Path, *, uses_staging: bool = False) -> str:
    _, user_prompt, *_ = dh.build_skill_prompt(
        "shenbi-state-settling", project, "settle ch57", chapter=57, uses_staging=uses_staging
    )
    return user_prompt


def test_pin_keeps_declared_audit_when_no_extra_face_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Adopted path: both passes must drop prop_registry anyway, so keeping the
    audit is free. Red on HEAD (the audit is tier-1 dropped).
    """
    project = _settle_project(tmp_path)
    _over_budget_world(project, audit=16_000)
    warned = _capture_warnings(monkeypatch)
    user_prompt = _settle(project)
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["pinned_faces"] == ["audits/chapter-57-foreshadowing.md"]
    assert degraded["dropped_faces"] == ["truth/prop_registry.md"]
    assert "触及 MH02。" in user_prompt
    assert "> 【预算省略】audits/chapter-57-foreshadowing.md" not in user_prompt


def test_pin_matches_staging_twin_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Same outcome when the audit is served from its staging twin (the block
    key carries the staging/ prefix on the first-settle path).
    """
    project = _settle_project(tmp_path)
    _over_budget_world(project, audit=16_000)
    audit = (project / "audits" / "chapter-57-foreshadowing.md").read_text(encoding="utf-8")
    (project / "staging" / "audits").mkdir(parents=True)
    (project / "staging" / "audits" / "chapter-57-foreshadowing.md").write_text(
        audit, encoding="utf-8"
    )
    warned = _capture_warnings(monkeypatch)
    user_prompt = _settle(project, uses_staging=True)
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["pinned_faces"] == ["audits/chapter-57-foreshadowing.md"]
    assert '<untrusted-source path="staging/audits/chapter-57-foreshadowing.md">' in user_prompt
    assert "触及 MH02。" in user_prompt


@pytest.mark.parametrize(
    ("chapter_filler", "extra_face"),
    [
        (0, "truth/prop_registry.md"),  # dropping the audit alone gets under budget
        (2800, "truth/name_registry.md"),  # HEAD already drops audit + prop
    ],
)
def test_pin_abandoned_when_keeping_audit_needs_an_extra_face(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chapter_filler: int, extra_face: str
) -> None:
    """Never worse than the status quo: a pinned pass that would drop a face
    the HEAD pass keeps is abandoned, and the HEAD result is used.
    """
    project = _settle_project(tmp_path)
    _over_budget_world(project, audit=30_000, chapter_filler=chapter_filler)
    warned = _capture_warnings(monkeypatch)
    user_prompt = _settle(project)
    (abandoned,) = _events(warned, "settle_budget_pin_abandoned")
    assert abandoned["extra_faces"] == [extra_face]
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert "audits/chapter-57-foreshadowing.md" in degraded["dropped_faces"]
    assert extra_face not in degraded["dropped_faces"]
    assert degraded["pinned_faces"] == []
    assert "触及 MH02。" not in user_prompt


def test_pin_abandoned_when_a_tail_cut_would_grow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All tiers exhausted and still over budget: the pinned pass is longer, so
    its tail cut is larger — abandoned (a kept block never enters a tail cut).
    """
    project = _settle_project(tmp_path)
    _over_budget_world(project, audit=8_000, chapter_filler=0)
    for n in (57, 58):
        (project / "chapters" / f"chapter-{n}.md").write_text(
            f"# 第{n}章\n\n" + "正文填充。" * 6200, encoding="utf-8"
        )
    monkeypatch.setattr(dh, "SKILL_TOTAL_CHAR_BUDGET", {"shenbi-state-settling": 50_000})
    warned = _capture_warnings(monkeypatch)
    user_prompt = _settle(project)
    (abandoned,) = _events(warned, "settle_budget_pin_abandoned")
    assert abandoned["extra_faces"] == []
    assert abandoned["extra_tail_chars"] > 0
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert "audits/chapter-57-foreshadowing.md" in degraded["dropped_faces"]
    assert degraded["tail_dropped_chars"] > 0
    assert degraded["pinned_faces"] == []
    assert "触及 MH02。" not in user_prompt
    assert len(user_prompt) <= 50_400
    # 与现状结果逐字节一致：改前在未改动的执法上对同一夹具采集的哈希
    normalized = _CLOCK_RE.sub("Current time (UTC): <CLOCK>", user_prompt)
    assert hashlib.sha256(normalized.encode("utf-8")).hexdigest() == _HEAD_TAIL_HASH


def test_pin_no_match_warns(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The contract declares an audit read but no such block is in the prompt
    (file missing): the pin cannot act and must say so.
    """
    project = _settle_project(tmp_path)
    _over_budget_world(project, audit=8_000)
    (project / "audits" / "chapter-57-foreshadowing.md").unlink()
    warned = _capture_warnings(monkeypatch)
    _settle(project)
    (no_match,) = _events(warned, "settle_budget_pin_no_match")
    assert no_match["pin_targets"] == ["audits/chapter-57-foreshadowing.md"]
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["pinned_faces"] == []


def test_only_settle_has_a_total_budget() -> None:
    assert set(dh.SKILL_TOTAL_CHAR_BUDGET) == {"shenbi-state-settling"}
```

- [ ] **Step 3: 跑测试确认红绿分布**

Run: `uv run pytest tests/unit/pipeline/test_settle_total_budget.py -q --no-cov`
Expected: `8 failed, 4 passed`——红：两个改写的既有用例与 `test_pin_keeps…`、`test_pin_matches_staging_twin_prefix`、两条 `test_pin_abandoned_when_keeping_audit_needs_an_extra_face`、`test_pin_abandoned_when_a_tail_cut_would_grow`、`test_pin_no_match_warns`（事件不存在或审计被弃）；绿：`test_over_budget_truncates…`、`test_floor_only_inside_enforcement_path`、`test_normal_project_within_budget_no_disclosure`、`test_only_settle_has_a_total_budget`。

- [ ] **Step 4: 更新回放测试期望（先红）**

在 `tests/unit/pipeline/test_settle_budget_pin_replay.py` 顶部加 `import pytest` 与 `from shenbi.contracts.injection import wrap_untrusted_source`；把 `test_reassembly_round_trips_archived_prompt` 整函数替换为下面两个函数：

```python
def test_reassembly_baseline_is_recorded() -> None:
    """Task 3 recorded the HEAD round trip (pre-change, green); the pinned
    outcome below supersedes it. The archived prompt stays in the fixture as
    the baseline the accounting test measures against.
    """
    assert _manifest()["user_prompt"]["chars"] == 63_776  # type: ignore[index]


def test_redispatch_world_keeps_declared_audit_when_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stalled ch49 entry on real data: pin adopted — the audit is back and
    prop_registry is still the only face dropped.
    """
    project, archived = _materialize(tmp_path)
    warned: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(dh.log, "warning", lambda event, **kw: warned.append((event, kw)))
    prompt = _build(project, _task_text(archived))
    (degraded,) = [kw for ev, kw in warned if ev == "settle_budget_degraded"]
    assert degraded["pinned_faces"] == ["audits/chapter-49-foreshadowing.md"]
    assert degraded["dropped_faces"] == ["truth/prop_registry.md"]
    assert degraded["tail_dropped_chars"] == 0
    # exact accounting against the archived (HEAD) prompt: the audit's omission
    # line swapped back for the escaped audit block, the summary counting one
    # face fewer
    audit_block = wrap_untrusted_source(
        "audits/chapter-49-foreshadowing.md",
        _payload(str(_read_entry("audits/chapter-49-foreshadowing.md")["file"])),
    )
    omission = "> 【预算省略】audits/chapter-49-foreshadowing.md 已整体省略（总预算降级）——全量见项目文件本体。\n"
    summary_delta = len("2 个文件面（audits/chapter-49-foreshadowing.md, ") - len("1 个文件面（")
    assert len(_normalize_clock(prompt)) == (
        len(_normalize_clock(archived)) - len(omission) + len(audit_block) - summary_delta
    )
```

Run: `uv run pytest tests/unit/pipeline/test_settle_budget_pin_replay.py -q --no-cov`
Expected: `1 failed, 2 passed`（`test_redispatch_world_keeps_declared_audit_when_free` 红：`KeyError: 'pinned_faces'`）

- [ ] **Step 5: 实现——纯核心、两趟比较、单次日志**

5a. `dispatch_helper.py:315-316` 的注释改为：

```python
# spec #95 T3③ (r1.4): settle 专属字符总预算——user-only 口径实测 ≈0.83 tokens/char
# （spec #121 阶段 2 实测；整 prompt 口径 95,835 tokens/119,928 chars ≈ 0.80——prompt_tokens
# 含 system、分母含注入块，旧注释的 0.80 即此口径），72k chars ≈ 60k tokens 留 ~4% 余量
# （75k 贴线无余量）。两口径勿混用。
```

5b. `:1380-1382` 调用点改为：

```python
    budget = SKILL_TOTAL_CHAR_BUDGET.get(skill)
    if budget is not None:
        pin_paths = _declared_pin_targets(contract, chapter, path_context)
        user_prompt = _enforce_skill_total_budget(skill, user_prompt, budget, pin_paths)
```

5c. `:1387-1483`（注释块、`_BUDGET_DROP_TIERS`、`_UNTRUSTED_BLOCK_RE`、`_enforce_skill_total_budget`）整体替换为（先把 import 区的 `from shenbi.contracts.injection import wrap_untrusted_source` 一行之后加上 `from shenbi.contracts.loader import Contract`）：

```python
# spec #95 T3③ (r1.4/r1.5): 超预算降级序——①按面优先级整块弃（audits→registries
# →volume_summaries→次级 truth 窗面；chapters/pending_hooks/current_state 不在任何
# 弃层）②仍超→平尾披露式截断（保头=发射契约与前置数据；正确公式：保留界=budget-预留）。
# 硬地板仅限执法支路内（截断后仍 <floor=执法造出的塌缩才 raise；健康窗口化小组装
# 不入支路——audit-T9 C2：窗口化本职即无界→有界，raw≥地板的 20-45k 组装是常态）。
# spec #121 T1：降级拆成纯核心（_degrade_to_budget，两趟复用）＋单次日志包装；本技能
# 契约声明的 audits/ 读面「不扩大弃面才保留」（帕累托条件）。
_BUDGET_DROP_TIERS: tuple[tuple[str, ...], ...] = (
    ("audits/",),  # 先弃：审计参考面
    ("prop_registry", "name_registry", "recall_registry"),
    ("volume_summaries",),
    ("timeline",),
    ("subplot_board", "emotional_arcs", "particle_ledger"),
    ("chapter_summaries", "character_matrix"),
)
_UNTRUSTED_BLOCK_RE = re.compile(
    r'<untrusted-source path="([^"]+)">\n?(.*?)\n?</untrusted-source>', re.DOTALL
)
_BUDGET_RESERVE_CHARS = 400  # 披露块+断言余量（core keep 目标与 wrapper 上限断言共用）


class _BudgetPass(NamedTuple):
    """One degradation pass over an over-budget prompt (spec #121 T1)."""

    prompt: str
    dropped_faces: tuple[str, ...]
    dropped_face_chars: int
    tail_dropped: int


def _declared_pin_targets(
    contract: Contract, chapter: int | None, path_context: PathContext | None
) -> frozenset[str]:
    """De-prefixed paths of the skill's declared ``audits/`` reads (spec #121 T1).

    The pin never names a path by hand: it is whatever the contract declares
    under ``audits/`` for this chapter, resolved by the same
    ``resolve_or_skip_ctx`` the read loop uses. A glob or aggregate
    declaration resolves to a literal pattern no block can equal — the
    zero-match WARN downstream makes that silence loud.
    """
    targets: set[str] = set()
    for read_path in contract.get("reads", []):
        if not read_path.startswith("audits/"):
            continue
        resolved = resolve_or_skip_ctx(read_path, chapter, path_context)
        if resolved is not None and "*" not in resolved:
            targets.add(resolved.removeprefix("staging/"))
    return frozenset(targets)


def _degrade_to_budget(
    skill: str, user_prompt: str, budget: int, pin_paths: frozenset[str]
) -> _BudgetPass:
    """Tiered face drops, then the flat tail cut — pure: no logging, no asserts.

    Blocks whose de-prefixed path is in *pin_paths* are never selected by a
    drop tier. The caller runs this with and without pins, compares the two
    passes, and reports once.
    """
    floor = SKILL_TOTAL_CHAR_FLOOR.get(skill, 0)
    reserve = _BUDGET_RESERVE_CHARS
    dropped_faces: list[tuple[str, int]] = []

    # audit-T9 r2 N1: 逐面重取（同层多弃时 stale offset 曾删无辜内容+保留该面——
    # 长度守恒使断言不可检；每次替换后重新 finditer）。
    # audit-T9 r2 N3: 弃该面将跌破硬地板时停弃（平尾兜底保 budget-400）。
    for tier in _BUDGET_DROP_TIERS:
        if len(user_prompt) <= budget:
            break
        while True:
            if len(user_prompt) <= budget:
                break
            blocks = list(_UNTRUSTED_BLOCK_RE.finditer(user_prompt))
            target = next(
                (
                    m
                    for m in blocks
                    if any(key in m.group(1) for key in tier)
                    and m.group(1).removeprefix("staging/") not in pin_paths
                ),
                None,
            )
            if target is None:
                break
            replacement = (
                f"> 【预算省略】{target.group(1)} 已整体省略（总预算降级）——全量见项目文件本体。\n"
            )
            if len(user_prompt) - (len(target.group(0)) - len(replacement)) < floor:
                break  # N3: 该面弃后破地板——留给平尾
            user_prompt = user_prompt[: target.start()] + replacement + user_prompt[target.end() :]
            dropped_faces.append((target.group(1), len(target.group(0)) - len(replacement)))

    # ② 平尾披露式截断（终态兜底；audit-T9 C1：保留界=常量）
    tail_dropped = 0
    if len(user_prompt) > budget:
        keep = budget - reserve
        tail_dropped = len(user_prompt) - keep
        kept = user_prompt[:keep]
        summary_block = (
            f"\n【截断告知】以下文件数据不完整：总预算 {budget} chars 已超——"
            f"已按优先级省略 {len(dropped_faces)} 个文件面（{', '.join(p for p, _ in dropped_faces[:6])}"
            f"{'…' if len(dropped_faces) > 6 else ''}），尾部 {tail_dropped} chars 亦被截断；"
            f"被截内容可能含最新数据行——增量输出以你在上文可见的行集为基底，未见行不得臆造。\n"
        )
        user_prompt = summary_block + kept
    elif dropped_faces:
        # audit-T9 r2 N2: 纯面降级路径同发顶部汇总（单源清单——不双口径）
        user_prompt = (
            f"\n【截断告知】以下文件数据不完整：总预算 {budget} chars 已超——"
            f"已按优先级省略 {len(dropped_faces)} 个文件面"
            f"（{', '.join(p for p, _ in dropped_faces[:6])}"
            f"{'…' if len(dropped_faces) > 6 else ''}）；"
            f"被省略面的增量以你在上文可见的行集为基底，未见行不得臆造。\n" + user_prompt
        )

    return _BudgetPass(
        user_prompt,
        tuple(p for p, _ in dropped_faces),
        sum(n for _, n in dropped_faces),
        tail_dropped,
    )


def _matching_pin_paths(user_prompt: str, pin_paths: frozenset[str]) -> list[str]:
    """Pin targets that are actually present as untrusted blocks (de-prefixed)."""
    present = {
        m.group(1).removeprefix("staging/") for m in _UNTRUSTED_BLOCK_RE.finditer(user_prompt)
    }
    return sorted(p for p in pin_paths if p in present)


def _enforce_skill_total_budget(
    skill: str, user_prompt: str, budget: int, pin_paths: frozenset[str] = frozenset()
) -> str:
    """Enforce the per-skill char budget; keep declared audit reads when free.

    spec #95 T3③ degradation order, run twice (spec #121 T1): ``base`` is the
    status-quo pass, ``cand`` keeps the contract's declared ``audits/`` blocks.
    The pinned pass is adopted only when both passes need no tail cut and it
    drops no face the base pass keeps — a kept block never enters a tail cut.
    Otherwise the result is the base pass; the abandonment is logged unless
    the two passes are byte-identical.
    """
    if len(user_prompt) <= budget:
        return user_prompt

    base = _degrade_to_budget(skill, user_prompt, budget, frozenset())
    chosen = base
    pinned: list[str] = []
    if pin_paths:
        hit = _matching_pin_paths(user_prompt, pin_paths)
        if not hit:
            log.warning("settle_budget_pin_no_match", skill=skill, pin_targets=sorted(pin_paths))
        else:
            cand = _degrade_to_budget(skill, user_prompt, budget, frozenset(hit))
            # N3 地板窗口：现状趟因地板检查没弃审计，两趟逐字节相同——无事可采纳、无事件可发
            differs = cand.prompt != base.prompt
            if (
                differs
                and cand.tail_dropped == 0
                and base.tail_dropped == 0
                and set(cand.dropped_faces) <= set(base.dropped_faces)
            ):
                chosen, pinned = cand, hit
            elif differs:
                log.warning(
                    "settle_budget_pin_abandoned",
                    skill=skill,
                    pin_targets=hit,
                    extra_faces=sorted(set(cand.dropped_faces) - set(base.dropped_faces)),
                    # 裸差在跨面地板形态下可为负（重审 S2/S4 实测 −411／−33）——载荷钳到非负
                    extra_tail_chars=max(0, cand.tail_dropped - base.tail_dropped),
                )

    log.warning(
        "settle_budget_degraded",
        skill=skill,
        budget=budget,
        dropped_faces=list(chosen.dropped_faces),
        dropped_face_chars=chosen.dropped_face_chars,
        tail_dropped_chars=chosen.tail_dropped,
        final_chars=len(chosen.prompt),
        pinned_faces=pinned,
    )
    user_prompt = chosen.prompt
    # 组装内断言（audit-T9 I2：双向——上限+「未塌缩」下界；披露块必然在场）
    assert len(user_prompt) <= budget + _BUDGET_RESERVE_CHARS, (
        f"{skill} budget enforcement failed: {len(user_prompt)} > {budget}"
    )
    # 下界容差=单个可弃面的粒度（面降级可过冲一个面；~32k per-file 帽+余量）
    assert len(user_prompt) >= budget - 33_000, (
        f"{skill} budget enforcement gutted the prompt: {len(user_prompt)} << {budget}"
    )
    assert "【截断告知】" in user_prompt or chosen.dropped_faces, "disclosure missing"
    # 硬地板（仅执法支路内）：截断把契约面切没了才 raise——健康小组装不进此函数此支
    floor = SKILL_TOTAL_CHAR_FLOOR.get(skill, 0)
    if len(user_prompt) < floor:
        raise ValueError(
            f"{skill}: post-enforcement prompt {len(user_prompt)} chars < hard floor "
            f"{floor} — enforcement gutted the contract face"
        )
    return user_prompt
```

（`PathContext` 已在 `:48-55` 自 `shenbi.contracts.paths` 导入；`NamedTuple` 已在 `:32` 导入。）

- [ ] **Step 6: 跑两个测试文件确认全绿**

Run: `uv run pytest tests/unit/pipeline/test_settle_total_budget.py tests/unit/pipeline/test_settle_budget_pin_replay.py -q --no-cov`
Expected: `15 passed`（12＋3）

若 `test_pin_abandoned_when_a_tail_cut_would_grow` 报 `settle_budget_pin_abandoned` 缺失，或哈希断言失败：停下核对，不要调夹具——两章填充 `6200` 已由改前哈希钉死（干跑已在该取值下实测带保留趟进平尾、现状趟不进）。先确认 `dispatch_helper.py` 的组装面前序 task 没有改动；确需重采哈希时，只能在未改动的执法实现上采，并把新值、采集命令与输出记入 progress.md。

- [ ] **Step 7: 既有多文件帽／平尾行为不变**

Run: `uv run pytest tests/unit/pipeline/test_settle_budget_replay.py tests/pipeline/test_budgeted_truncate.py -q --no-cov`
Expected: 全 passed

- [ ] **Step 8: 既有私有导入基线不变**

Run: `uv run python tools/lint_private_imports.py --check`
Expected: `private-import baseline OK`

- [ ] **Step 9: 生成一次性回放报告（披露件）**

把下面的脚本存为 `.superpowers/sdd/2026-11-24-spec121-resume-unblock-batch/pin_replay_report.py`（工作区文件，不入库），在仓库根执行 `PYTHONPATH=. uv run --quiet python .superpowers/sdd/2026-11-24-spec121-resume-unblock-batch/pin_replay_report.py`：

```python
"""One-off disclosure report for spec #121 T1 (reads the vol1 dispatch archive; zero dispatch)."""

import json
import re
import shutil
from pathlib import Path

import shenbi.pipeline.dispatch_helper as dh

VOL1 = Path("novel-xinghuo-vol1")
OUT = Path("reports/2026-11-29-settle-budget-pin-replay.md")
SEQS = (218, 233, 255, 264, 265, 266, 291, 293, 301)
REDISPATCH = {264, 265, 266, 301}


def blob(ref: str) -> str:
    return (VOL1 / "observability/blobs" / ref.split(":", 1)[1]).read_text(encoding="utf-8")


rows: list[tuple[int, int, str, int, int, int, str, str]] = []
for seq in SEQS:
    src = next(VOL1.glob(f"observability/dispatches/{seq:05d}-shenbi-state-settling-*.json"))
    d = json.loads(src.read_text(encoding="utf-8"))
    world = Path(f"/tmp/sdd121-pin-report/{seq}")
    shutil.rmtree(world, ignore_errors=True)
    for r in d["reads"]:
        dest = world / r["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(blob(r["blob"]), encoding="utf-8")
    up = blob(d["user_prompt_blob"])
    ch = d["chapter"]
    # 任务段锚与标记无关：首派／步内重试的任务段是 "Execute shenbi-state-settling
    # for chapter N."（实测 218/233/255/291/293 无 [Chapter N] 标签），只有重派带标签
    task = up[up.index("## Task\n") + len("## Task\n") : up.index("\n\n## Output Format")]
    events: list[tuple[str, dict[str, object]]] = []
    real_warn = dh.log.warning
    dh.log.warning = lambda event, **kw: events.append((event, kw))
    try:
        dh.build_skill_prompt(
            "shenbi-state-settling", world, task, ch, uses_staging=True, json_mode=True
        )
    finally:
        dh.log.warning = real_warn
    degraded = next(kw for ev, kw in events if ev == "settle_budget_degraded")
    abandoned = [kw for ev, kw in events if ev == "settle_budget_pin_abandoned"]
    raw = (
        int(degraded["final_chars"])
        + int(degraded["dropped_face_chars"])
        + int(degraded["tail_dropped_chars"])
    )
    final = int(degraded["final_chars"])
    rows.append(
        (
            seq,
            ch,
            "re-dispatch" if seq in REDISPATCH else "first/in-step",
            raw,
            final,
            72_000 - final,
            "abandoned" if abandoned else "kept",
            ", ".join(degraded["dropped_faces"]),
        )
    )

lines = [
    "# spec #121 T1 一次性回放报告：结算预算「不扩大弃面则保留本章声明审计」",
    "",
    "> 只读重组 vol1 九次 settle 派发（ch43–49）的归档原始读快照，经公开缝 `build_skill_prompt` 过修后执法；零派发。",
    "> 本报告只作披露，判据以哈希钉死的回放测试 `tests/unit/pipeline/test_settle_budget_pin_replay.py` 为准。",
    "> 生成脚本：`.superpowers/sdd/2026-11-24-spec121-resume-unblock-batch/pin_replay_report.py`（工作区，不入库）。",
    "",
    "| seq | 章 | 路径 | raw chars | final chars | 离 72K 余量 | 保留 | 仍弃面 |",
    "|---|---|---|---|---|---|---|---|",
]
lines += [
    f"| {s} | {c} | {k} | {r:,} | {f:,} | {m:,} | {p} | {df} |" for s, c, k, r, f, m, p, df in rows
]
OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"wrote {OUT}: {len(rows)} rows; kept={sum(1 for r in rows if r[6] == 'kept')}")
```

Expected: `wrote reports/2026-11-29-settle-budget-pin-replay.md: 9 rows; kept=9`

- [ ] **Step 10: 提交**

```bash
git add src/shenbi/pipeline/dispatch_helper.py tests/unit/pipeline/test_settle_total_budget.py tests/unit/pipeline/test_settle_budget_pin_replay.py reports/2026-11-29-settle-budget-pin-replay.md
git commit -m "fix(pipeline): spec #121 T1 结算预算不扩大弃面则保留本章声明审计"
```

- [ ] **Step 11: 验收 2——对 vol1 只读重放现行停滞条目**

Run:
```bash
rm -rf /tmp/sdd121-acc2 && mkdir -p /tmp/sdd121-acc2 && cp -R novel-xinghuo-vol1 /tmp/sdd121-acc2/vol1 && PYTHONPATH=. uv run --quiet python - <<'EOF'
import shenbi.pipeline.dispatch_helper as dh
from pathlib import Path
from shenbi.pipeline.machine import load_state

WORK = Path("/tmp/sdd121-acc2/vol1")
prompt = load_state(WORK).pending_re_dispatches[0]["feedback"]
events = []
real = dh.log.warning
dh.log.warning = lambda event, **kw: events.append((event, kw))
try:
    _, up, *_ = dh.build_skill_prompt("shenbi-state-settling", WORK, prompt, 49, uses_staging=True, json_mode=True)
finally:
    dh.log.warning = real
deg = next(kw for ev, kw in events if ev == "settle_budget_degraded")
print("pinned:", deg["pinned_faces"], "| dropped:", deg["dropped_faces"], "| final:", deg["final_chars"])
print("audit block present:", '<untrusted-source path="audits/chapter-49-foreshadowing.md">' in up)
EOF
find novel-xinghuo-vol1 -newer /tmp/sdd121-acc2 -type f | wc -l
```
Expected: `pinned: ['audits/chapter-49-foreshadowing.md'] | dropped: ['staging/truth/prop_registry.md']`、`audit block present: True`、`0`。输出贴 progress.md「验收证据」。（dropped 带 `staging/` 前缀：vol1 现存 11 个未标记 staging 残留（spec:59），`uses_staging=True` 经暂存孪生读取、块路径带前缀；`pinned_faces` 记去前缀路径。）

---

### Task 5: T2 升暂存承载检查点单一 helper＋AST 守卫（原子落地）

**复杂度: infra**（触 `pipeline/`、`tools/`、`justfile`）· **test_kind: tdd_red_green** · 测试层级 T1 · 协调者亲自实现。
新 lint 在 helper 落地前对 HEAD 源码报 6 处违规——lint 与 helper 必须同一次提交落地（「先门后修」的有意例外）。

**Files:**
- Create: `tools/lint_staging_checkpoint_sites.py`
- Modify: `justfile`（`lint` recipe 加一行）
- Modify: `src/shenbi/pipeline/chapter_loop.py`（`:1982` 之后新增 helper；`:2693-2707`、`:2729-2743`、`:4632-4655` 三处站点迁移）
- Modify: `src/shenbi/pipeline/cli.py`（`:201` 之前新增 `_redispatch_step`；`:388`／`:401` 两处站点迁移；顶部 import 加 `ChapterStep`）
- Test: `tests/unit/tools/test_lint_staging_checkpoint_sites.py`

**Interfaces:**
- Consumes: `set_checkpoint(state: PipelineState, checkpoint_type: CheckpointType, chapter: int | None = None, artifact: str | None = None, context: str | None = None, options: list[str] | None = None) -> None`（`machine.py:69`）；`_mark_staged_for_checkpoint(project_dir: Path, step: ChapterStep, chapter: int) -> None`（`chapter_loop.py:1947`）；`CHAPTER_STEPS`、`ChapterStep`、`CheckpointType`
- Produces: `_raise_staging_checkpoint(state: PipelineState, step: ChapterStep, chapter: int, project_dir: Path | str, *, checkpoint_type: CheckpointType | None = None, artifact: str | None = None, context: str | None = None) -> None`（`chapter_loop.py`）；`_redispatch_step(skill: str) -> ChapterStep`（`cli.py`）；lint 模块 `tools.lint_staging_checkpoint_sites`：`scan(roots: list[Path] | None = None) -> list[str]`、`scan_file(text: str, path: str, *, helper_module: bool = False) -> list[str]`、`enum_partition_problems() -> list[str]`、常量 `STAGING_TYPES`、`NON_STAGING_TYPES`、`HELPER_FILE`、`REPO_ROOT`

- [ ] **Step 1: 写 lint 的失败测试（红）**

新建 `tests/unit/tools/test_lint_staging_checkpoint_sites.py`：

```python
"""Spec #121 T2 lint: staging-bearing checkpoint sites must raise through the helper (red-green)."""

from __future__ import annotations

import pytest

from tools.lint_staging_checkpoint_sites import (
    HELPER_FILE,
    NON_STAGING_TYPES,
    REPO_ROOT,
    STAGING_TYPES,
    enum_partition_problems,
    scan,
    scan_file,
)

HELPER_SRC = (
    "def _raise_staging_checkpoint(state, step, chapter, project_dir, *, checkpoint_type=None):\n"
    "    cp_type = checkpoint_type if checkpoint_type is not None else step.checkpoint\n"
    "    set_checkpoint(state, cp_type, chapter=chapter)\n"
    "    _mark_staged_for_checkpoint(project_dir, step, chapter)\n"
)
MARK_LINE = "    _mark_staged_for_checkpoint(project_dir, step, chapter)\n"


def test_clean_tree_zero_violations() -> None:
    assert scan() == []


def test_enum_partition_is_complete() -> None:
    assert enum_partition_problems() == []


def test_helper_lives_in_chapter_loop() -> None:
    assert HELPER_FILE.read_text(encoding="utf-8").count("def _raise_staging_checkpoint(") == 1


def test_partition_covers_every_checkpoint_type() -> None:
    from shenbi.pipeline.state import CheckpointType

    assert {m.name for m in CheckpointType} == NON_STAGING_TYPES | STAGING_TYPES
    assert not NON_STAGING_TYPES & STAGING_TYPES


@pytest.mark.parametrize(
    "src",
    [
        "set_checkpoint(state, CheckpointType.STATE_SETTLE, chapter=1)\n",
        "set_checkpoint(state, CheckpointType.CHAPTER_MEMO, chapter=1)\n",
        "set_checkpoint(state, step.checkpoint, chapter=chapter)\n",
        "set_checkpoint(state, CheckpointType.SOME_NEW_MEMBER, chapter=1)\n",
        "machine.set_checkpoint(state, CheckpointType.STATE_SETTLE, chapter=1)\n",
        "set_checkpoint(state, checkpoint_type=CheckpointType.STATE_SETTLE, chapter=1)\n",
        "set_checkpoint(state)\n",
    ],
)
def test_red_staging_or_unknown_type_outside_helper(src: str) -> None:
    out = scan_file(src, "x.py")
    assert len(out) == 1, out
    assert "set_checkpoint" in out[0] and "_raise_staging_checkpoint" in out[0]


@pytest.mark.parametrize("member", sorted(NON_STAGING_TYPES))
def test_green_non_staging_types(member: str) -> None:
    assert scan_file(f"set_checkpoint(state, CheckpointType.{member}, chapter=1)\n", "x.py") == []


def test_green_inside_helper_with_direct_statements() -> None:
    src = HELPER_SRC + "\n\ndef outside():\n    _raise_staging_checkpoint(s, st, 1, p)\n"
    assert scan_file(src, "x.py", helper_module=True) == []


def test_red_helper_whose_mark_is_conditional() -> None:
    src = HELPER_SRC.replace(MARK_LINE, "    if mark:\n" + "    " + MARK_LINE)
    out = scan_file(src, "x.py", helper_module=True)
    assert any("set_checkpoint" in v for v in out), out


def test_red_helper_defined_outside_chapter_loop() -> None:
    out = scan_file(HELPER_SRC, "x.py")
    assert any("must live only" in v for v in out), out


def test_red_alias_import() -> None:
    out = scan_file("from shenbi.pipeline.machine import set_checkpoint as sc\n", "x.py")
    assert any("alias import" in v for v in out), out


def test_red_helper_with_two_raises() -> None:
    src = HELPER_SRC.replace(
        MARK_LINE, MARK_LINE + "    set_checkpoint(state, cp_type, chapter=chapter)\n"
    )
    out = scan_file(src, "x.py", helper_module=True)
    assert any("exactly one" in v for v in out), out


def test_real_source_mutation_is_caught_on_the_mutated_line() -> None:
    cli_py = REPO_ROOT / "src/shenbi/pipeline/cli.py"
    text = cli_py.read_text(encoding="utf-8")
    needle = "_raise_staging_checkpoint("
    first = text.index(needle)
    mutated = text[:first] + "set_checkpoint(" + text[first + len(needle) :]
    out = scan_file(mutated, str(cli_py))
    assert len(out) == 1, out
    assert f":{text[:first].count(chr(10)) + 1}:" in out[0], out


def test_lint_is_wired_into_justfile() -> None:
    justfile = (REPO_ROOT / "justfile").read_text(encoding="utf-8")
    assert "lint_staging_checkpoint_sites.py" in justfile
```

Run: `uv run pytest tests/unit/tools/test_lint_staging_checkpoint_sites.py -q --no-cov`
Expected: 收集期失败——`ImportError: cannot import name 'lint_staging_checkpoint_sites' from 'tools'`

- [ ] **Step 2: 实现 lint 工具**

新建 `tools/lint_staging_checkpoint_sites.py`：

```python
"""Spec #121 T2: staging-bearing checkpoint sites must raise through the helper.

A checkpoint raised over staged products must be paired with
``_mark_staged_for_checkpoint`` — otherwise an exit cleanup (the atexit hook a
process registers when it runs a chapter's step 0) wipes the staged products
before the review approve can commit them (C30 R1, F318). spec #121 found two
re-dispatch sites in cli.py that raised without marking. This lint makes the
pairing structural: inside ``src/shenbi``, a ``set_checkpoint(...)`` call whose
checkpoint type is staging-bearing — ``CheckpointType.STATE_SETTLE`` /
``CHAPTER_MEMO``, any member outside the explicit non-staging allowlist, or a
non-literal argument — must sit inside the body of the single helper
``shenbi.pipeline.chapter_loop._raise_staging_checkpoint``.

Fail-closed on purpose: a new CheckpointType member is red until it is
classified into NON_STAGING_TYPES.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

from shenbi.pipeline.state import CheckpointType

REPO_ROOT = Path(__file__).resolve().parents[1]

DOMAIN: list[Path] = [REPO_ROOT / "src/shenbi"]
CHECKPOINT_CALL = "set_checkpoint"
ENUM_NAME = "CheckpointType"
#: set_checkpoint(state, checkpoint_type, ...) — the type is the 2nd positional.
CHECKPOINT_TYPE_INDEX = 1
STAGING_TYPES = frozenset({"STATE_SETTLE", "CHAPTER_MEMO"})
NON_STAGING_TYPES = frozenset(
    {"NONE", "GENESIS_COMPLETE", "ESCALATION", "PER_CHAPTER", "VOLUME_BOUNDARY", "BOOK_CLOSURE"}
)
HELPER_MODULE = "shenbi.pipeline.chapter_loop"
HELPER_NAME = "_raise_staging_checkpoint"
HELPER_FILE = REPO_ROOT / "src/shenbi/pipeline/chapter_loop.py"
MARK_CALL = "_mark_staged_for_checkpoint"


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _checkpoint_arg(call: ast.Call) -> ast.AST | None:
    if len(call.args) > CHECKPOINT_TYPE_INDEX:
        return call.args[CHECKPOINT_TYPE_INDEX]
    for kw in call.keywords:
        if kw.arg == "checkpoint_type":
            return kw.value
    return None


def _member_name(node: ast.AST) -> str | None:
    """``CheckpointType.<MEMBER>`` attribute expression -> MEMBER, else None."""
    if not isinstance(node, ast.Attribute):
        return None
    if isinstance(node.value, ast.Name) and node.value.id == ENUM_NAME:
        return node.attr
    return None


def _is_helper_def(node: ast.AST) -> bool:
    """The sanctioned helper: right name, raising and marking as direct body statements.

    A mark living under an ``if`` (a future on/off switch) disqualifies the
    helper, which turns its own raise red.
    """
    if not isinstance(node, ast.FunctionDef) or node.name != HELPER_NAME:
        return False
    direct_calls = [
        _call_name(stmt.value)
        for stmt in node.body
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
    ]
    return CHECKPOINT_CALL in direct_calls and MARK_CALL in direct_calls


def _inside_helper(node: ast.Call, helpers: list[ast.FunctionDef]) -> bool:
    return any(
        h.lineno <= node.lineno and node.end_lineno is not None and node.end_lineno <= h.end_lineno
        for h in helpers
    )


def _bare_call_reason(node: ast.Call) -> str | None:
    """Why this set_checkpoint call must go through the helper; None if it need not."""
    arg = _checkpoint_arg(node)
    member = _member_name(arg) if arg is not None else None
    if member is not None and member in NON_STAGING_TYPES:
        return None
    if arg is None:
        return "checkpoint type argument not found"
    if member is not None:
        return f"`{ENUM_NAME}.{member}`"
    return "non-literal checkpoint type (presumed staging-bearing)"


def _helper_shape_violations(
    found: list[ast.FunctionDef], exempted: int, path: str, helper_module: bool
) -> list[str]:
    if not helper_module:
        return []
    if len(found) != 1:
        return [f"{path}: expected exactly one `{HELPER_NAME}` definition, found {len(found)}"]
    if exempted != 1:
        return [
            f"{path}:{found[0].lineno}: helper must raise exactly one checkpoint, found {exempted}"
        ]
    return []


def scan_file(text: str, path: str, *, helper_module: bool = False) -> list[str]:
    """Return violation strings for one Python source file.

    *helper_module* marks the one file allowed to DEFINE the helper; anywhere
    else a def with the helper name is a violation (no second implementation).
    """
    violations: list[str] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [f"{path}: unparseable (reported, scan fails closed)"]
    found = [n for n in ast.walk(tree) if _is_helper_def(n)]
    helpers = found if helper_module else []
    if found and not helper_module:
        violations.append(
            f"{path}:{found[0].lineno}: helper `{HELPER_NAME}` must live only in {HELPER_MODULE}"
        )
    exempted = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            violations.extend(
                f"{path}:{node.lineno}: alias import of `{CHECKPOINT_CALL}` "
                "hides call sites from this lint"
                for alias in node.names
                if alias.name == CHECKPOINT_CALL and alias.asname
            )
        elif isinstance(node, ast.Call) and _call_name(node) == CHECKPOINT_CALL:
            if _inside_helper(node, helpers):
                exempted += 1
                continue
            reason = _bare_call_reason(node)
            if reason is not None:
                violations.append(
                    f"{path}:{node.lineno}: bare `{CHECKPOINT_CALL}` for {reason} — "
                    f"raise through {HELPER_MODULE}.{HELPER_NAME}"
                )
    violations.extend(_helper_shape_violations(found, exempted, path, helper_module))
    return violations


def scan(roots: list[Path] | None = None) -> list[str]:
    """Scan ``src/shenbi`` (or the given roots) and return every violation."""
    targets = roots if roots is not None else DOMAIN
    violations: list[str] = []
    for root in targets:
        files = sorted(root.rglob("*.py")) if root.is_dir() else [root]
        for py in files:
            if not py.exists():
                continue
            violations.extend(
                scan_file(
                    py.read_text(encoding="utf-8"),
                    str(py),
                    helper_module=py.resolve() == HELPER_FILE,
                )
            )
    return violations


def enum_partition_problems() -> list[str]:
    """The allowlist plus the staging pair must cover CheckpointType exactly."""
    members = {m.name for m in CheckpointType}
    classified = NON_STAGING_TYPES | STAGING_TYPES
    if members == classified:
        return []
    return [
        "CheckpointType partition drifted: "
        f"unclassified={sorted(members - classified)} stale={sorted(classified - members)}"
    ]


def main(argv: list[str] | None = None) -> int:
    """Print every violation; exit 1 if any found."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args(list(argv) if argv is not None else None)
    violations = enum_partition_problems() + scan()
    for v in violations:
        print(v)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
```

Run: `uv run python tools/lint_staging_checkpoint_sites.py; echo "exit=$?"`
Expected: 恰 7 行违规、`exit=1`——六处裸调用 `src/shenbi/pipeline/chapter_loop.py:2699`、`:2735`（`step.checkpoint`）、`:4639`、`:4647`（`STATE_SETTLE`）、`src/shenbi/pipeline/cli.py:388`（`STATE_SETTLE`）、`:401`（`CHAPTER_MEMO`），加一行 `chapter_loop.py: expected exactly one `_raise_staging_checkpoint` definition, found 0`。行数不是 7 → 停下核对，不要继续。

- [ ] **Step 3: 接线 justfile**

在 `justfile` 的 `lint` recipe 里，`uv run python tools/lint_gate_status_comparisons.py` 一行之后加：

```
    uv run python tools/lint_staging_checkpoint_sites.py
```

- [ ] **Step 4: 实现 helper 并迁移五个站点**

4a. `chapter_loop.py`：在 `_mark_staged_for_checkpoint`（`:1947-1982`）之后新增：

```python
def _raise_staging_checkpoint(
    state: PipelineState,
    step: ChapterStep,
    chapter: int,
    project_dir: Path | str,
    *,
    checkpoint_type: CheckpointType | None = None,
    artifact: str | None = None,
    context: str | None = None,
) -> None:
    """Raise a checkpoint over a staging-bearing step AND mark its staged products.

    spec #121 T2: the only sanctioned way to raise STATE_SETTLE / CHAPTER_MEMO
    (or any ``step.checkpoint`` of a staging step). Pairing the raise with
    ``_mark_staged_for_checkpoint`` here makes the C30 R1 marking obligation
    structural — the two re-dispatch sites in cli.py used to raise without
    marking, so an exit cleanup wiped the redo products before the approve
    could commit them. ``tools/lint_staging_checkpoint_sites.py`` rejects
    bare ``set_checkpoint`` calls for these types.
    """
    cp_type = checkpoint_type if checkpoint_type is not None else step.checkpoint
    if cp_type is None:
        return
    set_checkpoint(state, cp_type, chapter=chapter, artifact=artifact, context=context)
    _mark_staged_for_checkpoint(Path(project_dir), step, chapter)
```

4b. `chapter_loop.py:2693-2707`（facts_ops 拒收分支）替换为：

```python
            if _rejection is not None:
                _raise_staging_checkpoint(
                    state,
                    step,
                    chapter,
                    project_dir,
                    artifact=(
                        resolve_chapter_path(step.output_path, chapter)
                        if step.output_path
                        else f"chapter-{chapter}/{step.name}"
                    ),
                    context=f"settle 双写 facts_ops 拒收：{_rejection}",
                )
                return True
```

4c. `chapter_loop.py:2729-2743` 替换为：

```python
        else:
            _raise_staging_checkpoint(
                state,
                step,
                chapter,
                project_dir,
                artifact=(
                    resolve_chapter_path(step.output_path, chapter)
                    if step.output_path
                    else f"chapter-{chapter}/{step.name}"
                ),
                context=f"Review {step.name} for chapter {chapter}",
            )
            return True
```

4d. `chapter_loop.py:4637-4655`（`if isinstance(_settle_outcome, str):` 起至 `return True`；`:4632-4636` 的 `settling_artifact` 赋值块保留）替换为：

```python
    _ctx = (
        f"settle 双写 facts_ops 拒收：{_settle_outcome}"
        if isinstance(_settle_outcome, str)
        else f"Review {settling_step.name} for chapter {chapter}"
    )
    _raise_staging_checkpoint(
        state,
        settling_step,
        chapter,
        project_dir,
        checkpoint_type=CheckpointType.STATE_SETTLE,
        artifact=settling_artifact,
        context=_ctx,
    )
    return True
```

4e. `cli.py`：在 `_re_dispatch_g4_must_fix`（`:201`）之前新增：

```python
def _redispatch_step(skill: str) -> ChapterStep:
    """The CHAPTER_STEPS entry a re-dispatch re-runs (for the staging-checkpoint helper)."""
    from shenbi.pipeline.chapter_loop import CHAPTER_STEPS

    return next(s for s in CHAPTER_STEPS if s.skill == skill)
```
并把模块顶部的 `from shenbi.pipeline.chapter_loop import chapter_sort_key` 改为 `from shenbi.pipeline.chapter_loop import ChapterStep, chapter_sort_key`。

4f. `cli.py:383-409` 替换为：

```python
            log.info("re_dispatch_ok", skill=skill)
            if skill == "shenbi-state-settling" and ch is not None:
                # The re-settled increments ride staging — re-raise the
                # settle checkpoint so the human reviews them (approve
                # commits; the orchestrate loop returns on the checkpoint).
                # spec #121 T2: raise through the helper so the staged
                # products are marked and survive the exit cleanup.
                from shenbi.pipeline.chapter_loop import _raise_staging_checkpoint  # pyright: ignore[reportPrivateUsage]

                _raise_staging_checkpoint(
                    state,
                    _redispatch_step(skill),
                    ch,
                    project_dir,
                    checkpoint_type=CheckpointType.STATE_SETTLE,
                    context=(
                        f"Re-settlement after chapter {ch} revision — review "
                        "the staged truth increments before the chapter closes"
                    ),
                )
            elif skill == "shenbi-chapter-planning" and ch is not None:
                # #53 mismatch-deferred memo redo: the re-planned memo rides
                # staging — without re-raising CHAPTER_MEMO it would be
                # orphaned with no commit gate.
                from shenbi.pipeline.chapter_loop import _raise_staging_checkpoint  # pyright: ignore[reportPrivateUsage]

                _raise_staging_checkpoint(
                    state,
                    _redispatch_step(skill),
                    ch,
                    project_dir,
                    context=(
                        f"Re-planned chapter {ch} after a review redo — review "
                        "the staged chapter plan before the chapter resumes"
                    ),
                )
```

- [ ] **Step 5: 跑 lint 与测试确认全绿**

Run:
```bash
uv run python tools/lint_staging_checkpoint_sites.py; echo "exit=$?"
uv run pytest tests/unit/tools/test_lint_staging_checkpoint_sites.py -q --no-cov
```
Expected: lint 无输出、`exit=0`；测试 `24 passed`

- [ ] **Step 6: 既有重派／暂存测试零改动通过**

Run: `uv run pytest tests/pipeline/test_staging_lifecycle.py tests/unit/pipeline/test_audit_routed_settle_redispatch.py tests/pipeline/test_checkpoint_chapter_mismatch_guard.py tests/unit/pipeline/test_queue_re_dispatch_gate.py tests/pipeline/test_review_reject.py -q --no-cov`
Expected: 全 passed

- [ ] **Step 7: 私有导入基线不变**

Run: `uv run python tools/lint_private_imports.py --check`
Expected: `private-import baseline OK`

- [ ] **Step 8: 提交（lint 与 helper 原子落地）**

```bash
git add tools/lint_staging_checkpoint_sites.py justfile src/shenbi/pipeline/chapter_loop.py src/shenbi/pipeline/cli.py tests/unit/tools/test_lint_staging_checkpoint_sites.py
git commit -m "fix(pipeline): spec #121 T2 升暂存承载检查点单一 helper＋AST 守卫"
```

---

### Task 6: T2 批准面两条告警（无暂存真相 WARN／孤儿清除 ERROR）

**复杂度: infra**（触 `pipeline/cli.py`）· **test_kind: tdd_red_green** · 测试层级 T1 · 协调者亲自实现。

**Files:**
- Modify: `src/shenbi/pipeline/cli.py`（`_commit_staging_for_checkpoint`：STATE_SETTLE 分支加 WARN；末尾清理前加孤儿 ERROR）
- Test: `tests/pipeline/test_staging_checkpoint_commit_alarms.py`（新建）

**Interfaces:**
- Consumes: `cmd_review(args: argparse.Namespace) -> int`（公开）；`mark_staging_checkpointed(project_dir: Path | str, targets: list[str]) -> None`、`staging_checkpointed_targets(project_dir: Path | str) -> set[str]`、`STAGING_DIR`（`shenbi.pipeline.checkpoint`，公开）
- Produces: 日志事件 `state_settle_no_staged_truth`（WARN；`chapter=`）、`staging_marked_orphans_cleared`（ERROR；`checkpoint=`、`chapter=`、`orphans=`）

- [ ] **Step 1: 写失败测试（红）**

新建 `tests/pipeline/test_staging_checkpoint_commit_alarms.py`：

```python
"""Spec #121 T2: approve-face alarms for staged products, via the public cmd_review seam."""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from shenbi.pipeline import cli
from shenbi.pipeline.checkpoint import mark_staging_checkpointed
from shenbi.pipeline.machine import save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType, PipelineState


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, object]]]:
    seen: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(cli.log, "warning", lambda event, **kw: seen.append((event, kw)))
    monkeypatch.setattr(cli.log, "error", lambda event, **kw: seen.append((event, kw)))
    return seen


def _events(seen: list[tuple[str, dict[str, object]]], name: str) -> list[dict[str, object]]:
    return [kw for ev, kw in seen if ev == name]


def _pending(project: Path, cp_type: CheckpointType) -> None:
    state = PipelineState.default(str(project))
    state.pending_checkpoint = CheckpointData(type=cp_type, chapter=1)
    save_state(project, state)


def _approve(project: Path) -> int:
    return cli.cmd_review(
        argparse.Namespace(
            project_dir=str(project), decision="approve", feedback=None, redo_steps=None
        )
    )


def _staged(project: Path, rel: str, text: str) -> None:
    p = project / "staging" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_state_settle_approve_without_staged_truth_warns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The settle approve that commits nothing used to be silent."""
    _pending(tmp_path, CheckpointType.STATE_SETTLE)
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    hits = _events(seen, "state_settle_no_staged_truth")
    assert hits and hits[0].get("chapter") == 1


def test_state_settle_approve_with_staged_truth_is_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pending(tmp_path, CheckpointType.STATE_SETTLE)
    _staged(
        tmp_path,
        "truth/current_state.md",
        "# state\n| 章节 | 位置 |\n| --- | --- |\n| 第 1 章 | 南仓 |\n",
    )
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    assert _events(seen, "state_settle_no_staged_truth") == []
    assert "南仓" in (tmp_path / "truth" / "current_state.md").read_text(encoding="utf-8")


def test_marked_orphan_cleared_on_approve_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A marked product owned by no pending checkpoint (the #125 multi-entry shape)
    is cleared with this approve — loudly.
    """
    _pending(tmp_path, CheckpointType.CHAPTER_MEMO)
    _staged(tmp_path, "plans/chapter-1-plan.md", "# 第1章 章节备忘\n")
    _staged(tmp_path, "truth/current_state.md", "# orphan\n")
    mark_staging_checkpointed(tmp_path, ["plans/chapter-1-plan.md", "truth/current_state.md"])
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    hits = _events(seen, "staging_marked_orphans_cleared")
    assert len(hits) == 1 and hits[0]["orphans"] == ["truth/current_state.md"]
    assert (tmp_path / "plans" / "chapter-1-plan.md").exists()
    assert not (tmp_path / "staging" / "truth" / "current_state.md").exists()


def test_no_orphan_no_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _pending(tmp_path, CheckpointType.CHAPTER_MEMO)
    _staged(tmp_path, "plans/chapter-1-plan.md", "# 第1章 章节备忘\n")
    mark_staging_checkpointed(tmp_path, ["plans/chapter-1-plan.md"])
    seen = _spy(monkeypatch)
    assert _approve(tmp_path) == 0
    assert _events(seen, "staging_marked_orphans_cleared") == []
```

Run: `uv run pytest tests/pipeline/test_staging_checkpoint_commit_alarms.py -q --no-cov`
Expected: `2 failed, 2 passed`——红：`…without_staged_truth_warns`（无事件）、`…orphan_cleared_on_approve_errors`（无事件）

- [ ] **Step 2: 实现两条告警**

2a. `cli.py` 的 `_commit_staging_for_checkpoint`（自 `:749` 起）里 `elif cp.type in (CheckpointType.STATE_SETTLE, CheckpointType.PER_CHAPTER):` 分支改为。注意该分支头在文件里出现两次：改的是**第二处**（`:759`，本函数内）；第一处（`:701`）在 `_checkpoint_staging_targets`，其 `targets` 语义不同，改错会 `NameError`：

```python
    elif cp.type in (CheckpointType.STATE_SETTLE, CheckpointType.PER_CHAPTER):
        # I3: glob all staged truth files rather than hardcoding one.
        from shenbi.pipeline.checkpoint import STAGING_DIR

        staging_truth = project_dir / STAGING_DIR / "truth"
        if staging_truth.is_dir():
            targets = [f"truth/{p.name}" for p in sorted(staging_truth.glob("*.md"))]
            if not targets and cp.type == CheckpointType.PER_CHAPTER:
                # #39 observability: a per-chapter approve normally commits
                # staged truth; finding none after a settle ran is the smoke
                # of a silent-loss wipe.
                log.warning("per_chapter_no_staged_truth", chapter=cp.chapter)
        else:
            targets = []
            if cp.type == CheckpointType.PER_CHAPTER:
                log.warning("per_chapter_no_staged_truth", chapter=cp.chapter)
        if not targets and cp.type == CheckpointType.STATE_SETTLE:
            # spec #121 T2: the same smoke on the settle approve — the loss
            # this batch fixes (unmarked redo products wiped by an exit
            # cleanup) used to commit an empty set with no signal.
            log.warning("state_settle_no_staged_truth", chapter=cp.chapter)
```

**该块之后，原分支内的 spec #80 T8 尾段（cli.py:775-786）原样保留**：`# spec #80 T8 settle 双写` 注释、`from shenbi.facts.settle_ops import apply_sidecar_ops`、`settle_sidecars = staged_decisions_targets(project_dir, "shenbi-state-settling", cp.chapter)`、`targets += settle_sidecars`、`apply_sidecar_ops(...)`。本块只替换 glob if/else 段并紧接其后新增 settle WARN——照块整支替换会静默丢掉 approve 时的 sidecar 提交与 facts_ops 落库（Task 6 Step 4 的既有测试可兜住，但不要依赖兜底）。

2b. 同函数末尾的 `# Clear staging dir regardless …` 块改为：

```python
    # spec #121 T2: marked products owned by no pending checkpoint (a
    # multi-entry re-dispatch batch lets the later checkpoint overwrite the
    # earlier one — spec #125) used to vanish silently with this clear. The
    # file-exists clause matters: commit_staging raises on a missing target
    # before its own unmark runs, so a stale mark alone is not an orphan.
    from shenbi.pipeline.checkpoint import STAGING_DIR, staging_checkpointed_targets

    orphans = sorted(
        t
        for t in staging_checkpointed_targets(project_dir).difference(targets)
        if (project_dir / STAGING_DIR / t).is_file()
    )
    if orphans:
        log.error(
            "staging_marked_orphans_cleared",
            checkpoint=cp.type.value,
            chapter=cp.chapter,
            orphans=orphans,
        )

    # Clear staging dir regardless (remove any remaining staged files).
    from shenbi.pipeline.checkpoint import clear_staging

    clear_staging(project_dir)
```

- [ ] **Step 3: 跑测试确认全绿**

Run: `uv run pytest tests/pipeline/test_staging_checkpoint_commit_alarms.py -q --no-cov`
Expected: `4 passed`

- [ ] **Step 4: 既有提交面测试零改动通过**

Run: `uv run pytest tests/pipeline/test_staging_lifecycle.py tests/unit/pipeline/test_checkpoint_scope_symmetry.py tests/unit/facts/test_settle_ops.py tests/unit/pipeline/test_cli.py -q --no-cov`
Expected: 全 passed

- [ ] **Step 5: 提交**

```bash
git add src/shenbi/pipeline/cli.py tests/pipeline/test_staging_checkpoint_commit_alarms.py
git commit -m "fix(pipeline): spec #121 T2 批准面两条告警（无暂存真相 WARN／孤儿清除 ERROR）"
```

---

### Task 7: T2 整链回归 2×2（两段式子进程）

**复杂度: infra**（新增子进程驱动与集成测试）· **test_kind: regression_guard** · 测试层级 T2 · 协调者亲自实现。
钩子未启动两格是对照（修前即绿）；钩子已启动两格承担必红性——撤掉 helper 的标记即红。

**Files:**
- Create: `tests/support/redispatch_exit_driver.py`
- Create: `tests/pipeline/test_redispatch_exit_cleanup_chain.py`

**Interfaces:**
- Consumes: `cmd_next(args: argparse.Namespace) -> int`、`cmd_review(args: argparse.Namespace) -> int`、`run_gate_g4`（`shenbi.pipeline.cli`，公开）；`register_emergency_handlers(project_dir: Path, state: PipelineState) -> None`（`shenbi.pipeline.crash_recovery`，公开）；`dispatch_skill`、`DispatchResult(success: bool, returncode: int, stdout: str, stderr: str)`（`shenbi.pipeline.dispatch_helper`，公开）；`load_state`、`save_state`（`shenbi.pipeline.machine`，公开）；`PipelineState.default(project_dir: str) -> PipelineState`、`CheckpointData`、`CheckpointType`、`PipelinePhase`

- [ ] **Step 1: 写子进程驱动**

新建 `tests/support/redispatch_exit_driver.py`：

```python
"""Subprocess driver for the re-dispatch / exit-cleanup / approve chain (spec #121 T2).

The cleanup under test is the atexit hook ``register_emergency_handlers``
installs, so the scene must run in a child interpreter that exits on its own.

- ``run``: stub the two PUBLIC seams — ``dispatch_skill`` writes a minimal real
  staged product carrying the marker; ``run_gate_g4`` is stubbed only for the
  memo entry — execute the queue via ``cmd_next``. With ``hook=on`` the exit
  handlers are registered AFTER ``cmd_next`` using the state reloaded from
  disk: registering a stale in-memory state would write it back at exit and
  clobber the checkpoint ``cmd_next`` just raised.
- ``review``: approve the pending checkpoint via ``cmd_review``.

Usage:
    python redispatch_exit_driver.py run <project_dir> <settle|memo> <hook:on|hook:off> <marker>
    python redispatch_exit_driver.py review <project_dir>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_CURRENT_STATE_STAGED = (
    "| 章节 | 位置 | 时间锚 | 主角处境 | 势力态势 | 待处理压力 |\n"
    "| ---- | ---- | ------ | -------- | -------- | ---------- |\n"
    "| 第 1 章 | 南仓 | 第1日 | 入仓 | 平稳 | {marker} |\n"
)


def _run(args: argparse.Namespace) -> int:
    project = Path(args.project_dir)
    from shenbi.logging import configure_logging

    configure_logging()
    from shenbi.pipeline import cli, crash_recovery, dispatch_helper
    from shenbi.pipeline.machine import load_state

    def fake_dispatch(skill: str, project_dir: str, prompt: str, **kwargs: object) -> object:
        pd = Path(project_dir)
        if skill == "shenbi-state-settling":
            (pd / "staging" / "truth").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "truth" / "current_state.md").write_text(
                _CURRENT_STATE_STAGED.format(marker=args.marker), encoding="utf-8"
            )
        else:
            (pd / "staging" / "plans").mkdir(parents=True, exist_ok=True)
            (pd / "staging" / "plans" / "chapter-1-plan.md").write_text(
                f"# 第1章 章节备忘\n\n{args.marker}\n", encoding="utf-8"
            )
        return dispatch_helper.DispatchResult(True, 0, "", "")

    dispatch_helper.dispatch_skill = fake_dispatch  # type: ignore[assignment]
    if args.entry == "memo":
        cli.run_gate_g4 = lambda *a, **k: {"status": "PASS", "must_fix": []}  # type: ignore[assignment]
    rc = cli.cmd_next(argparse.Namespace(project_dir=str(project)))
    if args.hook == "hook:on":
        crash_recovery.register_emergency_handlers(project, load_state(project))
    return rc


def _review(args: argparse.Namespace) -> int:
    from shenbi.logging import configure_logging

    configure_logging()
    from shenbi.pipeline import cli

    return cli.cmd_review(
        argparse.Namespace(
            project_dir=str(args.project_dir), decision="approve", feedback=None, redo_steps=None
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("project_dir")
    run_p.add_argument("entry", choices=["settle", "memo"])
    run_p.add_argument("hook", choices=["hook:on", "hook:off"])
    run_p.add_argument("marker")
    review_p = sub.add_parser("review")
    review_p.add_argument("project_dir")
    args = parser.parse_args(argv)
    return _run(args) if args.mode == "run" else _review(args)


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: 写整链测试**

新建 `tests/pipeline/test_redispatch_exit_cleanup_chain.py`：

```python
"""Spec #121 T2: re-dispatch / exit cleanup / approve chain (2 entries x hook on/off).

The loss this pins: a re-dispatch raises STATE_SETTLE / CHAPTER_MEMO over
staged products; the atexit cleanup (registered when the process ran a
chapter's step 0 earlier) keeps only marked products; without the mark the
redo products are wiped before the approve, which then commits nothing and
still returns ok. Hook-off cells are the controls; the hook-on cells go red
the moment the marking is missing.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from shenbi.pipeline.machine import load_state, save_state
from shenbi.pipeline.state import CheckpointData, CheckpointType, PipelinePhase, PipelineState

DRIVER = Path(__file__).resolve().parents[1] / "support" / "redispatch_exit_driver.py"
MARKER = "spec121-redo-marker"
ENTRIES: dict[str, tuple[dict[str, Any], CheckpointType, str, str]] = {
    "settle": (
        {
            "skill": "shenbi-state-settling",
            "checkpoint_type": "per-chapter",
            "chapter": 1,
            "feedback": "Re-settle after revision",
        },
        CheckpointType.STATE_SETTLE,
        "truth/current_state.md",
        "staging/truth/current_state.md",
    ),
    "memo": (
        {
            "skill": "shenbi-chapter-planning",
            "checkpoint_type": "chapter-memo",
            "chapter": 1,
            "feedback": "Re-plan after review redo",
        },
        CheckpointType.CHAPTER_MEMO,
        "plans/chapter-1-plan.md",
        "staging/plans/chapter-1-plan.md",
    ),
}


def _seed(project: Path, entry: dict[str, Any]) -> None:
    (project / "chapters").mkdir()
    (project / "chapters" / "chapter-1.md").write_text("# Chapter 1\n正文\n", encoding="utf-8")
    state = PipelineState.default(str(project))
    state.phase = PipelinePhase.CHAPTER_LOOP
    state.chapter_loop.current_chapter = 2
    state.chapter_loop.step_index = 0
    state.pending_checkpoint = CheckpointData(type=CheckpointType.NONE)
    state.pending_re_dispatches = [entry]
    save_state(project, state)


def _driver(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(DRIVER), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


@pytest.mark.parametrize("hook", ["hook:on", "hook:off"])
@pytest.mark.parametrize("entry_name", ["settle", "memo"])
def test_redo_products_survive_exit_cleanup_and_commit(
    tmp_path: Path, hook: str, entry_name: str
) -> None:
    entry, cp_type, live_rel, staged_rel = ENTRIES[entry_name]
    _seed(tmp_path, entry)

    run = _driver("run", str(tmp_path), entry_name, hook, MARKER)
    assert run.returncode == 0, run.stderr
    assert load_state(tmp_path).pending_checkpoint.type == cp_type
    staged = tmp_path / staged_rel
    assert staged.exists(), f"exit cleanup wiped the redo product ({entry_name}, {hook})"
    assert MARKER in staged.read_text(encoding="utf-8")

    review = _driver("review", str(tmp_path))
    assert review.returncode == 0, review.stderr
    assert MARKER in (tmp_path / live_rel).read_text(encoding="utf-8")
```

- [ ] **Step 3: 跑测试**

Run: `uv run pytest tests/pipeline/test_redispatch_exit_cleanup_chain.py -q --no-cov`
Expected: `4 passed`

若钩子未启动格也红：多半是 `cmd_next` 在子进程里的前置条件没满足（看 `run.stderr` 的 structlog 行）；按报错补齐 `_seed`，不得打桩私有名。

- [ ] **Step 4: 私有导入基线不变**

Run: `uv run python tools/lint_private_imports.py --check`
Expected: `private-import baseline OK`

- [ ] **Step 5: 提交**

```bash
git add tests/support/redispatch_exit_driver.py tests/pipeline/test_redispatch_exit_cleanup_chain.py
git commit -m "test(pipeline): spec #121 T2 重派→退出清理→批准整链回归 2×2"
```

---

## 阶段 7 的回撤验证（回归红绿回撤；每项四步输出全贴 progress.md）

- **T3**：`git checkout 7292b2d1 -- src/shenbi/gates/g4/state_settling.py` → `uv run pytest tests/unit/gates/g4/test_spec121_hooks_own_chapter.py -q --no-cov` → Expected `4 failed, 7 passed` → `git checkout HEAD -- src/shenbi/gates/g4/state_settling.py` → `11 passed`。
- **T1**：`git checkout 7292b2d1 -- src/shenbi/pipeline/dispatch_helper.py` → `uv run pytest tests/unit/pipeline/test_settle_total_budget.py tests/unit/pipeline/test_settle_budget_pin_replay.py -q --no-cov` → Expected `9 failed, 6 passed` → 复原 → `15 passed`。
- **T2**：把 `cli.py` 两处 `_raise_staging_checkpoint(` 调用**整支还原为 Task 5 替换前的原形**（`set_checkpoint(state, CheckpointType.X, chapter=ch, context=…)`——两函数实参形状不同，只改函数名不改实参会使四格全 TypeError、控制格也红，无法判读必红性；AST lint 同步报红——预期内）→ `uv run pytest tests/pipeline/test_redispatch_exit_cleanup_chain.py -q --no-cov` → Expected `2 failed, 2 passed`（钩子已启动两格红）→ 复原 → `4 passed`、lint `exit=0`。

## Self-Review（writing-plans 自查）

- **Spec coverage**：T3（豁免谓词／标签语法／`project_dir` 穿参／正负例／首派金样／判据）→ Task 1–2；T1（保留集／帕累托判定／短路／平尾规则／测试／回放／报告／注释更正／验收 2）→ Task 3–4；T2（helper／五站点／AST 守卫／两条告警／helper 性质测试／整链 2×2／测试纪律）→ Task 5–7。验收 3 → Task 2 Step 6；验收 4 随用户令，不在 plan。
- **Placeholder scan**：无 TBD；两处带条件的步骤（Task 3 Step 3、Task 4 Step 6）给出了具体判别与具体处置。
- **Type consistency**：`_raise_staging_checkpoint`、`_redispatch_step`、`_BudgetPass`、`_degrade_to_budget`、`_declared_pin_targets`、`_matching_pin_paths`、`_hooks_exempt_chapters`、lint 的 `scan`／`scan_file`／`enum_partition_problems` 在各 task 的 Interfaces 与代码块中签名一致。
- **夹具算术**：T1 六个结构型用例的体量区间已在 HEAD 上用公开缝实测校准（`/tmp/sdd121-verify/t1_calib.py`）；平尾回退用例的现状结果哈希在未改动的执法上采集（三次试验一致、不含 tmp 路径）；T3 两个首派金样世界已在 HEAD 上预探为 `PASS`、钩子面零项。
- **整份 plan 干跑**（`/tmp/sdd121-dryrun/run_dryrun.zsh`，仓库零改动）：从 plan 抽出 33 个代码块重建测试与补丁源树——T3 在 HEAD `4 failed, 7 passed` → 补丁后 `11 passed`；T1 `9 failed, 6 passed` → `15 passed`；T2 `4 failed, 4 passed` → `8 passed`；AST lint 在 HEAD 7 行 → 补丁后 0 行、把 `cli.py` 第一处 helper 调用改回裸 `set_checkpoint` 即被 lint 抓到。spec r2.5 同步后、以及阶段 5 首审修复（00266 腿、`_BUDGET_RESERVE_CHARS` 单源、报告脚本任务段锚）后各复跑一次，全部计数不变。
- **整仓门禁彩排**（`/tmp/sdd121-dryrun/lint_copy.zsh`：仓库副本叠加补丁源＋新文件＋夹具＋justfile 行）：`just lint` 的 34 条工具全部 `exit=0`（含章号单源 lint、私有导入基线 `169 current <= 170 baseline`、新 AST lint 对补丁树 0 行）；整仓 `ruff check`／`ruff format --check` 全过（含本 plan 的 Python 代码块——`ruff format` 会检查 Markdown 代码块，故代码块去缩进后须是规范形）；`tests/unit/tools` `365 passed`（新 lint 的 24 条含 clean-tree／wired／helper-lives）；basedpyright strict 全项目 `0 errors`、mypy strict `221 source files` 无问题；既有 `tests/pipeline`／`tests/unit/pipeline`／`tests/unit/tools`／`tests/unit/gates` 套件在补丁前后同为 `4063 passed, 7 skipped, 2 xfailed`。未彩排的面（测试两腿＋覆盖率、docs 站点构建、生成器漂移门）留给阶段 7 的 `just check`。
