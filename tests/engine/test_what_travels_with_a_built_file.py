"""Ticket 269: the build answer names everything that has to travel with a built file.

``files_needed`` said "none: ... self-contained" while the file loads a component of the
user's own from their disk, or reads its media through an expression. A component file was
named without its place, ``output_file`` could be a relative path below a folder nobody
names, and the list of components stayed when the components had gone.

The rule for a file a parameter names is ``core/file_parameters.py``'s (ticket 128,
``test_files_named_by_parameters.py``); what is new there is an address without a scheme.
"""
import asyncio
import copy
import json
import os
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import design_build  # noqa: E402
from core import file_parameters as fp  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402

BOTH = pytest.mark.parametrize("tox", [True, False], ids=["tox", "toe"])
NOT_RELATIVE = ("by a path that is not relative, which a copy of the project on another "
                "machine does not find (copy them into the project folder and name them by "
                "relative path)")


def _none(tox):
    return (f"none: p.{'tox' if tox else 'toe'} is self-contained as far as its plain values "
            f"say (shader, script and table text embedded, no file linked)")


def _where(tox):
    return "beside the .toe that loads p.tox" if tox else "beside p.toe"


def _build(folder, operators, tox, name="p", **extra):
    design = {"operators": copy.deepcopy(operators), **copy.deepcopy(extra)}
    if tox:
        b = ToxBuilder(str(folder), verbose=False)
        b.build_tox(design, name)
    else:
        b = ToeBuilderBridge(str(folder), verbose=False)
        b.build_from_design(design, name)
    return b


@pytest.fixture
def register(tmp_path, monkeypatch):
    """register(name, source, tox_path): a component of the user's own in a registry of
    this test's (what ``register_component`` writes)."""
    folder = tmp_path / "registry"
    folder.mkdir()
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(folder))
    monkeypatch.setattr(bridge, "_PALETTE_COMPONENTS_CACHE", None)
    monkeypatch.setattr(bridge, "_PALETTE_COMPONENTS_CACHE_KEY", None)
    entries = {}

    def put(name, source, tox_path):
        entries[name] = {"source": source, "tox_path": tox_path, "wrapper": False,
                         "inner_type": "COMP:base",
                         "inputs": [{"index": 0, "in_op": "in1", "family": "TOP"}],
                         "outputs": [{"index": 0, "out_op": "out1", "family": "TOP"}],
                         "harvest": {"method": "offline_manifest"}}
        (folder / "user_components.json").write_text(json.dumps({"components": entries}),
                                                     encoding="utf-8")
    return put


# --------------------------------------------------------------------------------------
# Components
# --------------------------------------------------------------------------------------

