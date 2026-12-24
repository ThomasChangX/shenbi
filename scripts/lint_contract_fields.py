#!/usr/bin/env python3
"""Lint: contract.reads field declarations vs truth file actual headings/keys.

Scans all skills' contract.reads dict-form fields, resolves each declared file
to a representative on-disk sample (parametric paths via glob; runtime-only
truth files via the ``tests/fixtures`` example fixtures), and reports any
declared field that does not appear as an actual H2 heading (markdown) or
top-level key (JSON). Hooked into ``just check`` via ``just lint-contracts``.

Design notes (spec B.5):
- Truth files like ``plans/chapter-N-plan.md`` are runtime-generated and never
  exist at repo root. They are represented in-repo by example fixtures such as
  ``tests/fixtures/chapter-plan-example.md``. The lint resolves a declared path
  to the most representative available sample and skips paths with no sample
  (WARN-only: a missing sample is not a field-name drift).
- Matching uses the UNIFIED matcher ``shenbi.contracts.fields.match_field``
  (Task 2): strip + fold ASCII whitespace AND U+3000 to a single ASCII space;
  does NOT lowercase (preserves CJK heading semantics). This keeps the lint and
  the runtime field filter (``filter_to_fields``) identical, so any drift the
  lint flags would also be a runtime WARN/FAIL. A declared field that no actual
  heading/key matches is a contract drift -> exit 1 (FAIL, blocks PR).
"""

from __future__ import annotations

import glob as globmod
import json
import sys
from pathlib import Path
from typing import Any

import yaml

# Make the in-tree ``shenbi`` package importable regardless of CWD/invocation.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from shenbi.contracts.fields import match_field

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
PROJECT_DIR = REPO_ROOT  # truth files live under project root at runtime
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"

# Frontmatter is delimited by "---": a leading "---\n...\n---" yields 3 split parts
# (empty-string before the first delimiter, the body, then the remainder).
_FRONTMATTER_PARTS = 3

# Representative example fixtures for runtime-only truth files.
# Keyed by the declared contract path (parametric form). ALL existing files
# in each list are collected as samples; a declaration passes if ANY sample
# contains the field (spec #28 any-match). ``None`` entries are documented
# no-sample paths (skipped without warning).
EXAMPLE_FIXTURES: dict[str, list[Path] | None] = {
    "plans/chapter-N-plan.md": [FIXTURES_DIR / "chapter-plan-example.md"],
    "style/style_profile.md": [FIXTURES_DIR / "style-profile-example.md"],
    # probe17 real output carries the OPTIONAL chapter_word/trope_inventory
    # blocks (the older example predates them); any-match keeps both valid.
    "genre-config.json": [
        FIXTURES_DIR / "genre-config-example.json",
        FIXTURES_DIR / "genre-config-xinghuo-probe17.json",
    ],
    "novel.json": [FIXTURES_DIR / "novel-example.json"],
    "chapters/chapter-N.md": [
        FIXTURES_DIR / "chapter-draft-example.md",
        FIXTURES_DIR / "chapter-8-example.md",
    ],
    "truth/book_spine.md": [FIXTURES_DIR / "book-spine-example.md"],
    "truth/book_strata.md": [FIXTURES_DIR / "book-strata-example.md"],
    "truth/volume_summaries.md": [FIXTURES_DIR / "volume-summary-example.md"],
    "truth/arcs/arc-N.md": [FIXTURES_DIR / "arc-example.md"],
    "truth/current_state.md": [
        FIXTURES_DIR / "snapshots" / "chapter-025" / "truth" / "current_state.md",
        FIXTURES_DIR / "truth-current_state.md",
        FIXTURES_DIR / "truth-current_state-xinghuo.md",
    ],
    "truth/pending_hooks.md": [
        FIXTURES_DIR / "snapshots" / "chapter-025" / "truth" / "pending_hooks.md",
        FIXTURES_DIR / "truth-pending_hooks.md",
    ],
    "truth/chapter_summaries.md": [
        FIXTURES_DIR / "snapshots" / "chapter-025" / "truth" / "chapter_summaries.md",
        FIXTURES_DIR / "chapter-summaries-example.md",
        FIXTURES_DIR / "truth-chapter_summaries.md",
    ],
    "truth/character_matrix.md": [
        FIXTURES_DIR / "snapshots" / "chapter-025" / "truth" / "character_matrix.md",
        FIXTURES_DIR / "truth-character_matrix.md",
    ],
    # Mirrored production sample (G0.11 hash-checked via g0.MIRROR_MAP).
    "outline/volume_map.md": [FIXTURES_DIR / "volume-map-xinghuo.md"],
    # Synthetic sample (spec #54 C16) carrying the full producer template-8
    # header set (spec #65 §3.2 — without this entry the declaration vacuous-skips).
    "world/power_system.md": [FIXTURES_DIR / "world-power-system-example.md"],
}


