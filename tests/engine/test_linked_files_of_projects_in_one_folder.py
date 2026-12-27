"""Ticket 208: a linked build never takes another project's file, and a refused build
changes none.

A build writes shader and script files beside the built file, unless it is standalone.
Two projects in one folder, each with a GLSL TOP named ``glsl1``, both got
``shaders/glsl1_pixel.glsl``: the second build replaced the first one's shader, SUCCESS, no
warning, no copy. And a build that ended in ERROR had already replaced the files of the
build before it.

The first part drives both roads a user has, the td_build_project tool and the command
line, with a stand-in for TouchDesigner's toecollapse. The second drives the guard and the
builders alone and needs no KB.
"""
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

import stand_in_tools  # noqa: E402
from meta_agentic.execution import output_guard as og  # noqa: E402
from meta_agentic.execution import packing  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution import tox_builder as tb  # noqa: E402
from test_command_line_builds_like_the_tool import _run, _tool  # noqa: E402

PIXEL = "shaders/glsl1_pixel.glsl"
OWN_B = "shaders/proj_b/glsl1_pixel.glsl"


def _pixel(kind, name="p", file="glsl1_pixel.glsl"):
    """A .tox has its files in the folder of its component (ticket 336)."""
    return f"shaders/{name}/{file}" if kind == "tox" else f"shaders/{file}"


def _shader(colour):
    return ("out vec4 fragColor;\nvoid main() { fragColor = TDOutputSwizzle(vec4("
            + colour + ")); }\n")


RED, GREEN, BLUE = _shader("1,0,0,1"), _shader("0,1,0,1"), _shader("0,0,1,1")


def _glsl(text=None, name="glsl1"):
    return {"name": name, "type": "glsl", "family": "TOP", **({"shader": text} if text else {})}


def _dat(text, file, name="t1"):
    return {"name": name, "type": "text", "family": "DAT", "text": text, "file": file}


def _linked(*operators):
    return {"standalone": False, "operators": list(operators), "connections": []}


UNPACKED = re.compile(r"\.(toe|tox)\.(dir|toc)(/|$)")


def _held(folder):
    """{path: content} of everything a user has in the folder: the built files, the files
    they link, the copies and what the record says of them. Not the unpacked working folders,
    nor their entries in the record: a build that is not packed leaves and notes them too
    (ticket 271), so that the next one knows them for its own."""
    folder = Path(folder)
    held = {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and not UNPACKED.search(p.relative_to(folder).as_posix())}
    record = json.loads(held.pop(og.RECORD_NAME, b"{}"))
    builds = {artifact: {rel: sha for rel, sha in files.items() if not UNPACKED.search(rel)}
              for artifact, files in record.get("builds", {}).items()}
    if any(builds.values()):
        held[og.RECORD_NAME] = builds, record["links"]
    return held


def _link(folder, artifact, dat="glsl1_pixel"):
    """The file the DAT of a built project links, read from its unpacked folder."""
    folder = Path(folder)
    found = list((folder / f"{artifact}.dir").rglob(f"{dat}.parm"))
    assert len(found) == 1, found
    line = next(ln for ln in found[0].read_text(encoding="utf-8").splitlines()
                if ln.startswith("file "))
    return line.split(" ", 2)[2].strip('"')


def _reads(folder, artifact, dat="glsl1_pixel"):
    return (Path(folder) / _link(folder, artifact, dat)).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Both roads: the tool, and the command line as a user starts it
# ---------------------------------------------------------------------------
@pytest.fixture(params=["tool", "command line"])
def build(request, tmp_path, stand_in, monkeypatch):
    """``build(name, design)`` -> the answer, into one folder, ``build.folder``."""
    folder = tmp_path / "out"

    def go(name, design, expect="SUCCESS"):
        if request.param == "tool":
            server = request.getfixturevalue("server")
            stem, _, mode = name.rpartition(".")
            answer = _tool(server, design, folder, stem, mode, monkeypatch, stand_in)
        else:
            _code, out, err = _run(design, folder / name, collapse=stand_in)
            answer = json.loads(out)
        assert answer["status"] == expect, answer
        return answer
    go.folder = folder
    return go


