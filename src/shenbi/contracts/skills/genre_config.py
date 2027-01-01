"""Genre-config contract model (spec workflow A batch 1).

Encodes the 9 checkable rules from shenbi-genre-config SKILL.md
"可自动检查的计数规则" table as Pydantic validators.
Canonical snake_case keys everywhere (top-level and nested); legacy camelCase /
Chinese keys are rejected (extra="forbid") so drift fails loud.
"""

from __future__ import annotations

from collections.abc import Iterator
import re
from typing import Any

from typing import get_args

from shenbi.contracts.enums import ApprovalDecision, PlatformName
from shenbi.contracts.ownership import GENRE_KEYS
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Single-source keyset authority (F214): 8 required = GENRE_KEYS minus the
# optional trope_inventory / chapter_word blocks (chapter_word baseline is
# writer-mandated since 3bfc4a3b; pre-baseline real outputs lack it).
# spec #72: primary_platform is optional too — legacy/pre-#72 configs and
# historical fixtures carry no platform declaration; consumers fall back.
_OPTIONAL_TOP_KEYS = frozenset(
    {
        "trope_inventory",
        "chapter_word",
        "primary_platform",
        "market_params",
        "domain_lexicon",
    }
)
_REQUIRED_TOP_KEYS = tuple(sorted(k for k in GENRE_KEYS if k not in _OPTIONAL_TOP_KEYS))

#: 写侧锚点占位词标记——占位词表值落库会让门禁静默空转，一律拒绝。
_LEXICON_PLACEHOLDER_MARKERS = ("示例", "占位")


def _iter_lexicon_strings(value: Any, path: str = "domain_lexicon") -> Iterator[tuple[str, str]]:
    """Yield ``(path, text)`` for every key/value string in a dumped lexicon."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield f"{path}.<key>", key
            yield from _iter_lexicon_strings(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            yield from _iter_lexicon_strings(item, f"{path}[{index}]")


class FatigueWordsConfig(BaseModel):
    """Nested ``fatigue_words`` block (snake_case keys; extra=forbid).

    The legacy Chinese keys 禁用/慎用/替换建议 were retired with the rest of
    the schema; rejecting them here prevents a config from silently bypassing
    the fatigue-word gates (the old plain-dict shape accepted them).
    """

    model_config = ConfigDict(extra="forbid")

    forbidden: list[str] = Field(default_factory=list)
    caution: list[str] = Field(default_factory=list)
    replacements: dict[str, list[str]] = Field(default_factory=dict)


class CounterAnchorRule(BaseModel):
    """Per-counter prose-anchor rule (domain_lexicon.counter_anchors entry).

    ``family`` names the prose count-word family (e.g. 名字) and ``anchors``
    the same-sentence anchor words (e.g. 鉴录) for one counter name.
    """

    model_config = ConfigDict(extra="forbid")

    counter: str
    family: list[str] = Field(default_factory=list)
    anchors: list[str] = Field(default_factory=list)


class EndingArchetypeRule(BaseModel):
    """Custom closing-archetype rule (domain_lexicon.ending_archetypes entry)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    pattern: str

    @field_validator("pattern")
    @classmethod
    def _pattern_compiles(cls, v: str) -> str:
        if not v:
            raise ValueError("ending_archetypes[].pattern must be non-empty")
        try:
            re.compile(v)
        except re.error as exc:
            raise ValueError(f"ending_archetypes[].pattern is not a valid regex: {exc}") from exc
        return v


