"""07 号票：seed_identity_from_cards——角色卡到 identity 维的幂等播种。

G0.9 注：角色卡为测试内构造的结构性输入（frontmatter 形状照
shenbi-character-design 契约，spec §3 钉死的豁免面）。
"""

from __future__ import annotations

import json
from pathlib import Path

from shenbi.facts.enums import FactsDim
from shenbi.facts.store import load_facts, seed_empty, seed_identity_from_cards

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
    assert set(facts) == {"protagonist", "timur", "clerk"}
    hero = facts["protagonist"]
    assert hero.narration_name == "那罕"
    assert hero.role == "protagonist"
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
    doc["facts"]["主角"] = {
        "narration_name": "临",
        "from_ch": 25,
        "aliases": ["那罕"],
        "entity_id": "主角",
        "is_protagonist": True,
    }
    facts_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    seed_identity_from_cards(tmp_path)
    file = load_facts(tmp_path, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert facts["主角"].narration_name == "临"  # 未被角色卡覆盖
    assert "timur" in facts  # 缺席实体补齐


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