@pytest.mark.requires_kb
def test_two_projects_in_one_folder_keep_their_own_shader(build):
    out = build.folder
    build("proj_a.toe", _linked(_glsl(RED)))
    answer = build("proj_b.toe", _linked(_glsl(GREEN)))
    assert (_reads(out, "proj_a.toe"), _reads(out, "proj_b.toe")) == (RED, GREEN)
    assert _link(out, "proj_b.toe") == OWN_B and OWN_B in answer["files_needed"]
    told = [w for w in answer["warnings"] if "proj_a.toe" in w and OWN_B in w]
    assert len(told) == 1, answer
    assert not (out / og.BACKUP_DIR).exists()

    # A rebuild of either, with the same or with new text, changes nothing of the other.
    before = _held(out)
    for name, text in (("proj_a.toe", RED), ("proj_b.toe", GREEN)):
        assert not build(name, _linked(_glsl(text))).get("warnings"), name
        assert _held(out) == before
    build("proj_a.toe", _linked(_glsl(BLUE)))
    assert (_link(out, "proj_a.toe"), _link(out, "proj_b.toe")) == (PIXEL, OWN_B)
    assert (_reads(out, "proj_a.toe"), _reads(out, "proj_b.toe")) == (BLUE, GREEN)


@pytest.mark.requires_kb
def test_a_refused_build_leaves_every_file_as_it_was(build):
    build("p.toe", _linked(_glsl(RED)))
    before = _held(build.folder)
    answer = build("p.toe", _linked(_glsl(BLUE), _glsl(GREEN, "glsl2"),
                                    _dat("x", "../notes.txt")), expect="ERROR")
    assert "'..'" in answer["message"]
    assert _held(build.folder) == before


@pytest.mark.requires_kb
def test_a_path_the_design_names_is_used_and_the_other_projects_text_is_kept(build):
    out = build.folder
    build("proj_a.toe", _linked(_glsl(RED)))
    answer = build("proj_b.toe", _linked(_dat("mine", PIXEL)))
    assert _reads(out, "proj_b.toe", "t1") == "mine"
    copy = out / "Backup/shaders/glsl1_pixel.before-rebuild-1.glsl"
    assert copy.read_text(encoding="utf-8") == RED
    told = [w for w in answer["warnings"] if "proj_a.toe" in w and PIXEL in w]
    assert len(told) == 1 and "Backup/shaders/glsl1_pixel.before-rebuild-1.glsl" in told[0], answer
    # The next build of proj_a gets its text back, in a place of its own.
    build("proj_a.toe", _linked(_glsl(RED)))
    assert (_reads(out, "proj_a.toe"), _reads(out, "proj_b.toe", "t1")) == (RED, "mine")


@pytest.mark.requires_kb
def test_a_standalone_build_says_nothing_wrong_of_another_projects_files(build):
    """Pull request 134, review item 2: "not read and editing them changes nothing"."""
    build("proj_a.toe", _linked(_glsl(RED)))
    for design in ({"operators": [_glsl(GREEN)]}, {"operators": [_glsl()]}):
        said = " ".join(build("proj_b.toe", {**design, "standalone": True}).get("warnings", []))
        assert "shaders/" not in said, said
    # Its own files, left by an earlier linked build, are still named.
    said = " ".join(build("proj_a.toe", {"operators": [_glsl(RED)], "standalone": True})["warnings"])
    assert PIXEL in said and "not read" in said


# ---------------------------------------------------------------------------
# A build that stops after the operators are written (no KB)
# ---------------------------------------------------------------------------
def _builder(folder, kind):
    return (tb.ToxBuilder(str(folder), verbose=False) if kind == "tox"
            else bridge.ToeBuilderBridge(Path(folder), verbose=False))


def _make(folder, name, design, spoil=None):
    """Build ``design`` as ``name`` (p.toe, p.tox): (the builder, what it returned)."""
    stem, _, kind = name.rpartition(".")
    b = _builder(folder, kind)
    if spoil:
        spoil(b)
    go = b.build_tox if kind == "tox" else b.build_from_design
    return b, go(json.loads(json.dumps(design)), stem)