class DomainLexiconConfig(BaseModel):
    """Optional genre-neutral ``domain_lexicon`` block (snake_case, extra=forbid).

    Carries genre-specific vocabulary formerly hardcoded in framework code.
    Every field defaults to an empty collection (neutral default).
    """

    model_config = ConfigDict(extra="forbid")

    voice_verbs: list[str] = Field(default_factory=list)
    simile_domains: dict[str, list[str]] = Field(default_factory=dict)
    opening_verb_families: dict[str, list[str]] = Field(default_factory=dict)
    monotonous_opener_families: list[str] = Field(default_factory=list)
    counter_anchors: list[CounterAnchorRule] = Field(default_factory=list)
    ending_archetypes: list[EndingArchetypeRule] = Field(default_factory=list)
    currency_units: list[str] = Field(default_factory=list)
    drift_system_terms: list[str] = Field(default_factory=list)
    drift_pattern_fingerprints: list[str] = Field(default_factory=list)
    reserved_names: list[str] = Field(default_factory=list)
    known_orgs: list[str] = Field(default_factory=list)

    @field_validator("voice_verbs")
    @classmethod
    def _voice_verbs_min_length(cls, v: list[str]) -> list[str]:
        for verb in v:
            if len(verb) < 2:
                raise ValueError(
                    f"domain_lexicon.voice_verbs entries must be at least 2 chars, got {verb!r}"
                )
        return v

    @model_validator(mode="after")
    def _reject_placeholder_and_blank_entries(self) -> DomainLexiconConfig:
        for path, text in _iter_lexicon_strings(self.model_dump()):
            if not text.strip():
                raise ValueError(f"domain_lexicon entry must not be blank: {path}")
            for marker in _LEXICON_PLACEHOLDER_MARKERS:
                if marker in text:
                    raise ValueError(
                        f"domain_lexicon placeholder entry rejected: {path}={text!r} "
                        f"contains {marker!r}; write real project vocabulary or leave it empty"
                    )
        return self


