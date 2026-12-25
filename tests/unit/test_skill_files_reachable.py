"""The how-to skill's files reach a client that cannot load skills (ticket 307).

A client without skills had SKILL.md at best, pasted by hand, and a table in it
that names files it could not read. ``get_expert_prompt(skill_file=...)`` now
returns each file of ``Agents/td-builder-howto/`` by name, and
``skill_file="list"`` names them. What these tests hold:

  * every file the installer copies (``skill_lint.skill_files()``) comes back
    byte for byte, and the list is that function's list, in its order;
  * the text is read from the skill folder at call time, with the installer's
    own function: no second copy, no second way of listing;
  * an unknown name is answered with the valid names, and nothing outside the
    list is ever read (no path out of the folder, no dot file);
  * an answer stays under the answer budget: a longer file comes in parts whose
    first line says which part it is and how to ask for the next, and the parts
    joined are the file;
  * the always-on rules name the call in one line, in both scopes.

Hermetic: get_expert_prompt needs no KB; called through the real call_tool.
"""
from __future__ import annotations

import asyncio
import inspect
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))
sys.path.insert(0, str(REPO / "MCP"))
sys.path.insert(0, str(REPO / "scripts"))

import mcp_server as srv  # noqa: E402
import server_instructions as si  # noqa: E402
import skill_lint  # noqa: E402
import skill_pages  # noqa: E402

SKILL_DIR = REPO / "Agents" / "td-builder-howto"
NAMES = skill_lint.skill_files(SKILL_DIR)
_HEADER = re.compile(r"^\[get_expert_prompt skill_file=(.+): part (\d+) of (\d+)\. .*\]$")


def _call(args):
    return asyncio.run(srv.call_tool("get_expert_prompt", args))[0].text


def _file_text(folder: Path, name: str) -> str:
    return (folder / name).read_bytes().decode("utf-8")


def _whole(name: str) -> str:
    """The file as the tool returns it: one answer, or its parts joined."""
    first = _call({"skill_file": name})
    assert len(first.encode("utf-8")) < srv.ANSWER_MAX_BYTES, name
    head = _HEADER.match(first.split("\n", 1)[0])
    if head is None:
        return first
    assert head.group(1) == name and head.group(2) == "1", first[:200]
    n = int(head.group(3))
    bodies = [first.split("\n", 1)[1]]
    for k in range(2, n + 1):
        text = _call({"skill_file": name, "part": k})
        assert len(text.encode("utf-8")) < srv.ANSWER_MAX_BYTES, (name, k)
        line, body = text.split("\n", 1)
        m = _HEADER.match(line)
        assert m and m.group(1) == name and m.group(2) == str(k) and m.group(3) == str(n), line
        bodies.append(body)
    return "".join(bodies)


@pytest.fixture
def skill(tmp_path, monkeypatch):
    """A skill folder of this test's own, in place of the repo's."""
    folder = tmp_path / "td-builder-howto"
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(b"---\nname: td-builder-howto\n---\n# Core\n")
    monkeypatch.setattr(srv, "HOWTO_SKILL_DIR", folder)
    return folder


# --------------------------------------------------------------------------
# The repo's own skill
# --------------------------------------------------------------------------

def test_the_skill_has_its_core_and_detail_files():
    assert "SKILL.md" in NAMES and len(NAMES) > 1, NAMES
    assert skill_pages.LIST not in NAMES, "a file's name is the word that asks for the list"


@pytest.mark.parametrize("name", NAMES)
def test_every_file_comes_back_byte_for_byte(name):
    got = _whole(name)
    assert got.encode("utf-8") == (SKILL_DIR / name).read_bytes()


def test_the_list_is_the_installers_list():
    answer = _call({"skill_file": skill_pages.LIST})
    assert not answer.startswith("ERROR"), answer[:200]
    head, *names = answer.split("\n")
    assert names == NAMES
    assert skill_pages.names(SKILL_DIR) == NAMES
    assert "get_expert_prompt(skill_file=" in head and "SKILL.md" in head
    assert len(answer.encode("utf-8")) < srv.ANSWER_MAX_BYTES


def test_the_installer_and_the_server_list_with_one_function():
    """One definition of a skill's files: scripts/skill_lint.py's, which the
    installer imports too. The server module walks no folder of its own."""
    lister = skill_pages.lister()
    assert lister.__name__ == "skill_files"
    assert Path(inspect.getsourcefile(lister)).resolve() == (
        REPO / "scripts" / "skill_lint.py").resolve()
    source = (REPO / "MCP" / "server_core" / "skill_pages.py").read_text(encoding="utf-8")
    for walk in ("os.walk", ".iterdir(", ".glob(", ".rglob(", "os.listdir", "os.scandir"):
        assert walk not in source, f"skill_pages.py lists files itself ({walk})"


