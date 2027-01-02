"""T1: facts op 状态机——纯内存合法性校验（spec #80 §1.1）。

G0.9 注：facts 态种子为测试内构造的结构性输入（spec §3 钉死的豁免面）。
"""

from __future__ import annotations

import pytest

from shenbi.exceptions import FactsOpRejectedError
from shenbi.facts.enums import PropStatus
from shenbi.facts.schemas import FactsFile, PropTransferEvent
from shenbi.facts.store import (
    IDENTITY_REPLAY_KEYS,
    apply_counter_op,
    apply_identity_op,
    apply_prop_op,
)


def props_file() -> FactsFile:
    return FactsFile.model_validate(
        {
            "$schema": "shenbi-facts-v1",
            "dim": "props",
            "facts": {
                "火纹骨哨": {"entity": "火纹骨哨", "owner": "那罕", "events": ["ch3 老驼所授"]},
            },
            "ops_log": [],
        }
    )


def counters_file() -> FactsFile:
    return FactsFile.model_validate(
        {
            "$schema": "shenbi-facts-v1",
            "dim": "counters",
            "facts": {"鉴录名数": {"name": "鉴录名数", "value": 3, "history": ["ch8 添第三名"]}},
            "ops_log": [],
        }
    )


def identity_file() -> FactsFile:
    return FactsFile.model_validate(
        {
            "$schema": "shenbi-facts-v1",
            "dim": "identity",
            "facts": {
                "主角": {
                    "narration_name": "那罕",
                    "from_ch": 3,
                    "aliases": ["林烽"],
                }
            },
            "ops_log": [],
        }
    )


# ── props 状态机 ──────────────────────────────────────────────


def test_transfer_from_current_owner_passes():
    ev = PropTransferEvent.model_validate(
        {
            "op": "transfer",
            "prop": "火纹骨哨",
            "from": "那罕",
            "to": "帖木哥",
            "evidence": "chapter-20.md L218",
            "chapter": 20,
        }
    )
    out = apply_prop_op(props_file(), ev)
    assert out.props()["火纹骨哨"].owner == "帖木哥"
    assert len(out.ops_log) == 1


def test_transfer_from_wrong_owner_rejected():
    ev = PropTransferEvent.model_validate(
        {
            "op": "transfer",
            "prop": "火纹骨哨",
            "from": "老驼",
            "to": "帖木哥",
            "evidence": "chapter-20.md L218",
            "chapter": 20,
        }
    )
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), ev)


def test_acquire_without_source_rejected():
    # ch20 伤口形态：帖木哥「我揣了二十年」——无来源的二次获得
    ev = PropTransferEvent.model_validate(
        {
            "op": "acquire",
            "prop": "火纹骨哨",
            "from": "",
            "to": "帖木哥",
            "evidence": "chapter-20.md L218",
            "chapter": 20,
        }
    )
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), ev)


def test_acquire_unknown_entity_is_first_sighting():
    ev = PropTransferEvent.model_validate(
        {
            "op": "acquire",
            "prop": "半块墨",
            "from": "",
            "to": "林烽",
            "evidence": "chapter-1.md L10",
            "chapter": 1,
        }
    )
    out = apply_prop_op(props_file(), ev)
    assert out.props()["半块墨"].owner == "林烽"


def test_copy_entity_is_a_new_key_not_reacquisition():
    # 实体副本语义（spec rev1）：同母题新实体=独立键初见——修复后 ch20 双哨并存全绿
    ev = PropTransferEvent.model_validate(
        {
            "op": "acquire",
            "prop": "火纹骨哨·帖木哥支",
            "from": "",
            "to": "那罕",
            "evidence": "chapter-20.md L218",
            "chapter": 20,
        }
    )
    out = apply_prop_op(props_file(), ev)
    assert out.props()["火纹骨哨"].owner == "那罕"  # 老键不动
    assert out.props()["火纹骨哨·帖木哥支"].owner == "那罕"


