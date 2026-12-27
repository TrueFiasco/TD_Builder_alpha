"""Ticket 271: one place decides a project's name, and no build replaces or removes a file it
did not write without a copy.

A folder in ``project_name`` led the build past the guard for a person's files: it looked at
``clock.toe`` and wrote ``shows/clock.toe``. A component could be written over the file it
loads. The folder ``clock.toe.dir``, which TouchDesigner's own toeexpand makes under that
name, was emptied before the design was judged, whoever's files were in it. Two builds in one
second got one made-up name.

Everything goes through the doors a caller has: ``design_build.run_build`` (the tool's and the
command line's one road), the command line, the tool, and the two builders themselves.
TouchDesigner's programs are stood in for (stand_in_tools.py). An empty design and null
operators need no KB.
"""
import asyncio
import copy
import json
import os
import re
import sys
import threading
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

import design_build  # noqa: E402
import stand_in_tools  # noqa: E402  (beside this file)
from cli import td_build  # noqa: E402
from meta_agentic.execution import output_guard as og  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution import tox_builder as tb  # noqa: E402
from meta_agentic.execution import working_folder as wf  # noqa: E402

KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
ROUTES = pytest.mark.parametrize("route", ["design", "network_design"])
WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to move a "
                             "folder with an open file inside")

EMPTY = {"operators": []}
# Refused when every operator is written: the wire's source is no operator of the design.
FAILS = {"operators": [], "connections": [{"from": "nobody", "to": "null1"}]}


def _null(name):
    return {"name": name, "type": "null", "family": "TOP"}


@pytest.fixture
def packs(monkeypatch):
    """TouchDesigner's two programs, stood in for in this process."""
    return stand_in_tools.install(monkeypatch)


def _build(folder, name, kind, design=EMPTY, route="design"):
    """The answer of the one road the tool and the command line take."""
    given = {"design": None, "network_design": None, route: copy.deepcopy(design)}
    return asyncio.run(design_build.run_build(given["network_design"], given["design"], None,
                                              name, str(folder), kind))


def _built(folder, name, kind, design=EMPTY, route="design"):
    answer = _build(folder, name, kind, design, route)
    assert answer["status"] == "SUCCESS", answer
    return answer


def _line(monkeypatch, capsys, folder, output, *options, design=EMPTY):
    """(exit code, answer) of the command line, in this process and without the KB."""
    monkeypatch.setattr(td_build, "build_validation_stack", lambda: (None, None, None))
    monkeypatch.setattr(design_build, "type_refusal", lambda *_a, **_k: None)
    source = Path(folder).parent / "design.json"
    source.write_text(json.dumps(design), encoding="utf-8")
    capsys.readouterr()
    code = td_build.main([str(source), "-o", f"{folder}{os.sep}{output}", *options])
    return code, json.loads(capsys.readouterr().out)


def _direct(folder, name, kind, design=EMPTY):
    """The builder itself, as a script calls it."""
    if kind == "tox":
        return tb.ToxBuilder(str(folder), verbose=False).build_tox(copy.deepcopy(design), name)
    return bridge.ToeBuilderBridge(Path(folder), verbose=False).build_from_design(
        copy.deepcopy(design), name)


def _tree(folder):
    """{path: bytes, or None for a folder} of everything below ``folder``."""
    folder = Path(folder)
    return {p.relative_to(folder).as_posix(): p.read_bytes() if p.is_file() else None
            for p in sorted(folder.rglob("*"))}


def _put(folder, **files):
    """Files of a person: {name with "/" and ".": text}."""
    for rel, text in files.items():
        path = Path(folder) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _names(folder):
    return sorted(p.name for p in Path(folder).iterdir())


def _root(folder, name, kind):
    """The unpacked project a build left."""
    return Path(folder) / f"{name}.{kind}.dir"


# ---------------------------------------------------------------------------
# A folder in the name
# ---------------------------------------------------------------------------
IN_A_FOLDER = ["shows/clock", "shows\\clock", "../clock", "..\\clock", "clock/", "..", ".",
               "C:clock", "<the whole path>"]
NO_FILE_NAME = ["a:b", "what?", "a*b", 'say "x"', "a<b", "a|b", "a\nb"]


@KINDS
@pytest.mark.parametrize("name", IN_A_FOLDER + NO_FILE_NAME)
def test_a_name_that_is_more_than_a_name_is_refused_and_nothing_is_touched(
        tmp_path, packs, kind, name):
    """The guard looked at the last part of the path and the build wrote to all of it."""
    out = tmp_path / "out"
    _put(tmp_path, **{f"{at}clock.{ending}": f"a person's {at}{ending}"
                      for at in ("", "out/", "out/shows/", "far/") for ending in ("toe", "tox")})
    whole = name == "<the whole path>"
    before = _tree(tmp_path)
    answer = _build(out, str(tmp_path / "far" / "clock") if whole else name, kind)
    assert answer["status"] == "ERROR", answer
    if name in IN_A_FOLDER:
        assert "output_dir" in answer["message"], answer
    if "clock" in name or whole:
        assert "'clock'" in answer["message"], "the name to give instead"
    assert "[WinError" not in answer["message"] and "[Errno" not in answer["message"]
    assert _tree(tmp_path) == before