def extract_headings_md(text: str) -> set[str]:
    """Extract raw H2 headings (``## Foo``) from markdown (post-``## ``)."""
    headings: set[str] = set()
    for line in text.splitlines():
        if line.startswith("## "):
            headings.add(line[3:].strip())
    return headings


def extract_keys_json(text: str) -> set[str]:
    """Extract raw top-level keys from a JSON object."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return set()
    if isinstance(data, dict):
        return set(data)
    return set()


def _field_unmatched(declared: str, actual: set[str]) -> bool:
    """True if no actual heading/key matches ``declared`` via ``match_field``."""
    return not any(match_field(declared, h) for h in actual)


def resolve_samples(path: str) -> list[Path]:
    """Resolve a declared path to ALL on-disk samples (spec #28 any-match).

    Collects, in order: the literal file under the project root, every
    existing curated fixture candidate (see ``EXAMPLE_FIXTURES``), and every
    glob match for parametric paths (``N``/``NNN`` -> ``*``). Deduplicated,
    order-stable. A declaration passes if ANY sample contains the declared
    heading/key — real-product shapes vary across snapshots/projects, so
    any-match across all real samples is the correct semantics; zero samples
    means skip (no drift).
    """
    found: list[Path] = []
    # 1. Concrete file at project root.
    literal = PROJECT_DIR / path
    if literal.is_file():
        found.append(literal)
    # 2. Curated example fixtures.
    if path in EXAMPLE_FIXTURES:
        for cand in EXAMPLE_FIXTURES[path] or []:
            if cand.is_file():
                found.append(cand)
    # 3. Parametric glob resolution (e.g. chapters/chapter-N-decisions.json).
    pattern = path.replace("NNN", "*").replace("N", "*")
    for m in sorted(globmod.glob(str(PROJECT_DIR / pattern))):
        found.append(Path(m))
    seen: set[Path] = set()
    return [p for p in found if not (p in seen or seen.add(p))]


def _parse_contract(skill_md: Path) -> dict[str, Any] | None:
    """Return the parsed ``contract`` mapping from a SKILL.md, or ``None``."""
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return None
    parts = text.split("---", 2)
    if len(parts) < _FRONTMATTER_PARTS:
        return None
    try:
        data = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def _check_read_item(skill_name: str, item: object) -> str | None:
    """Check one reads entry; return an issue string or ``None`` if clean."""
    issue: str | None = None
    if not (isinstance(item, dict) and isinstance(item.get("file"), str)):
        return None
    path: str = item["file"]
    fields = item.get("fields")
    if not fields:
        return None
    if not isinstance(fields, list):
        kind = type(fields).__name__
        return f"{skill_name}: {path} has non-list 'fields' ({kind})"

    samples = resolve_samples(path)
    # No representative samples on disk -> not a drift (skip).
    if not samples:
        return None
    declared = [f for f in fields if isinstance(f, str)]
    miss_count: dict[str, int] = {}
    sample_count = 0
    for sample in samples:
        actual = _extract_actual(path, sample)
        if actual is None:
            continue
        sample_count += 1
        for f in declared:
            if _field_unmatched(f, actual):
                miss_count[f] = miss_count.get(f, 0) + 1
    if sample_count:
        truly_missing = sorted(f for f, n in miss_count.items() if n == sample_count)
        if truly_missing:
            rels = ", ".join(
                str(s.relative_to(REPO_ROOT) if s.is_relative_to(REPO_ROOT) else s)
                for s in samples[:3]
            )
            issue = (
                f"{skill_name}: {path} declares fields {truly_missing} "
                f"not found in any sample ({rels})"
            )
    return issue


def _extract_actual(path: str, sample: Path) -> set[str] | None:
    """Extract actual headings (md) or keys (json); ``None`` if unsupported type."""
    content = sample.read_text(encoding="utf-8")
    if path.endswith(".md") or sample.suffix == ".md":
        return extract_headings_md(content)
    if path.endswith(".json") or sample.suffix == ".json":
        return extract_keys_json(content)
    return None


def lint_skill(skill_dir: Path) -> list[str]:
    """Check one skill's contract reads fields against representative samples."""
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return []

    data = _parse_contract(skill_md)
    if data is None:
        return []

    contract = data.get("contract", {})
    if not isinstance(contract, dict):
        return []
    reads = contract.get("reads", [])
    if not isinstance(reads, list):
        return []

    issues: list[str] = []
    for item in reads:
        issue = _check_read_item(skill_dir.name, item)
        if issue is not None:
            issues.append(issue)
    return issues


def main() -> int:
    """Run the lint over all skills; exit non-zero if any mismatch is found."""
    all_issues: list[str] = []
    if SKILLS_DIR.is_dir():
        for skill_dir in sorted(SKILLS_DIR.iterdir()):
            if skill_dir.is_dir() and (skill_dir / "SKILL.md").exists():
                all_issues.extend(lint_skill(skill_dir))

    if all_issues:
        print("Contract field mismatches found:", file=sys.stderr)
        for issue in all_issues:
            print(f"  {issue}", file=sys.stderr)
        return 1
    print("All contract field declarations match truth files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
