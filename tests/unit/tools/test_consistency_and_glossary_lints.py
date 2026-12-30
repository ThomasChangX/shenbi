"""Unit tests for tools/lint_glossary_terms.py and tools/lint_consistency_guards.py."""

from __future__ import annotations

from pathlib import Path

from tools.lint_consistency_guards import scan_python_file
from tools.lint_glossary_terms import parse_avoided_terms, scan_files


def test_glossary_parser_skips_blockquotes_and_extracts_terms() -> None:
    md = (
        "> 说明：避免：条目 不要抓我。\n"
        "### 真值文件\n定义。避免：truth-files。\n"
        "### 伏笔账本\n定义。Avoid: hook pool, old pool.\n"
    )
    assert parse_avoided_terms(md) == ["truth-files", "hook pool", "old pool"]


def test_glossary_scan_flags_prose_and_ignores_code_spans(tmp_path: Path) -> None:
    fp = tmp_path / "SKILL.md"
    fp.write_text("请更新 `truth-files` 文档。\n禁止说 hook pool。\n", encoding="utf-8")
    vios = scan_files([fp], ["truth-files", "hook pool"], root=tmp_path)
    assert len(vios) == 1
    assert "hook pool" in vios[0]


def test_consistency_guard_catches_all_violations(tmp_path: Path) -> None:
    bad_src = tmp_path / "src" / "shenbi" / "bad.py"
    bad_src.parent.mkdir(parents=True)
    bad_src.write_text(
        "import datetime, re\n"
        "PAT = re.compile(r'[\\u4e00-\\u9fa5]')\n"
        "TS = datetime.datetime.now(datetime.UTC).isoformat()\n"
        "KEY = 'auditDimensions'\n",
        encoding="utf-8",
    )
    issues = scan_python_file(bad_src, root=tmp_path)
    assert any("local CJK regex" in i for i in issues)
    assert any("inline datetime.now().isoformat()" in i for i in issues)
    assert any("retired camelCase" in i for i in issues)

    bad_tool = tmp_path / "tools" / "regen_accept.py"
    bad_tool.parent.mkdir(parents=True)
    bad_tool.write_text("x = word_count_md('a')\n", encoding="utf-8")
    tool_issues = scan_python_file(bad_tool, root=tmp_path)
    assert any("word_count_md()" in i for i in tool_issues)


def test_consistency_guard_accepts_clean_file(tmp_path: Path) -> None:
    good = tmp_path / "src" / "shenbi" / "good.py"
    good.parent.mkdir(parents=True)
    good.write_text(
        "from shenbi.safe_write import now_iso\nKEY = 'audit_dimensions'\nTS = now_iso()\n",
        encoding="utf-8",
    )
    assert scan_python_file(good, root=tmp_path) == []
