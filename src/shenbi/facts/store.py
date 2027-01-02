"""facts op 状态机——纯内存应用与合法性校验（spec #80 §1.1 T1 + 07 号票）。

纯函数：不碰文件系统；拒收 raise ``FactsOpRejectedError``（fail-fast，
spec：无来源的二次获得=拒收）。实体副本语义（spec rev1）：同母题新实体=
独立键（``·`` 消歧后缀）初见，老键不动。

07 号票扩展：props 状态机（LOST 可重拾、DESTROYED 终态）、counters
ADJUST 带符号增量与上下界、identity 多实体 REGISTER；写侧统一走
``truth/facts/.facts`` 目录锁（``facts_dir_lock``）。
"""

from __future__ import annotations

import json
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, NoReturn

from pydantic import ValidationError

from shenbi.exceptions import FactsOpRejectedError, TruthFileParseError
from shenbi.facts.enums import FactsDim, PropStatus
from shenbi.facts.schemas import (
    FACTS_SCHEMA,
    CounterFact,
    CounterLedgerEntry,
    FactsFile,
    IdentityFact,
    PropFact,
    PropTransferEvent,
)
from shenbi.pipeline.truth_io import truth_file_flock
from shenbi.safe_write import safe_write


def _reject(reason: str) -> NoReturn:
    raise FactsOpRejectedError(reason)


# 重放指纹键集（audit-T8 round2 #1：粗键 (prop,op,chapter) 会把同章合法
# 二跳转移错当重放吞掉）。props 含 from/to 全指纹；evidence 刻意排除——
# 重派 settle 重述证据不算新 op。写侧（settle_ops）与读侧（G4.ss
# simulate）必须同键集 + 同判定。identity 含 entity_id（07 号票多实体；
# 旧 log 条目缺该键 ⇒ .get 两侧同为 None，指纹不漂移）。
PROP_REPLAY_KEYS: tuple[str, ...] = ("prop", "op", "chapter", "from", "to")
COUNTER_REPLAY_KEYS: tuple[str, ...] = ("name", "op", "delta", "chapter")
IDENTITY_REPLAY_KEYS: tuple[str, ...] = ("entity_id", "op", "new_name", "alias", "from_ch")


def replay_skip(
    ops_log: list[dict[str, Any]],
    entry: dict[str, Any],
    match_keys: tuple[str, ...],
    seen_in_batch: int,
) -> bool:
    """多重集幂等重放判定（audit-T8 round2 #1，取代布尔版 op_in_log）。

    批内第 ``seen_in_batch`` 个（0 基）同指纹 op 是重放 ⇔ ops_log 已持有
    **多于** ``seen_in_batch`` 个同指纹条目——log 已记的 L 条对应批内前
    L 条（跳过），超出部分是新增（应用）。布尔"在 log 中即跳"会把同章
    合法重复指纹（二跳转移的第二跳、同 delta 双 increment）错当重放：
    写侧丢第二跳、读侧模拟同盲、同章双 acquire 被静默吞成合法。
    """
    matches = sum(1 for logged in ops_log if all(logged.get(k) == entry.get(k) for k in match_keys))
    return matches > seen_in_batch


