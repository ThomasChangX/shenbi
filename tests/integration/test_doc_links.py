"""Verify internal markdown links resolve (pure Python, no npm deps).

C17 T2 (spec #55, F001/F732): the former markdown-link-check subprocess
implementation required an npm tool that is never installed in CI, so the
371 parametrized cases were permanently skipped and internal link rot had
no defense. This rewrite checks internal relative links in-process and runs
on every PR as part of the ordinary pytest suite.

External http(s) links are out of scope (they were already ignored by the
old mlc-config.json); checking them would gate PRs on third-party uptime.

Frozen historical evidence is not link-checked: specs/, plans/, audit-runs/
and design/ under docs/superpowers/. The 2026-12 cutover retired the SDD
flow documents and froze these directories in place as source material, so
their links to those documents are expected to dangle. They are no longer
checked alongside living content. Everything else under docs/ is checked.
"""

import posixpath
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# Subdirectories of docs/superpowers/ that hold frozen historical evidence.
# Their files are not link-checked; see the module docstring.
FROZEN_HISTORY_SUBDIRS = ("specs", "plans", "audit-runs", "design")

_CODE_SPAN_RE = re.compile(r"`[^`\n]*`")
# Markdown link targets: [text](target) — image syntax ![alt](src) matches too.
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def _strip_code(text: str) -> str:
    """Remove fenced blocks and inline code spans from markdown text.

    docs/specs/plans are full of link *examples* inside backticks that are
    not real links; without stripping, those mass-fail as false positives.
    """
    without_fences = re.sub(
        r"^ {0,3}(?:```|~~~).*?(?:^ {0,3}(?:```|~~~)|\Z)",
        "",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    return _CODE_SPAN_RE.sub("", without_fences)


def check_internal_links(doc: Path) -> list[str]:
    """Return descriptions of broken internal links in ``doc`` (empty = OK).

    A link is checked when its target is relative (not http(s)/mailto/#) and
    resolves against the document's own directory. ``#anchor`` suffixes are
    stripped before the file-existence check.
    """
    text = _strip_code(doc.read_text(encoding="utf-8"))
    broken: list[str] = []
    for target in _LINK_RE.findall(text):
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("#"):
            continue  # absolute URI scheme (http, mailto, ...) or pure anchor
        path_part = target.split("#", 1)[0]
        if not path_part:
            continue  # same-file anchor
        path_part = path_part.rstrip("/")  # directory links may carry trailing slash
        if not (doc.parent / path_part).exists():
            broken.append(f"{doc.name}: [{target}]")
    return broken


def _markdown_docs() -> list[str]:
    """Markdown files that are documentation (link-checked).

    Scoped to docs/ and repo-root *.md. Test fixtures (tests/fixtures/) and
    archived round output (tests/rounds/archived/) are test data with
    intentionally illustrative content — not documentation — so they are
    excluded from link-checking. So are the frozen history directories under
    docs/superpowers/ (FROZEN_HISTORY_SUBDIRS), for the reason given in the
    module docstring.
    """
    frozen = tuple(REPO_ROOT / "docs" / "superpowers" / sub for sub in FROZEN_HISTORY_SUBDIRS)
    docs = [
        p
        for p in (REPO_ROOT / "docs").rglob("*.md")
        if not any(p.is_relative_to(d) for d in frozen)
    ]
    root = [p for p in REPO_ROOT.glob("*.md")]
    return sorted(str(p.relative_to(REPO_ROOT)) for p in docs + root)


@pytest.mark.parametrize("doc", _markdown_docs())
def test_internal_links_resolve(doc: str) -> None:
    broken = check_internal_links(REPO_ROOT / doc)
    assert not broken, f"Broken internal links in {doc}:\n" + "\n".join(broken)


class TestCheckInternalLinks:
    """Unit tests for the parser (synthetic tmp_path inputs — G0.9 does not
    apply: these are unit-test inputs, not tests/fixtures/ artifacts).
    """

    def test_code_fence_and_span_ignored(self, tmp_path: Path) -> None:
        d = tmp_path / "sub.md"
        d.write_text(
            "```\n[example](nonexistent-a.md)\n```\n"
            "`[inline](nonexistent-b.md)`\n"
            "[real](exists.md)\n",
            encoding="utf-8",
        )
        (tmp_path / "exists.md").write_text("x", encoding="utf-8")
        assert check_internal_links(d) == []

    def test_relative_and_anchor_links(self, tmp_path: Path) -> None:
        d = tmp_path / "page.md"
        (tmp_path / "target.md").write_text("x", encoding="utf-8")
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "t.md").write_text("x", encoding="utf-8")
        d.write_text(
            "[a](target.md#section) [b](sub/t.md) [c](#top) "
            "[d](mailto:x@y.z) [e](https://example.com)\n",
            encoding="utf-8",
        )
        assert check_internal_links(d) == []

    def test_broken_link_reported(self, tmp_path: Path) -> None:
        d = tmp_path / "page.md"
        d.write_text("[gone](missing.md)\n", encoding="utf-8")
        assert check_internal_links(d) == ["page.md: [missing.md]"]

    def test_directory_link_with_trailing_slash(self, tmp_path: Path) -> None:
        d = tmp_path / "page.md"
        (tmp_path / "dir").mkdir()
        d.write_text("[dir](dir/)\n", encoding="utf-8")
        assert check_internal_links(d) == []