def test_the_server_reads_the_repos_skill_folder():
    """The files are served from the folder the installer copies; the server's own
    tree, the scripts and the docs hold no copy of one."""
    assert srv.HOWTO_SKILL_DIR.resolve() == SKILL_DIR.resolve()
    detail = {Path(n).name for n in NAMES} - {"SKILL.md"}
    for tree in ("MCP", "scripts", "docs"):
        copies = [p.relative_to(REPO).as_posix() for p in (REPO / tree).rglob("*.md")
                  if p.name in detail]
        assert copies == [], copies


# --------------------------------------------------------------------------
# Read at call time, from the folder, and only what the list names
# --------------------------------------------------------------------------

def test_the_text_is_the_file_as_it_is_now(skill):
    (skill / "detail.md").write_bytes(b"first\n")
    assert _call({"skill_file": "detail.md"}) == "first\n"
    (skill / "detail.md").write_bytes(b"second \xe2\x86\x92 line\r\nlast, no newline")
    assert _call({"skill_file": "detail.md"}).encode("utf-8") == (
        b"second \xe2\x86\x92 line\r\nlast, no newline")
    (skill / "sub").mkdir()
    (skill / "sub" / "more.md").write_bytes(b"deeper\n")
    assert _call({"skill_file": "sub/more.md"}) == "deeper\n"
    assert _call({"skill_file": "list"}).split("\n")[1:] == [
        "SKILL.md", "detail.md", "sub/more.md"]


def test_an_unknown_name_is_answered_with_the_valid_names():
    answer = _call({"skill_file": "no-such-file.md"})
    assert answer.startswith("ERROR"), answer[:200]
    assert "'no-such-file.md'" in answer
    for name in NAMES:
        assert name in answer, f"{name} is not offered: {answer}"
    assert "get_expert_prompt(skill_file=" in answer
    assert srv._is_failed_answer(asyncio.run(
        srv.call_tool("get_expert_prompt", {"skill_file": "no-such-file.md"})))
    huge = _call({"skill_file": "x" * 200_000})
    assert huge.startswith("ERROR") and "SKILL.md" in huge
    assert len(huge.encode("utf-8")) < srv.ANSWER_MAX_BYTES


@pytest.mark.parametrize("name", [
    "../outside.md", "..\\outside.md", "sub/../../outside.md", "./SKILL.md",
    ".hidden.md", "__pycache__/cached.md", "skill.md", "   ", 7, ["SKILL.md"],
])
def test_nothing_outside_the_list_is_read(skill, name):
    (skill.parent / "outside.md").write_bytes(b"not a file of the skill\n")
    (skill / ".hidden.md").write_bytes(b"a dot file is not installed\n")
    (skill / "__pycache__").mkdir()
    (skill / "__pycache__" / "cached.md").write_bytes(b"neither is this\n")
    answer = _call({"skill_file": name})
    assert answer.startswith("ERROR"), (name, answer[:200])
    assert "SKILL.md" in answer
    assert "not a file of the skill" not in answer and "not installed" not in answer
    assert "neither is this" not in answer


def test_a_file_that_is_not_text_is_named_not_sent(skill):
    (skill / "picture.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe\x00")
    assert "picture.png" in _call({"skill_file": "list"}).split("\n")
    answer = _call({"skill_file": "picture.png"})
    assert answer.startswith("ERROR") and "picture.png" in answer and "text" in answer


def test_a_missing_skill_folder_is_said(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "HOWTO_SKILL_DIR", tmp_path / "gone")
    for name in ("list", "SKILL.md"):
        answer = _call({"skill_file": name})
        assert answer.startswith("ERROR") and "td-builder-howto" in answer, answer


# --------------------------------------------------------------------------
# One argument or the other
# --------------------------------------------------------------------------

def test_expert_and_skill_file_are_not_mixed():
    answer = _call({"expert_name": "td_designer", "skill_file": "SKILL.md"})
    assert answer.startswith("ERROR") and "expert_name" in answer and "skill_file" in answer


@pytest.mark.parametrize("args", [{}, {"skill_file": None}, {"skill_file": ""},
                                  {"expert_name": None, "phase": "build"}])
def test_a_call_with_neither_says_what_to_give(args):
    answer = _call(args)
    assert answer.startswith("ERROR") and "expert_name" in answer, answer
    assert "skill_file='list'" in answer, answer


@pytest.mark.parametrize("empty", [None, ""])
def test_an_empty_argument_counts_as_not_given(empty):
    """Some clients send every optional argument, empty."""
    assert _call({"expert_name": "critic", "skill_file": empty}) == _call(
        {"expert_name": "critic"})
    assert _call({"skill_file": "ui.md", "expert_name": empty}) == _call({"skill_file": "ui.md"})


def test_an_expert_prompt_is_as_before():
    assert _call({"expert_name": "critic"}) == srv._expert_prompt_part(
        srv.load_expert_prompt("critic", "build"), "critic", "build", 1)


def test_the_schema_offers_skill_file():
    tool = {t.name: t for t in asyncio.run(srv.list_tools())}["get_expert_prompt"]
    props = tool.inputSchema["properties"]
    assert props["skill_file"]["type"] == "string"
    assert "'list'" in props["skill_file"]["description"]
    assert "required" not in tool.inputSchema or "expert_name" not in tool.inputSchema["required"]
    assert "skill_file" in tool.description
    # The call the schema must let through: a file, no expert.
    import jsonschema
    jsonschema.validate({"skill_file": "SKILL.md"}, tool.inputSchema)
    jsonschema.validate({"expert_name": "critic", "phase": "build", "part": 2}, tool.inputSchema)