@KINDS
@ROUTES
def test_no_output_folder_is_made_for_a_refused_name(tmp_path, packs, kind, route):
    assert _build(tmp_path / "out", "shows/clock", kind, route=route)["status"] == "ERROR"
    assert _tree(tmp_path) == {}


@KINDS
@pytest.mark.parametrize("name", ["My Show", "Bühne", "日本", "Jo's", "2024", "set.v2",
                                  "clock..v2", "-x", ".hidden", "a%b&c", " x"])
def test_any_other_name_is_the_files_name(tmp_path, packs, kind, name):
    answer = _built(tmp_path, name, kind)
    assert Path(answer["output_file"]) == tmp_path / f"{name}.{kind}"
    assert not any("ending" in line for line in answer.get("adjusted", []))


@KINDS
def test_the_builders_refuse_the_name_themselves(tmp_path, packs, kind):
    """A script calls them without the tool, and may leave the name to the design."""
    _put(tmp_path, **{f"out/shows/clock.{kind}": "a person's"})
    before = _tree(tmp_path)
    refused = _build(tmp_path / "out", "shows/clock", kind)["message"]
    for name, design in (("shows/clock", EMPTY), (None, {**EMPTY, "project": "shows/clock"})):
        with pytest.raises(ValueError) as stop:
            _direct(tmp_path / "out", name, kind, design)
        assert str(stop.value) == refused
    assert _tree(tmp_path) == before


def test_the_command_line_refuses_what_is_no_file_name(tmp_path, packs, monkeypatch, capsys):
    code, answer = _line(monkeypatch, capsys, tmp_path / "out", "a?b.toe")
    assert code == 1 and answer["status"] == "ERROR" and "'?'" in answer["message"], answer
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("more", [{}, {"async_build": True}], ids=["sync", "async"])
def test_the_tool_refuses_at_once(server, tmp_path, more):
    """A background build is not started for a name that is refused."""
    answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
        "design": EMPTY, "project_name": "shows/clock", "output_dir": str(tmp_path / "out"),
        **more}))[0].text)
    assert answer["status"] == "ERROR" and "output_dir" in answer["message"], answer
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------------------
# An ending in the name
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name, kind, file, component", [
    ("fx.tox", "tox", "fx.tox", "fx"), ("FX.TOX", "tox", "FX.tox", "FX"),
    ("show.toe", "tox", "show.tox", "show"), ("fx.tox", "toe", "fx.toe", "project1"),
    ("show.toe", "toe", "show.toe", "project1"),
    ("fx.tox.tox", "tox", "fx.tox.tox", "fx_tox"),       # once, not again
    ("my show.tox", "tox", "my show.tox", "my_show"),
])
@ROUTES
def test_an_ending_is_taken_off_once_and_said(tmp_path, packs, name, kind, file, component, route):
    answer = _built(tmp_path, name, kind, route=route)
    assert Path(answer["output_file"]).name == file
    assert _names(tmp_path) == sorted([og.RECORD_NAME, file, f"{file}.dir", f"{file}.toc"])
    assert (tmp_path / f"{file}.dir" / f"{component}.n").is_file()
    said = [line for line in answer["adjusted"] if f"'{name}'" in line and "ending" in line]
    assert len(said) == 1 and file in said[0], answer


@pytest.mark.parametrize("output, options, file, said", [
    ("p.toe", (), "p.toe", False), ("p.tox", (), "p.tox", False), ("p", (), "p.toe", False),
    ("fx.tox.tox", (), "fx.tox.tox", False), ("set.v2", (), "set.v2.toe", False),
    ("show.toe", ("--mode", "tox"), "show.tox", True),   # not the file that was asked for
])
def test_the_command_line_takes_the_ending_off_in_the_same_place(
        tmp_path, packs, monkeypatch, capsys, output, options, file, said):
    code, answer = _line(monkeypatch, capsys, tmp_path / "out", output, *options)
    assert code == 0 and Path(answer["output_file"]).name == file, answer
    assert any("ending" in line for line in answer.get("adjusted", [])) is said, answer


# ---------------------------------------------------------------------------
# A component that would be written over the file it loads
# ---------------------------------------------------------------------------
def _loads(ref, **more):
    return {"name": "part", "type": "base", "family": "COMP", "external_tox": ref, **more}


def _names_it(switch, **more):
    """A component that names the file in its parameters, with "Enable External .tox"."""
    return {"name": "part", "type": "base", "family": "COMP",
            "parameters": {"externaltox": "glow.tox", "enableexternaltox": switch}, **more}


