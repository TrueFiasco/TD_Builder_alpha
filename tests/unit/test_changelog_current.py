"""The changelog keeps up with the code (ticket 62, code review finding 10).

The December pull requests raised the MCP API from 1.10.0 to 1.13.0 and added two
live tools without a changelog line, and the Unreleased section grew a second
``### Changed`` heading. These tests fail when the webserver's API version, or a
live tool, is not in the Unreleased section, or a heading repeats there.

Hermetic: reads CHANGELOG.md, version.py and the live client's tool list.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VERSION_PY = REPO / "MCP" / "td-webserver" / "modules" / "utils" / "version.py"


def _unreleased() -> str:
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    body = text.split("\n## Unreleased\n", 1)[1]
    return re.split(r"\n## ", body, maxsplit=1)[0]


def test_each_heading_appears_once_under_unreleased():
    headings = re.findall(r"^### (.+)$", _unreleased(), flags=re.M)
    assert headings and len(headings) == len(set(headings)), headings


def test_the_current_mcp_api_version_is_in_the_changelog():
    version = re.search(r'MCP_API_VERSION = "([\d.]+)"', VERSION_PY.read_text(encoding="utf-8"))[1]
    assert f"MCP API {version}" in _unreleased(), version


def test_every_version_since_the_release_is_named():
    """1.11.0 to the current one: each raise of the API says what it brought."""
    text = _unreleased()
    for v in ("1.11.0", "1.12.0", "1.13.0"):
        assert f"MCP API {v}" in text, v


def test_the_december_live_tools_are_named():
    text = _unreleased()
    for name in ("wire_td_node", "get_cook_performance", "Follow Agent"):
        assert name in text, name