class TestMarkdownDocs:
    """Unit tests for the documentation file list (synthetic tmp_path inputs —
    G0.9 does not apply: these are unit-test inputs, not tests/fixtures/
    artifacts).
    """

    def test_only_frozen_history_dirs_are_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # repo-root markdown, the rest of docs/, files directly under
        # docs/superpowers/, its other subdirectories and look-alike siblings
        # of the frozen directories are collected; the four frozen directories
        # themselves are skipped, at any depth.
        collected = [
            "CONTRIBUTING.md",
            "README.md",
            "docs/framework/gates.md",
            "docs/index.md",
            "docs/superpowers/overview.md",
            "docs/superpowers/reports/report.md",
            "docs/superpowers/specs-extra/spec.md",
        ]
        skipped = [
            "docs/superpowers/audit-runs/2026-12-04-panel-1/fixtures/README-sandbox.md",
            "docs/superpowers/design/overview.md",
            "docs/superpowers/plans/plan.md",
            "docs/superpowers/specs/INDEX.md",
            "docs/superpowers/specs/archive/old.md",
        ]
        for rel in collected + skipped:
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# doc\n", encoding="utf-8")
        monkeypatch.setattr(sys.modules[__name__], "REPO_ROOT", tmp_path)

        assert _markdown_docs() == collected

    def test_broken_link_outside_frozen_dirs_is_still_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The skip is scoped to the four frozen directories. Every file below
        # links to the same retired document: reported in living content, not
        # reported in the frozen directories.
        retired = "docs/superpowers/seat-probe-catalog.md"
        frozen = [
            "docs/superpowers/audit-runs/2026-12-04-panel-1/fixtures/README-sandbox.md",
            "docs/superpowers/design/overview.md",
            "docs/superpowers/plans/plan.md",
            "docs/superpowers/specs/INDEX.md",
        ]
        living = [
            "docs/framework/gates.md",
            "docs/superpowers/overview.md",
            "docs/superpowers/reports/report.md",
        ]
        targets = {
            rel: posixpath.relpath(retired, posixpath.dirname(rel)) for rel in frozen + living
        }
        for rel, target in targets.items():
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"[retired]({target})\n", encoding="utf-8")
        monkeypatch.setattr(sys.modules[__name__], "REPO_ROOT", tmp_path)

        # The frozen files do hold a broken link, so the empty result below is
        # the skip at work and not an intact fixture.
        for rel in frozen:
            assert check_internal_links(tmp_path / rel) == [f"{Path(rel).name}: [{targets[rel]}]"]
        broken = {doc: check_internal_links(tmp_path / doc) for doc in _markdown_docs()}
        assert broken == {rel: [f"{Path(rel).name}: [{targets[rel]}]"] for rel in living}
