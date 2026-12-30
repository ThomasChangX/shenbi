"""contract.load_contract: one loader, schema-validated, registry-resolved."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from shenbi.contracts import ContractError, OutputKind, load_contract, loader

# A minimal registry the test paths resolve against. Tests monkeypatch
# shenbi.contracts.loader.REGISTRY_PATH to this tmp file, so they are fully isolated
# from the real docs/framework/truth-files.yaml (authored in Task 5).
_TEST_REGISTRY = (
    "concepts:\n"
    "  - {name: plans/chapter-N-plan.md, kind: plan}\n"
    "  - {name: chapters/chapter-N.md, kind: chapter}\n"
    "patterns:\n"
    "  - {parametric: plans/chapter-N-plan.md, glob: plans/chapter-*-plan.md}\n"
    "  - {parametric: chapters/chapter-N.md, glob: chapters/chapter-*.md}\n"
    "globs: []\n"
)


def _setup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, body: str) -> None:
    skill_dir = tmp_path / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(body, encoding="utf-8")
    reg = tmp_path / "registry.yaml"
    reg.write_text(_TEST_REGISTRY, encoding="utf-8")
    monkeypatch.setattr("shenbi.contracts.loader.SKILLS", tmp_path)
    monkeypatch.setattr("shenbi.contracts.loader.REGISTRY_PATH", reg)


def test_valid_artifact_contract_loads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _setup(
        monkeypatch,
        tmp_path,
        "shenbi-x",
        "---\n"
        "name: shenbi-x\ndescription: Use when x\n"
        "contract:\n  kind: artifact\n  reads:\n    - plans/chapter-N-plan.md\n"
        "  writes:\n    - chapters/chapter-N.md\n  updates: []\n"
        "---\n\n# Body\n",
    )
    c = load_contract("shenbi-x")
    assert c["kind"] is OutputKind.ARTIFACT
    assert c["writes"] == ["chapters/chapter-N.md"]


def test_prose_writes_report_only_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Layer C root cause: 'report only' is not a list -> ContractError."""
    _setup(
        monkeypatch,
        tmp_path,
        "shenbi-bad",
        "---\nname: shenbi-bad\ndescription: Use when bad\n"
        "contract:\n  kind: report\n  reads: []\n  writes: report only\n  updates: []\n"
        "---\n\n# Body\n",
    )
    with pytest.raises(ContractError):
        load_contract("shenbi-bad")


def test_invalid_kind_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _setup(
        monkeypatch,
        tmp_path,
        "shenbi-bad",
        "---\nname: shenbi-bad\ndescription: x\n"
        "contract:\n  kind: wat\n  reads: []\n  writes: []\n  updates: []\n"
        "---\n\n# Body\n",
    )
    with pytest.raises(ContractError):
        load_contract("shenbi-bad")


def test_non_list_reads_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _setup(
        monkeypatch,
        tmp_path,
        "shenbi-bad",
        "---\nname: shenbi-bad\ndescription: x\n"
        "contract:\n  kind: artifact\n  reads: chapters/chapter-N.md\n  writes: []\n  updates: []\n"
        "---\n\n# Body\n",
    )
    with pytest.raises(ContractError):
        load_contract("shenbi-bad")


def test_unregistered_path_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _setup(
        monkeypatch,
        tmp_path,
        "shenbi-bad",
        "---\nname: shenbi-bad\ndescription: x\n"
        "contract:\n  kind: artifact\n  reads:\n    - totally/made/up.md\n"
        "  writes: []\n  updates: []\n---\n\n# Body\n",
    )
    with pytest.raises(ContractError):
        load_contract("shenbi-bad")


def test_missing_skill_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    reg = tmp_path / "registry.yaml"
    reg.write_text(_TEST_REGISTRY, encoding="utf-8")
    monkeypatch.setattr("shenbi.contracts.loader.SKILLS", tmp_path)
    monkeypatch.setattr("shenbi.contracts.loader.REGISTRY_PATH", reg)
    with pytest.raises(ContractError):
        load_contract("shenbi-nope")


def test_load_registry_still_returns_truth_files_vocab() -> None:
    """Transition period: load_registry still contains truth-files.yaml concepts.

    v2 C2: iterate reg['concepts'] names, not top-level keys.
    Task 10: load_registry now returns a TruthFilesRegistry model; concepts are
    accessed as model attributes (``reg.concepts`` / ``c.name``).
    """
    from shenbi.contracts import load_registry
    from shenbi.contracts.schemas.registry import TruthFilesRegistry

    reg = load_registry()
    assert isinstance(reg, TruthFilesRegistry)
    concepts = reg.concepts
    assert any("pending_hooks" in c.name for c in concepts)


def test_contracts_registry_coexists_with_contract_py() -> None:
    """Two-source coexistence: contract.py (unmigrated) + contracts.REGISTRY (migrated)."""
    from shenbi.contracts import REGISTRY

    assert "shenbi-foreshadowing-resolve" in REGISTRY
    from shenbi.contracts import load_contract

    c = load_contract("shenbi-worldbuilding")  # unmigrated, uses TypedDict
    assert c is not None


