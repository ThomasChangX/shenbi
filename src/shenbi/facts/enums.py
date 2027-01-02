"""facts 域词表（spec #80 T1）。

值集唯一定义处（status-vocab.md 域清单注册行须与本文件集合相等，
tools/lint_status_strings.py 对账）。
"""

from __future__ import annotations

from enum import StrEnum


class FactsDim(StrEnum):
    """facts 维度文件名（truth/facts/<value>.json）。"""

    PROPS = "props"
    COUNTERS = "counters"
    IDENTITY = "identity"


class PropStatus(StrEnum):
    """物象状态机（07 号票：丢失可重拾、销毁终态）。

    转移边：HELD --lose--> LOST --recover--> RECOVERED --transfer-->
    HELD；DESTROYED 为终态，拒收一切后续 op。旧小说 facts 无 status
    字段 ⇒ 解析默认 HELD（owner 为空的旧 lose 残留形按可重拾处理，
    不迁移已写小说）。
    """

    HELD = "held"
    LOST = "lost"
    RECOVERED = "recovered"
    DESTROYED = "destroyed"


class PropOp(StrEnum):
    """物象经手 op（spec #80 §4 F16：持有/传递/获得/遗失 + 07 号票重拾/销毁）。"""

    HOLD = "hold"
    TRANSFER = "transfer"
    ACQUIRE = "acquire"
    LOSE = "lose"
    RECOVER = "recover"
    DESTROY = "destroy"


class CounterOp(StrEnum):
    """计数器 op（increment 单调律保持 delta>0；adjust 带符号；set 仅种子期 chapter=0）。"""

    INCREMENT = "increment"
    SET = "set"
    ADJUST = "adjust"


class IdentityOp(StrEnum):
    """身份 op（narration_name 改名携带 from_ch 生效章界；register 播种新实体）。"""

    RENAME = "rename"
    SET_ALIAS = "set_alias"
    REGISTER = "register"
