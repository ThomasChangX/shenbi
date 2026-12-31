"""Spec #76 voice lexicon: shared single-source vocabulary for voice checks.

Consumed by G4.cd (chapter density), tools/lint_voice_meme.py (chapter/volume
modes) — one definition, no drift. Deterministic closed sets only; counting
is exact-string / regex over the stripped chapter body (G2 snapshot-exempt
domain), never LLM-judged.

06 号票：题材专属词表不再硬编码在框架代码里，统一由 genre-config.json 的
可选 ``domain_lexicon`` 块提供；模块级默认常量为中性空集，经
:func:`load_domain_lexicon` 读取项目配置。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

from pydantic import ValidationError

from shenbi.contracts.skills.genre_config import DomainLexiconConfig
from shenbi.logging import get_logger
from shenbi.text.cjk import CJK_CHAR_CLASS
from shenbi.truth_format import split_frontmatter

log = get_logger(__name__)

#: 账房动词族（封闭多字形集）——中性默认空集，由 domain_lexicon.voice_verbs 提供。
#: 单字排除：每项长度须 ≥2（schema validator 同源校验）。
ACCOUNTING_VERBS: tuple[str, ...] = ()

#: 自嘲式反问收尾句式（protagonist voice_profile 形态——反问+自答/吧呢收束）。
#: 密度下限缺省（genre-config 缺席时消费端回退——validator 不代入，无副作用）。
DEFAULT_VOICE_DENSITY_MIN = 2

#: 声口在场性 hard 臂缺省（spec #118 T1 裁定 B 两级拆分：在场 ≥1 hard——三类
#: 信号（口癖精确串/声口动词任一/自嘲反问）任一在场即过，absent＝三类全零才
#: FAIL）。genre-config 覆盖键 voice_density_min.presence_min（validator 域
#: [1,5]——0 非法，堵逐书清零 hard 臂面）；旧键 min_per_chapter 只填密度/WARN
#: 臂（deprecate）。
#: v1 (2026-11-20, spec #118): 1（vol1 定标，跨书重跑复核——B5）
DEFAULT_VOICE_PRESENCE_MIN = 1

#: 喻体域词表（domain_lexicon.simile_domains 提供）——中性默认空集。
#: 「其他」不入词表——>70% 其他降级 INFO「词表需扩」；空词表时消费端跳过指标。
SIMILE_DOMAINS: dict[str, tuple[str, ...]] = {}

#: 开头动作动词族（domain_lexicon.opening_verb_families 提供）——中性默认空集。
OPENING_VERB_FAMILIES: dict[str, tuple[str, ...]] = {}

#: 缺省通用中文货币单位字（后缀字符集）——1 至 4 字单位须以其中之一收尾。
#: 量度词（斤/斗/石）不列入，避免「一斗米」「两百斤」被读成金额；
#: 角/分/厘/毫/毛/圆/吊等通用货币单位列入，题材专名走 currency_units 配置。
#: 「块」既作口语货币单位也作量词（如「三块石板」），缺省口径保留其货币
#: 读法并在此注明两义。
DEFAULT_CURRENCY_UNIT_CHARS = "文钱元两块角分厘毫毛圆吊贯币锭银铜金铢缗"

#: 数字与「半」不参与单位前缀（避免「三百」「三两」回溯误配成金额）。
_NUMERAL_AND_HALF_CHARS = "零一二两三四五六七八九十百千万半"

#: 十进制复合金额的层级（同层等价：元/圆/块、角/毛），每层进率 10。
_CURRENCY_LEVELS: tuple[tuple[str, ...], ...] = (
    ("元", "圆", "块"),
    ("角", "毛"),
    ("分",),
    ("厘",),
    ("毫",),
)
_CURRENCY_LEVEL_OF: dict[str, int] = {
    ch: level for level, chars in enumerate(_CURRENCY_LEVELS) for ch in chars
}
_CURRENCY_LEVEL_FACTOR = 10

#: 数位字类（不含「两」）。「两」作数词（=2）只出现在数词 token 首位
#: （两文/两百文/两千五百元/两角五分）；跟在其它数位字之后的「两」必是
#: 货币/重量单位（三两/十两白银/二十三两银）。
_CURRENCY_DIGIT_CLASS = r"[零一二三四五六七八九十百千\d]"

#: 数词 token 整形：首位可「两」，其余位置只宽数位字——「三两银」不再被
#: 贪婪吞成数词 token「三两」（旧读 2，与「三两」的 3 同笔异值）。
_CURRENCY_NUMERAL_RUN = rf"(?:两{_CURRENCY_DIGIT_CLASS}*|{_CURRENCY_DIGIT_CLASS}+)"

#: 复合链连接位（单位字之后）的单个数字字：「两」合法——它必紧跟在单位字
#: 之后、自成一个小 token 的首位（八块两毛/三角两分/两毛五分）。
_CURRENCY_LINK_NUMERAL = r"[零一二两三四五六七八九十百千\d]"

_CURRENCY_PREFIX = rf"(?:(?![{_NUMERAL_AND_HALF_CHARS}]){CJK_CHAR_CLASS}){{0,3}}"

#: 歧义单位字（分/厘/毫）后面允许出现的字符：边界、标点（含备忘/账本表格
#: 的竖线分隔）、数字/量词、货币相关字与常见虚词。据此排除「十分钟」
#: 「十分满意」「十分之一」「一毫不差」这类同形常用词，而不靠枚举形容词词表。
_CURRENCY_NEXT_OK = (
    r"(?=$|[\s，。！？；：、,.!?;:）)\]】》」』”’—…·\-/|｜]"
    rf"|[{_NUMERAL_AND_HALF_CHARS}\d]"
    "|[文钱元两块角分厘毫毛圆吊贯币锭银铜金铢缗的里余多来左右])"
)

#: 显式货币字跟随集：「N十分」「百千万分」唯一豁免出口（三十分钱/一百分银）。
_CURRENCY_MONEY_FOLLOW = r"[文钱元两块角毛分厘毫圆吊贯币锭银铜金铢缗]"

#: 「分」守卫：任何位置的「分」都须后接 _CURRENCY_NEXT_OK，并排除
#: [二三四五六七八九两]十分 与 [百千万]分（三十分/二十分的时间读法、
#: 百分之/万分之一的分数读法），除非后接显式货币字（三十分钱/一百分银）；
#: 八十五分/十分钱/「袋底还剩十分。」保持可读（十前无数位字不命中排除）。
_FEN_GUARD = (
    r"(?:(?<![二三四五六七八九两]十)(?<![百千万])分"
    + _CURRENCY_NEXT_OK
    + r"|分(?="
    + _CURRENCY_MONEY_FOLLOW
    + r"))"
)

_CN_DIGIT_VALUES = {
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _guarded_unit_fragment(unit: str) -> str:
    """Per-unit fragment with the homograph guards applied to 分/厘/毫."""
    if unit == "分":
        return _FEN_GUARD
    if unit == "厘":
        return "厘" + _CURRENCY_NEXT_OK
    if unit == "毫":
        return "毫" + _CURRENCY_NEXT_OK
    return re.escape(unit)


def _default_unit_pattern() -> str:
    """Build the default unit-chain fragment (and its homograph guards)."""
    p = _CURRENCY_PREFIX
    num = _CURRENCY_LINK_NUMERAL
    u0 = p + r"[元圆块]"
    u1 = p + r"[角毛]"
    u2 = p + _FEN_GUARD
    u3 = p + r"厘" + _CURRENCY_NEXT_OK
    u4 = p + r"毫" + _CURRENCY_NEXT_OK
    others = p + r"[文钱两吊贯币锭银铜金铢缗]"
    chain0 = u0 + rf"(?:{num}{u1})?(?:{num}{u2})?(?:{num}{u3})?(?:{num}{u4})?"
    chain1 = u1 + rf"(?:{num}{u2})?(?:{num}{u3})?(?:{num}{u4})?"
    chain2 = u2 + rf"(?:{num}{u3})?(?:{num}{u4})?"
    chain3 = u3 + rf"(?:{num}{u4})?"
    return "(?:" + "|".join((chain0, chain1, chain2, chain3, u4, others)) + ")"


_SELF_MOCK_RE = re.compile(r"[^。！？]{2,24}(吧|呢|不成|得了)[？?]\s*$", re.MULTILINE)


def load_domain_lexicon(project_dir: str | Path | None) -> DomainLexiconConfig:
    """Read ``genre-config.json -> domain_lexicon`` from *project_dir*.

    Missing project, missing file, missing block, unreadable JSON or an
    invalid block all fall back to the neutral empty :class:`DomainLexiconConfig`
    (an invalid block is logged as a warning; G4 genre-config reports the error).
    """
    if not project_dir:
        return DomainLexiconConfig()
    gc = Path(project_dir) / "genre-config.json"
    if not gc.is_file():
        return DomainLexiconConfig()
    try:
        data = json.loads(gc.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DomainLexiconConfig()
    block = data.get("domain_lexicon") if isinstance(data, dict) else None
    if not isinstance(block, dict):
        return DomainLexiconConfig()
    try:
        return DomainLexiconConfig.model_validate(block)
    except ValidationError as exc:
        log.warning(
            "domain_lexicon_invalid",
            project_dir=str(project_dir),
            error=str(exc),
        )
        return DomainLexiconConfig()


def currency_unit_pattern(units: Sequence[str] | None = None) -> str:
    """Regex fragment matching the configured currency units.

    Units on the decimal ladder (:data:`_CURRENCY_LEVEL_OF` — 元/圆/块, 角/毛,
    分, 厘, 毫) build the same descending compound chain as the neutral
    default and share one merge computation in :func:`parse_currency_amount`
    (八角五分 → 85 with units=["元","角","分"] and with none); proper-noun
    units (灵石) stay exact single-unit matches. With no configured units the
    neutral default matches a 1-4 character generic Chinese unit whose final
    character is a common currency unit (文/钱/元/角/分/…), plus the
    descending decimal compound chain (e.g. 八角五分, 八块五毛). Ordinary
    counters such as 三样/五个/十二年 and measure words such as 斤/斗/石 never
    read as amounts, and a unit-less 「三百」 is not backtracked into a number.
    Homograph guards keep 分钟/秒钟, fractions (十分之一/百分之), degree
    adverbs (十分满意/七分熟) and the N十分 time family (三十分/二十分) from
    reading as currency unless an explicit currency character follows
    (十分钱/三十分钱); 毫/厘 idioms (一毫不差) are likewise excluded; 「块」 is
    both a colloquial currency unit and a measure word. 「两」 reads as the
    numeral 2 only at a numeral token's head (两百文/两千五百元/两角五分);
    after another digit character it is a weight/currency unit (三两银/二十三两银).
    Compound amounts merge into the trailing unit's scale (八角五分 → 85 in
    分) while a standalone unit keeps its face value (九角 → 9 in 角) — these
    are different scales, so cross-surface comparison must go through
    :func:`currency_amount_canonical` to unify them.
    """
    cleaned = sorted({u for u in (units or ()) if u}, key=len, reverse=True)
    if not cleaned:
        return _default_unit_pattern()
    levels: dict[int, list[str]] = {}
    others: list[str] = []
    for u in cleaned:
        level = _CURRENCY_LEVEL_OF.get(u)
        if level is None:
            others.append(u)
        else:
            levels.setdefault(level, []).append(u)
    parts: list[str] = []
    if levels:
        ordered = sorted(levels)
        for idx, start in enumerate(ordered):
            chain = "(?:" + "|".join(_guarded_unit_fragment(u) for u in levels[start]) + ")"
            for lower in ordered[idx + 1 :]:
                chain += (
                    rf"(?:{_CURRENCY_LINK_NUMERAL}"
                    + "(?:"
                    + "|".join(_guarded_unit_fragment(u) for u in levels[lower])
                    + ")"
                    + ")?"
                )
            parts.append(chain)
    if others:
        parts.append("(?:" + "|".join(re.escape(u) for u in others) + ")")
    return "(?:" + "|".join(parts) + ")"


def currency_amount_pattern(units: Sequence[str] | None = None) -> str:
    """Regex fragment matching a full amount: numeral run + unit chain + optional 半."""
    return _CURRENCY_NUMERAL_RUN + currency_unit_pattern(units) + r"半?"


@lru_cache(maxsize=64)
def _amount_token_re(cleaned: tuple[str, ...]) -> re.Pattern[str]:
    """Numeral-run + single-unit tokenizer shared by both unit paths.

    The flat single-unit alternatives mirror the chain's homograph guards
    (分/厘/毫 guarded) so a direct :func:`parse_currency_amount` call reads
    the same token space its chain matcher matches. The filler prefix is
    lazy: a unit character adjacent to the numeral is always taken as the
    unit (八块两毛 → (八,块)(两,毛) = 82), never skipped as filler.
    """
    if cleaned:
        unit_alt = "(?:" + "|".join(_guarded_unit_fragment(u) for u in cleaned) + ")"
    else:
        plain = "[元圆块角毛文钱两吊贯币锭银铜金铢缗]"
        unit_alt = (
            "(?:"
            + _FEN_GUARD
            + "|厘"
            + _CURRENCY_NEXT_OK
            + "|毫"
            + _CURRENCY_NEXT_OK
            + "|"
            + plain
            + ")"
        )
    prefix = _CURRENCY_PREFIX.replace("{0,3}", "{0,3}?")
    return re.compile(rf"({_CURRENCY_NUMERAL_RUN})(?:{prefix})?({unit_alt})")


def _split_amount_tokens(text: str, units: Sequence[str] | None) -> list[tuple[str, str]]:
    """Split an amount into (numeral token, unit string) pairs."""
    cleaned = tuple(sorted({u for u in (units or ()) if u}, key=len, reverse=True))
    return _amount_token_re(cleaned).findall(text)


def _parse_cn_number(tok: str) -> float | None:
    """Parse a Chinese/Arabic numeral token (supports 零/两/十/百/千).

    「两」只作数词首位（两百/两千五百）；数位字连写（三五/三两）非法——
    直接返回 ``None``，不静默覆盖前一位数字。
    """
    tok = tok.strip()
    if not tok:
        return None
    if tok.isdigit():
        return float(int(tok))
    total = 0
    num = 0
    for ch in tok:
        if ch in _CN_DIGIT_VALUES:
            if num:
                return None  # consecutive unit digits (三五/三两) never parse
            num = _CN_DIGIT_VALUES[ch]
        elif ch == "零":
            num = 0
        elif ch == "十":
            total += (num or 1) * 10
            num = 0
        elif ch == "百":
            total += (num or 1) * 100
            num = 0
        elif ch == "千":
            total += (num or 1) * 1000
            num = 0
        else:
            return None
    if not (total or num):
        return None
    return float(total + num)


def _strip_trailing_half(raw: str) -> tuple[str, float] | None:
    """Strip a trailing 半 (worth 0.5 in the trailing unit's scale)."""
    text = raw.strip()
    if text.endswith("半"):
        text = text[:-1]
        return text, 0.5
    return (text, 0.0) if text else None


def parse_currency_amount(raw: str, units: Sequence[str] | None = None) -> float | None:
    """Parse an amount matched by :func:`currency_amount_pattern`.

    Both unit paths (configured and neutral default) share one tokenizer and
    one merge computation: the token sequence merges into its trailing unit
    using decimal level steps (八角五分 → 85, 八块两毛 → 82, 一厘五毫 → 15); a
    standalone unit keeps its numeric value (一百零三角 → 103) and a trailing
    半 adds 0.5 in the trailing unit's scale. Returns ``None`` for
    unparseable input. 「两」 reads as the numeral 2 only at a numeral
    token's head (两百文 → 200); after another digit character it is a unit
    (三两银/三两银子 → 3). The merged value sits in the trailing unit's scale
    while a standalone value keeps its face — different scales, so
    cross-surface comparison goes through :func:`currency_amount_canonical`.
    """
    if not raw:
        return None
    stripped = _strip_trailing_half(raw)
    if stripped is None:
        return None
    text, half = stripped
    tokens = _split_amount_tokens(text, units)
    if not tokens:
        return None
    value: float | None = None
    prev_level: int | None = None
    for num_tok, unit in tokens:
        num = _parse_cn_number(num_tok)
        if num is None:
            return None
        level = _CURRENCY_LEVEL_OF.get(unit)
        if value is None:
            value = num
        elif prev_level is None or level is None or level <= prev_level:
            return None
        else:
            value = value * (_CURRENCY_LEVEL_FACTOR ** (level - prev_level)) + num
        prev_level = level
    if value is None:
        return None
    result = value + half
    return int(result) if result.is_integer() else result


def currency_amount_canonical(
    raw: str, units: Sequence[str] | None = None
) -> tuple[str, float] | None:
    """Scale-tagged amount for cross-surface comparison (量纲统一).

    Decimal-ladder amounts (元/圆/块=1, 角/毛=0.1, 分=0.01, 厘=0.001,
    毫=0.0001) return ``("元", value_in_yuan)`` — 八角五分 → ("元", 0.85)
    while 九角 → ("元", 0.9), so a cross-chapter balance delta of +0.05 元
    never reads as 85−9. A single non-decimal unit (文/两/灵石…) keeps its
    face value tagged by that unit (一百九十二文 → ("文", 192.0)); mixed
    scales (三两五钱), multi-token non-decimal chains and unparseable input
    return ``None``.
    """
    if not raw:
        return None
    stripped = _strip_trailing_half(raw)
    if stripped is None:
        return None
    text, half = stripped
    tokens = _split_amount_tokens(text, units)
    if not tokens:
        return None
    nums: list[float] = []
    levels: list[int] = []
    for num_tok, unit in tokens:
        num = _parse_cn_number(num_tok)
        if num is None:
            return None
        level = _CURRENCY_LEVEL_OF.get(unit)
        if level is None:
            # non-decimal unit: only a lone unit keeps a comparable face
            # value; mixed scales and multi-token chains have no common scale
            if len(tokens) > 1 or nums:
                return None
            return (unit, num + half)
        nums.append(num)
        levels.append(level)
    total = sum(
        num * (_CURRENCY_LEVEL_FACTOR**-level) for num, level in zip(nums, levels, strict=True)
    )
    if half:
        total += half * (_CURRENCY_LEVEL_FACTOR ** -levels[-1])
    return ("元", total)


def catchphrases_from_card(card_text: str) -> list[str]:
    """Extract protagonist catchphrases from card YAML frontmatter.

    Frontmatter fence boundary is single-sourced via
    :func:`shenbi.truth_format.split_frontmatter` (same boundary as
    ``read_character_card``). A scalar ``catchphrases`` value is one phrase;
    values that are neither a list nor a string are ignored.
    yaml.safe_load precedent (chapter_drafting frontmatter parsing); 类括注
    剥离——`（初期）` 等尾注剥去取净串（xinghuo-ranqiong fixture 卡全带括注）。
    """
    fm_text, _body = split_frontmatter(card_text)
    if not fm_text:
        return []
    fm_core = "\n".join(fm_text.split("\n")[1:-2])
    try:
        import yaml

        fm = yaml.safe_load(fm_core)
    except Exception:  # noqa: BLE001 (C13 allowlist: broad catch, structured fallback below)
        return []
    if not isinstance(fm, dict):
        return []
    raw = fm.get("voice_profile")
    if not isinstance(raw, dict):
        return []
    catchphrases = raw.get("catchphrases")
    if isinstance(catchphrases, str):
        phrases: list[object] = [catchphrases]
    elif isinstance(catchphrases, list):
        phrases = catchphrases
    else:
        return []
    out: list[str] = []
    for phrase in phrases:
        if not isinstance(phrase, str):
            continue
        net = re.sub(r"[（(][^）)]*[）)]", "", phrase).strip(" 。.，,")
        if net:
            out.append(net)
    return out


def distinct_voice_signals(
    body: str,
    catchphrases: list[str] | None = None,
    voice_verbs: Sequence[str] | None = None,
) -> int:
    """Count DISTINCT voice signals in a chapter body (each source scores once).

    Signal classes: protagonist catchphrases (exact strings), configured
    voice-verb family (any member present), self-mock rhetorical closing
    (regex hit). ``voice_verbs`` defaults to the neutral empty tuple.
    """
    signals = 0
    for phrase in catchphrases or []:
        if phrase and phrase in body:
            signals += 1
    verbs = ACCOUNTING_VERBS if voice_verbs is None else tuple(voice_verbs)
    if any(v in body for v in verbs):
        signals += 1
    if _SELF_MOCK_RE.search(body):
        signals += 1
    return signals