ITSELF = {
    "by its name": [_loads("glow.tox")],
    "with a dot in front": [_loads("./glow.tox")],
    "in another letter case": [_loads("Glow.TOX")],
    "by way of a folder": [_loads("parts/../glow.tox")],
    "with backslashes": [_loads(".\\glow.tox")],
    "by its whole path": [_loads("<OUT>/glow.tox")],
    "inside a component": [{"name": "a", "type": "base", "family": "COMP",
                            "operators": [_loads("glow.tox")]}],
    "under the other key": [{"name": "part", "type": "base", "family": "COMP",
                             "externaltox": "glow.tox"}],
    "by the parameter": [_names_it(True)],
    "switched on by a number": [_names_it(1)],
    # read in 2025.33550 (ticket 247): a word TouchDesigner does not know changes no switch
    "left on by a word that is none of its two": [_names_it("no")],
    "switched by an expression": [_names_it({"expr": "me.digits == 1"})],
    "beside one of its name that is switched off": [
        {"name": "a", "type": "base", "family": "COMP", "operators": [_names_it(False)]},
        _names_it(True)],
    "by the field, and left on by such a word": [
        _loads("glow.tox", parameters={"enableexternaltox": "no"})],
    "as it is written": [{"name": "part", "type": "base", "family": "COMP",
                          "parameters": {"externaltox": {"raw": "./glow.tox"}}}],
    "in an Engine COMP": [{"name": "part", "type": "engine", "family": "COMP",
                           "parameters": {"file": "glow.tox"}}],
    "in an Engine COMP, whose file has no switch": [
        {"name": "part", "type": "engine", "family": "COMP",
         "parameters": {"file": "glow.tox", "enableexternaltox": False}}],
}
# The build looks the name of a parameter up in the KB.
WAYS = [pytest.param(how, marks=pytest.mark.requires_kb if '"parameters"' in json.dumps(ops)
                     else ()) for how, ops in ITSELF.items()]


def _in(folder, design):
    return json.loads(json.dumps(design).replace("<OUT>", Path(folder).as_posix()))


@ROUTES
@pytest.mark.parametrize("earlier", ["a person", "the builder"])
@pytest.mark.parametrize("how", WAYS)
def test_a_component_is_not_written_over_the_file_it_loads(tmp_path, packs, how, earlier, route):
    """The new file loaded itself, and the component was gone: without a copy where the
    builder had made it."""
    if earlier == "the builder":
        _built(tmp_path, "glow", "tox", {"operators": [_null("the_component")]})
    else:
        _put(tmp_path, **{"glow.tox": "a person's component"})
    before = _tree(tmp_path)
    answer = _build(tmp_path, "glow", "tox", _in(tmp_path, {"operators": ITSELF[how]}), route)
    assert answer["status"] == "ERROR", answer
    assert "glow.tox" in answer["message"] and "project_name" in answer["message"], answer
    assert "'part'" in answer["message"], answer
    assert _tree(tmp_path) == before


@ROUTES
@pytest.mark.parametrize("name, ref", [
    ("my glow", "my glow.tox"), ("my glow", "parts/../my glow.tox"), ("Gr\u00f6\u00dfe", "Gr\u00f6\u00dfe.tox"),
    ("glow", ".\\glow.tox"), ("my glow", ".\\my glow.tox")],
    ids=["a blank", "a blank and a folder", "letters outside ASCII", "a backslash", "both"])
def test_the_file_is_known_however_its_name_is_written_in_the_built_file(tmp_path, packs, name,
                                                                        ref, route):
    """A blank, a letter outside ASCII and a backslash have a form of their own in a line of a
    .parm file. What the component loads is read from that line."""
    _put(tmp_path, **{f"{name}.tox": "a person's component"})
    before = _tree(tmp_path)
    answer = _build(tmp_path, name, "tox", {"operators": [_loads(ref)]}, route)
    assert answer["status"] == "ERROR" and "'part'" in answer["message"], answer
    assert _tree(tmp_path) == before


HOLDERS = {
    "by itself": lambda part: [part],
    "in a component": lambda part: [{"name": "a", "type": "base", "family": "COMP",
                                     "operators": [part]}],
    "with operators inside": lambda part: [{**part, "operators": [_null("inside")]}],
    "with operators that name it": lambda part: [part, {**_null("inside"), "parent": "part"}],
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("by, holder, off", [
    *[(by, "by itself", off) for by in ("the parameter", "the field")
      for off in (False, 0, 0.0, "off", "0", "false", "", {"raw": "off"}, {"value": False})],
    *[("the parameter", holder, False) for holder in list(HOLDERS)[1:]],
    # with the field, operators inside are refused for a reason of their own
    ("the field", "in a component", False)])
def test_a_component_with_loading_switched_off_loads_nothing(tmp_path, packs, by, holder, off):
    """TouchDesigner takes what is in it from the built file: no reason to refuse the design.
    The file that stood there is kept, like any other. The field ``external_tox`` switches
    loading on only when the design does not say it itself (ticket 267)."""
    _put(tmp_path, **{"glow.tox": "a person's component"})
    part = _names_it(off) if by == "the parameter" else _loads(
        "glow.tox", parameters={"enableexternaltox": off})
    answer = _built(tmp_path, "glow", "tox", {"operators": HOLDERS[holder](part)})
    copy_of = "Backup/glow.before-rebuild-1.tox"
    assert any(copy_of in said for said in answer["warnings"]), answer
    assert (tmp_path / copy_of).read_text(encoding="utf-8") == "a person's component"


@pytest.mark.parametrize("source, refused", [("project", True), ("user", False)])
def test_a_registered_component_can_lie_in_the_project_folder(tmp_path, packs, monkeypatch,
                                                              source, refused):
    """One in the user's own palette folder has the same path in the registry: another file."""
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: {"components": {"glow": {
        "source": source, "tox_path": "glow.tox", "inner_type": "COMP:base"}}})
    _put(tmp_path, **{"glow.tox": "a person's component"})
    before, design = _tree(tmp_path), {"operators": [{"name": "part", "palette": "glow"}]}
    if refused:
        with pytest.raises(ValueError, match="'part' loads 'glow.tox'.*project_name"):
            _direct(tmp_path, "glow", "tox", design)
        assert _tree(tmp_path) == before
    else:
        assert _direct(tmp_path, "glow", "tox", design).name == "glow.tox"


