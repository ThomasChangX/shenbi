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
DEFAULT_CURRENCY_UNIT_CHARS = "文钱元两块角分厘毫毛圆吊贯币锭银铜金铢缗"

#: 数字与「半」不参与单位前缀（避免「三百」「三两」回溯误配成金额）。
_NUMERAL_AND_HALF_CHARS = "零一二两三四五六七八九十百千万半"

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
    whose final character is a common currency unit (文/钱/元/角/分/…). Ordinary
    counters such as 三样/五个/十二年 and measure words such as 斤/斗/石 never
    read as amounts, and a unit-less 「三百」 is not backtracked into a number.
    """
    cleaned = sorted({u for u in (units or ()) if u}, key=len, reverse=True)
    if cleaned:
        return "(?:" + "|".join(re.escape(u) for u in cleaned) + ")"
    prefix = rf"(?:(?![{_NUMERAL_AND_HALF_CHARS}]){CJK_CHAR_CLASS}){{0,3}}"
    return rf"{prefix}[{re.escape(DEFAULT_CURRENCY_UNIT_CHARS)}]"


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