def test_lose_by_non_owner_rejected():
    ev = PropTransferEvent.model_validate(
        {
            "op": "lose",
            "prop": "火纹骨哨",
            "from": "帖木哥",
            "to": "",
            "evidence": "chapter-21.md L1",
            "chapter": 21,
        }
    )
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), ev)


# ── counters 单调律 ───────────────────────────────────────────


def test_counter_increment_monotonic():
    out = apply_counter_op(counters_file(), "鉴录名数", "increment", delta=1, chapter=9)
    assert out.counters()["鉴录名数"].value == 4


def test_counter_nonpositive_delta_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(counters_file(), "鉴录名数", "increment", delta=0, chapter=9)
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(counters_file(), "鉴录名数", "increment", delta=-1, chapter=9)


def test_counter_set_only_legal_at_seed_chapter():
    out = apply_counter_op(counters_file(), "鉴录名数", "set", delta=3, chapter=0)
    assert out.counters()["鉴录名数"].value == 3
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(counters_file(), "鉴录名数", "set", delta=5, chapter=9)


# ── identity 改名路径 ─────────────────────────────────────────


def test_identity_rename_updates_narration_name():
    out = apply_identity_op(identity_file(), "rename", new_name="临", alias=None, from_ch=25)
    renamed = out.identity()
    assert renamed is not None
    assert renamed.narration_name == "临"
    assert renamed.from_ch == 25


def test_identity_set_alias_appends():
    out = apply_identity_op(identity_file(), "set_alias", new_name=None, alias="萤", from_ch=0)
    aliased = out.identity()
    assert aliased is not None
    assert "萤" in aliased.aliases


# ── audit-T1 M5 补：hold 分支 / lose 成功 / rename 边界 / 校验面 / 不可变性 ──


def test_hold_first_sighting_registers():
    out = apply_prop_op(
        props_file(),
        PropTransferEvent.model_validate(
            {"op": "hold", "prop": "盐包", "from": "", "to": "林烽", "chapter": 2}
        ),
    )
    assert out.props()["盐包"].owner == "林烽"


def test_hold_matching_owner_records_no_change():
    out = apply_prop_op(
        props_file(),
        PropTransferEvent.model_validate(
            {"op": "hold", "prop": "火纹骨哨", "from": "", "to": "那罕", "chapter": 5}
        ),
    )
    assert out.props()["火纹骨哨"].owner == "那罕"
    assert len(out.props()["火纹骨哨"].events) == 2  # 追加持有不变行


def test_hold_wrong_owner_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(
            props_file(),
            PropTransferEvent.model_validate(
                {"op": "hold", "prop": "火纹骨哨", "from": "", "to": "帖木哥", "chapter": 5}
            ),
        )


def test_lose_by_owner_succeeds_and_clears_owner():
    out = apply_prop_op(
        props_file(),
        PropTransferEvent.model_validate(
            {"op": "lose", "prop": "火纹骨哨", "from": "那罕", "to": "", "chapter": 21}
        ),
    )
    assert out.props()["火纹骨哨"].owner == ""
    assert any("lost" in e for e in out.props()["火纹骨哨"].events)


def test_transfer_empty_from_on_owned_entity_rejected():
    # audit-T1 I4：空 from_ 的在场实体 = 无来源获得（与 acquire 同罪）
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(
            props_file(),
            PropTransferEvent.model_validate(
                {"op": "transfer", "prop": "火纹骨哨", "from": "", "to": "帖木哥", "chapter": 20}
            ),
        )


def test_identity_rename_requires_from_ch_bound():
    with pytest.raises(FactsOpRejectedError):
        apply_identity_op(identity_file(), "rename", new_name="临", alias=None, from_ch=0)
    with pytest.raises(FactsOpRejectedError):
        apply_identity_op(identity_file(), "rename", new_name="", alias=None, from_ch=25)


def test_dim_mismatch_rejected_by_validator():
    import pytest as _pytest

    with _pytest.raises(ValueError):
        FactsFile.model_validate(
            {
                "$schema": "shenbi-facts-v1",
                "dim": "props",
                "facts": {"x": {"name": "x", "value": 1, "history": []}},
            }
        )