@pytest.mark.requires_kb
@pytest.mark.parametrize("name, kind, ref", [
    ("glow", "toe", "glow.tox"), ("wrapper", "tox", "glow.tox"), ("glow", "tox", "parts/glow.tox"),
    ("glow", "tox", "glow2.tox")])
def test_loading_another_file_is_allowed(tmp_path, packs, name, kind, ref):
    _put(tmp_path, **{ref: "a component"})
    _built(tmp_path, name, kind, {"operators": [_loads(ref)]})
    assert (tmp_path / ref).read_text(encoding="utf-8") == "a component"


# ---------------------------------------------------------------------------
# A folder or a list of a person where the build writes its own
# ---------------------------------------------------------------------------
def _unpacked_by_a_person(folder, name, kind):
    """What TouchDesigner's toeexpand leaves, worked on."""
    _put(folder, **{f"{name}.{kind}.dir/mine.txt": "my notes",
                    f"{name}.{kind}.dir/project1/text1.text": "my text",
                    f"{name}.{kind}.toc": "mine.txt\nproject1/text1.text\n"})


def _kept(folder, answer, name, kind, number=1):
    """The one warning that names the copy of the folder; its files."""
    copy_of = f"Backup/{name}.before-rebuild-{number}.{kind}.dir"
    said = [w for w in answer.get("warnings", []) if copy_of in w]
    assert len(said) == 1 and f"'{name}.{kind}.dir'" in said[0], answer
    held = _tree(Path(folder) / copy_of)
    toc = Path(folder) / f"Backup/{name}.before-rebuild-{number}.{kind}.toc"
    return held, toc.read_text(encoding="utf-8") if toc.is_file() else None


@KINDS
def test_an_unpacked_project_of_a_person_is_kept(tmp_path, packs, kind):
    _unpacked_by_a_person(tmp_path, "clock", kind)
    answer = _built(tmp_path, "clock", kind)
    held, toc = _kept(tmp_path, answer, "clock", kind)
    assert held == {"mine.txt": b"my notes", "project1": None, "project1/text1.text": b"my text"}
    assert toc == "mine.txt\nproject1/text1.text\n", "folder and .toc pack together"
    assert not (_root(tmp_path, "clock", kind) / "mine.txt").exists()
    # The next build finds what this one made: nothing to keep.
    assert not _built(tmp_path, "clock", kind).get("warnings")
    assert len(_names(tmp_path / "Backup")) == 2


@KINDS
@pytest.mark.parametrize("theirs", [True, False], ids=["a person's folder", "the builder's own"])
def test_a_design_that_fails_leaves_every_file_as_it_was(tmp_path, packs, kind, theirs):
    """The folder was emptied first, and the design judged afterwards."""
    if theirs:
        _unpacked_by_a_person(tmp_path, "clock", kind)
    else:
        _built(tmp_path, "clock", kind, {"operators": [_null("a")]})
    before = _tree(tmp_path)
    assert _build(tmp_path, "clock", kind, FAILS)["status"] == "ERROR"
    assert _tree(tmp_path) == before


@KINDS
def test_a_first_build_that_fails_leaves_nothing(tmp_path, packs, kind):
    assert _build(tmp_path, "clock", kind, FAILS)["status"] == "ERROR"
    assert _names(tmp_path) == []


CHANGES = {
    "a file added": lambda d: (d / "mine.txt").write_text("my notes", encoding="utf-8"),
    "a file changed": lambda d: (d / ".build").write_text("mine", encoding="utf-8"),
    "a file taken out": lambda d: (d / ".build").unlink(),
    "its list changed": lambda d: d.with_suffix(".toc").write_text("mine", encoding="utf-8"),
}


@KINDS
@pytest.mark.parametrize("change", list(CHANGES))
def test_the_builders_own_folder_is_kept_when_somebody_worked_in_it(tmp_path, packs, kind, change):
    _built(tmp_path, "clock", kind)
    CHANGES[change](_root(tmp_path, "clock", kind))
    changed = _tree(_root(tmp_path, "clock", kind))
    held, _toc = _kept(tmp_path, _built(tmp_path, "clock", kind), "clock", kind)
    assert held == changed


@KINDS
@pytest.mark.parametrize("by_itself", ["a file the system leaves", "an empty folder", "no folder"])
def test_nothing_is_kept_where_there_is_nothing_of_a_person(tmp_path, packs, kind, by_itself):
    _built(tmp_path, "clock", kind)
    root = _root(tmp_path, "clock", kind)
    if by_itself == "a file the system leaves":         # Finder and Explorer, by looking at it
        for name in (".DS_Store", "Thumbs.db", "desktop.ini"):
            (root / name).write_bytes(b"x")
    else:
        wf.clear(root, "clock")
        if by_itself == "an empty folder":
            root.mkdir()
    assert not _built(tmp_path, "clock", kind).get("warnings")
    assert not (tmp_path / "Backup").exists()


