"""07 号票：seed_identity_from_cards——角色卡到 identity 维的幂等播种。

G0.9 注：角色卡为测试内构造的结构性输入（frontmatter 形状照
shenbi-character-design 契约，spec §3 钉死的豁免面）。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from shenbi.facts.enums import FactsDim
from shenbi.facts.schemas import FactsFile, IdentityFact
from shenbi.facts.store import (
    _write_facts_unlocked,
    facts_dir_lock,
    load_facts,
    save_facts,
    seed_empty,
    seed_identity_from_cards,
)
from tools.facts_backfill import IDENTITY_KEY

_CARD = """---
name: {name}
role: {role}
personality_tags: ["沉毅", "寡言"]
core_value: "账要平"
---

# 人物

正文不影响播种。
"""


def _write_card(base: Path, rel: str, name: str, role: str) -> None:
    path = base / "characters" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_CARD.format(name=name, role=role), encoding="utf-8")


def test_seed_creates_facts_from_cards(tmp_path: Path) -> None:
    _write_card(tmp_path, "protagonist.md", "那罕", "protagonist")
    _write_card(tmp_path, "major/timur.md", "帖木哥", "major")
    _write_card(tmp_path, "minor/clerk.md", "书吏", "minor")
    seed_empty(tmp_path)
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    # 主角卡落约定主角键「主角」（M3：与 backfill/settle 的既有主角键
    # 同一约定，不再用卡文件名 stem 自造平行主角实体）
    assert set(facts) == {IDENTITY_KEY, "timur", "clerk"}
    hero = facts[IDENTITY_KEY]
    assert hero.narration_name == "那罕"
    assert hero.role == "protagonist"
    assert hero.entity_id == IDENTITY_KEY
    assert hero.is_protagonist is True
    assert facts["timur"].is_protagonist is False
    assert facts["timur"].entity_id == "timur"


def test_seed_is_idempotent(tmp_path: Path) -> None:
    _write_card(tmp_path, "protagonist.md", "那罕", "protagonist")
    seed_empty(tmp_path)
    seed_identity_from_cards(tmp_path)
    first = load_facts(tmp_path, FactsDim.IDENTITY)
    assert first is not None
    seed_identity_from_cards(tmp_path)
    second = load_facts(tmp_path, FactsDim.IDENTITY)
    assert second is not None
    assert first == second


def test_seed_never_overwrites_existing_entities(tmp_path: Path) -> None:
    # settle 已给 protagonist 建档（叙事名已改）——播种只补缺席实体
    _write_card(tmp_path, "protagonist.md", "那罕", "protagonist")
    _write_card(tmp_path, "major/timur.md", "帖木哥", "major")
    seed_empty(tmp_path)
    facts_path = tmp_path / "truth" / "facts" / "identity.json"
    doc = json.loads(facts_path.read_text(encoding="utf-8"))
    doc["facts"][IDENTITY_KEY] = {
        "narration_name": "临",
        "from_ch": 25,
        "aliases": ["那罕"],
        "entity_id": IDENTITY_KEY,
        "is_protagonist": True,
    }
    facts_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert facts[IDENTITY_KEY].narration_name == "临"  # 未被角色卡覆盖
    assert facts[IDENTITY_KEY].is_protagonist is True  # 既有旗标不动
    assert "timur" in facts  # 缺席实体补齐
    # M3：主角卡不再按卡 stem 另建平行主角实体
    assert "protagonist" not in facts


def test_seed_backfilled_project_gains_no_stem_duplicate(tmp_path: Path) -> None:
    # M3 评审探针 P3 的测试化：既有键「主角」（backfill 形，is_protagonist
    # 缺省 False）的项目上再播种——主角卡命中既有键，绝不另建 "protagonist"
    _write_card(tmp_path, "protagonist.md", "那罕", "protagonist")
    seed_empty(tmp_path)
    facts_path = tmp_path / "truth" / "facts" / "identity.json"
    doc = json.loads(facts_path.read_text(encoding="utf-8"))
    doc["facts"][IDENTITY_KEY] = {
        "narration_name": "临",
        "from_ch": 25,
        "aliases": ["那罕"],
    }
    facts_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    before = facts_path.read_text(encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert set(facts) == {IDENTITY_KEY}  # 无平行主角实体
    assert facts[IDENTITY_KEY].narration_name == "临"  # backfill 产物原样
    assert facts_path.read_text(encoding="utf-8") == before  # 无新实体不写盘


def test_seed_skips_name_matched_existing_entities(tmp_path: Path) -> None:
    # M3：settle/backfill 若已按叙事名建档，卡 stem 键不再重复建档
    _write_card(tmp_path, "major/linwan.md", "林晚", "major")
    seed_empty(tmp_path)
    facts_path = tmp_path / "truth" / "facts" / "identity.json"
    doc = json.loads(facts_path.read_text(encoding="utf-8"))
    doc["facts"]["林晚"] = {
        "narration_name": "林晚",
        "from_ch": 9,
        "aliases": ["晚娘"],
    }
    facts_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert set(facts) == {"林晚"}  # 卡 stem 键未建档
    assert facts["林晚"].aliases == ["晚娘"]  # 既有别名集未被覆盖


def test_seed_skips_alias_matched_existing_entities(tmp_path: Path) -> None:
    # M3：卡 name 命中既有实体的别名集同样跳过（叙事名已改名的情形）
    _write_card(tmp_path, "major/timur.md", "帖木哥", "major")
    seed_empty(tmp_path)
    facts_path = tmp_path / "truth" / "facts" / "identity.json"
    doc = json.loads(facts_path.read_text(encoding="utf-8"))
    doc["facts"]["屠三"] = {
        "narration_name": "屠三",
        "from_ch": 12,
        "aliases": ["帖木哥"],
    }
    facts_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert set(facts) == {"屠三"}  # 别名命中 ⇒ 不按卡 stem 重建


def test_seed_upgrades_legacy_stem_seed_without_duplicate(tmp_path: Path) -> None:
    # 上一轮实现的存量形（主角实体键 = "protagonist"）上再播种：按叙事名
    # 命中既有主角实体，不另造「主角」平行实体（不迁移、也不恶化）
    _write_card(tmp_path, "protagonist.md", "那罕", "protagonist")
    seed_empty(tmp_path)
    facts_path = tmp_path / "truth" / "facts" / "identity.json"
    doc = json.loads(facts_path.read_text(encoding="utf-8"))
    doc["facts"]["protagonist"] = {
        "narration_name": "那罕",
        "from_ch": 1,
        "entity_id": "protagonist",
        "is_protagonist": True,
    }
    facts_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert set(facts) == {"protagonist"}  # 叙事名命中，无第二个主角
    hero = file.identity()
    assert hero is not None
    assert hero.narration_name == "那罕"  # 主角解析不漂移


def test_seed_without_cards_is_noop(tmp_path: Path) -> None:
    seed_empty(tmp_path)
    facts_path = tmp_path / "truth" / "facts" / "identity.json"
    before = facts_path.read_text(encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    assert facts_path.read_text(encoding="utf-8") == before


def test_seed_tolerates_untitled_cards(tmp_path: Path) -> None:
    # 无 name 字段的角色卡跳过（诚实缺名，不编 entity）
    _write_card(tmp_path, "major/mute.md", "", "major")
    seed_empty(tmp_path)
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    assert file.is_empty


def test_seed_rmw_survives_concurrent_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """评审 r-20270102-08 第 2 轮 B：播种的读改写全程持 facts 目录锁。

    探针（P2 形）：包装 load_facts 在 identity 维读后让出 0.3s 窗口。红形
    （读在锁外）：并发写者在窗口内整段持锁提交「旧实体→新名」，播种醒后
    按陈旧读整档写回，并发提交被静默回退（lost-update 复现）；绿形（读在
    锁内）：并发写被目录锁挡到播种完成之后，读到的就是播种后的现态——两
    种可串行次序下断言都成立：播种实体与并发写者的改动同时存活。
    """
    _write_card(tmp_path, "protagonist.md", "那罕", "protagonist")
    seed_empty(tmp_path)
    existing = load_facts(tmp_path, FactsDim.IDENTITY)
    assert existing is not None
    existing.identities()["旧实体"] = IdentityFact(narration_name="旧名", entity_id="旧实体")
    save_facts(tmp_path, existing)

    original_load = load_facts
    read_done = threading.Event()

    def slow_load(project_dir: Path, dim: FactsDim) -> FactsFile | None:
        result = original_load(project_dir, dim)
        if dim is FactsDim.IDENTITY:
            read_done.set()
            time.sleep(0.3)  # 播种读后窗口：红形下并发写整段落进窗口
        return result

    monkeypatch.setattr("shenbi.facts.store.load_facts", slow_load)

    seeder = threading.Thread(target=seed_identity_from_cards, args=(tmp_path,))
    seeder.start()
    assert read_done.wait(timeout=5.0), "播种未在 5s 内完成 identity 维读取"
    # 并发写者：独立写面按验收 5 纪律整段持锁读改写（与 settle 两阶段同域锁）
    with facts_dir_lock(tmp_path):
        current = original_load(tmp_path, FactsDim.IDENTITY)
        assert current is not None
        current.identities()["旧实体"].narration_name = "新名"
        _write_facts_unlocked(tmp_path / "truth" / "facts" / "identity.json", current)
    seeder.join(timeout=10.0)
    assert not seeder.is_alive(), "播种线程未在 10s 内收束"

    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert IDENTITY_KEY in facts  # 播种实体在场
    assert facts["旧实体"].narration_name == "新名"  # 并发写者提交未被覆盖
