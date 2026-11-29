"""Spec #95 T3③: settle-exclusive total char budget at the assembly exit.

72k chars (≈60k tokens @0.83 measured) with disclosed truncation + WARN above budget;
hard floor 40k raises (cannot carry the incremental contract); the in-function
assertion pins budget-path + disclosure co-occurrence.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import pytest

import shenbi.pipeline.dispatch_helper as dh
from tests.unit.pipeline.test_read_extractors_slicing import _settle_project


def _inflate(project: Path, rel: str, filler_lines: int) -> None:
    f = project / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    pad = "\n".join(f"| 第 {n} 章 | {'x' * 80} | 填充行 n{n} |" for n in range(filler_lines))
    f.write_text(f.read_text(encoding="utf-8") + "\n" + pad + "\n", encoding="utf-8")


def _capture_warnings(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    warned: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(dh.log, "warning", lambda event, **kw: warned.append((event, kw)))
    return warned


def _events(warned: list[tuple[str, dict[str, Any]]], name: str) -> list[dict[str, Any]]:
    return [kw for ev, kw in warned if ev == name]


#: 时钟行归一（与回放测试同一正则）
_CLOCK_RE = re.compile(r"Current time \(UTC\): [^\n]+")
#: 改前在未改动的执法（src == 7292b2d1）上对平尾回退用例的同一夹具采集的现状结果
#: （两章填充 5800——6200 会让 raw 总量 130,160 > 128K，旧 `_budgeted_truncate` 先截审计；
#: 那条路径归 spec #111 T3，不钉进本哈希）
_HEAD_TAIL_HASH = "40a0a581222fc074879231fde1501afb863bc6f30296c93e6bb1570ac705bfaf"


def test_over_budget_truncates_with_disclosure_and_warn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _settle_project(tmp_path)
    # 推高总量 >72k：三份 full-read 面各顶 32k per-file 帽（audits/正文/matrix
    # fulltext 回退——cast 不命中），组装 ~100k 触发总预算路径
    (project / "audits" / "chapter-57-foreshadowing.md").write_text(
        "触及 MH02。" + "填充" * 20000, encoding="utf-8"
    )
    (project / "chapters" / "chapter-57.md").write_text(
        "# 第57章\n\n" + "正文填充。" * 12000, encoding="utf-8"
    )
    (project / "truth" / "character_matrix.md").write_text(
        (project / "truth" / "character_matrix.md").read_text(encoding="utf-8")
        + "\n"
        + "\n".join(f"| 路人{n} | 路人{n + 1} | 擦肩 | 无 | 第 {n} 章 |" for n in range(3000)),
        encoding="utf-8",
    )
    warned: list[str] = []
    monkeypatch.setattr(dh.log, "warning", lambda event, **kw: warned.append(event))
    _, user_prompt, _, _, _ = dh.build_skill_prompt(
        "shenbi-state-settling", project, "settle ch57", chapter=57
    )
    assert len(user_prompt) <= 72_000 + 400, len(user_prompt)
    # audit-T9 I2: 下界——体量必须保住（容差=单个可弃面粒度 ~31k）
    assert len(user_prompt) >= 72_000 - 33_000, len(user_prompt)
    # 披露必然在场：整面省略行（面降级）或顶部【截断告知】（平尾）
    assert ("【截断告知】" in user_prompt) or ("【预算省略】" in user_prompt)
    assert "settle_budget_degraded" in warned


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


def test_floor_only_inside_enforcement_path(tmp_path: Path) -> None:
    """audit-T9 C2: healthy windowed small assemblies must NOT raise.

    Five chapter-keyed tables at ~54k raw each (recent_increments keeps the
    last 3 rows): raw_total >40k while assembly <40k — the old floor
    misfire shape; it must now return normally (floor lives inside the
    enforcement branch only).
    """
    project = _settle_project(tmp_path)
    big_rows = "\n".join(f"| 第 {n} 章 | {'y' * 80} | {'z' * 40} |" for n in range(1, 600))
    for name, header in (
        ("current_state.md", "| 章节 | 位置 | 时间锚 |"),
        ("particle_ledger.md", "| 章节 | 变动项 | 收支 |"),
        ("emotional_arcs.md", "| 章节 | 角色 | 本章情感弧线 |"),
        ("subplot_board.md", "| 章节 | 支线 | 起始章 |"),
        (
            "chapter_summaries.md",
            "| 章节 | 一句话事件 | 出场角色 | 推进的支线 | 新增／回收伏笔 | 结尾钩子 |",
        ),
    ):
        ncols = header.count("|") - 1
        row = "| 第 1 章 | " + " | ".join("d" * 20 for _ in range(ncols - 1)) + " |"
        (project / "truth" / name).write_text(
            f"---\ntype: truth\n---\n\n# {name}\n\n{header}\n|{'---|' * ncols}\n{big_rows}\n{row}\n",
            encoding="utf-8",
        )
    _, user_prompt, _, _, _ = dh.build_skill_prompt(
        "shenbi-state-settling", project, "settle ch57", chapter=57
    )
    assert len(user_prompt) < 40_000  # the healthy-windowed premise shape
    # not raising is the pass condition


def test_normal_project_within_budget_no_disclosure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _settle_project(tmp_path)
    warned: list[str] = []
    monkeypatch.setattr(dh.log, "warning", lambda event, **kw: warned.append(event))
    _, user_prompt, _, _, _ = dh.build_skill_prompt(
        "shenbi-state-settling", project, "settle ch57", chapter=57
    )
    assert "【截断告知】" not in user_prompt
    assert "settle_budget_degraded" not in [w for w in warned if w == "settle_budget_degraded"]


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
    # 5800 per chapter keeps the raw total under the legacy 128K cap, so the pinned
    # hash below covers the layered enforcement alone (6200 reaches 130,160 and lets
    # _budgeted_truncate trim the audit first — a path owned by spec #111 T3).
    for n in (57, 58):
        (project / "chapters" / f"chapter-{n}.md").write_text(
            f"# 第{n}章\n\n" + "正文填充。" * 5800, encoding="utf-8"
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


_DROPPABLE_TRUTH_FACES = (
    "volume_summaries.md",
    "particle_ledger.md",
    "emotional_arcs.md",
    "subplot_board.md",
    "chapter_summaries.md",
    "character_matrix.md",
)


def _leave_audit_the_only_droppable_face(project: Path) -> None:
    """Remove every tier-3..6 truth face: the audit is then the one droppable block."""
    for name in _DROPPABLE_TRUTH_FACES:
        (project / "truth" / name).unlink()


def test_pin_abandoned_when_only_the_pinned_pass_needs_a_tail_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default budget: the base pass drops the audit alone and lands under budget
    with no tail cut; the pinned pass has nothing else to drop and is still over
    budget, so it needs a tail cut — abandoned by the "both passes need no tail"
    clause (a kept block never enters a tail cut).
    """
    project = _settle_project(tmp_path)
    _leave_audit_the_only_droppable_face(project)
    (project / "audits" / "chapter-57-foreshadowing.md").write_text(
        "触及 MH02。" + "甲" * 8_000, encoding="utf-8"
    )
    for n, filler in ((57, 6400), (58, 11800)):
        (project / "chapters" / f"chapter-{n}.md").write_text(
            f"# 第{n}章\n\n" + "正文填充。" * filler, encoding="utf-8"
        )
    warned = _capture_warnings(monkeypatch)
    user_prompt = _settle(project)
    (abandoned,) = _events(warned, "settle_budget_pin_abandoned")
    assert abandoned["extra_faces"] == []
    assert abandoned["extra_tail_chars"] > 0
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["dropped_faces"] == ["audits/chapter-57-foreshadowing.md"]
    assert degraded["tail_dropped_chars"] == 0  # base pass: face drop only, no tail
    assert degraded["pinned_faces"] == []
    assert "触及 MH02。" not in user_prompt


