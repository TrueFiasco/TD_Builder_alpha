"""Tickets 295 and 300: what a build writes for itself is never the file of a DAT, and an output
folder or a name no build can use is refused in a sentence.

A build that links its files (all but ``"standalone": true``) puts the text of a DAT into the file the design names,
after the built file is there. A DAT with the file ``glow.toe`` in the project ``glow`` put its
text in the place of the project, and the answer said SUCCESS.

The doors are those of ``test_the_project_name_and_a_persons_files.py``, whose helpers are used
here. TouchDesigner's programs are stood in for (stand_in_tools.py). A Text DAT and a component
file need no KB. Many files are tried in one folder: a refusal leaves it as it was.
"""
import asyncio
import json
import os
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _path in (_REPO_ROOT, Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import dat_files, design_parts  # noqa: E402
from core import project_name as names  # noqa: E402
from meta_agentic.execution import working_folder as wf  # noqa: E402
from test_the_project_name_and_a_persons_files import (  # noqa: E402,F401
    EMPTY, KINDS, ROUTES, _build, _built, _direct, _line, _loads, _put, _tree, packs)

ON_WINDOWS = sys.platform == "win32"
TEXT = "the text of the design"
RECORD = ".td_builder_written.json"

# What a build of `glow` writes for itself, as a design may spell it. ``<k>``: the ending of
# this build, ``<o>``: the other one. `glow.toe` and `glow.tox` are one project: a build of the
# one replaces a text it finds there without a copy, as its own.
OF_THE_BUILD = [
    "glow.<k>", "GLOW.<k>", "./glow.<k>", ".\\glow.<k>", "glow.<k>.", "glow.<k> ",
    "glow.<k>.toc", "Glow.<k>.TOC", "glow.<k>.dir/notes.txt", "glow.<k>.new/notes.txt",
    ".glow.<k>.previous", "glow.components.md", "glow.<o>", "glow.<o>.toc", "glow.<o>.dir/notes.txt"]
OF_THE_FOLDER = [RECORD, ".TD_Builder_Written.json", f"./{RECORD}", f"{RECORD}."]


def _dat(file, name="text1", **more):
    return {"name": name, "type": "text", "family": "DAT", "file": file, "content": TEXT, **more}


def _linked(*operators):
    return {"standalone": False, "operators": list(operators)}


def _alone(*operators):
    return {"standalone": True, "operators": list(operators)}


def _for(kind, patterns):
    return [p.replace("<k>", kind).replace("<o>", "tox" if kind == "toe" else "toe")
            for p in patterns]


def _why_not(answer, file, dat="text1"):
    """What is wrong with a refusal of ``file``, or None. A build names it as it links it,
    with forward slashes."""
    said = answer.get("message", "").replace("\\", "/")
    if answer["status"] != "ERROR":
        return answer["status"]
    file = file.replace("\\", "/")
    right = f"'{dat}'" in said and f"'{file}'" in said and "Give the DAT another file" in said
    return None if right and "[WinError" not in said and "[Errno" not in said else said


# ---------------------------------------------------------------------------
# Refused, and the folder is as it was
# ---------------------------------------------------------------------------
@KINDS
@pytest.mark.parametrize("there", ["nothing", "a person's file", "both built files"])
def test_a_text_never_takes_the_place_of_what_the_build_writes(tmp_path, packs, there, kind):
    """The text stood in the built file, in its list or in the record of the folder."""
    if there == "a person's file":
        _put(tmp_path, **{f"glow.{kind}": "a person's project"})
    elif there == "both built files":
        for each in ("toe", "tox"):
            _built(tmp_path, "glow", each)
    before, wrong = _tree(tmp_path), {}
    for file in _for(kind, OF_THE_BUILD + OF_THE_FOLDER):
        wrong[file] = _why_not(_build(tmp_path, "glow", kind, _linked(_dat(file))), file)
    assert {file: why for file, why in wrong.items() if why} == {}
    assert _tree(tmp_path) == before


@KINDS
def test_the_sentence_names_the_dat_the_file_and_what_to_change(tmp_path, packs, kind):
    said = _build(tmp_path, "glow", kind, _linked(_dat(f"glow.{kind}")))["message"]
    assert said == (f"'text1' links 'glow.{kind}', which is the file this build writes. Give the "
                    f"DAT another file, or the build another project_name.")
    said = _build(tmp_path, "glow", kind, _linked(_dat(f"glow.{kind}.dir/notes.txt")))["message"]
    assert said == (f"'text1' links 'glow.{kind}.dir/notes.txt', and a build of 'glow' writes "
                    f"'glow.{kind}.dir' itself. Give the DAT another file, or the build another "
                    f"project_name.")


@KINDS
def test_every_road_to_a_build_says_the_same(tmp_path, packs, monkeypatch, capsys, kind):
    design, out = _linked(_dat(f"glow.{kind}")), tmp_path / "out"
    said = _build(out, "glow", kind, design)["message"]
    assert _build(out, "glow", kind, design, "network_design")["message"] == said
    code, answer = _line(monkeypatch, capsys, out, f"glow.{kind}", design=design)
    assert code == 1 and answer["message"] == said, answer
    with pytest.raises(ValueError) as stop:
        _direct(out, "glow", kind, design)
    assert str(stop.value) == said and not (out / f"glow.{kind}").exists()


@KINDS
def test_a_dat_in_a_component_is_named_by_its_path(tmp_path, packs, kind):
    inside = {"name": "holder", "type": "base", "family": "COMP",
              "operators": [_dat(f"glow.{kind}")]}
    answer = _build(tmp_path, "glow", kind, _linked(inside))
    assert _why_not(answer, f"glow.{kind}", dat="holder/text1") is None


@KINDS
@pytest.mark.parametrize("there", [True, False], ids=["a file there", "nothing there"])
def test_a_dat_without_a_text_does_not_link_the_built_file_either(tmp_path, packs, kind, there):
    """It showed the inside of the project, or an empty file took the place of the new one."""
    if there:
        _put(tmp_path, **{f"glow.{kind}": "a person's project"})
    before = _tree(tmp_path)
    answer = _build(tmp_path, "glow", kind, _linked(_dat(f"glow.{kind}", content=None)))
    assert _why_not(answer, f"glow.{kind}") is None
    assert _tree(tmp_path) == before


@pytest.mark.requires_kb
@KINDS
def test_the_file_of_the_parameters_is_refused_too(tmp_path, packs, kind):
    dat = {"name": "text1", "type": "text", "family": "DAT", "content": TEXT,
           "parameters": {"file": f"glow.{kind}", "syncfile": True}}
    assert _why_not(_build(tmp_path, "glow", kind, _linked(dat)), f"glow.{kind}") is None


@KINDS
def test_a_way_back_into_the_folder_is_seen(tmp_path, packs, kind):
    """A folder in the output folder that is a link to it."""
    link = tmp_path / "here"
    if ON_WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(tmp_path), str(link))    # needs no right, as a symlink does
    else:
        link.symlink_to(tmp_path)
    try:
        for file in (f"here/glow.{kind}", f"here/{RECORD}"):
            assert _why_not(_build(tmp_path, "glow", kind, _linked(_dat(file))), file) is None
        assert os.listdir(tmp_path) == ["here"]
    finally:
        os.rmdir(link) if ON_WINDOWS else link.unlink()     # the link alone


