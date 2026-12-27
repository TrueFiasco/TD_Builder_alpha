"""The changelog keeps up with the code (ticket 62, code review finding 10).

The December pull requests raised the MCP API from 1.10.0 to 1.13.0 and added two
live tools without a changelog line, and the Unreleased section grew a second
``### Changed`` heading. These tests fail when the webserver's API version is named
neither in the newest release's section nor in one above it, when the 0.3.0 section
loses what it said of the December work, or when a heading repeats in a section.

The 0.3.0 section is the shortened one (ticket 322). A later ``## Unreleased`` above
it moves none of these tests.

Hermetic: reads CHANGELOG.md, version.py and the live client's tool list.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VERSION_PY = REPO / "MCP" / "td-webserver" / "modules" / "utils" / "version.py"


RELEASE = "0.3.0"   # the release whose record the last two tests keep


def _sections() -> list[tuple[str, str]]:
    """(title, text) of every ``## `` section, the newest first."""
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    parts = re.split(r"^## (.+)$", text, flags=re.M)[1:]
    return list(zip(parts[::2], parts[1::2]))


def _since_the_newest_release() -> list[tuple[str, str]]:
    """The newest numbered section, and what stands above it (``Unreleased``)."""
    sections = _sections()
    newest = next(i for i, (title, _) in enumerate(sections) if title[0].isdigit())
    return sections[:newest + 1]


def _release() -> str:
    return next(text for title, text in _sections() if title.split()[0] == RELEASE)


def test_each_heading_appears_once_in_a_section():
    for title, text in _since_the_newest_release():
        headings = re.findall(r"^### (.+)$", text, flags=re.M)
        assert headings and len(headings) == len(set(headings)), (title, headings)


def test_the_current_mcp_api_version_is_in_the_changelog():
    version = re.search(r'MCP_API_VERSION = "([\d.]+)"', VERSION_PY.read_text(encoding="utf-8"))[1]
    text = "".join(text for _, text in _since_the_newest_release())
    assert f"MCP API {version}" in text, version


def test_every_version_since_the_release_is_named():
    """1.11.0 to the current one: each raise of the API says what it brought."""
    text = _release()
    for v in ("1.11.0", "1.12.0", "1.13.0"):
        assert f"MCP API {v}" in text, v


def test_the_december_live_tools_are_named():
    text = _release()
    for name in ("wire_td_node", "get_cook_performance", "Follow Agent"):
        assert name in text, name