@pytest.fixture
def packs(monkeypatch):
    """TouchDesigner's two programs, stood in for; ``packs(how)`` spoils toecollapse."""
    tools = stand_in_tools.install(monkeypatch)

    def spoil(how):
        def collapse(toc):
            if how == "an error nobody foresaw":
                Path(toc).with_suffix("").write_bytes(b"half a file")
                raise ArithmeticError("nobody foresaw this")
            if how == "writes nothing":
                return 0, ""
            code, said = stand_in_tools.collapse(toc, keep=3 if how == "lacks a part" else None)
            return (1 if how == "fails" else code), said
        tools.collapse = collapse
        if how == "is missing":
            for module in (bridge, tb):
                monkeypatch.setattr(module, "resolve_td_tool", lambda *_a, **_k: None)
    spoil.patch = monkeypatch      # to install the sound programs again
    return spoil


# How the pack step can end a build, and what comes out of the builder then.
STOPS = {"fails": None, "writes nothing": None, "is missing": None,
         "lacks a part": packing.PackedFileIncomplete, "an error nobody foresaw": ArithmeticError}


@pytest.mark.parametrize("kind", ["toe", "tox"])
@pytest.mark.parametrize("how", STOPS)
@pytest.mark.parametrize("earlier", [True, False], ids=["a rebuild", "a first build"])
def test_a_build_that_is_not_packed_leaves_every_file_as_it_was(tmp_path, packs, kind, how,
                                                                earlier):
    """The linked files, the record, the earlier built file; and after a first build no
    broken one is left either."""
    if earlier:
        _make(tmp_path, f"p.{kind}", _linked(_glsl(RED)))
        assert (tmp_path / _pixel(kind)).read_text(encoding="utf-8") == RED
    before = _held(tmp_path)
    assert bool(before) == earlier
    packs(how)
    design = _linked(_glsl(BLUE), _glsl(GREEN, "glsl2"))
    if STOPS[how]:
        with pytest.raises(STOPS[how]):
            _make(tmp_path, f"p.{kind}", design)
    else:
        assert _make(tmp_path, f"p.{kind}", design)[1] is None
    assert _held(tmp_path) == before
    assert (tmp_path / "shaders").exists() == earlier


@pytest.mark.parametrize("name", ["p.toe", "p.tox"])
@pytest.mark.parametrize("route", ["design", "network_design"])
@pytest.mark.parametrize("how", STOPS)
def test_the_answer_lists_the_files_that_were_not_written(tmp_path, packs, name, route, how):
    import asyncio

    import design_build

    def answer(design):
        given = {"design": None, "network_design": None, route: design}
        return asyncio.run(design_build.run_build(
            given["network_design"], given["design"], None, "p", str(tmp_path),
            name.rpartition(".")[2]))
    packs(how)
    said = answer(_linked(_glsl(RED), _dat("x", "scripts/t1.py")))
    assert said["status"] == "ERROR"
    assert {_pixel(name[-3:]), "scripts/t1.py"} <= set(said["files_not_written"]), said
    # A design that is refused was not written at all, and one that links nothing has none.
    assert "files_not_written" not in answer(_linked(_glsl(RED), _dat("x", "../t1.py")))
    said = answer({"operators": [_glsl(RED)], "standalone": True})
    assert said["status"] == "ERROR" and "files_not_written" not in said


@pytest.mark.parametrize("kind", ["toe", "tox"])
def test_a_wire_that_is_not_in_the_files_leaves_every_file_as_it_was(tmp_path, packs, kind):
    _make(tmp_path, f"p.{kind}", _linked(_glsl(RED)))
    before = _held(tmp_path)

    def lose_the_wires(b):
        def stop():
            raise ValueError("a wire is not in the files")
        b._raise_on_unwritten_wires = stop
    with pytest.raises(ValueError, match="a wire is not"):
        _make(tmp_path, f"p.{kind}", _linked(_glsl(BLUE)), lose_the_wires)
    assert _held(tmp_path) == before


def _in_two_components(first, second, other="glsl1"):
    """Two components of one linked design, each with a GLSL TOP."""
    return _linked(*({"name": comp, "type": "base", "family": "COMP",
                      "operators": [_glsl(text, name)]}
                     for comp, name, text in (("a", "glsl1", first), ("b", other, second))))