@KINDS
def test_whatever_a_build_leaves_in_the_folder_is_no_file_of_a_dat(tmp_path, packs, kind):
    """The rule names what a build writes. A name it does not know would show here."""
    _built(tmp_path, "glow", kind, {"operators": [_loads("part.tox")]})
    left = sorted(os.listdir(tmp_path))
    assert len(left) == 5, left         # the file, its folder, its list, the components, the record
    before = _tree(tmp_path)
    for name in left:
        file = f"{name}/notes.txt" if (tmp_path / name).is_dir() else name
        assert _why_not(_build(tmp_path, "glow", kind, _linked(_dat(file))), file) is None
        assert _tree(tmp_path) == before


# ---------------------------------------------------------------------------
# The advice works when it is followed
# ---------------------------------------------------------------------------
@KINDS
@pytest.mark.parametrize("there", ["nothing", "a person's files", "the built files"])
def test_the_advice_leads_to_a_build(tmp_path, packs, kind, there):
    """Another project_name is offered only where it helps: with a file of that name in the
    folder the text would take its place under the new name as well."""
    files = _for(kind, ["glow.<k>", "glow.<o>.toc", "glow.components.md", RECORD])
    if there == "a person's files":
        _put(tmp_path, **{file: "a person's" for file in files})
    elif there == "the built files":
        for each in ("toe", "tox"):
            _built(tmp_path, "glow", each, {"operators": [_loads("part.tox")]})
    offered = {file: "another project_name" in _build(
        tmp_path, "glow", kind, _linked(_dat(file)))["message"] for file in files}
    assert offered == {file: there == "nothing" and file != RECORD for file in files}
    for file in [file for file in files if offered[file]]:
        _built(tmp_path, "glow2", kind, _linked(_dat(file)))
        assert (tmp_path / file).read_text(encoding="utf-8") == TEXT
    _built(tmp_path, "glow3", kind, _linked(_dat("text/text1.txt")))
    assert (tmp_path / "text" / "text1.txt").read_text(encoding="utf-8") == TEXT


