"""Generate per-platform plugin manifests from master.json.

Single source of truth: plugins/master.json
Output: codex platform manifest (.codex-plugin/).

With --check nothing is written: the rendered manifests are compared with the
files on disk, a stale file is named and the exit code is 1.
"""

import argparse
import json

from shenbi.cli_utils import echo
from shenbi.logging import get_logger
from shenbi.paths import REPO_ROOT

log = get_logger(__name__)
import sys
from pathlib import Path
from typing import Any, cast

import structlog

from shenbi.safe_write import safe_write

log = structlog.get_logger(__name__)

MASTER_PATH = REPO_ROOT / "plugins" / "master.json"

REQUIRED_FIELDS = {"name", "version", "description", "author", "skills", "platforms"}


def load_master() -> dict[str, Any]:
    """Load master.json with upfront structural validation."""
    if not MASTER_PATH.exists():
        raise FileNotFoundError(f"Master plugin file not found: {MASTER_PATH}")
    data = json.loads(MASTER_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{MASTER_PATH}: expected JSON object, got {type(data).__name__}")
    missing = REQUIRED_FIELDS - data.keys()
    if missing:
        raise ValueError(f"{MASTER_PATH}: missing required fields: {sorted(missing)}")
    return cast(dict[str, Any], data)


def _common_header(master: dict[str, Any]) -> dict[str, Any]:
    """Fields shared by all JSON platforms, in canonical key order."""
    return {
        "name": master["name"],
        "version": master["version"],
        "description": master["description"],
        "author": master["author"],
    }


def gen_codex(master: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    fields = config.get("fields", {})
    out = _common_header(master)
    # F627 (spec #38): missing fields default instead of bare KeyError.
    if "marketplace" not in fields or "type" not in fields:
        log.warning("gen_codex_missing_fields", keys=sorted(set(fields)))
    out["marketplace"] = fields.get("marketplace", "unknown")
    out["type"] = fields.get("type", "unknown")
    out["skills"] = master["skills"]
    return out


GENERATORS: dict[str, tuple[str, Any]] = {
    "codex-cli": ("json", gen_codex),
}


def _render_all() -> list[tuple[Path, str]] | None:
    """Render every platform manifest as ``(output path, file text)``.

    None when a platform names an unknown format (logged).
    """
    master = load_master()

    outputs: list[tuple[Path, str]] = []
    for platform_name, config in master["platforms"].items():
        fmt = config["format"]
        output_path = REPO_ROOT / config["output"]
        # T12-06 (spec #22 R3): outputs must stay inside the repo root
        if not output_path.resolve().is_relative_to(REPO_ROOT.resolve()):
            raise ValueError(
                f"platform {platform_name!r} output escapes repo root: {config['output']!r}"
            )

        if fmt not in GENERATORS:
            log.error("unknown_format", format=fmt, platform=platform_name)
            return None

        output_type, generator = GENERATORS[fmt]
        content = generator(master, config)
        if output_type == "json":
            outputs.append((output_path, json.dumps(content, indent=2, ensure_ascii=False) + "\n"))
        else:
            outputs.append((output_path, content))

    return outputs


def generate_all() -> int:
    """Generate all platform manifests from master.json."""
    outputs = _render_all()
    if outputs is None:
        return 1

    for output_path, rendered in outputs:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        safe_write(output_path, rendered)
        log.info("generated", path=str(output_path.relative_to(REPO_ROOT)))

    return 0


def _is_current(path: Path, rendered: str) -> bool:
    """Say whether the file on disk holds exactly ``rendered`` (a missing file does not)."""
    return path.exists() and path.read_text(encoding="utf-8") == rendered


def main(argv: list[str] | None = None) -> int:
    """Generate the manifests, or with ``--check`` only compare them with the files on disk."""
    parser = argparse.ArgumentParser(description="Generate per-platform plugin manifests.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare the rendered manifests with the files on disk; write nothing",
    )
    args = parser.parse_args(argv)
    if not args.check:
        return generate_all()

    outputs = _render_all()
    if outputs is None:
        return 1
    stale = [
        str(path.relative_to(REPO_ROOT))
        for path, rendered in outputs
        if not _is_current(path, rendered)
    ]
    for path in stale:
        echo(f"out of date: {path}")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