@KINDS
def test_a_folder_of_an_older_version_is_kept_once(tmp_path, packs, kind):
    """Its record does not say that the folder is the builder's."""
    _built(tmp_path, "clock", kind, {"operators": [_null("a")]})
    record = tmp_path / og.RECORD_NAME
    data = json.loads(record.read_text(encoding="utf-8"))
    record.write_text(json.dumps({"version": 1, "builds": {f"clock.{kind}": {
        f"clock.{kind}": data["builds"][f"clock.{kind}"][f"clock.{kind}"]}}, "links": {}}),
        encoding="utf-8")
    _kept(tmp_path, _built(tmp_path, "clock", kind), "clock", kind)
    assert not _built(tmp_path, "clock", kind).get("warnings")


@KINDS
def test_a_project_that_was_not_packed_is_known_too(tmp_path, packs, kind):
    """Without TouchDesigner the unpacked project is all a build leaves."""
    pack, packs.collapse = packs.collapse, lambda toc: (1, "")
    assert _build(tmp_path, "clock", kind)["status"] == "ERROR"
    assert (_root(tmp_path, "clock", kind) / ".build").is_file()
    packs.collapse = pack
    assert not _built(tmp_path, "clock", kind, {"operators": [_null("a")]}).get("warnings")
    assert not (tmp_path / "Backup").exists()


@KINDS
@ROUTES
@pytest.mark.parametrize("how", ["it fails", "it makes half a file"])
def test_a_build_that_is_not_packed_still_says_what_it_kept(tmp_path, packs, kind, route, how):
    _unpacked_by_a_person(tmp_path, "clock", kind)
    packs.collapse = (lambda toc: (1, "")) if how == "it fails" else (
        lambda toc: stand_in_tools.collapse(toc, keep=0))
    answer = _build(tmp_path, "clock", kind, route=route)
    assert answer["status"] == "ERROR"
    _kept(tmp_path, answer, "clock", kind)


@KINDS
def test_the_copies_of_one_project_never_share_a_number(tmp_path, packs, kind):
    """To pack a kept folder writes the file of its name beside it."""
    _unpacked_by_a_person(tmp_path, "clock", kind)
    _put(tmp_path, **{f"clock.{kind}": "saved in TouchDesigner"})
    _built(tmp_path, "clock", kind)
    copies = _names(tmp_path / "Backup")
    assert len(copies) == 3
    numbers = {re.match(r"clock\.before-rebuild-(\d+)\.", n).group(1): [] for n in copies}
    for n in copies:
        numbers[re.match(r"clock\.before-rebuild-(\d+)\.", n).group(1)].append(n)
    assert sorted(map(len, numbers.values())) == [1, 2]


@KINDS
def test_a_copy_never_takes_the_place_of_an_older_one(tmp_path, packs, kind):
    """`Clock` and `clock` are one file on Windows, their copies too."""
    older = tmp_path / "Backup" / f"Clock.before-rebuild-1.{kind}"
    _put(tmp_path, **{f"Backup/{older.name}": "an older copy",
                      f"clock.{kind}": "saved in TouchDesigner"})
    _built(tmp_path, "clock", kind)
    assert older.read_text(encoding="utf-8") == "an older copy"
    assert sorted(_names(older.parent)) == [older.name, f"clock.before-rebuild-2.{kind}"]


@WINDOWS
@KINDS
def test_a_folder_that_cannot_be_moved_stops_the_build(tmp_path, packs, monkeypatch, clock, kind):
    clock(wf)
    _unpacked_by_a_person(tmp_path, "clock", kind)
    _put(tmp_path, **{f"clock.{kind}": "a person's"})
    before = _tree(tmp_path)
    with open(_root(tmp_path, "clock", kind) / "mine.txt", "rb"):
        answer = _build(tmp_path, "clock", kind)
    assert answer["status"] == "ERROR" and f"'clock.{kind}.dir'" in answer["message"], answer
    assert "Backup" in answer["message"] and "output_dir" in answer["message"], answer
    assert _tree(tmp_path) == before


@WINDOWS
@KINDS
def test_what_a_stopped_removal_leaves_is_kept(tmp_path, packs, clock, kind):
    """A sync tool held a file of the builder's own folder for too long (ticket 71), and the
    others are gone: the next build works, and cannot know whose the rest is."""
    clock(wf)
    _built(tmp_path, "clock", kind, {"operators": [_null("a")]})
    with open(sorted(_root(tmp_path, "clock", kind).rglob("*.n"))[-1], "rb"):
        assert _build(tmp_path, "clock", kind)["status"] == "ERROR"
    left = _tree(_root(tmp_path, "clock", kind))
    answer = _built(tmp_path, "clock", kind)
    assert _kept(tmp_path, answer, "clock", kind)[0] == left
    assert "stopped" in " ".join(answer["warnings"]), answer


@KINDS
def test_a_pair_is_kept_whole_or_not_at_all(tmp_path, packs, monkeypatch, clock, kind):
    clock(wf)
    _unpacked_by_a_person(tmp_path, "clock", kind)
    before = _tree(tmp_path)
    for name in ("rename", "replace"):
        def refuse(source, target, *more, _real=getattr(os, name)):
            if str(source).endswith(".toc"):
                raise PermissionError(13, "Permission denied", str(source))
            return _real(source, target, *more)
        monkeypatch.setattr(os, name, refuse)
    assert _build(tmp_path, "clock", kind)["status"] == "ERROR"
    assert _tree(tmp_path) == before