def _shown(folder, artifact, *dats):
    """[(the file it links, what is in that)] for DATs of a built project, by their paths."""
    top = Path(folder) / f"{artifact}.dir" / "project1"
    links = [re.search(r'^file 0 "?([^"\n]+)"?$', (top / f"{dat}.parm").read_text(
        encoding="utf-8"), re.M).group(1) for dat in dats]
    return [(rel, (Path(folder) / rel).read_text(encoding="utf-8")) for rel in links]


@pytest.mark.parametrize("other", ["glsl1", "Glsl1"])
def test_two_operators_of_one_name_have_a_file_each(tmp_path, packs, other):
    """Two components of one linked build with a GLSL TOP of one name (one file name on
    Windows, whatever the letter case). The second shader has a file under its component's
    name (ticket 97); the build was stopped here."""
    _make(tmp_path, "p.toe", _in_two_components(RED, GREEN, other))
    assert _shown(tmp_path, "p.toe", "a/glsl1_pixel", f"b/{other}_pixel") == [
        (PIXEL, RED), (f"shaders/b/{other}_pixel.glsl", GREEN)]


@pytest.mark.parametrize("project", ["proj_b", "b"])
def test_and_beside_another_project_too(tmp_path, packs, project):
    """The two rules together, also for a project with the name of one of its components:
    four shaders in one folder are four files, and a rebuild finds its own two again."""
    dats = "a/glsl1_pixel", "b/glsl1_pixel"
    _make(tmp_path, "proj_a.toe", _in_two_components(RED, GREEN))
    others = _shown(tmp_path, "proj_a.toe", *dats)
    files = []
    for first, second in ((BLUE, _shader("0,0,0,1")), (_shader("1,1,1,1"), _shader("1,1,0,1"))):
        _make(tmp_path, f"{project}.toe", _in_two_components(first, second))
        own = _shown(tmp_path, f"{project}.toe", *dats)
        assert [text for _rel, text in own] == [first, second]
        assert _shown(tmp_path, "proj_a.toe", *dats) == others
        files.append([rel for rel, _text in own])
    assert files[0] == files[1] and len({rel for rel, _text in others}.union(files[0])) == 4
    assert not (tmp_path / og.BACKUP_DIR).exists()


def test_an_embedded_build_takes_no_file_for_an_edit_of_another_operator(tmp_path, packs):
    """``b/glsl1`` gives no shader, and the one of ``a/glsl1``, which an earlier linked build
    left in the folder, is not an edit of it."""
    _make(tmp_path, "p.toe", _in_two_components(RED, None))
    b, _ = _make(tmp_path, "p.toe", {**_in_two_components(RED, None), "standalone": True})
    assert not [w for w in b.build_warnings if "did NOT use it" in w], b.build_warnings
    said = " ".join(w for w in b.build_warnings if "no longer used" in w)
    assert PIXEL in said, b.build_warnings
    assert not (tmp_path / "shaders/b").exists()        # its default text alone got no file


