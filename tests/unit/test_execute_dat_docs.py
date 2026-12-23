"""F8 doc-surface guard: Execute-DAT (parexec) firing semantics + next-frame lines.

Greps the three runtime doc surfaces for the required substrings, mirroring the
canary-test pattern of asserting content rather than exact byte layout. No runtime
behavior changes, so this is a pure content check.
"""
from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]  # tests/unit/ -> repo root

_TD_LIVE_CLIENT = _REPO_ROOT / "MCP" / "live_client" / "td_live_client.py"
_SKILL_DIR = _REPO_ROOT / "Agents" / "td-builder-howto"
_SKILL_PYTHON = _SKILL_DIR / "python.md"
_BUILD_MD = _REPO_ROOT / "Agents" / "experts" / "td_python_expert" / "build.md"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_td_live_client_exec_description_documents_execute_dat_firing():
    text = _read(_TD_LIVE_CLIENT)
    # The execute_python_script Tool description must carry the parexec facts.
    for needle in ("onValueChange", "onPulse", "next frame"):
        assert needle in text, f"missing {needle!r} in td_live_client.py"


def test_update_params_description_notes_parexec_fires_on_writes():
    # The source splits the sentence across adjacent string literals, so assert on
    # fragments that each live within a single literal. Live-disproven 2026-07-15
    # (TD 2025.32820): parexec callbacks are a value diff at the frame boundary,
    # source-blind — scripted par.val= writes DO fire onValueChange.
    text = _read(_TD_LIVE_CLIENT)
    assert "WILL fire onValueChange" in text
    assert "source-blind" in text
    # The old wrong claim must not resurface on any doc surface in this file.
    assert "UI-edit only" not in text
    assert "UI edits only" not in text


def test_the_skill_documents_parexec_gotchas():
    # Rule 6 moved from SKILL.md into python.md (ticket 112).
    text = _read(_SKILL_PYTHON).lower()
    assert "onpulse" in text
    assert "silently" in text
    assert "source-blind" in text
    # The old wrong claim must not resurface in any file of the skill.
    for path in _SKILL_DIR.glob("*.md"):
        text = _read(path).lower()
        assert "fires only on ui edits" not in text, path.name
        assert "only fires on ui edits" not in text, path.name


def test_build_md_documents_execute_dat_gotchas():
    text = _read(_BUILD_MD)
    assert "onValueChange" in text
    assert "onPulse" in text
    assert "source-blind" in text
    assert "ONLY on UI edits" not in text


def test_python_md_holds_what_the_skill_map_sends_there_for_a_script_operator():
    """SKILL.md's map row sends "a Script operator" to python.md, which said nothing of
    them (ticket 133, item 8). The failed-callback paragraph lives there now, moved from
    glsl.md and not copied, and points to the Script operator rows of the symptoms table."""
    row = next(line for line in _read(_SKILL_DIR / "SKILL.md").splitlines()
               if "a Script operator" in line)
    assert "(python.md)" in row
    text = _read(_SKILL_PYTHON)
    part = text.split("### Script operators", 1)[1].split("\n### ", 1)[0]
    assert "scriptErrors()" in part and "(errors-and-symptoms.md)" in part
    assert "A failed Python callback" not in _read(_SKILL_DIR / "glsl.md")