class GenreConfig(BaseModel):
    """Validated genre-config.json structure (canonical snake_case, extra=forbid).

    Rules (from SKILL.md "可自动检查的计数规则"):
    1. approval.decision must be "approved" or "rejected"
    2. fatigue_words.forbidden count <= 50
    3. Every forbidden word must have >= 1 replacement
    4. Every caution word must have >= 1 replacement
    5. chapter_types count must be 6-10
    6. audit_dimensions count must be 5-10
    7. Every disabled audit_dimension must have a custom_rules reason
    8. approval.decision is required (no approval = invalid config)
    9. Top-level keyset = 8 required keys + optional trope_inventory/chapter_word/primary_platform (spec #72)/market_params (spec #73)/domain_lexicon
    """

    model_config = {"extra": "forbid"}

    approval: dict[str, Any] = Field(default_factory=dict)
    audit_dimensions: dict[str, bool] = Field(default_factory=dict)
    chapter_types: dict[str, Any] = Field(default_factory=dict)
    chapter_word: dict[str, Any] | None = None
    custom_rules: list[dict[str, Any]] = Field(default_factory=list)
    domain_lexicon: DomainLexiconConfig = Field(default_factory=DomainLexiconConfig)
    fatigue_words: FatigueWordsConfig = Field(default_factory=FatigueWordsConfig)
    pacing: dict[str, Any] = Field(default_factory=dict)
    trope_inventory: dict[str, Any] | None = None
    # spec #82: str（payoff_magnitude_floor.min「中」）/ None（retention_anchor.to_ch）/ bool（shadow⊂int）入域
    market_params: dict[str, dict[str, int | float | str | None]] = Field(default_factory=dict)
    # spec #73: optional market-parameter block — see _market_params_structure
    primary_platform: str = ""  # spec #72: qidian|fanqie; "" = undeclared (legacy)
    updated: str = ""
    version: str = ""

    @field_validator("primary_platform")
    @classmethod
    def _primary_platform_enum(cls, v: str) -> str:
        legal = get_args(PlatformName)
        if v and v not in legal:
            raise ValueError(f"primary_platform must be {'|'.join(legal)}, got '{v}'")
        return v

    @field_validator("market_params")
    @classmethod
    def _market_params_structure(
        cls, v: dict[str, dict[str, int | float]]
    ) -> dict[str, dict[str, int | float]]:
        """Spec #73 三态：块缺席 PASS（可选）；块在场须三必键齐且值域合法。

        - payoff_density: window∈[1,10], min>=1（接线 #78 频次窗）
        # emotion_band 退役（spec #82 T3：schema 校验在、零消费——存量容忍新项目勿写）
        - hook_grading: max_consecutive_micro∈[1,3]（接线 #78 轮换门）
        - voice_density_min / meme_quota / quote_type_quota: 数值域 #76 定档
          （voice_density_min∈[0,5] / meme_quota∈[1,20] /
          quote_type_quota∈[0,10] 可选——缺省代入在 lint 消费端）
        """
        if not v:
            return v
        # spec #82 T3: emotion_band 退役（死键——schema 校验在、零消费）；
        # 存量配置携带该键仍容忍（子键多余不拒），新键九个入域。
        required = ("payoff_density", "hook_grading")
        for key in required:
            if key not in v:
                raise ValueError(f"market_params: missing sub-key '{key}'")
        pd = v["payoff_density"]
        if not 1 <= pd.get("window", -1) <= 10 or pd.get("min", 0) < 1:
            raise ValueError(f"market_params.payoff_density: window∈[1,10]/min>=1, got {pd}")
        hg = v["hook_grading"]
        if not 1 <= hg.get("max_consecutive_micro", -1) <= 3:
            raise ValueError(f"market_params.hook_grading: max_consecutive_micro∈[1,3], got {hg}")
        # spec #95 T2: 卷期开卷热协议（可选——扁平标量子键；planning/drafting 经
        # volume_opening_protocol extractor 常驻注入；shadow 位为门运行时旗标非内容）
        vop = v.get("volume_opening_protocol")
        if vop is not None:
            # 值型（扁平标量 int|float|str|None）由字段注解经 pydantic mode-after
            # 保证；validator 只拦结构面：空块与空键。
            if not vop:
                raise ValueError(
                    "market_params.volume_opening_protocol: 须为非空子键 dict（扁平标量）"
                )
            for k in vop:
                if not k:
                    raise ValueError(
                        f"market_params.volume_opening_protocol: 键须非空 str, got {k!r}"
                    )
        # spec #82 T3 新键域（全部可选——缺席由消费端退 WARN；shadow 子键 bool⊂int 天然入域）：
        csc = v.get("cold_streak_cap")
        if csc is not None and not 1 <= csc.get("max", -1) <= 12:
            raise ValueError(f"market_params.cold_streak_cap: max∈[1,12], got {csc}")
        hhf = v.get("hot_hook_floor")
        if hhf is not None and (not 1 <= hhf.get("window", -1) <= 50 or hhf.get("min", 0) < 1):
            raise ValueError(f"market_params.hot_hook_floor: window∈[1,50]/min>=1, got {hhf}")
        pmf = v.get("payoff_magnitude_floor")
        if pmf is not None and not 1 <= pmf.get("window", -1) <= 50:
            raise ValueError(f"market_params.payoff_magnitude_floor: window∈[1,50], got {pmf}")
        tp = v.get("temperature_profile")
        if tp is not None and (
            not 1 <= tp.get("window", -1) <= 50 or not 0 < tp.get("hot_ratio_min", -1) <= 1
        ):
            raise ValueError(
                f"market_params.temperature_profile: window∈[1,50]/hot_ratio_min∈(0,1], got {tp}"
            )
        hma = v.get("hook_max_age")
        if hma is not None and not 1 <= hma.get("max", -1) <= 50:
            raise ValueError(f"market_params.hook_max_age: max∈[1,50], got {hma}")
        hdb = v.get("hook_defer_budget")
        if hdb is not None and not 0 <= hdb.get("per_volume", -1) <= 20:
            raise ValueError(f"market_params.hook_defer_budget: per_volume∈[0,20], got {hdb}")
        ra = v.get("retention_anchor")
        if ra is not None:
            if ra.get("from_ch", 0) < 1:
                raise ValueError(f"market_params.retention_anchor: from_ch>=1, got {ra}")
            to_ch = ra.get("to_ch")
            if to_ch is not None and to_ch < ra["from_ch"]:
                raise ValueError(
                    f"market_params.retention_anchor: to_ch None 或 >= from_ch, got {ra}"
                )
        # spec #76 数值域定档（#73 遗留债务清偿）：
        # - voice_density_min.min_per_chapter ∈ [0,5]
        # - meme_quota.per_volume ∈ [1,20]
        # - quote_type_quota.burning_per_volume ∈ [0,10]（可选键；缺省代入
        #   属 lint 消费端——validator 保持无副作用）
        # spec #118 T1 两级拆分：旧键检查改在场守卫（presence_min-only 新式
        # config 不被缺省 -1 误拒）；在场臂新键 presence_min∈[1,5]——0 非法，
        # 堵逐书清零 hard 臂面；旧键 min_per_chapter 语义=密度/WARN 臂。
        vdm = v.get("voice_density_min")
        if vdm is not None and "min_per_chapter" in vdm and not 0 <= vdm["min_per_chapter"] <= 5:
            raise ValueError(f"market_params.voice_density_min: min_per_chapter∈[0,5], got {vdm}")
        vpm = vdm.get("presence_min") if isinstance(vdm, dict) else None
        if vpm is not None and not 1 <= int(vpm) <= 5:
            raise ValueError(f"market_params.voice_density_min.presence_min∈[1,5], got {vpm}")
        mq = v.get("meme_quota")
        if mq is not None and not 1 <= mq.get("per_volume", -1) <= 20:
            raise ValueError(f"market_params.meme_quota: per_volume∈[1,20], got {mq}")
        qtq = v.get("quote_type_quota")
        if qtq is not None and not 0 <= qtq.get("burning_per_volume", -1) <= 10:
            raise ValueError(
                f"market_params.quote_type_quota: burning_per_volume∈[0,10], got {qtq}"
            )
        # spec #77 style_fingerprint（嵌套可选块；plan 域表）
        rw = v.get("recall_window")
        if rw is not None and not 3 <= float(rw.get("window", -1)) <= 20:
            raise ValueError(f"market_params.recall_window: window∈[3,20], got {rw}")
        sf = v.get("style_fingerprint")
        _SF_RANGES = {
            "question_per_k": (1, 40),
            "simile_share": (0.5, 1.0),
            "simile_min_n": (1, 20),
            "opener_run": (2, 6),
            "opener_share": (0.2, 1.0),
            "dialogue_min_chars": (50, 2000),
        }
        if sf is not None:
            for k, (lo, hi) in _SF_RANGES.items():
                if k in sf and not lo <= float(sf[k]) <= hi:
                    raise ValueError(
                        f"market_params.style_fingerprint.{k}: ∈[{lo},{hi}], got {sf[k]}"
                    )
        return v

    @model_validator(mode="before")
    @classmethod
    def _top_level_keyset(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        for key in data:
            if key not in GENRE_KEYS:
                raise ValueError(
                    f"unknown top-level key '{key}' (allowed: 8 required + optional trope_inventory/chapter_word/primary_platform/market_params/domain_lexicon)"
                )
        missing = [k for k in _REQUIRED_TOP_KEYS if k not in data]
        if missing:
            raise ValueError(f"missing required top-level keys: {missing}")
        return data

    @model_validator(mode="after")
    def _approval_decision_valid(self) -> GenreConfig:
        decision = self.approval.get("decision", "")
        if decision and decision not in get_args(ApprovalDecision):
            raise ValueError(
                f"approval.decision must be one of {get_args(ApprovalDecision)}, got '{decision}'"
            )
        if not self.approval or not self.approval.get("decision"):
            raise ValueError("approval.decision is required (rule 8)")
        return self

    @model_validator(mode="after")
    def _fatigue_word_count(self) -> GenreConfig:
        banned = self.fatigue_words.forbidden
        if len(banned) > 50:
            raise ValueError(f"禁用词数 {len(banned)} > 50")
        return self

    @model_validator(mode="after")
    def _banned_words_have_replacements(self) -> GenreConfig:
        replacements = self.fatigue_words.replacements
        for word in self.fatigue_words.forbidden:
            if not replacements.get(word, []):
                raise ValueError(f"禁用词 '{word}' 无替换建议")
        return self

    @model_validator(mode="after")
    def _cautioned_words_have_replacements(self) -> GenreConfig:
        replacements = self.fatigue_words.replacements
        for word in self.fatigue_words.caution:
            if not replacements.get(word, []):
                raise ValueError(f"慎用词 '{word}' 无替换建议")
        return self

    @model_validator(mode="after")
    def _chapter_type_count(self) -> GenreConfig:
        count = len(self.chapter_types)
        if not 6 <= count <= 10:
            raise ValueError(f"chapter_types count {count} not in [6, 10]")
        return self

    @model_validator(mode="after")
    def _audit_dimension_count(self) -> GenreConfig:
        count = len(self.audit_dimensions)
        if not 5 <= count <= 10:
            raise ValueError(f"audit_dimensions count {count} not in [5, 10]")
        return self

    @model_validator(mode="after")
    def _disabled_dimensions_have_rules(self) -> GenreConfig:
        disabled = [k for k, v in self.audit_dimensions.items() if v is False]
        if disabled:  # F216: empty custom_rules must not skip the check
            rule_texts = " ".join(
                str(r.get("description", "")) + str(r.get("id", "")) for r in self.custom_rules
            )
            for dim in disabled:
                if dim not in rule_texts:
                    raise ValueError(
                        f"auditDimension '{dim}' set to false but no custom_rules reason found"
                    )
        return self


Report = GenreConfig