def test_wrong_schema_literal_rejected():
    import pytest as _pytest

    with _pytest.raises(ValueError):
        FactsFile.model_validate({"$schema": "shenbi-facts-v2", "dim": "props", "facts": {}})


def test_is_empty_and_typed_accessors():
    empty = FactsFile.model_validate({"$schema": "shenbi-facts-v1", "dim": "identity", "facts": {}})
    assert empty.is_empty is True
    pf = props_file()
    assert set(pf.props()) == {"火纹骨哨"}
    with pytest.raises(ValueError):
        pf.counters()  # dim mismatch accessor


def test_apply_is_immutable_on_input():
    original = props_file()
    snapshot = original.model_copy(deep=True)
    ev = PropTransferEvent.model_validate(
        {"op": "transfer", "prop": "火纹骨哨", "from": "那罕", "to": "帖木哥", "chapter": 20}
    )
    apply_prop_op(original, ev)
    assert original == snapshot  # 输入未被改写


# ── props 状态机扩展（07 号票：status 终态机 + RECOVER/DESTROY） ─────────


def _ev(**kw: object) -> PropTransferEvent:
    base: dict[str, object] = {
        "op": "transfer",
        "prop": "火纹骨哨",
        "from": "",
        "to": "",
        "evidence": "chapter-20.md L1",
        "chapter": 20,
    }
    base.update(kw)
    return PropTransferEvent.model_validate(base)


def test_prop_fact_default_status_is_held():
    # 向后兼容：旧 facts JSON 无 status 字段 ⇒ 解析即 HELD（不迁移已写小说）
    assert props_file().props()["火纹骨哨"].status is PropStatus.HELD


def test_lose_marks_status_lost():
    out = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    fact = out.props()["火纹骨哨"]
    assert fact.owner == ""
    assert fact.status is PropStatus.LOST


def test_recover_from_lost_enters_recovered_with_new_owner():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    rec = apply_prop_op(lost, _ev(op="recover", to="老驼", chapter=22))
    fact = rec.props()["火纹骨哨"]
    assert fact.status is PropStatus.RECOVERED
    assert fact.owner == "老驼"


def test_recovered_transfer_returns_to_held():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    rec = apply_prop_op(lost, _ev(op="recover", to="老驼", chapter=22))
    back = apply_prop_op(rec, _ev(op="transfer", **{"from": "老驼"}, to="帖木哥", chapter=23))
    fact = back.props()["火纹骨哨"]
    assert fact.status is PropStatus.HELD
    assert fact.owner == "帖木哥"


def test_legacy_lost_artifact_owner_empty_is_recoverable():
    # 旧小说 facts：lose 曾只置 owner=""（无 status 字段，解析默认 HELD）——
    # 不迁移已写小说：owner 为空即视为可重拾的 LOST 等价形
    legacy = FactsFile.model_validate(
        {
            "$schema": "shenbi-facts-v1",
            "dim": "props",
            "facts": {"火纹骨哨": {"entity": "火纹骨哨", "owner": "", "events": ["ch21 丢失"]}},
            "ops_log": [],
        }
    )
    rec = apply_prop_op(legacy, _ev(op="recover", to="老驼", chapter=30))
    fact = rec.props()["火纹骨哨"]
    assert fact.status is PropStatus.RECOVERED
    assert fact.owner == "老驼"


def test_recover_on_held_entity_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), _ev(op="recover", to="老驼", chapter=22))


def test_recover_missing_entity_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), _ev(op="recover", prop="无主旧灯", to="老驼", chapter=22))


def test_recover_requires_new_owner():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(lost, _ev(op="recover", to="", chapter=22))


def test_transfer_on_lost_entity_rejected():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(lost, _ev(op="transfer", **{"from": "那罕"}, to="帖木哥", chapter=22))


def test_hold_on_lost_entity_rejected():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(lost, _ev(op="hold", to="老驼", chapter=22))


