"""Ticket 128: the build answer names the files a design's parameters name.

``files_needed`` (ticket 72) listed linked shader, script and table files and
``external_tox`` components only. A Movie File In TOP whose ``file`` the design sets got
"self-contained", and a user who moved the built file lost the media without a word.

Which parameters name a file comes from ``MCP/engine/core/file_parameters.json``: per build
token the codes TouchDesigner 2025.33550 gives the style File or Folder, written by
``scripts/gen_file_parameters.py`` from a measurement of that build (the KB keeps no style).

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

from core import file_parameters as fp  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402

DATA = _REPO_ROOT / "MCP" / "engine" / "core" / "file_parameters.json"
SCRIPT = _REPO_ROOT / "scripts" / "gen_file_parameters.py"
# The measurement the list is written from: on the maintainer's machine, never in CI.
MEASURED = Path(r"C:/TD_Builder_v0.1_tests/reports/kb-edits-2026-12-18")
FAMILIES = ("CHOP", "TOP", "SOP", "DAT", "COMP", "MAT", "POP")
SELF_CONTAINED = ("none: {} is self-contained (shader, script and table text embedded, no "
                  "file linked)")


# --------------------------------------------------------------------------------------
# The list
# --------------------------------------------------------------------------------------

def test_the_list_has_its_shape():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    assert data["td_build"] == "099.2025.33550"
    assert "FileSave" in data["note"] and "left out" in data["note"]
    ops = data["operators"]
    assert len(ops) > 50
    for token, codes in ops.items():
        family, _, kind = token.partition(":")
        assert family in FAMILIES and re.fullmatch(r"[a-z0-9]+", kind), token
        assert codes and all(re.fullmatch(r"[a-z0-9]+", c) for c in codes), token
        assert set(codes.values()) <= {"file", "folder"}, token
    assert ops["TOP:moviefilein"] == {"file": "file"}
    assert ops["DAT:folder"] == {"rootfolder": "folder"}
    # Style FileSave is a file the operator writes: not in the list.
    assert "TOP:moviefileout" not in ops and "DAT:fileout" not in ops
    assert "file" not in ops.get("CHOP:audiofileout", {})
    # One line per token, as the script writes it (read_text joins a CRLF checkout's lines).
    assert len(DATA.read_text(encoding="utf-8").splitlines()) == len(ops) + 2


def test_kind_and_named():
    assert fp.kind("TOP:moviefilein", "file") == "file"
    assert fp.kind("TOP:moviefilein", "FILE") == "file"
    assert fp.kind("DAT:folder", "rootfolder") == "folder"
    assert fp.kind("TOP:moviefilein", "play") is None
    assert fp.kind("TOP:nosuch", "file") is None
    named = lambda v: fp.named("TOP:moviefilein", "file", v)  # noqa: E731
    assert named("media/clip.mov") == ("media/clip.mov", "file", False)
    assert named("media\\clip.mov") == ("media/clip.mov", "file", False)
    assert named("clip.mov") == ("clip.mov", "file", False)
    for absolute in ("C:/media/clip.mov", "C:\\media\\clip.mov", "/media/clip.mov",
                     "\\\\server\\share\\clip.mov", "$MEDIA/clip.mov"):
        assert named(absolute) == (absolute, "file", True), absolute
    # Nothing a built file has to carry: empty, a web address, TouchDesigner's own folders.
    for nothing in ("", "  ", "https://example.com/clip.mp4", "rtsp://cam/1",
                    "$TT/Map/Banana.tif", "$TFS/Config/Audio/Notify.aiff", 0, None):
        assert named(nothing) is None, nothing
    assert fp.named("DAT:folder", "rootfolder", "clips") == ("clips", "folder", False)
    assert fp.named("TOP:moviefilein", "play", "media/clip.mov") is None


@pytest.mark.requires_kb
def test_every_token_is_one_the_builder_knows():
    """Each token is the one the builder writes for an operator of the KB in use: its
    ``build_token``, or the family and name of a record without one."""
    from core import starting_values
    from paths import KB_OPERATORS
    kb = json.loads(Path(KB_OPERATORS).read_text(encoding="utf-8"))
    known = {starting_values.token_of(r) for r in kb["operators"] if r.get("type") == "operator"}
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
    import importlib.util
    from paths import KB_OPERATORS
    spec = importlib.util.spec_from_file_location("gen_file_parameters", SCRIPT)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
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
    {"name": "movie1", "type": "moviefilein", "family": "TOP",
     "parameters": {"file": {"expr": "project.folder + '/media/clip.mov'"}}},
    {"name": "movie1", "type": "moviefilein", "family": "TOP",
     "expressions": {"file": "project.folder + '/media/clip.mov'"}},
    _movie(value="$TT/Map/Banana.tif"),
    _movie(value="https://example.com/clip.mp4"),
    _movie(value=""),
], ids=["left out", "an expression", "an expression apart", "TouchDesigner's own folder",
        "a web address", "empty"])
def test_what_names_no_file_of_the_project_is_not_listed(tmp_path, tox, op):
    b = _build(tmp_path, [op], tox)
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
def test_a_folder_is_listed_as_a_folder_and_one_path_once(tmp_path, tox):
    ops = [_movie(), _movie("movie2"),
           {"name": "folder1", "type": "folder", "family": "DAT",
            "parameters": {"rootfolder": "clips"}}]
    b = _build(tmp_path, ops, tox)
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
        "the component file(s) it loads by path: comps/c1.tox; the 1 file(s) and folder(s) "
        f"its parameters name by relative path, {_where(tox)}: 'media/clip.mov' (movie1 file)")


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
    assert b.files_needed().count("media/notes.txt") == 1, b.files_needed()


@pytest.mark.requires_kb
@BOTH
def test_a_value_the_starting_values_pass_writes_is_not_listed(tmp_path, tox, monkeypatch):
    """Ticket 101's pass writes a new operator's starting value for a parameter the design
    leaves out; such a value is TouchDesigner's, not a file of the design."""
    monkeypatch.setattr(bridge._STARTS, "write", lambda parts, folder, line: _start(folder))
    b = _build(tmp_path, [{"name": "movie1", "type": "moviefilein", "family": "TOP"}], tox)
    assert b.starting_values == 1
    assert b.files_needed() == SELF_CONTAINED.format("p.tox" if tox else "p.toe")


def _start(folder):
    """Stand-in for the pass: one line on the built Movie File In TOP."""
    parm = next(Path(folder).rglob("movie1.parm"))
    text = parm.read_text(encoding="utf-8")
    parm.write_text(text[: text.rindex("?")] + "file 0 media/start.mov\n?\n", encoding="utf-8")
    return 1


@pytest.mark.requires_kb
def test_the_answer_carries_it(server, tmp_path):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    for mode in ("toe", "tox"):
        r = asyncio.run(server._run_build({"operators": [_movie()]}, None, {}, "clip",
                                          str(tmp_path / mode), mode))
        if r.get("status") != "SUCCESS":
            pytest.skip(f"no collapsed file on this machine: {r.get('message')}")
        where = "beside the .toe that loads clip.tox" if mode == "tox" else "beside clip.toe"
        assert r["files_needed"] == (f"the 1 file(s) and folder(s) its parameters name by "
                                     f"relative path, {where}: 'media/clip.mov' "
                                     f"(movie1 file)"), r