@KINDS
def test_a_file_of_a_person_is_linked_under_another_project_name(tmp_path, packs, kind):
    """Nothing is written there: the design gives the DAT no text."""
    _put(tmp_path, **{"glow.components.md": "a person's list"})
    design = _linked(_dat("glow.components.md", content=None))
    assert "another project_name" in _build(tmp_path, "glow", kind, design)["message"]
    _built(tmp_path, "glow2", kind, design)
    assert (tmp_path / "glow.components.md").read_text(encoding="utf-8") == "a person's list"


# ---------------------------------------------------------------------------
# What goes on building
# ---------------------------------------------------------------------------
@ROUTES
@KINDS
def test_any_other_file_still_builds(tmp_path, packs, kind, route):
    files = _for(kind, [
        "text/glow.<k>", "text/glow.<k>.toc", "sub/./glow.<k>", f"text/{RECORD}", "glow2.<k>",
        "glow.txt", "glow", "glow.<k>.txt", "glow.<k>.dir.txt", "other.<k>", "other.components.md",
        ".glow.<k>", "glow.3.<k>", "Backup/glow.<k>", "toe", "components.md", ".toe", ".previous"])
    answer = _built(tmp_path, "glow", kind,
                    _linked(*(_dat(file, f"text{n}") for n, file in enumerate(files))), route)
    assert {(tmp_path / file).read_text(encoding="utf-8") for file in files} == {TEXT}
    assert Path(answer["output_file"]).read_bytes().startswith(b"STAND-IN"), "the built file"
    assert not answer.get("warnings")


@KINDS
def test_a_name_with_a_blank_and_letters_outside_ascii(tmp_path, packs, kind):
    """The built file has a mark before such a name (ticket 260): it is no part of the name."""
    for file in _for(kind, ["Größe 2.<k>", "GRÖßE 2.<k>.toc", "größe 2.components.md"]):
        answer = _build(tmp_path, "Größe 2", kind, _linked(_dat(file)))
        assert _why_not(answer, file) is None
    assert _tree(tmp_path) == {}
    _built(tmp_path, "Größe 2", kind, _linked(_dat("Größe 2.txt")))
    assert (tmp_path / "Größe 2.txt").read_text(encoding="utf-8") == TEXT
    assert (tmp_path / f"Größe 2.{kind}").read_bytes().startswith(b"STAND-IN")


@KINDS
def test_a_text_in_the_built_file_needs_no_file(tmp_path, packs, kind):
    """``"standalone": true``: no file is linked and none is written, whatever its name."""
    files = _for(kind, ["glow.<k>", "glow.<k>.toc", "glow.components.md", RECORD])
    _built(tmp_path, "glow", kind,
           _alone(*(_dat(file, f"text{n}") for n, file in enumerate(files))))
    assert sorted(os.listdir(tmp_path)) == sorted(
        [RECORD, f"glow.{kind}", f"glow.{kind}.dir", f"glow.{kind}.toc"])
    assert (tmp_path / f"glow.{kind}").read_bytes().startswith(b"STAND-IN")


