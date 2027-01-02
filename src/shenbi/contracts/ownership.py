"""写所有权矩阵 + 写越权检查接口（spec 支柱四 Tier B）。

粒度由文件格式决定（spec N1）：JSON→field；markdown truth→record；chapter/report→file。
本文件含参考 OWNERSHIP 条目（genre-config.json 真实 13 顶层键 + pending_hooks.md
plant/track/resolve/state-settling 写键集），均经 tests/fixtures/ 亲手核对（v5 C1/New-A/B）。

注：全量技能 OWNERSHIP 迁移是「支柱一续」（计数以 skills/ 磁盘与对账 lint 为准）；本矩阵是 Tier B 审计消费的接口 +
参考 fixture 条目。审计粒度为 per-skill-per-file（New-H），非 per-record；值正确性不在范围。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class FileChange:
    """单个被审文件的变更描述（snapshot 产出，ownership 消费）。"""

    relpath: str
    status: Literal["added", "deleted", "modified", "unchanged"]
    changed_top_keys: tuple[str, ...] = ()  # JSON field-level
    new_record_ids: tuple[str, ...] = ()  # markdown record-level（新增记录）
    deleted_record_ids: tuple[str, ...] = ()  # 删除记录
    modified_record_keys: tuple[tuple[str, frozenset[str]], ...] = ()  # (id, 改动键集)


@dataclass(frozen=True)
class FileOwnership:
    level: Literal["field", "record_create", "record_field"]
    write_keys: frozenset[str] = field(default_factory=frozenset)
    read_keys: frozenset[str] = field(default_factory=frozenset)


# —— 参考 OWNERSHIP 条目（Tier B 审计消费；完整迁移见「支柱一续」）——
# genre-config.json：真实 13 顶层键（9 fixture 亲手核对 + chapter_word 基线
# 块，3bfc4a3b skill 模板起为写手必产出、G0.3/G2/G4/G6 同源读取；
# spec #72 增 primary_platform——可选，双平台发布层缺省，release_split v2 消费；
# spec #73 增 market_params——可选市场参数块（爽点密度/情绪带/钩子分级/声口/梗位）；
# 06 号票增 domain_lexicon——可选题材词表块（声口/喻体/收束/货币/漂移/称谓））
GENRE_KEYS = frozenset(
    {
        "approval",
        "audit_dimensions",
        "chapter_types",
        "chapter_word",
        "custom_rules",
        "domain_lexicon",
        "market_params",
        "fatigue_words",
        "pacing",
        "primary_platform",
        "trope_inventory",
        "updated",
        "version",
    }
)
# pending_hooks.md 新记录键（fixture ## hooks 16 键；state 非 status，亲手核对）
_HOOK_KEYS_NEW_RECORD = frozenset(
    {
        "id",
        "state",
        "operation",
        "type",
        "dimension",
        "content",
        "subtlety",
        "plant_chapter",
        "cultivation_interval",
        "last_reinforced",
        "max_distance",
        "escalation_curve",
        "depends_on",
        "core_hook",
        "promoted",
        "notes",
    }
)

OWNERSHIP: dict[tuple[str, str], FileOwnership] = {
    ("shenbi-genre-config", "genre-config.json"): FileOwnership(
        level="field", write_keys=GENRE_KEYS
    ),
    # pending_hooks.md 分工（分工骨架依 state-settling SKILL.md 权威声明，track
    # 服从；resolve 行字段集另依 resolve 自己的 SKILL.md）。证据/notes 是两技能
    # 契约明文允许增补的累积 bullet（settling「累积型字段（证据/notes）更新时
    # 必须重述完整历史」条款与 resolve 详情增量「仅当本章为该钩新增证据或注记
    # 时才写 证据/notes bullet」条款）；生产 ## 详情 格式被解析成记录后，累积
    # 字段进记录键集——缺位会把合法写入判成越权（票 13 修复轮评审 F1）。
    # resolve 行的 state/last_reinforced 依 resolve SKILL.md 详情增量条款
    # 「lifecycle_state / last_reinforced 单独成 bullet 即可」与模板「既有钩只发
    # colon bullet（lifecycle_state/last_reinforced/证据/notes）」——resolve 的
    # 兑现 bullet 缺位同样判越权（票 13 修复轮评审 F4）。
    ("shenbi-foreshadowing-resolve", "truth/pending_hooks.md"): FileOwnership(
        level="record_field",
        write_keys=frozenset({"state", "last_reinforced", "证据", "notes"}),
    ),
    ("shenbi-state-settling", "truth/pending_hooks.md"): FileOwnership(
        level="record_field",
        write_keys=frozenset({"last_reinforced", "subtlety", "证据", "notes"}),
    ),
}


def get_ownership(skill: str, relpath: str) -> FileOwnership | None:
    return OWNERSHIP.get((skill, relpath))


def check_write_ownership(skill: str, change: FileChange) -> list[str]:
    """检查单个文件的写越权。返回 violations（空=合规）。

    - deleted：OWNERSHIP 管控文件整体删除 → 直接违规——record/field 级粒度
      对"无 post 内容"天然失明（记录/键集载荷恒空），按 status 判（F502）；
    - field（JSON）：改动顶层键 ⊆ write_keys；
    - record_create（plant）：新增记录允许；改/删已有记录 → 越权；
    - record_field（track/resolve/state-settling）：已有记录仅可改 write_keys 内字段；
      新增/删除记录 → 越权。
    无 OWNERSHIP 条目 → 返回 []，由调用方（write_audit）做 file-level 声明写入检查。
    """
    own = get_ownership(skill, change.relpath)
    if own is None:
        return []
    if change.status == "deleted":
        return [f"{change.relpath}: 不允许删除 OWNERSHIP 管控文件"]
    v: list[str] = []
    if own.level == "field":
        bad = [k for k in change.changed_top_keys if k not in own.write_keys]
        if bad:
            v.append(
                f"{change.relpath}: 越权改 field {sorted(bad)}（允许 {sorted(own.write_keys)}）"
            )
    elif own.level == "record_create":
        if change.deleted_record_ids:
            v.append(f"{change.relpath}: 不允许删除记录 {list(change.deleted_record_ids)}")
        for rid, _keys in change.modified_record_keys:
            v.append(f"{change.relpath}: 不允许修改已有记录 id={rid}（plant 仅创建）")
    elif own.level == "record_field":
        if change.new_record_ids:
            v.append(f"{change.relpath}: 不允许新增记录 {list(change.new_record_ids)}")
        if change.deleted_record_ids:
            v.append(f"{change.relpath}: 不允许删除记录 {list(change.deleted_record_ids)}")
        for rid, keys in change.modified_record_keys:
            bad = [k for k in keys if k not in own.write_keys]
            if bad:
                v.append(
                    f"{change.relpath}: id={rid} 越权改字段 {sorted(bad)}（允许 {sorted(own.write_keys)}）"
                )
    return v
