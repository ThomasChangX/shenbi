"""facts 域 pydantic schema（spec #80 T1）。

``FactsFile`` 按 ``dim`` 判 ``facts`` 值类型（model_validator 收口）——
props→PropFact、counters→CounterFact、identity→IdentityFact。事件 op
字段直接用枚举类型（``PropOp`` 等）——值集唯一信源在 enums.py。
"""

from __future__ import annotations

from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from shenbi.facts.enums import CounterOp, FactsDim, IdentityOp, PropOp, PropStatus

FACTS_SCHEMA = "shenbi-facts-v1"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class PropFact(StrictModel):
    entity: str
    owner: str
    events: list[str] = []
    # 07 号票：向后兼容默认——旧 facts JSON 无 status 字段解析即 HELD
    status: PropStatus = PropStatus.HELD


class CounterLedgerEntry(StrictModel):
    """结构化台账条目（07 号票，为 15 号票 particle_ledger 五列投影备齐数据源）。"""

    chapter: int
    delta: int
    balance: int
    source: str = ""
    note: str = ""


class CounterFact(StrictModel):
    name: str
    value: int
    history: list[str] = []
    # 07 号票：可选上下界与单位（缺省 = 无界），entries 为结构化台账
    min_value: int | None = None
    max_value: int | None = None
    unit: str = ""
    entries: list[CounterLedgerEntry] = []


class IdentityFact(StrictModel):
    narration_name: str
    from_ch: int = 1
    aliases: list[str] = []
    # 07 号票：多实体扩展（entity_id 与 facts 字典键一致；缺省保持旧单实体形）
    entity_id: str = ""
    role: str = ""
    category: str = ""
    note: str = ""
    is_protagonist: bool = False


class PropTransferEvent(StrictModel):
    op: PropOp
    prop: str
    from_: str = Field(default="", alias="from")
    to: str = ""
    evidence: str = ""
    chapter: int = 0


class CounterEvent(StrictModel):
    name: str
    op: CounterOp
    delta: int
    chapter: int
    # 07 号票：对应 CounterFact 新字段的可选元数据（set 携带界/单位；
    # increment/adjust 携带台账 source/note）
    min_value: int | None = None
    max_value: int | None = None
    unit: str = ""
    source: str = ""
    note: str = ""


class IdentityEvent(StrictModel):
    op: IdentityOp
    new_name: str | None = None
    alias: str | None = None
    from_ch: int = 0
    # 07 号票：多实体目标（register 必填；rename/set_alias 缺省 = 主角优先）
    entity_id: str | None = None


_FACT_MODEL_BY_DIM: dict[str, type[PropFact | CounterFact | IdentityFact]] = {
    FactsDim.PROPS: PropFact,
    FactsDim.COUNTERS: CounterFact,
    FactsDim.IDENTITY: IdentityFact,
}


class FactsFile(StrictModel):
    schema_: str = Field(alias="$schema")
    dim: FactsDim
    facts: dict[str, PropFact | CounterFact | IdentityFact] = {}
    ops_log: list[dict[str, Any]] = []

    @model_validator(mode="before")
    @classmethod
    def _schema_literal(cls, data: Any) -> Any:
        if isinstance(data, dict):
            schema_val = data.get("$schema")
            if schema_val is not None and schema_val != FACTS_SCHEMA:
                raise ValueError(f"$schema must be {FACTS_SCHEMA!r}, got {schema_val!r}")
        return data

    @model_validator(mode="after")
    def _facts_match_dim(self) -> FactsFile:
        model = _FACT_MODEL_BY_DIM[self.dim]
        for key, value in self.facts.items():
            if not isinstance(value, model):
                raise ValueError(
                    f"dim={self.dim} but facts[{key!r}] is {type(value).__name__},"
                    f" expected {model.__name__}"
                )
        return self

    @property
    def is_empty(self) -> bool:
        """空种子语义（spec rev5 R4-M2）：键缺失 ≡ 维缺失 ⇒ 门检 WARN。"""
        return not self.facts

    def props(self) -> dict[str, PropFact]:
        """dim=props 专用类型化访问；其它 dim 调用即 ValueError。"""
        if self.dim is not FactsDim.PROPS:
            raise ValueError(f"props() on dim={self.dim}")
        return cast(dict[str, PropFact], self.facts)

    def counters(self) -> dict[str, CounterFact]:
        if self.dim is not FactsDim.COUNTERS:
            raise ValueError(f"counters() on dim={self.dim}")
        return cast(dict[str, CounterFact], self.facts)

    def identity(self, entity_id: str | None = None) -> IdentityFact | None:
        """单实体访问（向后兼容）：``entity_id`` 指名取条目；缺省取主角
        实体（``is_protagonist``）优先，否则首个条目（旧单实体约定）。
        """
        if self.dim is not FactsDim.IDENTITY:
            raise ValueError(f"identity() on dim={self.dim}")
        facts = cast(dict[str, IdentityFact], self.facts)
        if entity_id is not None:
            return facts.get(entity_id)
        for value in facts.values():
            if value.is_protagonist:
                return value
        for value in facts.values():
            return value
        return None

    def identities(self) -> dict[str, IdentityFact]:
        """Identity 维全字典访问（07 号票多实体）。"""
        if self.dim is not FactsDim.IDENTITY:
            raise ValueError(f"identities() on dim={self.dim}")
        return cast(dict[str, IdentityFact], self.facts)


__all__ = [
    "FACTS_SCHEMA",
    "CounterEvent",
    "CounterFact",
    "CounterLedgerEntry",
    "CounterOp",
    "FactsDim",
    "FactsFile",
    "IdentityEvent",
    "IdentityFact",
    "IdentityOp",
    "PropFact",
    "PropOp",
    "PropStatus",
    "PropTransferEvent",
]
