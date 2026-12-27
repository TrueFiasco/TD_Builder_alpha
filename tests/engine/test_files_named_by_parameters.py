"""Ticket 128: the build answer names the files a design's parameters name.

``files_needed`` (ticket 72) listed linked shader, script and table files and
``external_tox`` components only. A Movie File In TOP whose ``file`` the design sets got
"self-contained", and a user who moved the built file lost the media without a word.

Which parameters name a file comes from ``MCP/engine/core/file_parameters.json``: per build
token the codes TouchDesigner 2025.33550 gives the style File, Folder or FileSave, each with
its style, written by ``kb_build/gen_file_parameters.py`` from a measurement of that build. A
custom parameter names a file when the design declares it with the style file or folder.

The list's own tests need no KB. A build that writes a parameter of the design reads the
KB's parameter lists, so the build tests are marked ``requires_kb``.
"""
import asyncio
import copy
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

for _p in (str(_REPO_ROOT / "kb_build"),):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import gen_file_parameters as gen  # noqa: E402
from core import file_parameters as fp  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402

DATA = _REPO_ROOT / "MCP" / "engine" / "core" / "file_parameters.json"
# The measurement the list is written from: on the maintainer's machine, never in CI.
MEASURED = Path(r"C:/TD_Builder_v0.1_tests/reports/kb-edits-2026-12-18")
FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP")
SELF_CONTAINED = ("none: {} is self-contained as far as its plain values say (shader, script and "
                  "table text embedded, no file linked)")


# --------------------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------------------

def test_the_list_has_its_shape():
    """What the file may hold: per build token, codes and the three style words, and the
    fixed about line that says what FileSave is. CI runs this."""
    data = json.loads(DATA.read_text(encoding="utf-8"))
    assert data["td_build"] == "099.2025.33550"
    assert data["_about"] == gen.ABOUT and "passes it over" in data["_about"]["FileSave"]
    assert gen.strays(data) == 0
    ops = data["operators"]
    assert len(ops) > 50
    for token, codes in ops.items():
        family, _, kind = token.partition(":")
        assert family in FAMILIES and re.fullmatch(r"[a-z0-9]+", kind), token
        assert codes and all(re.fullmatch(r"[a-z0-9]+", c) for c in codes), token
        assert set(codes.values()) <= {"File", "Folder", "FileSave"}, token
    assert ops["TOP:moviefilein"] == {"file": "File"}
    assert ops["DAT:folder"] == {"rootfolder": "Folder"}
    assert ops["TOP:moviefileout"] == {"file": "FileSave"}
    # One line per token, as the script writes it (read_text joins a CRLF checkout's lines).
    assert DATA.read_text(encoding="utf-8") == gen.gen_corrections.dumps(data)


# TouchDesigner gives these the style File, and the operator writes the file (ticket 180).
WRITERS = [("CHOP", "midiout"), ("COMP", "gltfout"), ("POP", "alembicout"), ("POP", "fileout")]


def test_an_operator_that_writes_its_file_takes_none():
    ops = json.loads(DATA.read_text(encoding="utf-8"))["operators"]
    assert sorted(gen.WRITES) == [(f"{family}:{kind}", "file") for family, kind in WRITERS]
    for token, code in gen.WRITES:
        assert ops[token][code] == "FileSave" and fp.style(token, code) is None, token
        assert gen.WRITES[token, code], "each has its reason"
        assert f"{token} {code}" in gen.ABOUT["not as measured"], token


def _measured(style):
    kb = {"operators": [{"type": "operator", "name": "Lamp Out TOP", "family": "TOP"},
                        {"type": "operator", "name": "Lamp In TOP", "family": "TOP"}]}
    pars = {"file": {"style": style}} if style else {"play": {"style": "Toggle"}}
    return {"td_build": "099.2025.33550", "operators": {
        "Lamp Out TOP": {"pars": pars}, "Lamp In TOP": {"pars": {"file": {"style": "File"}}}}}, kb


def test_a_new_measurement_keeps_the_exceptions(monkeypatch):
    monkeypatch.setattr(gen, "WRITES", {("TOP:lampout", "file"): "The lamp file to export."})
    measured, kb = _measured("File")
    assert gen.generate(measured, {}, {}, kb)["operators"] == {
        "TOP:lampin": {"file": "File"}, "TOP:lampout": {"file": "FileSave"}}


@pytest.mark.parametrize("style, match", [
    ("FileSave", r"TOP:lampout file: TouchDesigner gives it the style FileSave now"),
    (None, r"TOP:lampout file: the measurement does not list it"),
])
def test_an_exception_that_fits_the_measurement_no_more_is_refused(monkeypatch, style, match):
    monkeypatch.setattr(gen, "WRITES", {("TOP:lampout", "file"): "The lamp file to export."})
    measured, kb = _measured(style)
    with pytest.raises(ValueError, match=match):
        gen.generate(measured, {}, {}, kb)