def test_lose_on_lost_entity_rejected():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(lost, _ev(op="lose", **{"from": "那罕"}, chapter=22))


def test_destroyed_is_terminal_all_ops_rejected():
    destroyed = apply_prop_op(props_file(), _ev(op="destroy", **{"from": "那罕"}, chapter=24))
    fact = destroyed.props()["火纹骨哨"]
    assert fact.status is PropStatus.DESTROYED
    for op, kw in (
        ("transfer", {"from": "那罕", "to": "帖木哥"}),
        ("hold", {"to": "那罕"}),
        ("acquire", {"to": "帖木哥"}),
        ("lose", {"from": "那罕"}),
        ("recover", {"to": "老驼"}),
        ("destroy", {"from": "那罕"}),
    ):
        with pytest.raises(FactsOpRejectedError):
            apply_prop_op(destroyed, _ev(op=op, **kw, chapter=25))  # type: ignore[arg-type]


def test_destroy_missing_entity_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), _ev(op="destroy", prop="无主旧灯", chapter=24))


def test_destroy_by_foreign_declarer_on_held_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_prop_op(props_file(), _ev(op="destroy", **{"from": "帖木哥"}, chapter=24))


def test_destroy_from_lost_entity_allowed():
    lost = apply_prop_op(props_file(), _ev(op="lose", **{"from": "那罕"}, chapter=21))
    destroyed = apply_prop_op(lost, _ev(op="destroy", chapter=24))
    assert destroyed.props()["火纹骨哨"].status is PropStatus.DESTROYED


# ── counters ADJUST 与上下界（07 号票） ──────────────────────────────


def _bounded_counters_file() -> FactsFile:
    return FactsFile.model_validate(
        {
            "$schema": "shenbi-facts-v1",
            "dim": "counters",
            "facts": {
                "鉴录名数": {
                    "name": "鉴录名数",
                    "value": 3,
                    "history": [],
                    "min_value": 0,
                    "max_value": 10,
                }
            },
            "ops_log": [],
        }
    )


def test_counter_adjust_negative_delta_moves_value():
    out = apply_counter_op(counters_file(), "鉴录名数", "adjust", delta=-1, chapter=9)
    assert out.counters()["鉴录名数"].value == 2


def test_counter_adjust_positive_delta_moves_value():
    out = apply_counter_op(counters_file(), "鉴录名数", "adjust", delta=2, chapter=9)
    assert out.counters()["鉴录名数"].value == 5


def test_counter_adjust_on_unseeded_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(counters_file(), "未登记计数", "adjust", delta=1, chapter=9)


def test_counter_below_min_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(_bounded_counters_file(), "鉴录名数", "adjust", delta=-5, chapter=9)


def test_counter_above_max_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(_bounded_counters_file(), "鉴录名数", "adjust", delta=8, chapter=9)


def test_counter_within_bounds_passes():
    out = apply_counter_op(_bounded_counters_file(), "鉴录名数", "adjust", delta=-3, chapter=9)
    assert out.counters()["鉴录名数"].value == 0


def test_counter_increment_still_rejects_nonpositive_delta():
    # 向后兼容：INCREMENT 的单调律不变（delta >= 1）
    with pytest.raises(FactsOpRejectedError):
        apply_counter_op(counters_file(), "鉴录名数", "increment", delta=0, chapter=9)


def test_counter_ledger_entry_appended():
    out = apply_counter_op(counters_file(), "鉴录名数", "adjust", delta=-1, chapter=9)
    entries = out.counters()["鉴录名数"].entries
    assert len(entries) == 1
    entry = entries[0]
    assert (entry.chapter, entry.delta, entry.balance) == (9, -1, 2)


def test_counter_ledger_entry_carries_source_and_note():
    out = apply_counter_op(
        counters_file(),
        "鉴录名数",
        "adjust",
        delta=1,
        chapter=20,
        source="chapter-20.md L88",
        note="鉴录新收一名",
    )
    entry = out.counters()["鉴录名数"].entries[-1]
    assert entry.source == "chapter-20.md L88"
    assert entry.note == "鉴录新收一名"


