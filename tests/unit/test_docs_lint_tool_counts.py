"""Docs lint rule `tool-count` (scripts/docs_lint.py): a number of tools on a page.

The lint read line by line, so a number at the end of a line and its "tools" on the next
one were never seen: MCP/README.md said 19 live tools long after there were 24
(ticket 201). Each case builds a small repo in a temporary folder.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _load():
    mod = sys.modules.get("docs_lint")
    if mod is None:
        spec = importlib.util.spec_from_file_location("docs_lint", REPO / "scripts" / "docs_lint.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
    return mod


docs_lint = _load()
PAGE = "The offline server has 2 tools.\n\nThe live server has 3 tools.\n"


@pytest.fixture()
def found(tmp_path, monkeypatch):
    """The lint's findings for a page: 2 offline tools and 3 live ones exist."""
    real = json.loads((REPO / "scripts" / "docs_lint_rules.json").read_text(encoding="utf-8"))
    rules = {"tool_counts": {**real["tool_counts"], "expected_offline": 2, "expected_live": 3,
                             "offline_registry": "offline.py", "live_registry": "live.py",
                             "claim_files": ["page.md"]}}
    (tmp_path / "offline.py").write_text(
        '@app.list_tools()\nTool(name="a")\nTool(name="b")\n', encoding="utf-8")
    (tmp_path / "live.py").write_text("".join(
        f'LiveTool(\n    name="{n}")\n' for n in "abc"), encoding="utf-8")
    monkeypatch.setattr(docs_lint, "REPO", tmp_path)

    def lint(text):
        (tmp_path / "page.md").write_text(text, encoding="utf-8")
        findings: list = []
        docs_lint.check_tool_counts(rules, findings)
        return [(line, message) for _, _, line, _, message in findings]
    return lint


def test_right_numbers_pass(found):
    assert found(PAGE) == []


def test_a_wrong_number_is_found(found):
    [(line, message)] = found(PAGE + "\nThe live server has 7 tools.\n")
    assert line == 5 and "claims 7 tools" in message


@pytest.mark.parametrize("claim", [
    "Register the live server (it carries 7 extra\ntool schemas).",
    "Register the live server, which has 7\n  tools.",
])
def test_a_number_at_the_end_of_a_line_is_found_too(found, claim):
    [(line, message)] = found(PAGE + "\n" + claim + "\n")
    assert line == 5 and "claims 7 tools" in message


def test_a_number_and_the_next_paragraph_are_no_claim(found):
    assert found(PAGE + "\nThe live client is version 7\n\ntools are listed below.\n") == []