def test_a_stray_word_is_counted():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    for spoil in (lambda d: d["operators"].__setitem__("TOP:moviefilein", {"file": "Str"}),
                  lambda d: d["operators"].__setitem__("TOP:moviefilein", {"file": "a.mov"}),
                  lambda d: d["operators"].__setitem__("TOP:moviefilein", {"File 1": "File"}),
                  lambda d: d["operators"].__setitem__("Movie File In TOP", {"file": "File"}),
                  lambda d: d.__setitem__("default", "x")):
        d = copy.deepcopy(data)
        spoil(d)
        assert gen.strays(d) >= 1


def test_style_and_named():
    assert fp.style("TOP:moviefilein", "file") == "File"
    assert fp.style("TOP:moviefilein", "FILE") == "File"
    assert fp.style("DAT:folder", "rootfolder") == "Folder"
    assert fp.style("TOP:moviefilein", "play") is None
    assert fp.style("TOP:nosuch", "file") is None
    # A file the operator writes: in the list for the KB build, and passed over here.
    assert fp.style("TOP:moviefileout", "file") is None
    assert fp.style("SOP:capture", "savefile") is None
    assert fp.style("SOP:capture", "captfile") == "File"
    named = lambda v, d=None: fp.named("File", v, d)  # noqa: E731
    assert named("media/clip.mov") == ("media/clip.mov", False)
    assert named("media\\clip.mov") == ("media/clip.mov", False)
    # quotation marks belong to the text: TouchDesigner looks for them in the name (ticket 260)
    assert named('"media/clip.mov"') == ('"media/clip.mov"', False)
    assert named("clip.mov") == ("clip.mov", False)
    for absolute in ("C:/media/clip.mov", "C:\\media\\clip.mov", "/media/clip.mov",
                     "\\\\server\\share\\clip.mov", "$MEDIA/clip.mov",
                     # The address of a file on this machine, not of the web (ticket 180).
                     "file:///C:/pages/index.html", "FILE:///C:/pages/index.html",
                     "file://server/share/index.html", "file:/C:/pages/index.html"):
        assert named(absolute) == (absolute, True), absolute
    # Nothing a built file has to carry: empty, a web address, TouchDesigner's own folders,
    # the declared default.
    for nothing in ("", "  ", "https://example.com/clip.mp4", "rtsp://cam/1",
                    "$TT/Map/Banana.tif", "$TFS/Config/Audio/Notify.aiff", 0, None):
        assert named(nothing) is None, nothing
    assert named("media/start.mov", "media/start.mov") is None
    assert named("media/clip.mov", "media/start.mov") == ("media/clip.mov", False)
    assert fp.named("Folder", "clips") == ("clips", False)
    assert fp.named(None, "media/clip.mov") is None
    assert fp.named("FileSave", "media/clip.mov") is None


def test_kb_parameter_default_reads_the_kb_in_use(monkeypatch):
    fake = {"operators": [{"build_token": "TOP:moviefilein", "parameters": [
        {"code": "file", "default": "media/start.mov"}, {"code": "play"}]}]}
    monkeypatch.setattr(resolver, "_kb_cache", fake)
    assert resolver.kb_parameter_default("TOP:moviefilein", "file") == "media/start.mov"
    assert resolver.kb_parameter_default("TOP:moviefilein", "play") is None
    assert resolver.kb_parameter_default("TOP:nosuch", "file") is None
    assert resolver.kb_lists_parameter("TOP:moviefilein", "play") is True


def test_kb_parameter_default_with_no_kb(monkeypatch, tmp_path):
    monkeypatch.setattr(resolver, "_kb_cache", None)
    monkeypatch.setattr(resolver, "KB_PATH", tmp_path / "no_operators.json")
    assert resolver.kb_parameter_default("TOP:moviefilein", "file") is None


@pytest.mark.requires_kb
def test_every_token_is_one_the_builder_knows():
    """Each token is the one the builder writes for an operator of the KB in use: its
    ``build_token``, or the family and name of a record without one."""
    from core import kb_operators, starting_values
    known = {starting_values.token_of(r._asdict()) for r in kb_operators.entries()
             if r.type == "operator"}
    unknown = sorted(set(fp.table()) - known)
    assert not unknown, unknown


