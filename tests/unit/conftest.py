"""Unit-test-scoped fixtures.

The existing autouse fixture (_isolate_structlog_config) lives in
tests/conftest.py (repo root). pytest merges conftest scopes, so both
coexist correctly. This file is specifically for unit-test-scoped fixtures.

The former autouse reset_executor_caches fixture was retired with the
executor module-global caches it reset (spec #93 T4): the derived sets are
now derived per call behind the loader's stat-key cache.

``tmp_project`` is defined here rather than in tests/unit/pipeline/conftest.py
although only pipeline tests use it: with files passed explicitly, pytest
9.1.1 fails to offer a package-level fixture to a later file of the same
package when a file from the parent directory sits between them (observed
2026-12-25: "fixture 'tmp_project' not found" for every later pipeline file,
8 errors). A fixture from the parent conftest is registered before any unit
file is collected, so the argument order cannot hide it.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def tmp_project(tmp_path: Path) -> Path:
    """Temporary novel project directory."""
    project = tmp_path / "novel-project"
    project.mkdir()
    return project
