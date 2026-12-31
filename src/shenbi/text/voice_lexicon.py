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
_CURRENCY_NUMERAL_CLASS = r"[零一二两三四五六七八九十百千\d]"
_CURRENCY_PREFIX = rf"(?:(?![{_NUMERAL_AND_HALF_CHARS}]){CJK_CHAR_CLASS}){{0,3}}"

#: 歧义单位字（分/厘/毫）后面允许出现的字符：边界、标点、数字/量词、
#: 货币相关字与常见虚词。据此排除「十分钟」「十分满意」「十分之一」
#: 「一毫不差」这类同形常用词，而不靠枚举形容词词表。
_CURRENCY_NEXT_OK = (
    r"(?=$|[\s，。！？；：、,.!?;:）)\]】》」』”’—…·\-/]"
    rf"|[{_NUMERAL_AND_HALF_CHARS}\d]"
    "|[文钱元两块角分厘毫毛圆吊贯币锭银铜金铢缗的里余多来左右])"
)

_DEFAULT_AMOUNT_TOKEN_RE = re.compile(
    rf"({_CURRENCY_NUMERAL_CLASS}+)"
    rf"(?:{_CURRENCY_PREFIX})?"
    rf"([{re.escape(DEFAULT_CURRENCY_UNIT_CHARS)}])"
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


def _default_unit_pattern() -> str:
    """Build the default unit-chain fragment (and its homograph guards)."""
    p = _CURRENCY_PREFIX
    num = _CURRENCY_NUMERAL_CLASS
    u0 = p + r"[元圆块]"
    u1 = p + r"[角毛]"
    fen = r"(?:(?<![十百千万])分(?!钟|秒|之|比)|分" + _CURRENCY_NEXT_OK + r")"
    u2 = p + fen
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

    Configured units are escaped and matched longest-first. With no configured
    units the neutral default matches a 1-4 character generic Chinese unit
    whose final character is a common currency unit (文/钱/元/角/分/…), plus a
    descending decimal compound chain (e.g. 八角五分, 八块五毛). Ordinary
    counters such as 三样/五个/十二年 and measure words such as 斤/斗/石 never
    read as amounts, and a unit-less 「三百」 is not backtracked into a number.
    Homograph guards keep 分钟/秒钟, fractions (十分之一/百分之), degree adverbs
    (十分满意) and 毫/厘 idioms (一毫不差) from reading as currency; 「块」 is
    both a colloquial currency unit and a measure word. Single-unit amounts
    keep their numeric value; compound amounts are merged into the trailing
    unit (10 分 = 1 角, 10 角 = 1 元/块, equal-level 毛 = 角).
    """
    cleaned = sorted({u for u in (units or ()) if u}, key=len, reverse=True)
    if cleaned:
        return "(?:" + "|".join(re.escape(u) for u in cleaned) + ")"
    return _default_unit_pattern()


def currency_amount_pattern(units: Sequence[str] | None = None) -> str:
    """Regex fragment matching a full amount: numeral + unit chain + optional 半."""
    return _CURRENCY_NUMERAL_CLASS + r"+" + currency_unit_pattern(units) + r"半?"


def _parse_cn_number(tok: str) -> float | None:
    """Parse a Chinese/Arabic numeral token (supports 零/两/十/百/千)."""
    tok = tok.strip()
    if not tok:
        return None
    if tok.isdigit():
        return float(int(tok))
    total = 0
    num = 0
    for ch in tok:
        if ch in _CN_DIGIT_VALUES:
            num = _CN_DIGIT_VALUES[ch]
        elif ch == "零":
            continue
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


def parse_currency_amount(raw: str, units: Sequence[str] | None = None) -> float | None:
    """Parse an amount matched by :func:`currency_amount_pattern`.

    Configured units are stripped as a suffix. On the neutral default path the
    token sequence is merged into its trailing unit using decimal level steps
    (e.g. 八角五分 → 85, 八块五毛 → 85, 一厘五毫 → 15); a standalone unit keeps
    its numeric value (一百零三角 → 103) and a trailing 半 adds 0.5. Returns
    ``None`` for unparseable input.
    """
    if not raw:
        return None
    text = raw.strip()
    half = 0.0
    if text.endswith("半"):
        half = 0.5
        text = text[:-1]
    if not text:
        return None
    cleaned = sorted({u for u in (units or ()) if u}, key=len, reverse=True)
    if cleaned:
        unit = next((u for u in cleaned if text.endswith(u)), None)
        if unit is None:
            return None
        parsed_num = _parse_cn_number(text[: -len(unit)])
        if parsed_num is None:
            return None
        result = parsed_num + half
        return int(result) if result.is_integer() else result
    tokens = _DEFAULT_AMOUNT_TOKEN_RE.findall(text)
    if not tokens:
        return None
    value: float | None = None
    prev_level: int | None = None
    for num_tok, unit_char in tokens:
        num = _parse_cn_number(num_tok)
        if num is None:
            return None
        level = _CURRENCY_LEVEL_OF.get(unit_char)
        if value is None:
            value = num
        else:
            if prev_level is None or level is None or level <= prev_level:
                return None
            value = value * (_CURRENCY_LEVEL_FACTOR ** (level - prev_level)) + num
        prev_level = level
    if value is None:
        return None
    result = value + half
    return int(result) if result.is_integer() else result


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