@pytest.mark.requires_kb
def test_the_list_is_the_measurements(capsys):
    """Run only where the measurement is (the maintainer's machine); prints no value."""
    files = {"--measured": MEASURED / "measured-parameters-2025.33550.json",
             "--measured-new": MEASURED / "measured-new-operators-2025.33550.json",
             "--new-tokens": MEASURED / "new-operator-tokens-2025.33550.txt"}
    if not all(p.is_file() for p in files.values()):
        pytest.skip("the 2025.33550 measurement is not on this machine")
    from paths import KB_OPERATORS
    argv = [x for k, v in files.items() for x in (k, str(v))]
    code = gen.main(argv + ["--kb", str(KB_OPERATORS), "--out", str(DATA), "--check"])
    assert code == 0, capsys.readouterr().out


# --------------------------------------------------------------------------------------
# The build answer
# --------------------------------------------------------------------------------------

BOTH = pytest.mark.parametrize("tox", [True, False], ids=["tox", "toe"])


def _build(tmp_path, operators, tox, **extra):
    """Build up to the collapse step; the builder."""
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox({"operators": copy.deepcopy(operators), **extra}, "p")
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design({"operators": copy.deepcopy(operators), **extra}, "p")
    return b


def _where(tox):
    return "beside the .toe that loads p.tox" if tox else "beside p.toe"


def _movie(name="movie1", value="media/clip.mov"):
    return {"name": name, "type": "moviefilein", "family": "TOP",
            "parameters": {"file": value}}


@pytest.mark.requires_kb
@BOTH
def test_a_movie_file_in_with_a_file_names_it(tmp_path, tox):
    b = _build(tmp_path, [_movie()], tox)
    assert b.files_needed() == (f"the 1 file(s) and folder(s) its parameters name by "
                                f"relative path, {_where(tox)}: 'media/clip.mov' "
                                f"(movie1 file)")


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("op", [
    {"name": "movie1", "type": "moviefilein", "family": "TOP"},
    _movie(value="$TT/Map/Banana.tif"),
    _movie(value="https://example.com/clip.mp4"),
    _movie(value=""),
], ids=["left out", "TouchDesigner's own folder", "a web address", "empty"])
def test_what_names_no_file_of_the_project_is_not_listed(tmp_path, tox, op):
    b = _build(tmp_path, [op], tox)
    assert b.files_needed() == SELF_CONTAINED.format("p.tox" if tox else "p.toe")


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("family, kind", WRITERS)
def test_a_file_the_operator_writes_is_not_listed(tmp_path, tox, family, kind):
    b = _build(tmp_path, [{"name": "a", "type": kind, "family": family,
                           "parameters": {"file": "out/take1.dat"}}], tox)
    assert b.files_needed() == SELF_CONTAINED.format("p.tox" if tox else "p.toe")


@pytest.mark.requires_kb
@BOTH
def test_an_absolute_path_is_listed_and_flagged(tmp_path, tox):
    b = _build(tmp_path, [_movie(), _movie("movie2", "C:/media/other.mov")], tox)
    assert b.files_needed() == (
        f"the 1 file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"'media/clip.mov' (movie1 file); the 1 file(s) and folder(s) its parameters name "
        f"by a path that is not relative, which a copy of the project on another machine "
        f"does not find (copy them into the project folder and name them by relative "
        f"path): 'C:/media/other.mov' (movie2 file)")


@pytest.mark.requires_kb
@BOTH
def test_a_file_address_is_a_file_outside_the_project(tmp_path, tox):
    def page(url):
        return _build(tmp_path, [{"name": "page1", "type": "webrender", "family": "TOP",
                                  "parameters": {"url": url}}], tox).files_needed()
    assert page("file:///C:/pages/index.html") == (
        "the 1 file(s) and folder(s) its parameters name by a path that is not relative, "
        "which a copy of the project on another machine does not find (copy them into the "
        "project folder and name them by relative path): 'file:///C:/pages/index.html' "
        "(page1 url)")
    assert page("https://example.com/") == SELF_CONTAINED.format("p.tox" if tox else "p.toe")


