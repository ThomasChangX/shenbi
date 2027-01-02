"""07 号票修复轮（评审 M1）：resume_pipeline 是 identity 播种的生产入口。

init 内的播种通常 no-op（characters/ 通常刚建好为空，角色卡由 genesis/
import 在 init 之后写出；例外是目标目录已有角色卡而无 pipeline-state.json，
见本文件 D 例外形态测试）；修复后生产入口是 ``resume_pipeline``——每次
resume（含 genesis→章节循环的过渡轮）幂等补播。本测试在生产形态
（``init_project`` 真跑 + ``resume_pipeline`` 真跑）下钉住「卡写完 → 下一
次 resume 补播种」：状态停在 pending checkpoint 的 BLOCKED 早退上，全程
零 dispatch。

G0.9 注：角色卡与 pipeline 态均为测试内构造的结构性输入（spec §3 豁免面）。
"""

from __future__ import annotations

import json
from pathlib import Path

from shenbi.facts.enums import FactsDim
from shenbi.facts.store import load_facts
from shenbi.orchestration import checkpoint_flow
from shenbi.pipeline.machine import load_state, save_state
from shenbi.pipeline.state import CheckpointType
from shenbi.status import CommandStatus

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


def test_resume_reseeds_identity_from_cards_written_after_init(
    tmp_project: Path, sample_seed_content: str
) -> None:
    seed_file = tmp_project / "seed.md"
    seed_file.write_text(sample_seed_content, encoding="utf-8")
    init = checkpoint_flow.init_project(str(seed_file), str(tmp_project))
    assert init.exit_code == 0, init.payload

    # init 时点卡缺席（本测试目录无预置卡）——播种 no-op
    facts_path = tmp_project / "truth" / "facts" / "identity.json"
    doc = json.loads(facts_path.read_text(encoding="utf-8"))
    assert doc["facts"] == {}

    # genesis 写卡（生产时序：character-design 在 init 之后）
    _write_card(tmp_project, "protagonist.md", "那罕", "protagonist")
    _write_card(tmp_project, "major/timur.md", "帖木哥", "major")

    # 停在 checkpoint：resume 走到 BLOCKED 早退，不触发任何 dispatch
    state = load_state(tmp_project)
    state.pending_checkpoint.type = CheckpointType.GENESIS_COMPLETE
    state.pending_checkpoint.context = "test: hold at checkpoint"
    save_state(tmp_project, state)

    result = checkpoint_flow.resume_pipeline(tmp_project)
    assert result.exit_code == 1
    assert result.payload["status"] == CommandStatus.BLOCKED.value

    # resume 幂等补播：主角卡落约定主角键、次要卡按 stem 补齐
    file = load_facts(tmp_project, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert set(facts) == {"主角", "timur"}
    assert facts["主角"].narration_name == "那罕"
    assert facts["主角"].is_protagonist is True
    assert facts["timur"].narration_name == "帖木哥"
    assert facts["timur"].is_protagonist is False


def test_resume_answers_structured_error_on_corrupt_facts(
    tmp_project: Path, sample_seed_content: str
) -> None:
    """identity.json 损坏时 resume 走结构化 ERROR（与不可读 state 同形），
    不裸抛 traceback。
    """
    seed_file = tmp_project / "seed.md"
    seed_file.write_text(sample_seed_content, encoding="utf-8")
    init = checkpoint_flow.init_project(str(seed_file), str(tmp_project))
    assert init.exit_code == 0, init.payload

    _write_card(tmp_project, "protagonist.md", "那罕", "protagonist")
    facts_path = tmp_project / "truth" / "facts" / "identity.json"
    facts_path.write_text("{not json", encoding="utf-8")

    state = load_state(tmp_project)
    state.pending_checkpoint.type = CheckpointType.GENESIS_COMPLETE
    state.pending_checkpoint.context = "test: hold at checkpoint"
    save_state(tmp_project, state)

    result = checkpoint_flow.resume_pipeline(tmp_project)
    assert result.exit_code == 1
    assert result.payload["status"] == CommandStatus.ERROR.value
    assert "corrupt" in result.payload["message"]


def test_resume_answers_structured_error_on_unreadable_facts(
    tmp_project: Path, sample_seed_content: str
) -> None:
    """非 UTF-8 的 identity.json 同样走结构化 ERROR（评审第 2 轮 C）。

    UnicodeDecodeError 是 ValueError 族、不在 TruthFileParseError 之内——
    修复前裸 traceback 冲出 resume_pipeline（CLI 的 cmd_resume 与 main 均
    无全局捕获）；修复后捕获面放宽到与 G4 读 facts 同一口径。
    """
    seed_file = tmp_project / "seed.md"
    seed_file.write_text(sample_seed_content, encoding="utf-8")
    init = checkpoint_flow.init_project(str(seed_file), str(tmp_project))
    assert init.exit_code == 0, init.payload

    _write_card(tmp_project, "protagonist.md", "那罕", "protagonist")
    facts_path = tmp_project / "truth" / "facts" / "identity.json"
    facts_path.write_bytes(b"\xff\xfe\x00not-utf-8")

    state = load_state(tmp_project)
    state.pending_checkpoint.type = CheckpointType.GENESIS_COMPLETE
    state.pending_checkpoint.context = "test: hold at checkpoint"
    save_state(tmp_project, state)

    result = checkpoint_flow.resume_pipeline(tmp_project)
    assert result.exit_code == 1
    assert result.payload["status"] == CommandStatus.ERROR.value
    assert "corrupt" in result.payload["message"]


def test_init_answers_structured_error_on_corrupt_facts(
    tmp_project: Path, sample_seed_content: str
) -> None:
    """播种调用点（init 与 resume 两处）同一捕获口径（评审第 2 轮 C）。

    init 只对已存在 state 文件早退——目标目录可能带着残留或手工放入的损坏
    facts 文件进来（D 条例外形态），非法 JSON 的 identity.json 要让 init 返回
    结构化 ERROR 而非裸 traceback。
    """
    seed_file = tmp_project / "seed.md"
    seed_file.write_text(sample_seed_content, encoding="utf-8")
    # 有卡播种才会真读 facts 文件（无卡在锁外早退，读不到损坏面）
    _write_card(tmp_project, "protagonist.md", "那罕", "protagonist")
    facts_dir = tmp_project / "truth" / "facts"
    facts_dir.mkdir(parents=True, exist_ok=True)
    (facts_dir / "identity.json").write_text("{not json", encoding="utf-8")

    result = checkpoint_flow.init_project(str(seed_file), str(tmp_project))
    assert result.exit_code == 1
    assert result.payload["status"] == CommandStatus.ERROR.value
    assert "corrupt" in result.payload["message"]


def test_init_seeds_identity_when_cards_predate_init(
    tmp_project: Path, sample_seed_content: str
) -> None:
    """评审第 2 轮 D 的例外形态：目标目录已有角色卡而无 pipeline-state.json
    （init 只对已存在 state 文件早退）时，init 内播种真的建档——缺席实体
    补齐、无害幂等。把 ADR/注释条件化措辞所依据的行为钉住。
    """
    seed_file = tmp_project / "seed.md"
    seed_file.write_text(sample_seed_content, encoding="utf-8")
    _write_card(tmp_project, "protagonist.md", "那罕", "protagonist")

    result = checkpoint_flow.init_project(str(seed_file), str(tmp_project))
    assert result.exit_code == 0, result.payload

    file = load_facts(tmp_project, FactsDim.IDENTITY)
    assert file is not None
    facts = file.identities()
    assert set(facts) == {"主角"}
    assert facts["主角"].narration_name == "那罕"
    assert facts["主角"].is_protagonist is True