def apply_prop_op(file: FactsFile, ev: PropTransferEvent) -> FactsFile:
    """应用一条物象 op；非法即抛 FactsOpRejectedError。

    - transfer：实体在场须 from_ 非空且 == 当前 owner（空 from_ 的在场
      实体 = 无来源获得，与 acquire 同罪拒收）；实体缺席 = 初见登记；
      RECOVERED 经 transfer 回归 HELD（07 号票状态机）
    - acquire：实体在场 = 无来源二次获得（拒收）；缺席 = 合法初见
    - hold：实体在场须 owner == to（to 空仅记录持有不变）；缺席 = 初见；
      LOST/RECOVERED 拒收（LOST 须先 recover，RECOVERED 须先 transfer）
    - lose：声明者 from_ 须为当前 owner，owner 置空、status→LOST
    - recover（07 号票）：LOST（或旧小说 owner=="" 残留形）经 recover
      进入 RECOVERED，to 为拾得人
    - destroy（07 号票）：进入 DESTROYED 终态；终态拒收一切后续 op。
      不迁移任何已写小说——旧 facts 无 status 字段解析默认 HELD
    """
    out = file.model_copy(deep=True)
    prop = ev.prop
    existing: PropFact | None = out.props().get(prop)
    if existing is not None and existing.status is PropStatus.DESTROYED:
        _reject(
            f"prop.{ev.op.value} {prop}: DESTROYED is terminal —"
            f" no further ops accepted (ch{ev.chapter})"
        )
    if ev.op.value == "transfer":
        owner = ev.to or ev.from_
        if not owner:
            _reject(f"prop.transfer {prop}: to/from both empty (ch{ev.chapter})")
        if existing is None:
            out.facts[prop] = PropFact(
                entity=prop,
                owner=owner,
                events=[f"{prop}: {ev.from_}->{owner} (ch{ev.chapter}, {ev.evidence})"],
            )
        else:
            if existing.status is PropStatus.LOST:
                _reject(f"prop.transfer {prop}: entity is LOST — recover first (ch{ev.chapter})")
            if not ev.from_ or ev.from_ != existing.owner:
                _reject(
                    f"prop.transfer {prop}: from={ev.from_!r} does not match"
                    f" current owner {existing.owner!r} (ch{ev.chapter});"
                    " empty from on an owned entity is a sourceless"
                    " acquisition — use a disambiguated copy key"
                    f" ({prop}.<branch>) for a new same-motif entity"
                )
            existing.owner = owner
            if existing.status is PropStatus.RECOVERED:
                existing.status = PropStatus.HELD
            existing.events.append(f"{prop}: {ev.from_}->{owner} (ch{ev.chapter}, {ev.evidence})")
    elif ev.op.value == "acquire":
        if existing is not None:
            _reject(
                f"prop.acquire {prop}: entity exists (owner={existing.owner!r})"
                f" — sourceless re-acquisition rejected; a new same-motif"
                f" entity must use a disambiguated key ({prop}.<branch>)"
                f" (ch{ev.chapter})"
            )
        if not ev.to:
            _reject(f"prop.acquire {prop}: to empty (ch{ev.chapter})")
        out.facts[prop] = PropFact(
            entity=prop,
            owner=ev.to,
            events=[f"{prop}: first sighting ->{ev.to} (ch{ev.chapter}, {ev.evidence})"],
        )
    elif ev.op.value == "hold":
        if existing is None:
            if not ev.to:
                _reject(f"prop.hold {prop}: first-sighting declaration needs to (ch{ev.chapter})")
            out.facts[prop] = PropFact(
                entity=prop,
                owner=ev.to,
                events=[f"{prop}: first sighting held by {ev.to} (ch{ev.chapter})"],
            )
        elif existing.status is PropStatus.LOST:
            _reject(f"prop.hold {prop}: entity is LOST — recover first (ch{ev.chapter})")
        elif existing.status is PropStatus.RECOVERED:
            _reject(
                f"prop.hold {prop}: RECOVERED must return to HELD via"
                f" transfer first (ch{ev.chapter})"
            )
        elif ev.to and ev.to != existing.owner:
            _reject(
                f"prop.hold {prop}: declared holder {ev.to!r} != current"
                f" owner {existing.owner!r} (ch{ev.chapter})"
            )
        else:
            holder = ev.to or existing.owner
            existing.events.append(f"{prop}: still held by {holder} (ch{ev.chapter})")
    elif ev.op.value == "lose":
        if existing is None:
            _reject(f"prop.lose {prop}: entity not found (ch{ev.chapter})")
        if existing.status is PropStatus.LOST or not existing.owner:
            _reject(f"prop.lose {prop}: entity already LOST (ch{ev.chapter})")
        if existing.status is PropStatus.RECOVERED:
            _reject(
                f"prop.lose {prop}: RECOVERED must return to HELD via"
                f" transfer first (ch{ev.chapter})"
            )
        if not ev.from_ or ev.from_ != existing.owner:
            _reject(
                f"prop.lose {prop}: declarer {ev.from_!r} != current owner"
                f" {existing.owner!r} (ch{ev.chapter})"
            )
        existing.owner = ""
        existing.status = PropStatus.LOST
        existing.events.append(f"{prop}: {ev.from_} lost (ch{ev.chapter}, {ev.evidence})")
    elif ev.op.value == "recover":
        if existing is None:
            _reject(f"prop.recover {prop}: entity not found (ch{ev.chapter})")
        if not ev.to:
            _reject(f"prop.recover {prop}: recoverer (to) required (ch{ev.chapter})")
        # 旧小说 lose 残留形：status 字段缺省（HELD）而 owner==""——视为
        # 可重拾的 LOST 等价形（不迁移已写小说）
        legacy_lost = existing.status is PropStatus.HELD and not existing.owner
        if existing.status is PropStatus.RECOVERED:
            _reject(f"prop.recover {prop}: entity already RECOVERED (ch{ev.chapter})")
        if existing.status is not PropStatus.LOST and not legacy_lost:
            _reject(
                f"prop.recover {prop}: entity is not LOST"
                f" (status={existing.status.value}, owner={existing.owner!r})"
                f" (ch{ev.chapter})"
            )
        existing.owner = ev.to
        existing.status = PropStatus.RECOVERED
        existing.events.append(f"{prop}: {ev.to} recovered (ch{ev.chapter}, {ev.evidence})")
    elif ev.op.value == "destroy":
        if existing is None:
            _reject(f"prop.destroy {prop}: entity not found (ch{ev.chapter})")
        if (
            ev.from_
            and existing.status is PropStatus.HELD
            and existing.owner
            and ev.from_ != existing.owner
        ):
            _reject(
                f"prop.destroy {prop}: declarer {ev.from_!r} != current owner"
                f" {existing.owner!r} (ch{ev.chapter})"
            )
        existing.status = PropStatus.DESTROYED
        existing.events.append(f"{prop}: destroyed (ch{ev.chapter}, {ev.evidence})")
    else:  # pragma: no cover - PropOp exhausts
        _reject(f"unknown prop op: {ev.op!r}")
    out.ops_log.append(ev.model_dump(by_alias=True))
    return out