@pytest.mark.requires_kb
@BOTH
def test_a_folder_is_listed_as_a_folder_and_one_path_once(tmp_path, tox):
    ops = [_movie(), _movie("movie2"),
           {"name": "folder1", "type": "folder", "family": "DAT",
            "parameters": {"rootfolder": "clips"}}]
    b = _build(tmp_path, ops, tox, standalone=True)     # its callbacks DAT has no file then
    assert b.files_needed() == (
        f"the 2 file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"the folder 'clips' (folder1 rootfolder), 'media/clip.mov' (movie1 file, "
        f"movie2 file)")


@pytest.mark.requires_kb
@BOTH
def test_a_component_file_ticket_72_lists_appears_once(tmp_path, tox):
    ops = [{"name": "c1", "external_tox": "comps/c1.tox"},
           {"name": "c2", "type": "base", "family": "COMP",
            "parameters": {"externaltox": "comps/c1.tox"}},
           _movie()]
    b = _build(tmp_path, ops, tox)
    assert b.files_needed() == (
        f"the component file(s) it loads by relative path, {_where(tox)}: comps/c1.tox; the 1 "
        f"file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"'media/clip.mov' (movie1 file)")


@pytest.mark.requires_kb
@BOTH
def test_a_linked_file_ticket_72_lists_appears_once(tmp_path, tox):
    """A DAT's own ``file`` is ticket 72's link: it never reaches the parameter lines, and
    a parameter of another operator that names the same file is not listed again."""
    ops = [{"name": "t1", "type": "text", "family": "DAT", "file": "media/notes.txt",
            "text": "x"},
           _movie(value="media/notes.txt")]
    b = _build(tmp_path, ops, tox, standalone=False)
    assert "(movie1 file)" not in b.files_needed()
    listed = b.files_needed().split("; ")
    assert listed[0].count("media/notes.txt") == 1, listed
    # A .tox says of it that the name is the design's own, and nothing else names it again.
    again = [part for part in listed[1:] if "media/notes.txt" in part]
    assert [part.split(":")[0] for part in again] == \
        ["the design names 'media/notes.txt' itself"] * tox, listed


@pytest.mark.requires_kb
@BOTH
def test_a_value_the_starting_values_pass_writes_is_not_listed(tmp_path, tox, monkeypatch):
    """Ticket 101's pass writes a new operator's starting value for a parameter the design
    leaves out; such a value is TouchDesigner's, not a file of the design."""
    monkeypatch.setattr(bridge._STARTS, "write", lambda parts, folder, line: _start(folder))
    b = _build(tmp_path, [{"name": "movie1", "type": "moviefilein", "family": "TOP"}], tox)
    assert b.starting_values == 1
    assert b.files_needed() == SELF_CONTAINED.format("p.tox" if tox else "p.toe")


@pytest.mark.requires_kb
@BOTH
def test_the_declared_default_is_not_listed(tmp_path, tox, monkeypatch):
    """A constant equal to the default the KB declares is TouchDesigner's, not a file the
    design brings (Web Render TOP and Face Track CHOP declare one)."""
    monkeypatch.setattr(bridge, "kb_parameter_default",
                        lambda token, code: "media/start.mov" if code == "file" else None)
    b = _build(tmp_path, [_movie(value="media/start.mov")], tox)
    assert b.files_needed() == SELF_CONTAINED.format("p.tox" if tox else "p.toe")
    b = _build(tmp_path / "again", [_movie()], tox)
    assert "'media/clip.mov' (movie1 file)" in b.files_needed()


def _comp(pars, values=None, name="c1"):
    return {"name": name, "type": "base", "family": "COMP", "customPars": pars,
            "parameters": values or {}}


@pytest.mark.requires_kb
@BOTH
def test_a_custom_file_or_folder_parameter_is_listed(tmp_path, tox):
    """The style the design declares it with says it names a file or a folder: the value
    the design gives it, else the default it declares. An expression is named as one
    nobody looked at (ticket 269)."""
    pars = [{"name": "Clip", "type": "file", "page": "Media"},
            {"name": "Stills", "type": "folder", "page": "Media", "default": "stills"},
            {"name": "Lut", "type": "file", "page": "Media"},
            {"name": "Title", "type": "str", "page": "Media", "default": "media/not.mov"}]
    b = _build(tmp_path, [_comp(pars, {"Clip": "media/clip.mov",
                                       "Lut": {"expr": "project.folder + '/a.cube'"}})], tox)
    assert b.files_needed() == (
        f"the 2 file(s) and folder(s) its parameters name by relative path, {_where(tox)}: "
        f"'media/clip.mov' (c1 Clip), the folder 'stills' (c1 Stills); c1 Lut runs on an "
        f"expression and was not looked at, so it may need a file {_where(tox)}")


def _start(folder):
    """Stand-in for the pass: one line on the built Movie File In TOP."""
    parm = next(Path(folder).rglob("movie1.parm"))
    text = parm.read_text(encoding="utf-8")
    parm.write_text(text[: text.rindex("?")] + "file 0 media/start.mov\n?\n", encoding="utf-8")
    return 1


@pytest.mark.requires_kb
def test_the_answer_carries_it(server, can_pack, tmp_path):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    for mode in ("toe", "tox"):
        r = asyncio.run(server._run_build({"operators": [_movie()]}, None, {}, "clip",
                                          str(tmp_path / mode), mode))
        assert r.get("status") == "SUCCESS", r
        where = "beside the .toe that loads clip.tox" if mode == "tox" else "beside clip.toe"
        assert r["files_needed"] == (f"the 1 file(s) and folder(s) its parameters name by "
                                     f"relative path, {where}: 'media/clip.mov' "
                                     f"(movie1 file)"), r