@KINDS
def test_the_unfinished_folder_of_another_program_is_left_alone(tmp_path, packs, kind):
    """Another server at work on the same name, or one that was stopped from outside."""
    _put(tmp_path, **{f"clock.{kind}.new/.build": "not finished"})
    assert not _built(tmp_path, "clock", kind).get("warnings")
    assert _tree(tmp_path / f"clock.{kind}.new") == {".build": b"not finished"}
    assert not (tmp_path / f"clock.{kind}.new2").exists() and not (tmp_path / "Backup").exists()


@KINDS
def test_the_folder_another_program_puts_there_meanwhile_is_left_alone(
        tmp_path, packs, monkeypatch, clock, kind):
    """Two servers, one name, one moment: never a mixture of two designs in one folder."""
    clock(wf)
    _unpacked_by_a_person(tmp_path, "clock", kind)
    theirs, move = {".build": b"another build's"}, wf.move

    def meanwhile(source, target):
        if target == _root(tmp_path, "clock", kind):
            _put(tmp_path, **{f"clock.{kind}.dir/.build": "another build's"})
        move(source, target)
    monkeypatch.setattr(wf, "move", meanwhile)
    answer = _build(tmp_path, "clock", kind)
    assert answer["status"] == "ERROR" and f"'clock.{kind}.dir'" in answer["message"], answer
    assert "project_name" in answer["message"] and "[WinError" not in answer["message"], answer
    assert _tree(_root(tmp_path, "clock", kind)) == theirs
    # What had been moved out of the way stays where the answer says it is, both parts.
    for copy_of in (f"Backup/clock.before-rebuild-1.{kind}.{part}" for part in ("dir", "toc")):
        assert copy_of in answer["message"] and (tmp_path / copy_of).exists(), answer
    assert not (tmp_path / f"clock.{kind}.toc").exists()
    assert not (tmp_path / f"clock.{kind}.new").exists()


@pytest.mark.requires_kb
@KINDS
def test_notes_in_the_list_of_components_are_kept(tmp_path, packs, kind):
    design = {"operators": [_loads("two.tox")]}
    listed = tmp_path / "clock.components.md"
    first = _built(tmp_path, "clock", kind, design)
    own = listed.read_text(encoding="utf-8")
    listed.write_text(own + "\nmy notes\n", encoding="utf-8")
    answer = _built(tmp_path, "clock", kind, design)
    copy_of = "Backup/clock.components.before-rebuild-1.md"
    assert len([w for w in answer["warnings"] if copy_of in w]) == 1, answer
    assert (tmp_path / copy_of).read_text(encoding="utf-8").endswith("\nmy notes\n")
    assert listed.read_text(encoding="utf-8") == own
    # what the builder wrote is replaced quietly, also when another component is loaded (that
    # the component's file is not there is said of each) ...
    other = _built(tmp_path, "clock", kind, {"operators": [_loads("three.tox")]})
    assert [w.replace("three.tox", "two.tox") for w in other.get("warnings", [])] \
        == first.get("warnings", [])
    # ... and is no file "left by an earlier linked build"
    assert not _built(tmp_path, "clock", kind).get("warnings")
    assert _names(tmp_path / "Backup") == ["clock.components.before-rebuild-1.md"]


@pytest.mark.requires_kb
@KINDS
def test_a_refused_build_leaves_the_list_of_components(tmp_path, packs, kind):
    """A build that loads no component removes the list an earlier one left (ticket 269), and
    like every change of the folder it waits till the design has passed every check."""
    _built(tmp_path, "clock", kind, {"operators": [_loads("two.tox")]})
    listed = tmp_path / "clock.components.md"
    was = listed.read_text(encoding="utf-8")
    part = {"name": "part", "type": "base", "family": "COMP",
            "parameters": {"externaltox": f"clock.{kind}", "enableexternaltox": True}}
    answer = _build(tmp_path, "clock", kind, {"operators": [part]}, "network_design")
    assert answer["status"] == "ERROR" and "would load itself" in answer["message"], answer
    assert listed.exists() and listed.read_text(encoding="utf-8") == was
    _built(tmp_path, "clock", kind)
    assert not listed.exists()


# ---------------------------------------------------------------------------
# No name in the call
# ---------------------------------------------------------------------------
@pytest.fixture
def one_second(monkeypatch):
    """Every build of the test falls into the same second."""
    monkeypatch.setattr(design_build, "time", types.SimpleNamespace(time=lambda: 1734906438.5))


@KINDS
@ROUTES
@pytest.mark.parametrize("nothing", [None, "", "  "])
def test_builds_of_one_second_get_a_name_each(tmp_path, packs, one_second, kind, route, nothing):
    files = [Path(_built(tmp_path, nothing, kind, {"operators": [_null(n)]}, route)["output_file"])
             for n in ("a", "b", "c")]
    assert len(set(files)) == 3 and all(f.is_file() for f in files), files
    assert not (tmp_path / "Backup").exists()


@KINDS
def test_a_made_up_name_is_one_no_file_has(tmp_path, packs, one_second, kind):
    _put(tmp_path, **{"td_project_6438.toe": "a person's", "TD_Project_6439.tox": "a person's",
                      "td_project_6440.tox.dir/mine.txt": "a person's",
                      "td_project_6441.components.md": "a person's", "td_project_64422.toe": "x"})
    before = _tree(tmp_path)
    answer = _built(tmp_path, None, kind)
    assert Path(answer["output_file"]).name == f"td_project_6442.{kind}"
    after = _tree(tmp_path)
    assert {rel: after.get(rel) for rel in before} == before
    assert _names(tmp_path) == sorted(
        {rel.split("/")[0] for rel in before} | {og.RECORD_NAME} | {
            f"td_project_6442.{kind}{end}" for end in ("", ".dir", ".toc")})