class TestDecisionsRegistryPaths:
    """Integration-style: resolve decisions.json paths against the REAL registry.

    Unlike the _setup()-based tests above, these hit the authored
    docs/framework/truth-files.yaml so that a missing registration fails here
    (the authoring decision point that prevents silent synonym creation).
    """

    def test_context_decisions_json_resolves(self) -> None:
        from shenbi.contracts.loader import load_registry, resolves

        registry = load_registry()
        assert resolves("context/chapter-N-context-decisions.json", registry)

    def test_chapter_decisions_json_resolves(self) -> None:
        from shenbi.contracts.loader import load_registry, resolves

        registry = load_registry()
        assert resolves("chapters/chapter-N-decisions.json", registry)

    def test_decisions_kind_in_registry(self) -> None:
        from shenbi.contracts.registry import bootstrap_registry

        reg = bootstrap_registry()
        assert reg.get("context/chapter-N-context-decisions.json") == "decisions"
        assert reg.get("chapters/chapter-N-decisions.json") == "decisions"


_VALID_BODY = (
    "---\n"
    "name: shenbi-x\ndescription: Use when x\n"
    "contract:\n  kind: artifact\n  reads:\n    - plans/chapter-N-plan.md\n"
    "  writes:\n    - chapters/chapter-N.md\n  updates: []\n"
    "---\n\n# Body\n"
)


def _bump_mtime(path: Path) -> None:
    """Move mtime_ns forward by 1 ms (the cache stamp must not depend on FS granularity)."""
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


class TestLoadContractCache:
    """load_contract is cached per SKILL.md ``(path, mtime_ns, size)``, as load_registry is."""

    @staticmethod
    def _setup_counted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, int]:
        skill_md = tmp_path / "shenbi-x" / "SKILL.md"
        _setup(monkeypatch, tmp_path, "shenbi-x", _VALID_BODY)
        counts = {"read": 0, "parse": 0}
        real_read = Path.read_text

        def counting_read(self: Path, *a: object, **k: object) -> str:
            if self == skill_md:
                counts["read"] += 1
            return real_read(self, *a, **k)  # type: ignore[arg-type]

        monkeypatch.setattr(Path, "read_text", counting_read)
        real_parse = loader.read_frontmatter_contract

        def counting_parse(skill: str, path: Path) -> dict[str, Any]:
            counts["parse"] += 1
            return real_parse(skill, path)

        monkeypatch.setattr(loader, "read_frontmatter_contract", counting_parse)
        return counts

    def test_unchanged_skill_md_is_read_and_parsed_once(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        counts = self._setup_counted(monkeypatch, tmp_path)

        first = load_contract("shenbi-x")
        second = load_contract("shenbi-x")
        third = load_contract("shenbi-x")

        assert counts == {"read": 1, "parse": 1}
        assert first is second is third  # one shared instance; callers only read it

    def test_changed_skill_md_is_reloaded(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        counts = self._setup_counted(monkeypatch, tmp_path)
        before = load_contract("shenbi-x")

        skill_md = tmp_path / "shenbi-x" / "SKILL.md"
        skill_md.write_text(
            _VALID_BODY.replace("  writes:\n", "    - chapters/chapter-N.md\n  writes:\n"),
            encoding="utf-8",
        )
        _bump_mtime(skill_md)
        after = load_contract("shenbi-x")

        assert counts["parse"] == 2
        assert after is not before
        assert after["reads"] == ["plans/chapter-N-plan.md", "chapters/chapter-N.md"]

    def test_registry_edit_revalidates_the_cached_contract(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        self._setup_counted(monkeypatch, tmp_path)
        assert load_contract("shenbi-x")["reads"] == ["plans/chapter-N-plan.md"]

        empty_registry = tmp_path / "empty-registry.yaml"
        empty_registry.write_text("concepts: []\npatterns: []\nglobs: []\n", encoding="utf-8")
        monkeypatch.setattr("shenbi.contracts.loader.REGISTRY_PATH", empty_registry)

        with pytest.raises(ContractError):
            load_contract("shenbi-x")

    def test_failed_load_is_not_cached(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        _setup(
            monkeypatch,
            tmp_path,
            "shenbi-x",
            "---\nname: shenbi-x\ndescription: x\n"
            "contract:\n  kind: artifact\n  reads: chapters/chapter-N.md\n  writes: []\n  updates: []\n"
            "---\n\n# Body\n",
        )
        with pytest.raises(ContractError):
            load_contract("shenbi-x")

        skill_md = tmp_path / "shenbi-x" / "SKILL.md"
        skill_md.write_text(_VALID_BODY, encoding="utf-8")
        _bump_mtime(skill_md)
        assert load_contract("shenbi-x")["reads"] == ["plans/chapter-N-plan.md"]