def test_abandoned_extra_tail_chars_clamped_at_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cross-face floor shape: keeping the audit lets the pinned pass drop the big
    prop registry and land under budget with no tail cut, while the base pass
    (audit dropped first) is stopped by the hard floor and needs one — the raw
    T1 - T0 is negative, the payload is clamped at 0 (spec r2.5).
    """
    monkeypatch.setattr(dh, "SKILL_TOTAL_CHAR_BUDGET", {"shenbi-state-settling": 50_000})
    project = _settle_project(tmp_path)
    _over_budget_world(project, audit=16_000, chapter_filler=0)
    (project / "truth" / "name_registry.md").unlink()
    (project / "chapters" / "chapter-58.md").write_text(
        "# 第58章\n\n" + "正文填充。" * 3300, encoding="utf-8"
    )
    warned = _capture_warnings(monkeypatch)
    _settle(project)
    (abandoned,) = _events(warned, "settle_budget_pin_abandoned")
    assert abandoned["extra_tail_chars"] == 0
    assert abandoned["extra_faces"] == ["truth/prop_registry.md"]
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["tail_dropped_chars"] > 0


def test_no_abandonment_event_in_the_floor_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N3 floor window: the base pass cannot drop the audit without breaking the
    hard floor, so both passes come out byte-identical — nothing to adopt and
    nothing to abandon (degraded once, no abandoned event, no pinned faces).
    """
    monkeypatch.setattr(dh, "SKILL_TOTAL_CHAR_BUDGET", {"shenbi-state-settling": 50_000})
    project = _settle_project(tmp_path)
    _leave_audit_the_only_droppable_face(project)
    (project / "audits" / "chapter-57-foreshadowing.md").write_text(
        "触及 MH02。" + "甲" * 16_000, encoding="utf-8"
    )
    (project / "chapters" / "chapter-57.md").write_text(
        "# 第57章\n\n" + "正文填充。" * 6200, encoding="utf-8"
    )
    warned = _capture_warnings(monkeypatch)
    _settle(project)
    assert _events(warned, "settle_budget_pin_abandoned") == []
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["dropped_faces"] == []
    assert degraded["pinned_faces"] == []
    assert degraded["tail_dropped_chars"] > 0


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