def test_builds_of_one_moment_get_a_name_each(tmp_path, packs, one_second):
    answers, start = [], threading.Barrier(4)

    def build(n):
        start.wait(20)
        answers.append(_build(tmp_path, None, ("toe", "tox")[n % 2],
                              {"operators": [_null(f"n{n}")]}))
    threads = [threading.Thread(target=build, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert [a["status"] for a in answers] == ["SUCCESS"] * 4, answers
    assert len({Path(a["output_file"]).stem for a in answers}) == 4, answers


@KINDS
def test_no_claim_to_a_name_is_left_by_a_refused_design(tmp_path, packs, kind):
    assert _build(tmp_path, None, kind, FAILS)["status"] == "ERROR"
    assert _names(tmp_path) == []


@KINDS
@ROUTES
@pytest.mark.parametrize("held, key", [
    ({"name": "simple_noise"}, '"name"'), ({"project": "simple_noise"}, '"project"'),
    ({"project_name": "simple_noise"}, '"project_name"'),
    ({"meta": {"project_name": "simple_noise"}}, '"meta"')])
def test_a_name_in_the_design_that_is_not_used_is_said(tmp_path, packs, kind, route, held, key):
    design = {"operators": [_null("a")], **held}
    answer = _built(tmp_path, None, kind, design, route)
    file = Path(answer["output_file"]).name
    said = [w for w in answer["warnings"] if file in w]
    assert len(said) == 1, answer
    assert key in said[0] and "'simple_noise'" in said[0] and "project_name" in said[0], said
    # With a name in the call there is nothing to say of it.
    named = _built(tmp_path, "clock", kind, design, route)
    assert not any("simple_noise" in w for w in named.get("warnings", [])), named


@KINDS
@pytest.mark.parametrize("held", [{}, {"meta": {"project_name": "untitled"}}, {"project": None},
                                  {"meta": {}}, {"meta": None}])
def test_a_design_without_a_name_is_built_without_a_word(tmp_path, packs, kind, held):
    """td_convert writes "untitled" for every design that has no name."""
    design = {"operators": [_null("a")], **held}
    assert not _built(tmp_path, None, kind, design).get("warnings")


def test_a_project_name_in_the_design_is_not_sent_to_another_key(tmp_path, packs):
    """`"project_name" (did you mean "project"?)`: the tool does not read that one either."""
    design = {"operators": [_null("a")], "project_name": "clock"}
    note, = _built(tmp_path, "clock", "toe", design)["warnings"]
    assert '"project_name"' in note and '"project"?' not in note, note
    assert "td_build_project" in note, note


# ---------------------------------------------------------------------------
# Two builds under one name at the same moment
# ---------------------------------------------------------------------------
@KINDS
def test_two_builds_under_one_name_follow_each_other(tmp_path, packs, monkeypatch, kind):
    """One of the two ended with "N part(s) of the design are not in what was written", or
    both said SUCCESS and only the second design was there, without a word."""
    first_packs, second_is_there, second_packs = (threading.Event() for _ in range(3))
    answers, fresh = {}, bridge.ToeBuilderBridge._fresh_working_folder

    def at_its_folder(self, artifact):
        if first_packs.is_set():
            second_is_there.set()
        return fresh(self, artifact)
    monkeypatch.setattr(bridge.ToeBuilderBridge, "_fresh_working_folder", at_its_folder)

    def pack(toc):
        if not first_packs.is_set():
            first_packs.set()
            assert second_is_there.wait(60)
            second_packs.wait(1)            # it has emptied and filled the folder by now
        else:
            second_packs.set()
        return stand_in_tools.collapse(toc)
    packs.collapse = pack

    def build(which, operators):
        answers[which] = _build(tmp_path, "p", kind, {"operators": operators})
    first = threading.Thread(target=build, args=("first", [_null("a"), _null("b")]))
    second = threading.Thread(target=build, args=("second", [_null("c")]))
    first.start()
    assert first_packs.wait(60)
    second.start()
    first.join(60)
    second.join(60)
    assert [answers[n]["status"] for n in ("first", "second")] == ["SUCCESS"] * 2, answers
    assert not answers["first"].get("warnings"), answers
    said, = answers["second"]["warnings"]
    assert f"'p.{kind}'" in said and "at the same time" in said and "project_name" in said, said
    root = "p" if kind == "tox" else "project1"
    inside = {p.name for p in (_root(tmp_path, "p", kind) / root).glob("*.n")}
    assert "c.n" in inside and not {"a.n", "b.n"} & inside
    assert _names(tmp_path) == sorted([og.RECORD_NAME, f"p.{kind}", f"p.{kind}.dir",
                                       f"p.{kind}.toc"])


# ---------------------------------------------------------------------------
# "standalone"
# ---------------------------------------------------------------------------
YES = [True, 1, "true", "Yes", " ON ", "1"]
NO = [None, False, 0, "false", "No", "OFF", "0"]
NEITHER = ["", "embed", "t", 2, -1, 0.5, [], {}, ["yes"]]


@KINDS
@pytest.mark.parametrize("given, embeds", [(v, True) for v in YES] + [(v, False) for v in NO])
def test_a_yes_and_a_no(tmp_path, packs, kind, given, embeds):
    """``null`` is not given, so the text is linked as well, as when the key is left out."""
    script = {"name": "t1", "type": "text", "family": "DAT", "text": "x", "file": "t1.py"}
    answer = _built(tmp_path, "p", kind, {"standalone": given, "operators": [script]})
    assert ("self-contained" in answer["files_needed"]) is embeds, answer
    assert (tmp_path / "t1.py").exists() is not embeds


@KINDS
@pytest.mark.parametrize("given, embeds", [(None, False), ("yes", True), (False, False), ("no", False)])
def test_one_file_named_twice_stops_only_a_build_that_writes_it(server, tmp_path, packs, kind, given, embeds):
    """Embedded, each of two DATs has its own text; linked, one file cannot hold both."""
    design = {"standalone": given, "operators": [
        {"name": name, "type": "text", "family": "DAT", "text": text, "file": "t.py"}
        for name, text in (("t1", "x = 1"), ("t2", "x = 2"))]}
    answer = _build(tmp_path, "p", kind, design)
    assert (answer["status"] == "SUCCESS") is embeds, answer
    verdict = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert verdict["valid"] is embeds, verdict


@pytest.mark.parametrize("given, embeds", [(None, False), ("yes", True), (False, False), ("no", False)])
def test_what_is_said_of_a_dats_file_fits_the_build(server, given, embeds):
    """Embedded, a table does not come out of its .dat, and no DAT writes the file of another."""
    def said(*operators):
        verdict = json.loads(asyncio.run(server.call_tool("td_validate", {
            "network": {"standalone": given, "operators": list(operators)}}))[0].text)
        assert verdict["valid"] is True, verdict
        return json.dumps(verdict["warnings"])

    table = {"name": "t1", "type": "table", "family": "DAT", "text": "a\tb", "file": "t1.dat"}
    assert ("only in the form it writes itself" in said(table)) is not embeds
    first = {"name": "t1", "type": "text", "family": "DAT", "text": "x = 1", "file": "t.py"}
    second = {"name": "t2", "type": "text", "family": "DAT", "file": "t.py"}
    assert ("'t2': the design gives it no text" in said(first, second)) is embeds


@KINDS
@ROUTES
@pytest.mark.parametrize("given", NEITHER, ids=repr)
def test_what_is_neither_is_refused(tmp_path, packs, kind, route, given):
    answer = _build(tmp_path / "out", "p", kind, {"standalone": given, "operators": []}, route)
    assert answer["status"] == "ERROR", answer
    assert '"standalone"' in answer["message"] and "true or false" in answer["message"], answer
    assert _tree(tmp_path / "out") == {}


@pytest.mark.parametrize("given", NEITHER, ids=repr)
def test_td_validate_refuses_it_in_the_same_words(server, tmp_path, packs, given):
    design = {"standalone": given, "operators": []}
    verdict = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
    assert verdict["valid"] is False
    assert [e["message"] for e in verdict["errors"]] == [_build(tmp_path, "p", "toe", design)["message"]]


def test_td_validate_takes_every_yes_and_no(server):
    for given in YES + NO:
        verdict = json.loads(asyncio.run(server.call_tool(
            "td_validate", {"network": {"standalone": given, "operators": []}}))[0].text)
        assert verdict["valid"] is True and verdict["warnings"] == [], (given, verdict)


# ---------------------------------------------------------------------------
# The pages and the tool's own text
# ---------------------------------------------------------------------------
EXPERTS = _REPO_ROOT / "Agents" / "experts"


@pytest.mark.parametrize("page", ["td_designer", "network_builder", "ui_expert"])
def test_the_pages_put_the_name_into_the_call(page):
    """They printed it as a key of the design, where nothing reads it, and promised the file:
    "This produces: /output/simple_noise.tox"."""
    yaml = pytest.importorskip("yaml", reason="pyyaml is in requirements-light")
    text = (EXPERTS / page / "build.md").read_text(encoding="utf-8")
    named, seen = [], 0
    for block in re.findall(r"^```(?:yaml|json)\n(.*?)^```", text, re.M | re.S):
        try:
            data = yaml.safe_load(block)
        except yaml.YAMLError:
            continue
        design = data.get("design", data) if isinstance(data, dict) else None
        # A block with a type is a component with its operators, not a design.
        if isinstance(design, dict) and isinstance(design.get("operators"), list) \
                and "type" not in design:
            seen += 1
            if "name" in design:
                named.append(design["name"])
    assert seen and named == [], (page, named)
    assert re.search(r"project_name\b", text), page


def test_the_tool_says_where_a_folder_and_the_files_go(server):
    tools = {t.name: t for t in asyncio.run(server.list_tools())}
    says = {k: v["description"] for k, v in
            tools["td_build_project"].inputSchema["properties"].items() if "description" in v}
    assert "output_dir" in says["project_name"], says["project_name"]
    assert "MCP/server_core/output" in says["output_dir"], says["output_dir"]
    assert (Path(design_build.__file__).parent / "output").as_posix().endswith(
        "MCP/server_core/output")