# ---------------------------------------------------------------------------
# The built file of another project in the folder
# ---------------------------------------------------------------------------
@KINDS
def test_the_built_file_of_another_project_stays(tmp_path, packs, kind):
    """It was moved to Backup/, "no longer in this folder", or got a file into its folder."""
    for each in ("toe", "tox"):
        _built(tmp_path, "other", each)
    before, wrong = _tree(tmp_path), {}
    for file in _for(kind, ["other.<k>", "OTHER.<k>", "other.<k>.toc", "other.<o>",
                            "other.<k>.dir/notes.txt"]):
        answer = _build(tmp_path, "glow", kind, _linked(_dat(file)))
        wrong[file] = _why_not(answer, file)
        if not wrong[file] and ("a build of 'other'" not in answer["message"]
                                or "project_name" in answer["message"]):     # no name helps
            wrong[file] = answer["message"]
    assert {file: why for file, why in wrong.items() if why} == {}
    assert _tree(tmp_path) == before


@KINDS
def test_a_list_another_project_left_can_be_shown(tmp_path, packs, kind):
    """A DAT without a text of its own shows the file, and nothing is written there."""
    _built(tmp_path, "other", kind, {"operators": [_loads("part.tox")]})
    listed = (tmp_path / "other.components.md").read_bytes()
    _built(tmp_path, "glow", kind, _linked(_dat("other.components.md", content=None)))
    assert (tmp_path / "other.components.md").read_bytes() == listed


@KINDS
def test_a_file_nobody_knows_is_kept_and_written_as_before(tmp_path, packs, kind):
    _put(tmp_path, **{f"theirs.{kind}": "a person's project"})
    answer = _built(tmp_path, "glow", kind, _linked(_dat(f"theirs.{kind}")))
    copy_of = f"Backup/theirs.before-rebuild-1.{kind}"
    assert any(copy_of in said for said in answer["warnings"]), answer
    assert (tmp_path / copy_of).read_text(encoding="utf-8") == "a person's project"


# ---------------------------------------------------------------------------
# td_validate
# ---------------------------------------------------------------------------
def _judged(design):
    """(the refusals, {code: warnings}) of the rules td_validate reads."""
    parts = design_parts.settle(json.loads(json.dumps(design)))
    found = {}
    for code, said in dat_files.findings(parts):
        found.setdefault(code, []).append(said)
    return parts.problems, found


@KINDS
def test_the_record_is_refused_by_both_tools_in_one_sentence(tmp_path, packs, kind):
    """No project_name helps there, so nothing about the build has to be known."""
    for file in OF_THE_FOLDER:
        refused, warned = _judged(_linked(_dat(file)))
        assert [_build(tmp_path, "glow", kind, _linked(_dat(file)))["message"]] == refused
        assert "project_name" not in refused[0] and not warned
        assert _judged({"operators": [_dat(file)]}) == (refused, warned), "the default links it"
        refused, warned = _judged(_alone(_dat(file)))
        assert not refused and list(warned) == ["FILE_NOT_LINKED"]


@KINDS
def test_td_validate_names_the_build_that_refuses_the_design(tmp_path, packs, kind):
    """It is not given the name of the project. The sentence holds: the build of that name is
    refused, one of another name is not."""
    files = _for(kind, OF_THE_BUILD)
    for file in files:
        refused, warned = _judged(_linked(_dat(file)))
        said, = warned["FILE_OF_A_BUILD"]
        assert not refused and "'text1'" in said and f"'{file}'" in said, said
        named = re.search(r"project_name '(.+?)'", said).group(1)
        assert named.lower() == "glow"
        assert _why_not(_build(tmp_path, named, kind, _linked(_dat(file))), file) is None
        assert _judged({"operators": [_dat(file)]}) == (refused, warned), "the default links it"
        refused, warned = _judged(_alone(_dat(file)))
        assert not refused and list(warned) == ["FILE_NOT_LINKED"]
    _built(tmp_path, "show", kind, _linked(*(_dat(f, f"text{n}") for n, f in enumerate(files))))