@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
@pytest.mark.parametrize("nested", [False, True], ids=["top", "one level down"])
@pytest.mark.parametrize("source, path, said", [
    ("project", "D:/work/comps/myfx.tox",
     "the component file(s) it loads " + NOT_RELATIVE + ": D:/work/comps/myfx.tox"),
    ("project", "assets/myfx.tox",
     "the component file(s) it loads by relative path, {where}: assets/myfx.tox"),
    ("user", "TD_Builder/myfx.tox",
     "the component file(s) it loads from the user's palette folder, where another machine "
     "needs them as well: TD_Builder/myfx.tox"),
], ids=["absolute", "relative", "in the user's palette"])
def test_a_registered_component_is_named(tmp_path, register, tox, nested, source, path, said):
    register("myfx", source, path)
    ops = [{"name": "fx", "palette": "myfx"}]
    if nested:
        ops = [{"name": "box", "type": "base", "family": "COMP", "operators": ops}]
    assert _build(tmp_path, ops, tox).files_needed() == said.format(where=_where(tox))


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_touchdesigners_own_component_needs_no_file(tmp_path, register, tox):
    register("myfx", "project", "assets/myfx.tox")
    b = _build(tmp_path / "own", [{"name": "glow", "palette": "bloom"}], tox)
    assert b.files_needed() == _none(tox)
    b = _build(tmp_path / "both", [{"name": "glow", "palette": "bloom"},
                                   {"name": "fx", "palette": "myfx"}], tox)
    assert b.files_needed() == (
        f"the component file(s) it loads by relative path, {_where(tox)}: assets/myfx.tox")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_a_component_file_is_named_with_its_place(tmp_path, tox):
    """Beside the ``.toe``, also for a ``.tox``: a movie of the same design got that
    sentence, a component did not. A path that is not relative gets the movie's too."""
    ops = [{"name": "a", "external_tox": "comps\\a.tox"},
           {"name": "b", "external_tox": "comps/b.tox"},
           {"name": "c", "external_tox": "C:/shared/c.tox"},
           {"name": "movie1", "type": "moviefilein", "family": "TOP",
            "parameters": {"file": "media/clip.mov"}}]
    assert _build(tmp_path, ops, tox).files_needed() == (
        f"the component file(s) it loads by relative path, {_where(tox)}: comps/a.tox, "
        f"comps/b.tox; the component file(s) it loads {NOT_RELATIVE}: C:/shared/c.tox; "
        f"the 1 file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"'media/clip.mov' (movie1 file)")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_a_component_out_of_touchdesigners_own_folder_needs_no_file(tmp_path, tox):
    """The rule of a movie (ticket 128): ``$TFS/...`` comes with TouchDesigner."""
    ops = [{"name": "a", "external_tox": "$TFS/Palette/ImageFilters/bloom.tox"}]
    assert _build(tmp_path, ops, tox).files_needed() == _none(tox)


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_a_component_at_a_web_address_is_named_without_a_place(tmp_path, tox):
    """Nothing is carried, and still the built file is not complete without it: it is
    named, and no folder is claimed for it."""
    ops = [{"name": "a", "external_tox": "https://example.com/a.tox"},
           {"name": "b", "external_tox": "comps/b.tox"}]
    web = ("the component file(s) it loads from a web address, which the machine that opens "
           "it must reach: https://example.com/a.tox")
    assert _build(tmp_path, ops[:1], tox).files_needed() == web
    assert _build(tmp_path, ops, tox).files_needed() == (
        f"the component file(s) it loads by relative path, {_where(tox)}: comps/b.tox; {web}")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("can_pack")
def test_a_linked_build_names_its_registered_component_too(tmp_path, register):
    register("myfx", "project", "assets/myfx.tox")
    b = _build(tmp_path, [{"name": "g", "type": "glsl", "family": "TOP", "shader": "// x\n"},
                          {"name": "fx", "palette": "myfx"}], False, standalone=False)
    assert b.files_needed() == (
        "'shaders/' beside p.toe, holding the 1 file(s) it links by relative path: "
        "shaders/g_pixel.glsl; p.toe opens without them too, on the "
        "text inside it, and such a DAT then shows the warning \"File not found for sync\"; a "
        "file that is there before it is opened or loaded is followed, and wins over the text "
        "inside, also when it is older or empty; one that comes later is followed for certain only "
        "after the project is saved and opened again; the component file(s) it loads by relative path, beside p.toe: "
        "assets/myfx.tox")


# --------------------------------------------------------------------------------------
# A parameter that runs on an expression
# --------------------------------------------------------------------------------------

PLAYLIST = {"name": "playlist", "type": "table", "family": "DAT",
            "rows": [["file"], ["media/a.mov"], ["media/b.mov"]]}
FROM_THE_TABLE = "op('playlist')[1, 'file']"


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
@pytest.mark.parametrize("op, owner", [
    ({"name": "player", "type": "moviefilein", "family": "TOP",
      "parameters": {"file": {"expr": FROM_THE_TABLE}}}, "player file"),
    ({"name": "player", "type": "moviefilein", "family": "TOP",
      "expressions": {"file": "project.folder + '/media/a.mov'"}}, "player file"),
    ({"name": "list1", "type": "folder", "family": "DAT",
      "parameters": {"rootfolder": {"expr": "project.folder + '/media'"}}},
     "list1 rootfolder"),
    ({"name": "in1", "type": "filein", "family": "DAT",
      "parameters": {"file": {"expr": FROM_THE_TABLE}}}, "in1 file"),
    ({"name": "deck", "type": "base", "family": "COMP",
      "customPars": [{"name": "Movie", "type": "file", "page": "Deck"}],
      "parameters": {"Movie": {"expr": FROM_THE_TABLE}}}, "deck Movie"),
    ({"name": "fx", "type": "base", "family": "COMP",
      "parameters": {"externaltox": {"expr": "project.folder + '/fx.tox'"}}},
     "fx externaltox"),
], ids=["a table's cell", "apart", "a folder", "File In DAT",
        "a custom parameter", "externaltox"])
def test_a_file_parameter_on_an_expression_is_named(tmp_path, tox, op, owner):
    """What it names is known when it runs, so it is not listed as a file (ticket 128).
    That nobody looked is said now, and only "may": it can read a parameter whose file is
    listed already, or TouchDesigner's own samples."""
    b = _build(tmp_path, [PLAYLIST, op], tox, standalone=True)
    assert b.files_needed() == (
        f"no file named by a plain value; {owner} runs on an expression and was not looked at, "
        f"so it may need a file {_where(tox)}")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_only_a_file_that_needs_nothing_gets_none(tmp_path, tox):
    """The builder expert's page leaves the line out by the word the sentence begins with.
    The word is read off the page, so the two cannot part."""
    page = (Path(__file__).resolve().parents[2] / "Agents" / "experts" / "network_builder"
            / "build.md").read_text(encoding="utf-8")
    word = re.search(r'\{files_needed, unless it begins with "([^"]+)"\}', page).group(1)

    def answer(value):
        return _build(tmp_path, [PLAYLIST, {
            "name": "player", "type": "moviefilein", "family": "TOP",
            "parameters": {"file": value}}], tox).files_needed()
    assert answer("$TT/Map/Banana.tif").startswith(word)
    for value in ({"expr": FROM_THE_TABLE}, "media/a.mov"):
        assert not answer(value).startswith(word), answer(value)


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_operators_of_one_name_in_two_components_stay_two(tmp_path, tox):
    """Each is named with its path in the design: an operator's own parameter, a custom one,
    and the owners of a file that is named."""
    def deck(name, value):
        return {"name": name, "type": "base", "family": "COMP", "operators": [
            {"name": "m", "type": "moviefilein", "family": "TOP",
             "parameters": {"file": value}},
            {"name": "c", "type": "base", "family": "COMP",
             "customPars": [{"name": "Clip", "type": "file", "page": "Deck"}],
             "parameters": {"Clip": value}}]}
    runs = {"expr": "project.folder + '/media/a.mov'"}
    assert _build(tmp_path, [deck("a", runs), deck("b", runs)], tox).files_needed() == (
        f"no file named by a plain value; a/m file, a/c Clip, b/m file, b/c Clip run on an "
        f"expression and were not looked at, so they may need files {_where(tox)}")
    assert _build(tmp_path, [deck("a", "x.mov"), deck("b", "x.mov")], tox).files_needed() == (
        f"the 1 file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"'x.mov' (a/m file, a/c Clip, b/m file, b/c Clip)")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_expressions_beside_a_file_that_is_named(tmp_path, tox):
    def movie(name, value):
        return {"name": name, "type": "moviefilein", "family": "TOP",
                "parameters": {"file": value}}
    ops = [PLAYLIST, movie("m1", "media/clip.mov"), movie("m2", {"expr": FROM_THE_TABLE}),
           movie("m3", {"expr": FROM_THE_TABLE})]
    assert _build(tmp_path, ops, tox).files_needed() == (
        f"the 1 file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"'media/clip.mov' (m1 file); m2 file, m3 file run on an expression and were not "
        f"looked at, so they may need files {_where(tox)}")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_an_expression_that_can_name_no_file_is_not_named(tmp_path, tox):
    """Another parameter of the operator, a file it writes, a palette component's value
    (which the build leaves out and says so)."""
    ops = [{"name": "player", "type": "moviefilein", "family": "TOP",
            "parameters": {"speed": {"expr": "me.time.frame"}}},
           {"name": "out1", "type": "moviefileout", "family": "TOP",
            "parameters": {"file": {"expr": "project.folder + '/take.mov'"}}},
           {"name": "glow", "palette": "bloom",
            "parameters": {"externaltox": {"expr": "project.folder + '/x.tox'"}}}]
    assert _build(tmp_path, ops, tox).files_needed() == _none(tox)


# --------------------------------------------------------------------------------------
# An address
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("address", [
    "www.example.com", "localhost:3000", "about:blank", "data:text/html,<b>hi</b>",
    "example.com/page/index.html", "page/index.html", "//example.com/x",
    "https://example.com/"])
def test_an_address_without_a_scheme_is_no_file(address):
    assert fp.named("File", address, address=True) is None


@pytest.mark.parametrize("path", [
    "file:///C:/pages/index.html", "FILE:///C:/pages/index.html", "file:page.html",
    "file://server/share/index.html", "C:/pages/index.html", "C:\\pages\\index.html",
    "\\\\server\\share\\index.html", "$MEDIA/index.html"])
def test_a_file_address_and_a_path_of_this_machine_are_files(path):
    assert fp.named("File", path, address=True) == (path, True)


def test_only_the_url_of_an_operator_is_an_address():
    assert [(token, code) for token, codes in fp.table().items() for code in codes
            if fp.is_address(code)] == [("TOP:webrender", "url")]
    assert fp.named("File", "www.example.com") == ("www.example.com", False)


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_a_web_page_is_not_called_a_file(tmp_path, tox):
    def page(name, url):
        return {"name": name, "type": "webrender", "family": "TOP", "parameters": {"url": url}}
    ops = [page("w1", "www.example.com"), page("w2", "about:blank")]
    assert _build(tmp_path / "a", ops, tox).files_needed() == _none(tox)
    ops.append(page("w3", "file:///C:/pages/a.html"))
    assert _build(tmp_path / "b", ops, tox).files_needed() == (
        f"the 1 file(s) and folder(s) its parameters name {NOT_RELATIVE}: "
        f"'file:///C:/pages/a.html' (w3 url)")


# --------------------------------------------------------------------------------------
# Where the file lies
# --------------------------------------------------------------------------------------

def test_the_output_folder_is_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = design_build.output_folder
    assert folder("out/here") == str(tmp_path / "out" / "here")
    assert folder("../beside") == str(tmp_path.parent / "beside")
    assert folder(Path("out")) == str(tmp_path / "out")
    # An absolute one stays as it was given, a default one is the server's own.
    assert Path(folder(str(tmp_path / "x"))) == tmp_path / "x"
    for none in (None, ""):
        assert Path(folder(none)) == Path(design_build.__file__).absolute().parent / "output"


def test_a_tilde_is_the_users_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    for name in ("USERPROFILE", "HOME"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("USERNAME", home.name)       # what Windows asks to find `~name`
    folder = design_build.output_folder
    assert Path(folder("~")) == home
    assert Path(folder("~/td/out")) == home / "td" / "out"
    if os.sep == "\\":
        assert Path(folder("~\\td")) == home / "td"
    # Only in front, and only alone: a folder may be called so, also as a user is (`~root`).
    assert Path(folder("a/~/b")) == tmp_path / "a" / "~" / "b"
    for name in ("~backup", "~root"):
        assert Path(folder(name)) == tmp_path / name


@pytest.mark.requires_kb
@pytest.mark.usefixtures("can_pack")
@pytest.mark.parametrize("route", ["network_design toe", "network_design tox", "design tox"])
def test_the_answer_names_the_file_by_its_whole_path(server, tmp_path, monkeypatch, route):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    monkeypatch.chdir(tmp_path)
    key, mode = route.split()
    design = {"operators": [{"name": "noise1", "type": "noise", "family": "TOP"}]}
    args = (design, None) if key == "network_design" else (None, design)
    r = asyncio.run(server._run_build(*args, {}, "clock", "built/td", mode))
    assert r.get("status") == "SUCCESS", r
    assert r["output_file"] == str(tmp_path / "built" / "td" / f"clock.{mode}")
    assert Path(r["output_file"]).is_file()


def test_the_tool_says_where_a_folder_begins(server):
    tool = next(t for t in asyncio.run(server.list_tools()) if t.name == "td_build_project")
    said = tool.inputSchema["properties"]["output_dir"]["description"]
    for words in ("MCP/server_core/output", "relative", "`~`", "`output_file`"):
        assert words in said, said


# --------------------------------------------------------------------------------------
# The list of components beside the file
# --------------------------------------------------------------------------------------

FX = [{"name": "fx", "external_tox": "comps/fx.tox"}]
PLAIN = [{"name": "c", "type": "base", "family": "COMP"}]


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_the_list_goes_when_the_components_have_gone(tmp_path, tox):
    listed = tmp_path / "p.components.md"
    b = _build(tmp_path, FX, tox)
    assert "comps/fx.tox" in listed.read_text(encoding="utf-8")
    b = _build(tmp_path, PLAIN, tox)
    assert not listed.exists()
    assert b.build_warnings == []


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
def test_a_list_of_an_older_builder_goes_too(tmp_path, tox):
    """Its heading names the project without its kind."""
    listed = tmp_path / "p.components.md"
    listed.write_text("# p — external components (1)\n\n- **fx** (`COMP:base`) -> "
                      "`comps/fx.tox`  _(at `fx`)_\n", encoding="utf-8")
    _build(tmp_path, PLAIN, tox)
    assert not listed.exists()


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
def test_the_list_of_the_other_kind_of_file_stays(tmp_path):
    """p.toe and p.tox share one list, and its heading says whose it is."""
    listed = tmp_path / "p.components.md"
    _build(tmp_path, FX, False)
    was = listed.read_text(encoding="utf-8")
    assert was.startswith("# p.toe ")
    _build(tmp_path, PLAIN, True)
    assert listed.read_text(encoding="utf-8") == was
    _build(tmp_path, FX, True)
    assert listed.read_text(encoding="utf-8").startswith("# p.tox ")


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@BOTH
@pytest.mark.parametrize("text", [
    "# Components I still want to buy\n\n- a fog machine\n",
    "# p — external components (1)\n\n- **fx** (`COMP:base`) -> `comps/fx.tox`\n\nMine: ask "
    "Ana for the new version.\n"], ids=["another text", "a list with a note in it"])
def test_what_a_person_wrote_there_stays(tmp_path, tox, text):
    listed = tmp_path / "p.components.md"
    listed.write_text(text, encoding="utf-8")
    _build(tmp_path, PLAIN, tox)
    assert listed.read_text(encoding="utf-8") == text