def _check_counter_bounds(fact: CounterFact, value: int, op: str, chapter: int) -> None:
    """上下界校验（07 号票）：界声明缺席 = 无界（不拒收）。"""
    if fact.min_value is not None and value < fact.min_value:
        _reject(
            f"counter.{op} {fact.name}: balance {value} below min_value"
            f" {fact.min_value} (ch{chapter})"
        )
    if fact.max_value is not None and value > fact.max_value:
        _reject(
            f"counter.{op} {fact.name}: balance {value} above max_value"
            f" {fact.max_value} (ch{chapter})"
        )


def apply_counter_op(
    file: FactsFile,
    name: str,
    op: str,
    *,
    delta: int,
    chapter: int,
    source: str = "",
    note: str = "",
    min_value: int | None = None,
    max_value: int | None = None,
    unit: str = "",
) -> FactsFile:
    """计数器 op：单调律（increment 仅正向；set 仅种子期 chapter=0）+
    07 号票（adjust 带符号增量、上下界校验、结构化台账 entries）。

    - set：种子期建-counter，可携带 min_value/max_value/unit 声明界
    - increment：向后兼容保持 delta >= 1
    - adjust：带符号整数 delta（含负），界声明在 CounterFact 上强制
    - 每次 op 落一条 CounterLedgerEntry（chapter/delta/balance/source/note，
      为 15 号票 particle_ledger 五列投影备齐数据源）
    """
    out = file.model_copy(deep=True)
    if op == "set":
        if chapter != 0:
            _reject(f"counter.set {name}: seed-only (chapter=0), got ch{chapter}")
        fact = CounterFact(
            name=name,
            value=delta,
            history=[f"seed set={delta}"],
            min_value=min_value,
            max_value=max_value,
            unit=unit,
            entries=[
                CounterLedgerEntry(
                    chapter=chapter, delta=delta, balance=delta, source=source, note=note
                )
            ],
        )
        _check_counter_bounds(fact, fact.value, op, chapter)
        out.facts[name] = fact
    elif op == "increment":
        if delta <= 0:
            _reject(f"counter.increment {name}: delta={delta} violates monotonicity (need >=1)")
        counters = out.counters()
        existing = counters.get(name)
        if existing is None:
            _reject(f"counter.increment {name}: counter not seeded yet")
        new_value = existing.value + delta
        _check_counter_bounds(existing, new_value, op, chapter)
        existing.value = new_value
        existing.history.append(f"ch{chapter} +{delta} -> {existing.value}")
        existing.entries.append(
            CounterLedgerEntry(
                chapter=chapter, delta=delta, balance=new_value, source=source, note=note
            )
        )
    elif op == "adjust":
        counters = out.counters()
        existing = counters.get(name)
        if existing is None:
            _reject(f"counter.adjust {name}: counter not seeded yet")
        new_value = existing.value + delta
        _check_counter_bounds(existing, new_value, op, chapter)
        existing.value = new_value
        existing.history.append(f"ch{chapter} {delta:+d} -> {existing.value}")
        existing.entries.append(
            CounterLedgerEntry(
                chapter=chapter, delta=delta, balance=new_value, source=source, note=note
            )
        )
    else:  # pragma: no cover
        _reject(f"unknown counter op: {op!r}")
    entry: dict[str, Any] = {
        "dim": "counters",
        "name": name,
        "op": op,
        "delta": delta,
        "chapter": chapter,
    }
    if op == "set":
        entry.update(min_value=min_value, max_value=max_value, unit=unit)
    if source or note:
        entry.update(source=source, note=note)
    out.ops_log.append(entry)
    return out


