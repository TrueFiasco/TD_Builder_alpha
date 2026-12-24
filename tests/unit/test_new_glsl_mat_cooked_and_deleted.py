"""No script cooks a new GLSL operator by force and deletes it (ticket 288).

TouchDesigner 2025.33550 ended once in a script that cooked new GLSL MATs by force and
deleted them one by one. The cause is not known. Until it is, the how-to skill warns of such
a script, and the repository holds none.

Hermetic: reads files.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FOLDERS = ("Agents", "eval", "kb_build", "MCP", "scripts", "tests", "Tools", "docs")

_COOKS = re.compile(r"\.cook\(\s*(?:force\s*=\s*)?True")
_DELETES = re.compile(r"\.destroy\(")
# By its name, or every type in turn, where the GLSL operators come along.
_MAKES = re.compile(r"\.create\(\s*(?:td\.)?[\"']?glsl|\.create\(\s*getattr\(", re.IGNORECASE)


def _does_it(text: str) -> bool:
    """One file can hold a script and the one sent after it, so the whole file counts."""
    return all(found.search(text) for found in (_MAKES, _COOKS, _DELETES))


def test_the_guide_warns_of_it():
    guide = (_REPO_ROOT / "Agents" / "td-builder-howto" / "glsl.md").read_text(encoding="utf-8")
    section = guide.partition("## A new GLSL operator brings its own DATs\n")[2].partition("\n## ")[0]
    assert "Do not cook a new GLSL MAT by force and delete it in the same script." in section
    assert "delete its container as a whole in a later call" in section


@pytest.mark.parametrize("script,found", [
    ("m = c.create(glslMAT, 'm')\nm.cook(force=True)\nm.destroy()", True),
    ("m = c.create('glslMAT', 'm')\nm.cook(True)\nm.destroy()", True),
    ("m = c.create(td.glslTOP)\nm.cook( force = True )\nc.destroy()", True),
    ("for t in types:\n  o = c.create(getattr(td, t))\n  o.cook(force=True)\n  o.destroy()", True),
    ("m = c.create(glslMAT, 'm')\nm.destroy()", False),
    ("m = c.create(levelTOP, 'm')\nm.cook(force=True)\nm.destroy()", False),
])
def test_the_search_finds_such_a_script(script, found):
    assert _does_it(script) == found


def test_no_script_of_the_repository_does_it():
    files = [path for folder in _FOLDERS for kind in ("*.py", "*.md")
             for path in (_REPO_ROOT / folder).rglob(kind) if path != Path(__file__).resolve()]
    assert len(files) > 300
    assert [path.relative_to(_REPO_ROOT).as_posix() for path in files
            if _does_it(path.read_text(encoding="utf-8", errors="replace"))] == []