def test_td_validate_says_nothing_of_any_other_file():
    for file in ("text/glow.toe", "glow.txt", "glow.toe.txt", ".toe", ".toe.toc", "toe",
                 "components.md", ".components.md", "..toe.previous", f"text/{RECORD}"):
        assert _judged(_linked(_dat(file))) == ([], {}), file


def test_standalone_given_as_null_is_like_leaving_it_out():
    """The default links, and `a` gives the file its text. In a build of one file nothing does,
    and `b` comes out empty."""
    operators = [_dat("notes.txt", "a"), _dat("notes.txt", "b", content=None)]
    for design in ({"operators": operators}, {"standalone": None, "operators": operators},
                   _linked(*operators)):
        assert _judged(design) == ([], {})
    refused, warned = _judged(_alone(*operators))
    assert not refused and sorted(warned) == ["FILE_NOT_LINKED", "TEXT_LEFT_TO_A_FILE"]


@KINDS
@pytest.mark.parametrize("other", ["Notes.TXT", "./notes.txt", "notes.txt.", "notes.txt "])
def test_two_ways_to_write_one_file_hold_one_text(tmp_path, packs, kind, other):
    """Ticket 97's rule for two DATs that name one file, with the names Windows shortens."""
    design = _linked(_dat("notes.txt", "a"), _dat(other, "b", content="another text"))
    refused, _warned = _judged(design)
    assert len(refused) == 1 and "'a' and 'b' both name the file" in refused[0], refused
    answer = _build(tmp_path, "glow", kind, design)
    assert answer["status"] == "ERROR" and answer["message"] == refused[0], answer
    assert _tree(tmp_path) == {}


@pytest.mark.requires_kb
def test_the_tool_itself_says_so(server):
    def judged(file):
        got = json.loads(asyncio.run(server.call_tool("td_validate", {
            "network": _linked(_dat(file))}))[0].text)
        return got["valid"], [e["message"] for e in got["errors"]], got["warnings"]

    valid, errors, _warned = judged(RECORD)
    assert not valid and _judged(_linked(_dat(RECORD)))[0][0] in errors, errors
    valid, errors, warned = judged("glow.toe")
    assert valid and not errors
    said, = _judged(_linked(_dat("glow.toe")))[1]["FILE_OF_A_BUILD"]
    assert [w["message"] for w in warned if w["location"] == "file"] == [said], warned


# ---------------------------------------------------------------------------
# A copy is never written over another copy
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not ON_WINDOWS, reason="elsewhere these are two files")
@pytest.mark.parametrize("end", [" ", ".", ". ."])
def test_a_name_windows_shortens_keeps_every_copy(tmp_path, packs, end):
    """``notes.txt`` and ``notes.txt `` are one file there. The number of the copy was looked for
    under the long name, so the second copy took the place of the first: a person's text was
    gone."""
    for mine in ("the first text of a person", "the second"):
        _put(tmp_path, **{"notes.txt": mine})
        _built(tmp_path, "glow", "toe", _linked(_dat(f"notes.txt{end}")))
    kept = {p.read_text(encoding="utf-8") for p in (tmp_path / "Backup").iterdir()}
    assert kept == {"the first text of a person", "the second"}


# ---------------------------------------------------------------------------
# Ticket 300: a folder no build can write into
# ---------------------------------------------------------------------------
def _no_folders(at):
    """(an output_dir no folder can be made of, what the refusal says of it) one by one."""
    yield at / "notes.txt", "notes.txt': it is a file."
    yield at / "notes.txt" / "shows", "notes.txt' is a file."
    yield at / ("a" * 300), ""
    yield f"{at}/a\0b", "a\\0b': it holds a character that no path can have."
    if ON_WINDOWS:
        yield at / "a<b", ""
        yield next(f"{letter}:/shows" for letter in "QRSTUVWXYZBA"      # no such drive
                   if not os.path.exists(f"{letter}:/")), ""