def _identity_target(out: FactsFile, entity_id: str | None) -> IdentityFact:
    """定位 identity op 的目标实体：entity_id 指名；缺省 = 主角优先
    （向后兼容旧单实体约定）。
    """
    if entity_id is not None:
        fact = out.identities().get(entity_id)
        if fact is None:
            _reject(f"identity.apply: entity_id {entity_id!r} not found")
        return fact
    fact = out.identity()
    if fact is None:
        _reject("identity.apply: identity dim is empty (seed first)")
    return fact


def apply_identity_op(
    file: FactsFile,
    op: str,
    *,
    new_name: str | None,
    alias: str | None,
    from_ch: int,
    entity_id: str | None = None,
) -> FactsFile:
    """身份 op（07 号票多实体）：rename/set_alias 缺省作用主角实体、
    ``entity_id`` 指名；register 播种新实体（entity_id 必填且不得重复）。
    """
    out = file.model_copy(deep=True)
    if op == "register":
        if not entity_id:
            _reject("identity.register: entity_id required")
        if not new_name:
            _reject("identity.register: new_name required")
        if entity_id in out.facts:
            _reject(f"identity.register {entity_id}: entity already exists")
        out.facts[entity_id] = IdentityFact(
            narration_name=new_name,
            from_ch=from_ch,
            entity_id=entity_id,
        )
    else:
        fact = _identity_target(out, entity_id)
        if op == "rename":
            if not new_name:
                _reject("identity.rename: new_name required")
            if from_ch <= 0:
                _reject("identity.rename: from_ch bound required (>=1)")
            old = fact.narration_name
            if old not in fact.aliases:
                fact.aliases.append(old)
            fact.narration_name = new_name
            fact.from_ch = from_ch
        elif op == "set_alias":
            if not alias:
                _reject("identity.set_alias: alias required")
            if alias not in fact.aliases:
                fact.aliases.append(alias)
        else:  # pragma: no cover
            _reject(f"unknown identity op: {op!r}")
    out.ops_log.append(
        {
            "dim": "identity",
            "entity_id": entity_id,
            "op": op,
            "new_name": new_name,
            "alias": alias,
            "from_ch": from_ch,
        }
    )
    return out


# ── IO（T2）：flock + safe_write 原子写；内层无锁供 RMW 外层复用 ──────────

#: 07 号票：facts 目录单一事务锁的锁名（truth/facts/.facts —— 实际锁文件
#: 为同目录 ``.facts.lockfile``）。settle 两阶段全程与 save_facts 同域，
#: 消除 Stage 1/2 之间的 lost-update 窗口。
FACTS_DIR_LOCK_NAME = ".facts"


def facts_dir_lock(project_dir: Path) -> AbstractContextManager[None]:
    """Facts 维统一目录锁（07 号票）：所有 facts 写路径共享同一把锁。"""
    return truth_file_flock(project_dir / "truth" / "facts" / FACTS_DIR_LOCK_NAME)


def _facts_path(project_dir: Path, dim: FactsDim) -> Path:
    return project_dir / "truth" / "facts" / f"{dim.value}.json"


def load_facts(project_dir: Path, dim: FactsDim) -> FactsFile | None:
    """读 facts 文件；缺席 None（门检 WARN 降级依据），损坏 raise。"""
    path = _facts_path(project_dir, dim)
    if not path.is_file():
        return None
    try:
        return FactsFile.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as exc:
        raise TruthFileParseError(f"{path}: {exc}") from exc


def _write_facts_unlocked(path: Path, file: FactsFile) -> None:
    """无锁内层写（R3-C1）：外层持有 ``facts_dir_lock`` 时直调本函数。

    公开 ``save_facts`` 自带目录锁供独立调用方；同进程 flock 跨 fd
    无重入语义——外层持锁再进公开 save_facts 的自锁=死锁。
    """
    payload = json.dumps(file.model_dump(by_alias=True), ensure_ascii=False, indent=2)
    safe_write(path, payload)


def save_facts(project_dir: Path, file: FactsFile) -> None:
    """线程/进程安全落盘（07 号票目录锁 + safe_write 原子写）。

    与 ``apply_sidecar_ops`` 的两阶段事务同域（同一把 ``truth/facts/.facts``
    锁）——独立调用方不再可能与 settle 写侧交叠出 lost-update 窗口。
    """
    path = _facts_path(project_dir, file.dim)
    with facts_dir_lock(project_dir):
        _write_facts_unlocked(path, file)


