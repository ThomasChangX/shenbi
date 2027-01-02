"""07 号票（验收标准 7）：facts 三维的性质测试。

- props：DESTROYED 终态闭包——任意 op 序列下，destroy 成功后一切后续
  op 被拒收，终态不被违反。
- counters：带符号有界计数器——被接受的 op 落一条台账且余额恒在声明界
  内；被拒收的 op 不改值也不加台账（原子性）。
- identity 播种：任意角色卡集合下，叙事名唯一、主角旗标至多一个、重复
  播种幂等（M3 修复的-properties 面）。
- replay_skip：多重集幂等语义——批内第 i 个同指纹 op 被跳 ⇔ log 已持有
  多于 i 个同指纹条目；跳过数恰为 max(0, 批量 - 已记量)。

G0.9 注：facts 态与角色卡均为测试内构造的结构性输入（spec §3 豁免面）。
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from shenbi.exceptions import FactsOpRejectedError
from shenbi.facts.enums import FactsDim, PropOp, PropStatus
from shenbi.facts.schemas import FACTS_SCHEMA, FactsFile, PropTransferEvent
from shenbi.facts.store import (
    COUNTER_REPLAY_KEYS,
    apply_counter_op,
    apply_prop_op,
    replay_skip,
    seed_empty,
    seed_identity_from_cards,
)
from tools.facts_backfill import IDENTITY_KEY

# ── props：DESTROYED 终态闭包 ─────────────────────────────────────────────

_ACTORS = ["", "那罕", "帖木哥"]

_op_plan = st.tuples(
    st.sampled_from([op.value for op in PropOp]),
    st.sampled_from(_ACTORS),
    st.sampled_from(_ACTORS),
    st.integers(min_value=1, max_value=6),
)


def _empty_props() -> FactsFile:
    return FactsFile.model_validate(
        {"$schema": FACTS_SCHEMA, "dim": FactsDim.PROPS, "facts": {}, "ops_log": []}
    )


@given(st.lists(_op_plan, min_size=1, max_size=30))
@settings(max_examples=200, deadline=None)
def test_destroy_is_terminal_under_arbitrary_op_sequences(
    ops: list[tuple[str, str, str, int]],
) -> None:
    """Destroy 成功之后，同一实体的一切后续 op 都被拒收（终态闭包）。"""
    file = _empty_props()
    destroyed_at: int | None = None
    for idx, (op, frm, to, ch) in enumerate(ops):
        ev = PropTransferEvent.model_validate(
            {
                "op": op,
                "prop": "骨哨",
                "from": frm,
                "to": to,
                "chapter": ch,
                "evidence": "探针",
            }
        )
        if destroyed_at is not None:
            try:
                apply_prop_op(file, ev)
            except FactsOpRejectedError:
                continue
            raise AssertionError(f"op accepted after destroy at {idx}: {op}")
        try:
            file = apply_prop_op(file, ev)
        except FactsOpRejectedError:
            continue
        if op == PropOp.DESTROY.value:
            destroyed_at = idx
    if destroyed_at is not None:
        fact = file.props()["骨哨"]
        assert fact.status is PropStatus.DESTROYED


# ── counters：带符号有界 + 台账原子性 ────────────────────────────────────

_bound = st.integers(min_value=-6, max_value=6)
_signed = st.integers(min_value=-4, max_value=4)
_count_ops = st.lists(
    st.tuples(st.sampled_from(["increment", "adjust"]), st.integers(min_value=1, max_value=4)),
    min_size=0,
    max_size=24,
)


@given(_bound, _bound, _count_ops)
@settings(max_examples=200, deadline=None)
def test_counter_ops_respect_bounds_and_ledger_atomicity(
    lo: int, hi: int, ops: list[tuple[str, int]]
) -> None:
    """被接受的 op：余额在 [min, max] 内、恰落一条 balance==value 台账；
    被拒收的 op：值与台账均不动（原子性）。
    """
    min_value, max_value = min(lo, hi), max(lo, hi)
    file = FactsFile.model_validate(
        {"$schema": FACTS_SCHEMA, "dim": FactsDim.COUNTERS, "facts": {}, "ops_log": []}
    )
    seed_delta = min(max(0, min_value), max_value)  # 种子值夹进界内（set 同受校验）
    file = apply_counter_op(
        file,
        "签数",
        "set",
        delta=seed_delta,
        chapter=0,
        min_value=min_value,
        max_value=max_value,
    )
    fact = file.counters()["签数"]
    assert len(fact.entries) == 1
    for op, raw in ops:
        before_value = fact.value
        before_entries = len(fact.entries)
        delta = raw if op == "adjust" else max(raw, 1)
        try:
            file = apply_counter_op(file, "签数", op, delta=delta, chapter=3)
        except FactsOpRejectedError:  # 越界拒收：值与台账都必须原样
            assert fact.value == before_value, (op, delta)
            assert len(fact.entries) == before_entries, (op, delta)
            continue
        fact = file.counters()["签数"]
        assert min_value <= fact.value <= max_value, (op, delta, fact.value)
        assert len(fact.entries) == before_entries + 1
        assert fact.entries[-1].balance == fact.value
        assert fact.entries[-1].delta == delta
        assert fact.entries[-1].chapter == 3


# ── identity 播种：叙事名唯一 / 主角旗标至多一个 / 幂等 ──────────────────

_NAMES = ["那罕", "帖木哥", "林晚", "书吏", ""]
_ROLES = ["protagonist", "major", "minor"]

_card_plan = st.lists(
    st.tuples(
        st.sampled_from(["protagonist.md", "major/a.md", "major/b.md", "minor/c.md"]),
        st.sampled_from(_NAMES),
        st.sampled_from(_ROLES),
    ),
    min_size=0,
    max_size=6,
    unique_by=lambda card: card[0],  # 一个路径一张卡（后写不覆盖前写）
)


def _seed_cards(base: Path, cards: list[tuple[str, str, str]]) -> None:
    for rel, name, role in cards:
        path = base / "characters" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\nname: {name}\nrole: {role}\n---\n\n# 人物\n", encoding="utf-8")


@given(_card_plan)
@settings(max_examples=100, deadline=None)
def test_seed_identity_invariants(cards: list[tuple[str, str, str]]) -> None:
    """任意角色卡集合：叙事名唯一、主角旗标至多一个、重复播种幂等。"""
    with tempfile.TemporaryDirectory() as raw:
        base = Path(raw)
        seed_empty(base)
        _seed_cards(base, cards)
        seed_identity_from_cards(base)
        file = base / "truth" / "facts" / "identity.json"
        first = json.loads(file.read_text(encoding="utf-8"))
        seed_identity_from_cards(base)  # 幂等：重播不改盘
        assert json.loads(file.read_text(encoding="utf-8")) == first
        facts = first["facts"]
        names = [f["narration_name"] for f in facts.values()]
        assert len(names) == len(set(names)), names  # 叙事名唯一（无平行实体）
        assert sum(1 for f in facts.values() if f.get("is_protagonist")) <= 1
        assert len(facts) == len({f.get("entity_id") for f in facts.values()})
        if any(rel == "protagonist.md" and name for rel, name, _role in cards):
            assert IDENTITY_KEY in facts  # 主角卡 ⇒ 约定主角键建档


# ── replay_skip：多重集幂等语义 ──────────────────────────────────────────

_logged = st.integers(min_value=0, max_value=4)
_batched = st.integers(min_value=0, max_value=5)


@given(_logged, _batched)
@settings(max_examples=100, deadline=None)
def test_replay_skip_multiset_semantics(logged: int, batched: int) -> None:
    """Log 已记 L 条同指纹、批内再来 B 条：跳过数恰为 min(L, B)。

    语义照 store.replay_skip 契约：log 已记的 L 条对应批内前 L 条（跳过），
    超出部分是新增（应用）。对照布尔版 op_in_log 的对照 bug：同章合法
    重复（同 delta 双 increment）被整体错当重放吞掉。
    """
    entry = {"name": "签数", "op": "increment", "delta": 2, "chapter": 3}
    ops_log = [dict(entry) for _ in range(logged)]
    batch = [dict(entry) for _ in range(batched)]
    skipped = sum(
        1 for i in range(batched) if replay_skip(ops_log, batch[i], COUNTER_REPLAY_KEYS, i)
    )
    assert skipped == min(logged, batched)