def test_counter_set_declares_bounds_and_unit():
    out = apply_counter_op(
        counters_file(),
        "新计数",
        "set",
        delta=5,
        chapter=0,
        min_value=0,
        max_value=9,
        unit="名",
    )
    fact = out.counters()["新计数"]
    assert (fact.min_value, fact.max_value, fact.unit) == (0, 9, "名")
    assert fact.entries and fact.entries[0].balance == 5


def test_counter_adjust_respects_declared_bounds_only():
    plain = apply_counter_op(counters_file(), "鉴录名数", "adjust", delta=-3, chapter=9)
    assert plain.counters()["鉴录名数"].value == 0  # 无界声明 ⇒ 负值合法


# ── identity 多实体与 REGISTER（07 号票） ────────────────────────────


def test_identity_register_new_entity():
    out = apply_identity_op(
        identity_file(),
        "register",
        new_name="帖木哥",
        alias=None,
        from_ch=1,
        entity_id="major-timur",
    )
    assert set(out.facts) == {"主角", "major-timur"}
    timur = out.identities()["major-timur"]
    assert timur.narration_name == "帖木哥"
    assert timur.entity_id == "major-timur"


def test_identity_register_duplicate_rejected():
    seeded = apply_identity_op(
        identity_file(),
        "register",
        new_name="帖木哥",
        alias=None,
        from_ch=1,
        entity_id="major-timur",
    )
    with pytest.raises(FactsOpRejectedError):
        apply_identity_op(
            seeded,
            "register",
            new_name="帖木哥二号",
            alias=None,
            from_ch=2,
            entity_id="major-timur",
        )


def test_identity_register_requires_entity_id():
    with pytest.raises(FactsOpRejectedError):
        apply_identity_op(identity_file(), "register", new_name="帖木哥", alias=None, from_ch=1)


def test_identity_register_requires_new_name():
    with pytest.raises(FactsOpRejectedError):
        apply_identity_op(
            identity_file(), "register", new_name=None, alias=None, from_ch=1, entity_id="x"
        )


def test_identity_rename_targets_declared_entity():
    seeded = apply_identity_op(
        identity_file(),
        "register",
        new_name="帖木哥",
        alias=None,
        from_ch=1,
        entity_id="major-timur",
    )
    out = apply_identity_op(
        seeded,
        "rename",
        new_name="帖木哥汗",
        alias=None,
        from_ch=25,
        entity_id="major-timur",
    )
    assert out.identities()["major-timur"].narration_name == "帖木哥汗"
    assert out.identities()["主角"].narration_name == "那罕"  # 未殃及


def test_identity_rename_unknown_entity_rejected():
    with pytest.raises(FactsOpRejectedError):
        apply_identity_op(
            identity_file(),
            "rename",
            new_name="临",
            alias=None,
            from_ch=25,
            entity_id="不存在",
        )


def test_identities_returns_full_dict():
    assert set(identity_file().identities()) == {"主角"}


def test_identity_accessor_defaults_still_work():
    # 向后兼容：identity(entity_id=None) ⇒ 主角实体优先，否则首个条目
    fact = identity_file().identity()
    assert fact is not None and fact.narration_name == "那罕"


def test_identity_accessor_prefers_protagonist():
    multi = FactsFile.model_validate(
        {
            "$schema": "shenbi-facts-v1",
            "dim": "identity",
            "facts": {
                "major-timur": {
                    "narration_name": "帖木哥",
                    "entity_id": "major-timur",
                    "role": "major",
                },
                "主角": {
                    "narration_name": "那罕",
                    "entity_id": "主角",
                    "is_protagonist": True,
                },
            },
            "ops_log": [],
        }
    )
    fact = multi.identity()
    assert fact is not None and fact.narration_name == "那罕"
    assert fact.is_protagonist is True


def test_identity_replay_keys_include_entity_id():
    assert "entity_id" in IDENTITY_REPLAY_KEYS