@KINDS
@pytest.mark.parametrize("name", ["glow", None], ids=["a name", "no name"])
def test_a_folder_that_cannot_be_made_is_refused_in_a_sentence(tmp_path, packs, kind, name):
    """The answer was "[WinError 183] Cannot create a file when that file already exists"."""
    _put(tmp_path, **{"notes.txt": "a person's"})
    before, wrong = _tree(tmp_path), {}
    for folder, why in _no_folders(tmp_path):
        answer = _build(folder, name, kind)
        said = answer.get("message", "")
        right = (answer["status"] == "ERROR" and said.startswith("The build cannot use the "
                 "output_dir '") and said.endswith(". Give the path of a folder.")
                 and why in said and "[WinError" not in said and "[Errno" not in said)
        if right and name:              # a script that calls the builder gets the same sentence
            with pytest.raises(ValueError) as stop:
                _direct(folder, name, kind)
            right = str(stop.value) == said
        wrong[str(folder)] = None if right else answer
    assert {folder: what for folder, what in wrong.items() if what} == {}
    assert _tree(tmp_path) == before


def test_the_command_line_says_it_too(tmp_path, packs, monkeypatch, capsys):
    _put(tmp_path, **{"notes.txt": "a person's"})
    code, answer = _line(monkeypatch, capsys, tmp_path / "notes.txt", "glow.toe")
    assert code == 1 and "notes.txt': it is a file" in answer["message"], answer


def test_the_tool_answers_in_its_own_form(server, tmp_path):
    """A zero character in the path came back as "Error: mkdir: embedded null character in path",
    which is no JSON."""
    got = json.loads(asyncio.run(server.call_tool("td_build_project", {
        "design": EMPTY, "project_name": "glow", "output_dir": f"{tmp_path}/a\0b"}))[0].text)
    assert got["status"] == "ERROR" and "output_dir" in got["message"], got


@KINDS
def test_a_working_folder_that_cannot_be_made_says_what_to_change(tmp_path, packs, monkeypatch,
                                                                  kind):
    """A folder nobody may write into, a path that is too long on this computer."""
    make = os.mkdir

    def refuses(path, *more, **given):
        if str(path).endswith(".new"):
            raise OSError(13, "Permission denied", str(path))
        return make(path, *more, **given)
    monkeypatch.setattr(wf.os, "mkdir", refuses)
    for name in ("glow", None):
        answer = _build(tmp_path, name, kind)
        assert answer["status"] == "ERROR", answer
        for word in ("output_dir", "Permission denied"):
            assert word in answer["message"], answer
        assert "[Errno" not in answer["message"], answer
    assert _tree(tmp_path) == {}


# ---------------------------------------------------------------------------
# Ticket 300: a name that is too long for a file
# ---------------------------------------------------------------------------
LONGEST = 241       # 255 letters less "." and ".toe.previous", or ".components.md"


@KINDS
@pytest.mark.parametrize("name", ["n" * 300, "n" * (LONGEST + 1), "\N{MUSICAL SYMBOL G CLEF}" * 130],
                         ids=["300", "one too many", "130 signs of two units"])
def test_a_name_too_long_for_a_file_is_refused_in_a_sentence(tmp_path, packs, kind, name):
    answer = _build(tmp_path / "out", name, kind)
    said = answer["message"]
    assert answer["status"] == "ERROR" and "project_name" in said and str(LONGEST) in said, answer
    assert len(said) < 400, "the name itself is not repeated whole"
    assert not (tmp_path / "out").exists()
    with pytest.raises(ValueError) as stop:
        _direct(tmp_path / "out", name, kind)
    assert str(stop.value) == said


@KINDS
def test_the_longest_name_is_built_again_and_again(tmp_path, packs, kind):
    """With one letter more the first build went well and no other: the name the old file has
    while the new one is made was too long."""
    try:
        (tmp_path / ("p" * 255)).mkdir()
    except OSError:
        pytest.skip("this computer takes no path of that length")
    name = "n" * LONGEST
    assert names.problem(name) is None
    for _ in range(2):
        _built(tmp_path, name, kind, {"operators": [_loads("part.tox")]})
    assert (tmp_path / f"{name}.components.md").is_file()