@pytest.mark.parametrize("kind", ["toe", "tox"])
@pytest.mark.parametrize("earlier", [True, False], ids=["a rebuild", "a first build"])
def test_one_file_that_cannot_be_kept_puts_the_others_and_the_built_file_back(
        tmp_path, packs, monkeypatch, kind, earlier):
    if earlier:
        _make(tmp_path, f"p.{kind}", _linked(_glsl(RED), _dat("old", "scripts/t1.py")))
    else:
        (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/t1.py").write_text("precious edit", encoding="utf-8")
    before = _held(tmp_path)
    real = og.shutil.copy2

    def refuses(source, target, **kw):
        if Path(source).name == "t1.py":
            raise PermissionError("held by another program")
        return real(source, target, **kw)
    monkeypatch.setattr(og.shutil, "copy2", refuses)
    with pytest.raises(og.OutputKeepError, match="scripts/t1.py"):
        _make(tmp_path, f"p.{kind}", _linked(_glsl(BLUE), _dat("new", "scripts/t1.py")))
    assert _held(tmp_path) == before
    assert not (tmp_path / og.BACKUP_DIR).exists()


# ---------------------------------------------------------------------------
# Whose file is it (no KB)
# ---------------------------------------------------------------------------
def test_toe_and_tox_of_one_name_are_one_project(tmp_path, packs):
    """The file both name is theirs, and is replaced without a copy. The files a build names by
    itself are apart: the .tox has them in the folder of its component."""
    _make(tmp_path, "p.toe", _linked(_glsl(RED), _dat("one", "a.txt")))
    b, _ = _make(tmp_path, "p.tox", _linked(_glsl(GREEN), _dat("two", "a.txt")))
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "two"
    assert (_reads(tmp_path, "p.toe"), _reads(tmp_path, "p.tox")) == (RED, GREEN)
    assert _link(tmp_path, "p.tox") == _pixel("tox")
    assert not [w for w in b.build_warnings if "Backup" in w], b.build_warnings


def test_the_same_text_in_two_projects_is_one_file_until_one_changes(tmp_path, packs):
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    b, _ = _make(tmp_path, "proj_b.toe", _linked(_glsl(RED)))
    assert _link(tmp_path, "proj_b.toe") == PIXEL and b.build_warnings == []
    b, _ = _make(tmp_path, "proj_a.toe", _linked(_glsl(BLUE)))
    assert _link(tmp_path, "proj_a.toe") == "shaders/proj_a/glsl1_pixel.glsl"
    assert (_reads(tmp_path, "proj_a.toe"), _reads(tmp_path, "proj_b.toe")) == (BLUE, RED)
    assert [w for w in b.build_warnings if "proj_b.toe" in w], b.build_warnings
    # proj_b has the name to itself again: no second move, no copy, no warning.
    b, _ = _make(tmp_path, "proj_b.toe", _linked(_glsl(GREEN)))
    assert _link(tmp_path, "proj_b.toe") == PIXEL and b.build_warnings == []
    assert (_reads(tmp_path, "proj_a.toe"), _reads(tmp_path, "proj_b.toe")) == (BLUE, GREEN)


@pytest.mark.parametrize("left", ["nothing", "a numbered save"])
def test_a_project_that_is_gone_no_longer_holds_its_names(tmp_path, packs, left):
    """Its text is still kept once: the project may only have been renamed. A numbered
    save (TouchDesigner's proj_a.3.toe) is the project."""
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    (tmp_path / "proj_a.toe").unlink()
    if left == "a numbered save":
        (tmp_path / "proj_a.3.toe").write_bytes(b"saved")
    b, _ = _make(tmp_path, "proj_b.toe", _linked(_glsl(GREEN)))
    assert (_link(tmp_path, "proj_b.toe") == PIXEL) == (left == "nothing")
    if left == "nothing":
        copy = tmp_path / "Backup/shaders/glsl1_pixel.before-rebuild-1.glsl"
        assert copy.read_text(encoding="utf-8") == RED
        assert [w for w in b.build_warnings if "proj_a.toe" in w], b.build_warnings
        b, _ = _make(tmp_path, "proj_b.toe", _linked(_glsl(BLUE)))
        assert b.build_warnings == []
    else:
        assert (tmp_path / PIXEL).read_text(encoding="utf-8") == RED


def test_a_project_keeps_its_place_when_the_other_one_goes(tmp_path, packs):
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    _make(tmp_path, "proj_b.toe", _linked(_glsl(GREEN)))
    (tmp_path / "proj_a.toe").unlink()
    b, _ = _make(tmp_path, "proj_b.toe", _linked(_glsl(BLUE)))
    assert _link(tmp_path, "proj_b.toe") == OWN_B and b.build_warnings == []


@pytest.mark.parametrize("kind", ["toe", "tox"])
def test_the_folder_of_a_project_has_a_plain_name(tmp_path, packs, kind):
    """A project may be named as a file can be (ticket 209). The path goes into a parameter,
    so its folder has no space and no letter outside ASCII; two that come out alike are two."""
    names = ["My Show", "My.Show", "B\u00fchne"]
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    for n, name in enumerate(names):
        _make(tmp_path, f"{name}.{kind}", _linked(_glsl(_shader(f"{n},{n},{n},1"))))
    links = [_link(tmp_path, f"{name}.{kind}") for name in names]
    assert links == ["shaders/My_Show/glsl1_pixel.glsl", "shaders/My_Show-2/glsl1_pixel.glsl",
                     "shaders/B_hne/glsl1_pixel.glsl"]
    assert [_reads(tmp_path, f"{name}.{kind}") for name in names] == [
        _shader(f"{n},{n},{n},1") for n in range(3)]


@pytest.mark.parametrize("kind", ["toe", "tox"])
@pytest.mark.parametrize("how", STOPS)
def test_a_project_with_a_space_in_its_name_fails_and_builds_like_any_other(
        tmp_path, packs, kind, how):
    """Tickets 208 and 209 together: a linked "My Show", which in a .tox holds a component
    My_Show, beside another project's files. The guard goes by the file's name."""
    name = f"My Show.{kind}"
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    _make(tmp_path, name, _linked(_glsl(GREEN)))
    before = _held(tmp_path)
    assert name in before and "shaders/My_Show/glsl1_pixel.glsl" in before
    packs(how)
    if STOPS[how]:
        with pytest.raises(STOPS[how]):
            _make(tmp_path, name, _linked(_glsl(BLUE)))
    else:
        assert _make(tmp_path, name, _linked(_glsl(BLUE)))[1] is None
    assert _held(tmp_path) == before
    stand_in_tools.install(packs.patch)
    b, made = _make(tmp_path, name, _linked(_glsl(BLUE)))
    assert made == tmp_path / name
    assert b.build_warnings == []
    assert (_reads(tmp_path, "proj_a.toe"), _reads(tmp_path, name)) == (RED, BLUE)


def test_an_operator_without_text_gets_a_stub_and_not_the_other_projects_shader(tmp_path, packs):
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    _make(tmp_path, "proj_b.toe", _linked(_glsl()))
    dat = tmp_path / "proj_b.toe.dir/project1/glsl1_pixel"
    assert "file 0" not in dat.with_suffix(".parm").read_text(encoding="utf-8")   # no link
    assert RED.encode() not in dat.with_suffix(".text").read_bytes()
    # A file made by hand since, where the project's own would be, is left alone and named.
    (tmp_path / OWN_B).parent.mkdir(parents=True)
    (tmp_path / OWN_B).write_text("// mine\n", encoding="utf-8")
    b, _ = _make(tmp_path, "proj_b.toe", _linked(_glsl()))
    assert (tmp_path / OWN_B).read_text(encoding="utf-8") == "// mine\n"
    assert "file 0" not in dat.with_suffix(".parm").read_text(encoding="utf-8")
    assert len([w for w in b.build_warnings if OWN_B in w and "did NOT use it" in w]) == 1


def test_an_edit_of_the_other_project_on_disk_is_left_alone(tmp_path, packs):
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    (tmp_path / PIXEL).write_text("// edited for proj_a\n", encoding="utf-8")
    _make(tmp_path, "proj_b.toe", _linked(_glsl(RED)))
    assert _reads(tmp_path, "proj_a.toe") == "// edited for proj_a\n"
    assert _reads(tmp_path, "proj_b.toe") == RED


def test_a_project_that_embeds_its_text_now_holds_no_name(tmp_path, packs):
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    _make(tmp_path, "proj_a.toe", {"operators": [_glsl(RED)], "standalone": True})
    _make(tmp_path, "proj_b.toe", _linked(_glsl(GREEN)))
    assert _link(tmp_path, "proj_b.toe") == PIXEL


def test_a_record_of_an_older_version_holds_its_names(tmp_path, packs):
    """Records written before this change do not say what a project links now: every file
    they list counts."""
    _make(tmp_path, "proj_a.toe", _linked(_glsl(RED)))
    record = tmp_path / og.RECORD_NAME
    data = json.loads(record.read_text(encoding="utf-8"))
    record.write_text(json.dumps({"version": 1, "builds": data["builds"]}), encoding="utf-8")
    _make(tmp_path, "proj_b.toe", _linked(_glsl(GREEN)))
    assert (_reads(tmp_path, "proj_a.toe"), _reads(tmp_path, "proj_b.toe")) == (RED, GREEN)