def seed_empty(project_dir: Path) -> None:
    """pipeline-init 空种子（spec §4 F15 bootstrap）：三维 write-if-absent，幂等。"""
    for dim in FactsDim:
        path = _facts_path(project_dir, dim)
        if path.is_file():
            continue
        save_facts(
            project_dir,
            FactsFile.model_validate({"$schema": FACTS_SCHEMA, "dim": dim, "facts": {}}),
        )


_CARD_ROLES = ("protagonist", "major", "minor")

# 主角实体的约定键（与 tools/facts_backfill.py 的 IDENTITY_KEY 同一约定，
# 评审 r-20270102-08 M3）：主角卡不再按卡文件名 stem 自造平行主角实体。
_PROTAGONIST_KEY = "主角"


def seed_identity_from_cards(project_dir: Path) -> None:
    """角色卡 → identity 维幂等播种（07 号票：多实体初始化）。

    ``characters/protagonist.md`` 播种为约定主角键「主角」，其余卡按
    文件名 stem；frontmatter ``name`` 是叙事名。只补缺席实体，双重去重：
    先按键（约定键/stem 已登记即跳），再按叙事名/别名对既有实体匹配
    （settle、backfill 或旧版播种产物永不覆盖、永不重复建档）；无新实体
    不写盘；无角色卡 / 角色卡缺 ``name`` ⇒ 跳过（诚实缺名，不编实体）。

    生产入口是 ``resume_pipeline``（每次 resume 幂等补播，评审 M1）：init 时
    ``characters/`` 通常刚建好为空（genesis/import 在 init 之后写卡），init
    内调用因此通常 no-op——例外是目标目录已有角色卡而无 pipeline-state.json
    （init 只对已存在 state 文件早退），此时 init 内播种真的补建档（无害、
    幂等；评审第 2 轮 D），init 内调用保留只为满足票面「seed_empty 后调用」
    的字面与该例外形态。
    不迁移任何已写小说：已有 identity.json 原样保留缺席补齐语义。
    """
    import yaml

    from shenbi.truth_format import split_frontmatter

    paths: list[Path] = []
    proto = project_dir / "characters" / "protagonist.md"
    if proto.is_file():
        paths.append(proto)
    for sub in ("major", "minor"):
        subdir = project_dir / "characters" / sub
        if subdir.is_dir():
            paths.extend(sorted(subdir.glob("*.md")))
    cards: list[tuple[str, str, str, bool]] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        fm_text, _body = split_frontmatter(text)
        if not fm_text:
            continue
        inner = fm_text.strip()
        if inner.startswith("---"):
            inner = inner[3:]
        if inner.endswith("---"):
            inner = inner[:-3]
        try:
            fm = yaml.safe_load(inner) or {}
        except yaml.YAMLError:
            continue
        if not isinstance(fm, dict):
            continue
        name = str(fm.get("name") or "").strip()
        if not name:
            continue
        role = str(fm.get("role") or "").strip()
        is_protagonist_card = path == proto
        cards.append(
            (
                _PROTAGONIST_KEY if is_protagonist_card else path.stem,
                name,
                role,
                is_protagonist_card,
            )
        )
    if not cards:
        return
    # 评审 r-20270102-08 第 2 轮 B：读改写全程持目录锁（与 settle 两阶段事务
    # 同域）——读在锁外时，读与写之间提交的独立写者（facts 层公开 save_facts
    # 面，tools/facts_backfill.py 即一例）会被本次整档写静默覆盖，验收标准 5
    # 建立的 lost-update 不变量在播种写路径上重新出现。公开 save_facts 自带
    # 锁，同进程 flock 跨 fd 无重入语义——外层持锁再进即自锁死锁，落盘走
    # 无锁内层 _write_facts_unlocked。
    with facts_dir_lock(project_dir):
        current = load_facts(project_dir, FactsDim.IDENTITY)
        if current is None:
            current = FactsFile.model_validate(
                {"$schema": FACTS_SCHEMA, "dim": FactsDim.IDENTITY, "facts": {}}
            )
        facts = current.identities()
        added = False
        for entity_id, name, role, is_protagonist_card in cards:
            if entity_id in facts:
                continue
            if any(fact.narration_name == name or name in fact.aliases for fact in facts.values()):
                # 叙事名/别名已命中既有实体（settle 改名或 backfill 形）：
                # 重复建档会让 identity() 的主角优先解析漂移，跳过
                continue
            facts[entity_id] = IdentityFact(
                narration_name=name,
                entity_id=entity_id,
                role=role if role in _CARD_ROLES else "",
                is_protagonist=is_protagonist_card,
            )
            added = True
        if added:
            _write_facts_unlocked(_facts_path(project_dir, FactsDim.IDENTITY), current)
