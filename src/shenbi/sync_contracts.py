"""Derive generated artifacts from contracts (spec §5.4, fixes D4/D1).

Reads every skill's contract via contract.load_contract (no third parser) and
derives:
  * deps.json expected_outputs  (parametric -> glob; in place)
  * docs/framework/dependency-dag.json — RETIRED (spec #60 T203: the checked-in
    file had zero consumers beyond the codegen git-diff; build_dag() itself
    stays, consumed in memory by tools/lint_contracts.py)
  * docs/framework/truth-files.index.json (per-file usage)
  * the auto-rendered body 数据契约 view (OD-1)

``--check`` renders the same artifacts and only compares them with the files
on disk: nothing is written, and a stale file is named on stdout with exit 1.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from shenbi.cli_utils import echo
from shenbi.contracts import ContractError, load_contract, load_registry
from shenbi.contracts.graph import dag_key, normalize_to_glob
from shenbi.contracts.schemas.registry import TruthFilesRegistry
from shenbi.safe_write import safe_write
from shenbi.gates.shared import PROJECT, SKILLS, all_skills
from shenbi.logging import configure_logging, get_logger

log = get_logger(__name__)

DEPS_PATH = PROJECT / "tests" / "tiers" / "deps.json"
INDEX_PATH = PROJECT / "docs" / "framework" / "truth-files.index.json"
BODY_BANNER = "<!-- AUTO-GENERATED from frontmatter — do not edit -->"
BODY_END = "<!-- END AUTO-GENERATED -->"


def load_all_contracts() -> dict[str, dict[str, Any]]:
    """Load every skill's contract; skills without one (meta/pre-migration) are skipped."""
    out: dict[str, dict[str, Any]] = {}
    for skill in all_skills():
        try:
            c = load_contract(skill)
        except ContractError:
            continue
        out[skill] = {
            "kind": c["kind"],
            "reads": list(c["reads"]),
            "writes": list(c["writes"]),
            "updates": list(c["updates"]),
        }
    return out


def build_dag(contracts: dict[str, dict[str, Any]], registry: TruthFilesRegistry) -> dict[str, Any]:
    """Skill B reads file X that skill A writes/updates => A -> B.

    Matching is glob-aware (via dag_key) so a concrete producer write and a glob
    consumer read connect even when their literal strings differ.
    """
    producers: dict[str, list[str]] = {}
    for skill, c in contracts.items():
        for f in [*c["writes"], *c["updates"]]:
            key = dag_key(f, registry)
            bucket = producers.setdefault(key, [])
            # A skill that both writes and updates files sharing a glob key
            # (e.g. any truth/*.md) must appear once per key, not once per
            # file, or every downstream edge is duplicated.
            if skill not in bucket:
                bucket.append(skill)
    edges: list[dict[str, str]] = []
    for consumer, c in contracts.items():
        for f in c["reads"]:
            for producer in producers.get(dag_key(f, registry), []):
                if producer != consumer:
                    edges.append({"producer": producer, "consumer": consumer, "file": f})
    return {"edges": edges}


def derive_expected_outputs(
    phase: dict[str, Any], contracts: dict[str, dict[str, Any]], registry: TruthFilesRegistry
) -> list[str]:
    """Derive a phase's expected_outputs from member writes/updates.

    Parametric patterns normalize to their declared glob; declared globs and
    concrete paths pass through. The curated ``expected_outputs`` is NOT read
    here — it is the drift surface being regenerated, so comparing against it
    would make the generator fail on its own first run.
    """
    members: list[str] = phase.get("prerequisites", [])
    produced: list[str] = []
    for skill in members:
        c = contracts.get(skill, {})
        for f in [*c.get("writes", []), *c.get("updates", [])]:
            produced.append(normalize_to_glob(f, registry))
    return sorted(set(produced))


def verify_bijection(
    generated: list[str],
    phase: dict[str, Any],
    contracts: dict[str, dict[str, Any]],
    registry: TruthFilesRegistry,
) -> None:
    """Consistency guard (spec §5.4): ``generated`` must equal the normalized
    writes+updates of the phase's members.

    In ``main()`` this runs right after ``derive_expected_outputs``, so it
    confirms the two stay coupled — guarding a future refactor that decouples
    ``expected_outputs`` from member writes, or nondeterminism. It is NOT a
    meaningful check for logic bugs shared with ``derive_expected_outputs``
    (both iterate members identically, so they would drop the same write);
    the real D4 drift guard is the idempotency CI check. Called directly with
    an arbitrary ``generated`` it does verify the bijection. Raises on mismatch.
    """
    members: list[str] = phase.get("prerequisites", [])
    member_outputs = {
        normalize_to_glob(f, registry)
        for s in members
        for f in [*contracts.get(s, {}).get("writes", []), *contracts.get(s, {}).get("updates", [])]
    }
    gen_set = set(generated)
    missing = sorted(member_outputs - gen_set)
    spurious = sorted(gen_set - member_outputs)
    assert not missing and not spurious, f"bijection broken: missing={missing} spurious={spurious}"


def render_body_view(skill: str, contract: dict[str, Any]) -> str:
    """The auto-generated 数据契约 block, wrapped in start/end sentinels so
    re-rendering is an unambiguous regex replace (idempotent).
    """
    lines = [BODY_BANNER, "", "## 数据契约", ""]
    lines.append(f"- **Reads:** {', '.join(contract['reads']) or 'none'}")
    lines.append(f"- **Writes:** {', '.join(contract['writes']) or 'none'}")
    lines.append(f"- **Updates:** {', '.join(contract['updates']) or 'none'}")
    lines.append("")
    lines.append(BODY_END)
    return "\n".join(lines) + "\n"


