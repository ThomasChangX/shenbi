"""Canonical contract loader and validator.

Despite historical naming (originally a legacy compatibility layer),
this is the current single source of truth consumed by all gates,
dispatchers, and pipeline components.

The frontmatter ``contract:`` block is the ONE editable location for a skill's
I/O. Every consumer (dispatcher, phase_runner, gates, generator) imports
``load_contract`` — the loader-uniqueness lint forbids a second reader of the
frontmatter ``contract:`` key.

Validation layers (spec §4.2, all "impossible to land"):
  * schema  — kind in OutputKind; reads/writes/updates are list[str]
  * registry — every path resolves to a concept, glob, or parametric pattern
A per-skill load does NOT check cross-skill completeness (that needs the DAG);
the contract-completeness lint (Part IV) does.
"""

from __future__ import annotations

import fnmatch
import re
import threading
from enum import StrEnum
from pathlib import Path
from typing import Any, TypedDict

import yaml

from shenbi.contracts.read_extractor_names import READ_EXTRACTOR_NAMES
from shenbi.contracts.schemas.registry import TruthFilesRegistry
from shenbi.exceptions import FrameworkError
from shenbi.gates.shared import PROJECT, SKILLS

REGISTRY_PATH = PROJECT / "docs" / "framework" / "truth-files.yaml"


class ContractError(FrameworkError):
    """A skill contract is missing, malformed, or fails registry resolution."""


class OutputKind(StrEnum):
    ARTIFACT = "artifact"  # writes a durable project file -> G2 chapter/truth validation
    REPORT = "report"  # emits a persisted report (path declared in writes) -> G2 report-type
    EPHEMERAL = "ephemeral"  # transient guidance, no persisted artifact -> output gates skip


class Contract(TypedDict):
    kind: OutputKind
    reads: list[str]
    writes: list[str]
    updates: list[str]
    read_fields: dict[str, list[str]]
    read_extractors: dict[str, str]
    write_semantics: dict[str, dict[str, Any]]


#: T12-06 (spec #22 R3): skill names are joined into repo paths at three
#: sites — kebab-case only, fail-loud on traversal/separator/mixin names.
SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def validate_skill_name(skill: str) -> str:
    if SKILL_NAME_RE.fullmatch(skill) is None:
        raise ContractError("invalid skill name", skill=skill)
    return skill


def _skill_path(skill: str) -> Path:
    validate_skill_name(skill)
    return SKILLS / skill / "SKILL.md"


#: Closed registry of read extractor names (spec #65 §4.2). Unknown names
#: fail loudly at load (never silently degrade to full text). Plan A
#: (adjudication 096): hooks_audit_scoped / recent_increments slice the
#: unboundedly-growing cumulative truth tables — implementations and the
#: closed-shape contracts live in pipeline/read_extractors.py.
#: hooks_inventory_scoped (session30 T0): the volume-boundary resolve
#: variant — 总览 full + TRIGGERED/PARTIAL candidate detail sections (pool
#: 121KB blinded the mid-pool rows the full read served at 32K head-clip).
#: hooks_overview (session31 GO③): 总览 table only for the boundary chain
#: and planning/composing consumers — the detail evidence bulk is not their
#: concern.
#: threads_overview (session31 B 批): thread_map windowed to 线索总览表 +
#: active detail sections + the current chapter's 推进表 interval ± 1 —
#: the ledger grows per volume/weave at 千万字 scale.
#: relationships_overview / locations_overview (session31 挂账清偿): the
#: reference ledgers windowed for their per-chapter / per-volume readers —
#: pair 演化轨迹 recent bullets + latest 扩容复核 + 矩阵/待兑现; location
#: identity headers + 地理位置 + recent 功能事件 rows.
#: book_strata_current (P0 读面失配批): the strata ledger appends one
#: ``# 第N大弧合成`` H1 block per arc — H2 field reads are first-wins and
#: would forever serve arc 1; this extractor serves the current (last) arc.
#: spec #87 T2: derived from the zero-dependency leaf roster (single
#: source) — adding an extractor is a 2-edit change (leaf + REGISTRY).
READ_EXTRACTORS: frozenset[str] = READ_EXTRACTOR_NAMES