# --------------------------------------------------------------------------
# A file over the answer budget comes in parts
# --------------------------------------------------------------------------

def _long_text() -> str:
    lines = [f"## Section {i}\n\nRow {i}: caf\u00e9 \u2192 \u6f22\u5b57, a line of ordinary "
             f"length that says something about operator {i}.\r\n" for i in range(900)]
    lines.insert(450, "x" * 60_000 + "\n")           # one line longer than a part
    return "".join(lines) + "the last line has no newline"


def test_a_long_file_comes_in_parts_that_join_to_the_file(skill):
    text = _long_text()
    (skill / "long.md").write_bytes(text.encode("utf-8"))
    total = len(text.encode("utf-8"))
    assert total > 5 * srv.ANSWER_MAX_BYTES
    first = _call({"skill_file": "long.md"})
    line = first.split("\n", 1)[0]
    m = _HEADER.match(line)
    assert m, line
    n = int(m.group(3))
    assert n >= 5
    assert f"{total} bytes" in line
    assert "Next: get_expert_prompt(skill_file='long.md', part=2)." in line
    assert _whole("long.md").encode("utf-8") == (skill / "long.md").read_bytes()
    last = _call({"skill_file": "long.md", "part": n}).split("\n", 1)[0]
    assert "This is the last part." in last and "Next:" not in last
    assert _call({"skill_file": "long.md", "part": "2"}) == _call(
        {"skill_file": "long.md", "part": 2})


@pytest.mark.parametrize("part", [-1, 99, "two"])
def test_a_part_that_is_not_there_says_which_are(skill, part):
    (skill / "long.md").write_bytes(_long_text().encode("utf-8"))
    answer = _call({"skill_file": "long.md", "part": part})
    assert answer.startswith("ERROR") and "part 1 of" in answer, answer[:200]


def test_a_short_file_has_no_part_two(skill):
    answer = _call({"skill_file": "SKILL.md", "part": 2})
    assert answer.startswith("ERROR") and "part 1 of 1" in answer, answer[:200]


def test_a_file_just_under_the_budget_is_one_answer(skill, monkeypatch):
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 4096)
    (skill / "fits.md").write_bytes(b"a" * 4095)
    (skill / "over.md").write_bytes(b"a" * 4096)
    assert _call({"skill_file": "fits.md"}) == "a" * 4095
    over = _call({"skill_file": "over.md"})
    assert _HEADER.match(over.split("\n", 1)[0]), over[:200]
    assert len(over.encode("utf-8")) < 4096
    assert _whole("over.md") == "a" * 4096


def test_a_long_list_stays_under_the_budget(skill, monkeypatch):
    """A list too long for one answer is paged like a file, never cut; the answer to
    an unknown name then points at the list instead of holding it."""
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 4096)
    for i in range(400):
        (skill / f"detail-file-number-{i:03d}.md").write_bytes(b"x\n")
    names = skill_lint.skill_files(skill)
    first = _call({"skill_file": "list"})
    assert len(first.encode("utf-8")) < 4096
    m = _HEADER.match(first.split("\n", 1)[0])
    assert m and m.group(1) == "list", first[:200]
    assert "Next: get_expert_prompt(skill_file='list', part=2)." in first.split("\n", 1)[0]
    bodies = [first.split("\n", 1)[1]]
    for k in range(2, int(m.group(3)) + 1):
        text = _call({"skill_file": "list", "part": k})
        assert len(text.encode("utf-8")) < 4096
        bodies.append(text.split("\n", 1)[1])
    assert "".join(bodies).split("\n")[1:] == names
    unknown = _call({"skill_file": "nope.md"})
    assert unknown.startswith("ERROR") and len(unknown.encode("utf-8")) < 4096
    assert "get_expert_prompt(skill_file='list')" in unknown and "401 files" in unknown


# --------------------------------------------------------------------------
# The always-on rules name the call
# --------------------------------------------------------------------------

@pytest.mark.parametrize("scope", ["offline", "live"])
def test_the_always_on_rules_name_the_call_in_one_line(scope, monkeypatch):
    monkeypatch.setattr(si, "MAX_BYTES", 10 ** 6)          # what is written, uncut
    rules = si.load_instructions(REPO, scope=scope)
    assert len(rules.encode("utf-8")) < 2000
    lines = [line for line in rules.splitlines() if "skill_file" in line]
    assert len(lines) == 1, lines
    m = re.search(r'get_expert_prompt\(skill_file="([^"]+)"\)', lines[0])
    assert m, lines[0]
    assert "td-builder-howto" in lines[0], "the line does not say which skill"
    answer = _call({"skill_file": m.group(1)})
    assert not answer.startswith("ERROR"), answer[:200]
    assert answer.split("\n")[1:] == NAMES