def render_body(skill_md: Path, contract: dict[str, Any]) -> str | None:
    """Render a SKILL.md with the auto-generated body block injected or replaced (OD-1).

    Reads ``skill_md`` and returns the text the generator writes, or None when
    the file has no frontmatter. The block is delimited by BODY_BANNER ...
    BODY_END, so an existing block is replaced wholesale and a missing one is
    prepended after the frontmatter (idempotent).
    """
    text = skill_md.read_text(encoding="utf-8")
    m = re.match(r"^(---\n.*?\n---\n)(.*)$", text, flags=re.DOTALL)
    if not m:
        log.warning("skill_md_frontmatter_missing", path=str(skill_md))  # F130: not silent
        return None
    frontmatter, body = m.group(1), m.group(2)
    block = render_body_view(skill_md.parent.name, contract)
    pattern = re.compile(re.escape(BODY_BANNER) + r".*?" + re.escape(BODY_END) + r"\n?", re.DOTALL)
    if pattern.search(body):
        body = pattern.sub(block, body, count=1)
    else:
        body = block + "\n" + body.lstrip("\n")
    return frontmatter + body


def render_body_into(skill_md: Path, contract: dict[str, Any]) -> None:
    """Write the auto-generated body block into a SKILL.md (OD-1)."""
    rendered = render_body(skill_md, contract)
    if rendered is not None:
        safe_write(skill_md, rendered)


def _render_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_write(path, _render_json(data))


def _is_current(path: Path, rendered: str) -> bool:
    """Say whether the file on disk holds exactly ``rendered`` (a missing file does not)."""
    return path.exists() and path.read_text(encoding="utf-8") == rendered


def _render_bodies(contracts: dict[str, dict[str, Any]]) -> list[tuple[Path, str]]:
    """Render the body block of every migrated skill's SKILL.md as ``(path, text)``."""
    outputs: list[tuple[Path, str]] = []
    for skill, c in contracts.items():
        skill_md = SKILLS / skill / "SKILL.md"
        rendered = render_body(skill_md, c)
        if rendered is not None:
            outputs.append((skill_md, rendered))
    return outputs


def _report_stale(outputs: list[tuple[Path, str]]) -> int:
    """Name every rendered output whose file on disk differs; 1 when there is any."""
    stale = [str(path) for path, rendered in outputs if not _is_current(path, rendered)]
    for path in stale:
        echo(f"out of date: {path}")
    return 1 if stale else 0


def main(argv: list[str] | None = None) -> int:
    """Regenerate all contract-derived artifacts; bail pre-migration (no contracts).

    With ``--check`` nothing is written: the artifacts are only rendered and
    compared with the files on disk; a stale file is named and the exit code is 1.
    """
    parser = argparse.ArgumentParser(description="Derive the contract-generated artifacts.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare the rendered artifacts with the files on disk; write nothing",
    )
    args = parser.parse_args(argv)
    configure_logging()  # F159: main is a CLI entry — logs must respect the shared config
    registry = load_registry()
    contracts = load_all_contracts()
    if not contracts:
        # Pre-migration (Parts III–IV): no skill has a frontmatter contract yet.
        # Bail BEFORE writing anything — otherwise every phase's expected_outputs
        # would be overwritten with []. Run `just generate` only after Task 13.
        log.error("no_contracts_loaded", hint="run after the Task 13 migration")
        return 1

    # Fail fast on a corrupt deps.json BEFORE any artifact writes (partial
    # regeneration with a broken registry is worse than no regeneration).
    try:
        deps = json.loads(DEPS_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        # Fail closed: organizational fields (t2-phases map) cannot be trusted.
        log.error("deps_json_corrupt", path=str(DEPS_PATH), error=str(exc))
        return 1

    # index (DAG write retired — spec #60 T203)
    usage: dict[str, dict[str, list[str]]] = {}
    for skill, c in contracts.items():
        for role, files in (
            ("reads", c["reads"]),
            ("writes", c["writes"]),
            ("updates", c["updates"]),
        ):
            for f in files:
                usage.setdefault(f, {"reads": [], "writes": [], "updates": []})[role].append(skill)

    # deps.json expected_outputs in place (organizational fields preserved).
    # The curated expected_outputs is OVERWRITTEN — it is the D4 drift surface
    # being regenerated, so we never compare against it (that would fail the
    # generator on its own first run). Correctness is the bijection self-check.
    for phase_name, phase in deps.get("t2-phases", {}).items():
        generated = derive_expected_outputs(phase, contracts, registry)
        verify_bijection(generated, phase, contracts, registry)
        phase["expected_outputs"] = generated
        log.info("phase_synced", phase=phase_name, outputs=generated)

    if args.check:
        rendered = [
            (INDEX_PATH, _render_json(usage)),
            *_render_bodies(contracts),
            (DEPS_PATH, _render_json(deps)),
        ]
        return _report_stale(rendered)

    _write_json(INDEX_PATH, usage)

    # Auto-rendered body 数据契约 view into each migrated skill (OD-1).
    for skill, c in contracts.items():
        render_body_into(SKILLS / skill / "SKILL.md", c)

    _write_json(DEPS_PATH, deps)
    log.info("sync_complete", skills=len(contracts))
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