def test_glob_declared_audit_still_warns_when_no_block_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A glob-form audits/ read expands in the read loop but reaches the pin
    set as a literal pattern — it can never equal a block path, so the pin
    must stay loud (zero-match WARN), not skip silently (audit-T4 I1; spec
    :112 的 glob/聚合括注).
    """
    from shenbi.contracts.loader import load_contract

    real_loader = load_contract
    real = real_loader("shenbi-state-settling")
    globbed = {**real, "reads": ["audits/chapter-*-foreshadowing.md"]}
    monkeypatch.setattr(
        "shenbi.contracts.loader.load_contract",
        lambda skill: globbed if skill == "shenbi-state-settling" else real_loader(skill),
    )
    project = _settle_project(tmp_path)
    (project / "audits").mkdir(exist_ok=True)
    for n in (55, 56, 57):  # glob 展开 3 块 ×25K ≈ 75K——仅靠 glob 读即超预算
        (project / "audits" / f"chapter-{n}-foreshadowing.md").write_text(
            "触及 MH02。" + "甲" * 25_000, encoding="utf-8"
        )
    warned = _capture_warnings(monkeypatch)
    user_prompt = _settle(project)
    (no_match,) = _events(warned, "settle_budget_pin_no_match")
    assert no_match["pin_targets"] == ["audits/chapter-*-foreshadowing.md"]
    (degraded,) = _events(warned, "settle_budget_degraded")
    assert degraded["pinned_faces"] == []
    assert len(user_prompt) <= 72_400