def _normalize_read_item(item: Any) -> tuple[str, list[str] | None, str | None]:
    """Normalize a reads entry into (path, fields-or-None, extractor-or-None).

    Accepts a plain string or a dict ``{file, fields?}`` / ``{file,
    extractor?}``. Dict-form lets a skill annotate which fields of a truth
    file it consumes (R1 forward-compat) or name a dynamic-header extractor
    (spec #65 §4.2 — ``fields`` and ``extractor`` are mutually exclusive;
    extractor names resolve against the closed READ_EXTRACTORS registry).
    """
    if isinstance(item, str):
        return item, None, None
    if isinstance(item, dict) and "file" in item:
        fields = item.get("fields")
        extractor = item.get("extractor")
        if fields is not None and extractor is not None:
            raise ContractError(
                "contract.reads[] fields and extractor are mutually exclusive",
                field="reads",
            )
        if fields is not None and not (
            isinstance(fields, list) and all(isinstance(x, str) for x in fields)
        ):
            raise ContractError("contract.reads[].fields must be list[str]", field="reads")
        if extractor is not None:
            if not isinstance(extractor, str):
                raise ContractError(
                    "contract.reads[].extractor must be str", field="reads", extractor=extractor
                )
            if extractor not in READ_EXTRACTORS:
                raise ContractError(
                    "contract.reads[].extractor unknown",
                    field="reads",
                    extractor=extractor,
                    allowed=sorted(READ_EXTRACTORS),
                )
        return str(item["file"]), fields, extractor
    raise ContractError("contract.reads[] must be str or {file, fields?/extractor?}", field="reads")


def _normalize_write_item(item: Any, field: str, skill: str) -> tuple[str, dict[str, Any]]:
    """Normalize a writes/updates entry into (path, semantics_meta).

    Accepts a plain string (no declared semantics -> empty meta) or a dict
    {file, mode?, key?}. Dict-form is the write-semantics
    declaration (spec §3.2).
    """
    if isinstance(item, str):
        return item, {}
    if isinstance(item, dict) and "file" in item:
        meta = {k: v for k, v in item.items() if k != "file"}
        return str(item["file"]), meta
    raise ContractError(
        f"contract.{field}[] must be str or {{file, mode?}}", skill=skill, field=field
    )


# single-cell holder dict (avoids ``global``): {"entry": (stat_key, model)}
_registry_cache: dict[str, tuple[tuple[str, int, int], TruthFilesRegistry]] = {}
_REGISTRY_CACHE_LOCK = threading.Lock()

#: One slot per SKILL.md path: ``{path: (stat_key, contract)}``. The stat key
#: carries the SKILL.md ``(mtime_ns, size)`` and, because validation resolves
#: every path against it, the registry's ``(path, mtime_ns, size)`` — an
#: edited registry re-validates each skill on its next load, as before the
#: cache. The Contract instance is shared: callers only read it (audited —
#: every load_contract call site in src/ and tools/ iterates or indexes).
_contract_cache: dict[str, tuple[tuple[str, int, int, str, int, int], Contract]] = {}
_CONTRACT_CACHE_LOCK = threading.Lock()


def load_registry() -> TruthFilesRegistry:
    """Load and return the canonical file registry as a typed model.

    The single source of truth for the project file vocabulary: the YAML is
    parsed once and validated into a ``TruthFilesRegistry`` pydantic model, so a
    malformed concept/glob/pattern surfaces as a ``ValidationError`` at load
    rather than a silent synonym later. Consumers read model attributes
    (``registry.concepts``, ``registry.patterns``, ``registry.globs``).

    T1613/F215 (C28 R2a): results are cached per ``(mtime_ns, size)`` stat key
    — every dispatch, gate subprocess, and skill-template scan used to
    re-parse the 9KB YAML (~8.5ms each). The key granularity satisfies the
    deliberate no-cache rationale at audit/snapshot.py (cross-round
    vocabulary changes alter mtime_ns). The cached model instance is shared:
    callers must not mutate it (audited 2026-09-04 — zero mutation sites).
    """
    if not REGISTRY_PATH.exists():
        raise ContractError("registry missing", registry=str(REGISTRY_PATH))
    stat = REGISTRY_PATH.stat()
    key = (str(REGISTRY_PATH), stat.st_mtime_ns, stat.st_size)
    with _REGISTRY_CACHE_LOCK:
        cached = _registry_cache.get("entry")
        if cached is not None and cached[0] == key:
            return cached[1]
    model = _parse_registry_uncached()
    with _REGISTRY_CACHE_LOCK:
        _registry_cache["entry"] = (key, model)
    return model


def _parse_registry_uncached() -> TruthFilesRegistry:
    """Original parse path, kept public as the benchmark baseline (C28 T7)."""
    if not REGISTRY_PATH.exists():
        raise ContractError("registry missing", registry=str(REGISTRY_PATH))
    try:
        data = yaml.safe_load(REGISTRY_PATH.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ContractError("registry malformed YAML", registry=str(REGISTRY_PATH)) from e
    if not isinstance(data, dict):
        raise ContractError("registry malformed", registry=str(REGISTRY_PATH))
    try:
        return TruthFilesRegistry.model_validate(data)
    except ValueError as e:
        raise ContractError("registry schema invalid", registry=str(REGISTRY_PATH)) from e


def resolves(path: str, registry: TruthFilesRegistry) -> bool:
    """True if path is a concept, a declared glob, or a registered parametric."""
    concepts = {c.name for c in registry.concepts}
    if path in concepts:
        return True
    globs = [g.pattern for g in registry.globs]
    if any(fnmatch.fnmatch(path, g) for g in globs):
        return True
    # parametric: a contract may declare a parametric pattern (e.g. chapters/chapter-N.md);
    # it resolves if the registry has that parametric (lookup, not inference).
    parametrics = {p.parametric for p in registry.patterns}
    return path in parametrics


def read_frontmatter_contract(skill: str, skill_md: Path) -> dict[str, Any]:
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        raise ContractError("frontmatter missing", skill=skill)
    fm = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)  # F263: line-anchored
    if not fm:
        raise ContractError("frontmatter unterminated", skill=skill)
    try:
        data = yaml.safe_load(fm.group(1)) or {}
    except yaml.YAMLError as e:
        raise ContractError("frontmatter malformed YAML", skill=skill) from e
    if not isinstance(data, dict):
        raise ContractError("frontmatter not a mapping", skill=skill)
    contract = data.get("contract")
    if not isinstance(contract, dict):
        raise ContractError("contract block missing", skill=skill)
    return contract


def _validate(raw: dict[str, Any], skill: str, registry: TruthFilesRegistry) -> Contract:
    if "kind" not in raw:
        raise ContractError("contract.kind missing", skill=skill)
    try:
        kind = OutputKind(raw["kind"])
    except ValueError:
        raise ContractError(
            "contract.kind invalid",
            skill=skill,
            kind=raw["kind"],
            allowed=[k.value for k in OutputKind],
        ) from None

    validated: dict[str, list[str]] = {}
    read_fields: dict[str, list[str]] = {}
    read_extractors: dict[str, str] = {}
    write_semantics: dict[str, dict[str, Any]] = {}
    for field in ("reads", "writes", "updates"):
        val = raw.get(field)
        if not isinstance(val, list):
            raise ContractError(f"contract.{field} must be a list", skill=skill, field=field)
        if field == "reads":
            paths: list[str] = []
            for item in val:
                path, fields, extractor = _normalize_read_item(item)
                paths.append(path)
                if fields is not None:
                    read_fields[path] = fields
                if extractor is not None:
                    read_extractors[path] = extractor
            collected: list[str] = paths
        else:
            collected = []
            for item in val:
                path, meta = _normalize_write_item(item, field, skill)
                collected.append(path)
                if meta:
                    write_semantics[path] = meta
        for p in collected:
            if not resolves(p, registry):
                raise ContractError(
                    "contract path does not resolve in registry", skill=skill, field=field, path=p
                )
        validated[field] = collected
    return {
        "kind": kind,
        "reads": validated["reads"],
        "writes": validated["writes"],
        "updates": validated["updates"],
        "read_fields": read_fields,
        "read_extractors": read_extractors,
        "write_semantics": write_semantics,
    }


def load_contract(skill: str) -> Contract:
    """Load and fully validate a skill's frontmatter contract.

    Cached like :func:`load_registry`: while SKILL.md and the registry keep
    their ``(mtime_ns, size)``, repeated loads neither read nor parse the
    file again; a change to either reloads and re-validates. A failed load is
    never cached. The returned ``Contract`` is the shared instance.
    """
    path = _skill_path(skill)
    if not path.exists():
        raise ContractError("skill SKILL.md not found", skill=skill)
    registry = load_registry()
    skill_stat = path.stat()
    registry_stat = REGISTRY_PATH.stat()
    key = (
        str(path),
        skill_stat.st_mtime_ns,
        skill_stat.st_size,
        str(REGISTRY_PATH),
        registry_stat.st_mtime_ns,
        registry_stat.st_size,
    )
    with _CONTRACT_CACHE_LOCK:
        cached = _contract_cache.get(str(path))
    if cached is not None and cached[0] == key:
        return cached[1]
    raw = read_frontmatter_contract(skill, path)
    contract = _validate(raw, skill, registry)
    with _CONTRACT_CACHE_LOCK:
        _contract_cache[str(path)] = (key, contract)
    return contract


def requires_independent_agent(skill: str) -> bool:
    """Read the top-level frontmatter flag (not under contract:).

    A skill marked ``requires_independent_agent: true`` must run on a separate
    sub-agent so it cannot grade its own output (G3.4 independence).
    """
    path = _skill_path(skill)
    if not path.exists():
        raise ContractError("skill SKILL.md not found", skill=skill)
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return False
    fm = re.match(r"^---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.DOTALL)  # F263: line-anchored
    if not fm:
        return False
    try:
        data = yaml.safe_load(fm.group(1)) or {}
    except yaml.YAMLError:
        return False
    return bool(data.get("requires_independent_agent", False))
