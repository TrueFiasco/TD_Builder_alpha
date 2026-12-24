"""Ticket 252: what a .toe or .tox holds is in expand_toe_file's answer, or the answer says
what it leaves out.

One block for each way something was lost: a wire into a component, a file with a long name,
two operators whose names differ only in capitals, a value of two lines, the byte 13, a
project at 59.94 frames a second, custom parameters. (The pieces of a long file are in
tests/unit/test_expand_full_parts.py.) TouchDesigner is not needed: the folders come from the
builder, and toeexpand is the stand-in where a packed file is read.
"""
import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

import mcp_server as srv  # noqa: E402
import paths  # noqa: E402
import stand_in_tools  # noqa: E402
from cli import td_fixture_pipeline as pipeline  # noqa: E402
from core import component_manifest  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from parsers.lossless_parser import parse_toe_lossless  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

NOISE = {"name": "noise1", "type": "noise", "family": "TOP"}


def _built(folder, *operators, connections=(), name="p"):
    """The unpacked folder of a component the builder made."""
    design = {"operators": list(operators), "connections": list(connections)}
    ToxBuilder(str(folder), verbose=False).build_tox(json.loads(json.dumps(design)), name)
    return Path(folder) / f"{name}.tox.dir"


def _ask(path, **more):
    answer = asyncio.run(srv.call_tool("expand_toe_file", {"toe_path": str(path), **more}))
    return json.loads(answer[0].text)


def _data(path, **more):
    answer = _ask(path, **more)
    assert answer["ok"] is True, answer
    return answer["data"]


def _op(path, op, **more):
    return next(o for o in _data(path, **more)["operators"] if o["path"] == op)


def _values(path, op):
    return {p["name"]: p["value"] for p in _op(path, op)["params"]}


def _drop(folder, rel):
    """Without one file and its line."""
    toc = folder.with_suffix(".toc")
    lines = toc.read_text().splitlines()
    (folder / rel).unlink()
    lines.remove(rel)
    toc.write_text("\n".join(lines) + "\n")


def _add(folder, rel, content, listed=None):
    """One more file in an unpacked folder, and its line in the list beside it."""
    target = folder / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    toc = folder.with_suffix(".toc")
    toc.write_bytes(toc.read_bytes().rstrip() + f"\n{listed or rel}\n".encode())


# --- a wire into a component -----------------------------------------------------------------

FX = {"name": "fx", "type": "base", "family": "COMP",
      "operators": [{"name": "in1", "type": "in", "family": "TOP"},
                    {"name": "in2", "type": "in", "family": "TOP"},
                    {"name": "out1", "type": "out", "family": "TOP"}],
      "connections": [{"from": "in1", "to": "out1"}]}
INTO = {"from": "/p/noise1", "to": "/p/fx", "source_output": 0, "target_input": 0,
        "in_op": "in1"}


@pytest.fixture
def wired(tmp_path):
    return _built(tmp_path, NOISE, FX, {"name": "null1", "type": "null", "family": "TOP"},
                  connections=[{"from": "noise1", "to": "fx/in1"}, {"from": "fx", "to": "null1"}])


def test_a_wire_into_a_component_is_listed_with_its_in_op(wired):
    data = _data(wired)
    assert INTO in data["connections"]
    assert data["connection_count"] == data["manifest"]["connection_count"] == 3
    assert [c for c in data["connections"] if "in_op" in c] == [INTO], "only there"
    assert INTO in _data(wired, component="/p/fx")["connections"], "seen from inside too"


def test_mode_full_lists_and_counts_the_same_wire(wired):
    data = _data(wired, mode="full")
    assert data["statistics"]["total_connections"] == len(data["connections"]) == 3
    into = [c for c in data["connections"] if c["target"] == "/p/fx"]
    assert [(c["source"], c["target_input"], c["in_op"]) for c in into] == [("/p/noise1", 0, "in1")]


def test_a_connector_without_a_wire_is_none(wired):
    """TouchDesigner writes a row for every In op; one nothing is wired to has the name ""."""
    (wired / "p" / "fx.network").write_text(
        '1\ncompinputs\n{\n0 \t""\n\tin1\n\tTOP\n1 \tnoise1\n\tin2\n\tTOP\n}\nend\n')
    into = [c for c in _data(wired)["connections"] if c["to"] == "/p/fx"]
    assert into == [{**INTO, "target_input": 1, "in_op": "in2"}]


def test_a_wire_from_inside_another_component_keeps_its_whole_path(tmp_path):
    second = {**FX, "name": "fy"}
    folder = _built(tmp_path, NOISE, FX, second, connections=[{"from": "fx", "to": "fy/in2"}])
    into = [c for c in _data(folder)["connections"] if c["to"] == "/p/fy"]
    assert [(c["from"], c["in_op"]) for c in into] == [("/p/fx/out1", "in2")]


@pytest.mark.requires_kb
def test_the_way_back_to_a_design_names_the_in_op(wired):
    from core.format_converter import FormatConverter
    back = FormatConverter().to_builder(parse_toe_lossless(wired, verbose=False))
    assert [(w["from"], w["to"]) for w in back["connections"]] == [("/noise1", "/fx/in1")]


# --- a file whose own name is long -----------------------------------------------------------

@pytest.fixture
def long_name(tmp_path, monkeypatch):
    """A packed component whose name, not its content, is too long for toeexpand."""
    tools = stand_in_tools.install(monkeypatch)
    inner = {"name": "colour_correction_and_output", "type": "base", "family": "COMP",
             "operators": [NOISE, {"name": "null1", "type": "null", "family": "TOP"}],
             "connections": [{"from": "noise1", "to": "null1"}]}
    outer = {"name": "content_layer_with_feedback", "type": "base", "family": "COMP",
             "operators": [inner]}
    folder = _built(tmp_path / "b", outer)
    stand_in_tools.collapse(folder.with_suffix(".toc"))
    short = tmp_path / "t"
    short.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(short))
    monkeypatch.setattr(paths, "resolve_td_tool", lambda name: name)

    def run(args, cwd=None, **_kw):
        code, said = tools.expand(Path(args[1]))
        return SimpleNamespace(returncode=code, stdout=b"", stderr=said.encode())

    monkeypatch.setattr(subprocess, "run", run)
    # Under its own name the deepest file is a few characters over the limit.
    room = stand_in_tools.LONGEST_PATH - len(str(short / "td_expand_12345678" / ".tox.dir"))
    deepest = "p/content_layer_with_feedback/colour_correction_and_output/noise1.n"
    named = folder.with_suffix("").with_name("n" * (room - len(deepest) + 8) + ".tox")
    folder.with_suffix("").rename(named)
    assert len(str(named)) < stand_in_tools.LONGEST_PATH
    return named


def test_a_file_with_a_long_name_is_read_whole(long_name):
    answer = _ask(long_name)
    assert "incomplete" not in answer, answer.get("incomplete")
    assert (answer["data"]["node_count"], answer["data"]["connection_count"]) == (5, 1)
    assert answer["data"]["project_name"] == long_name.stem, "its own name, not the copy's"
    full = _data(long_name, mode="full")
    assert full["metadata"]["project_name"] == long_name.stem
    assert not list(Path(tempfile.gettempdir()).iterdir()), "nothing stays behind"


def test_the_reading_of_a_component_file_finds_all_of_it_too(long_name):
    manifest = component_manifest.manifest_from_tox(str(long_name))["manifest"]
    assert manifest["operator_count"] == 5


def test_a_component_file_of_which_only_a_part_is_read_is_no_component(
        tmp_path, long_name, monkeypatch):
    """Its In and Out ops may be in the part that is missing, so nothing is made of it."""
    deepest = "p/content_layer_with_feedback/colour_correction_and_output/noise1.n"
    here = Path(tempfile.gettempdir())
    room = stand_in_tools.LONGEST_PATH - len(str(here / "d" / "tdb_12345678" / "p.tox.dir" / deepest))
    deep = here / ("d" * (room + 4))
    deep.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(deep))
    with pytest.raises(component_manifest.ComponentManifestError, match="Only a part") as e:
        component_manifest.manifest_from_tox(str(long_name))
    assert e.value.kind == "expand_failed" and long_name.name in str(e.value)
    assert not list(deep.iterdir())


# --- two operators whose names differ only in capitals ---------------------------------------

@pytest.fixture
def twins(tmp_path):
    """box holds Out1 and out1, as TouchDesigner lists and unpacks them."""
    folder = _built(tmp_path, {"name": "box", "type": "base", "family": "COMP", "operators": [
        {"name": "Out1", "type": "out", "family": "TOP"}]})
    if (folder / "p" / "box" / "Out1.parm").exists():
        _drop(folder, "p/box/Out1.parm")
    _add(folder, "p/box/out1.n.2", "TOP:out\ntile 0 0 130 90\nend\n", "p/box/out1.n 2")
    _add(folder, "p/box/out1.parm", "?\nlabel 0 second\n?\n")
    _add(folder, "p/box/Kit.n", "COMP:base\nend\n")
    _add(folder, "p/box/kit.n.2", "COMP:base\nend\n", "p/box/kit.n 2")
    _add(folder, "p/box/kit.network",
         "1\ncompinputs\n{\n0 \tout1\n\tin1\n\tTOP\n}\nend\n")
    return folder


def test_both_operators_are_there_each_with_its_own_values(twins):
    answer = _ask(twins)
    assert "incomplete" not in answer, answer.get("incomplete")
    assert {o["path"] for o in answer["data"]["operators"]} == {
        "/p", "/p/box", "/p/box/Out1", "/p/box/out1", "/p/box/Kit", "/p/box/kit"}
    assert _values(twins, "/p/box/out1") == {"label": "second"}
    assert "label" not in _values(twins, "/p/box/Out1"), "not the other one's"
    assert ("/p/box/out1", "/p/box/kit") in {
        (c["from"], c["to"]) for c in answer["data"]["connections"]}


def test_a_file_that_belongs_to_a_numbered_operator_is_attached_to_it(twins):
    _add(twins, "p/box/kit.cparm.2", "2\npages 0\n?\n", "p/box/kit.cparm 2")
    ops = {o["path"]: o for o in _data(twins, mode="full", component="/p/box")["operators"]}
    assert set(ops["/p/box/kit"]["extra_files"]) == {"network", "cparm"}
    assert ops["/p/box/Kit"]["extra_files"] == {}


def test_a_component_with_two_such_out_ops_offers_both(twins):
    """The build refused a wire from the second one: "Its out ops: ['Out1']"."""
    toc = twins.with_suffix(".toc")
    lines = toc.read_text().splitlines()
    toc.write_text("\n".join([lines[0], "box.n", *[ln[2:] for ln in lines if "/box/" in ln]]))
    (twins / "p" / "box.n").rename(twins / "box.n")
    (twins / "p" / "box").rename(twins / "box")
    manifest = component_manifest.manifest_from_tox(str(twins))["manifest"]
    assert [o["name"] for o in manifest["outputs"]] == ["Out1", "out1"]


# --- a value of two lines --------------------------------------------------------------------

@pytest.mark.requires_kb
def test_a_value_of_two_lines_is_read_to_its_closing_quote(tmp_path):
    folder = _built(tmp_path, {"name": "title", "type": "text", "family": "TOP",
                               "parameters": {"text": "x", "fontsizex": 40}})
    parm = folder / "p" / "title.parm"
    parm.write_bytes(b'?\ntext 0 "Main Stage\nDoors open at 8"\nfontsizex 0 40\n?\n')
    values = _values(folder, "/p/title")
    assert values == {"text": '"Main Stage\nDoors open at 8"', "fontsizex": "40"}


@pytest.mark.parametrize("line, value", [
    ('text 0 "never closed', '"never closed'),
    ("text 0 'tis", "'tis"),
    ('text 0 "ends with \\"', '"ends with \\"'),
])
def test_a_quote_that_never_closes_costs_no_other_line(tmp_path, line, value):
    folder = _built(tmp_path, {"name": "title", "type": "text", "family": "TOP"})
    (folder / "p" / "title.parm").write_bytes(
        f"?\n{line}\nfontsizex 0 40\nfont 0 'Some Font'\ntop 49 0 op('a').x\n?\n".encode())
    values = _values(folder, "/p/title") if (folder / "p" / "title.parm").exists() else {}
    assert values["text"] == value
    assert (values["fontsizex"], values["font"], values["top"]) == ("40", "'Some Font'", "op('a').x")


def test_an_expression_beside_a_constant_of_two_lines(tmp_path):
    folder = _built(tmp_path, NOISE)
    (folder / "p" / "noise1.parm").write_bytes(b"?\nseed 49 \"a b\nc\" me.time.frame\n?\n")
    folder.with_suffix(".toc").write_text("# 4 0 0 0 1\n.build\np.n\np/noise1.n\np/noise1.parm\n")
    assert _op(folder, "/p/noise1")["params"] == [
        {"name": "seed", "value": "me.time.frame", "mode": "expression"}]
    full = _op(folder, "/p/noise1", mode="full")["parameters"]["seed"]
    assert (full["value"], full["expression"]) == ('"a b\nc"', "me.time.frame")


@pytest.mark.requires_kb
def test_other_marks_that_look_like_a_line_end_are_text(tmp_path):
    folder = _built(tmp_path, {"name": "title", "type": "text", "family": "TOP",
                               "parameters": {"text": "x"}})
    text = '"one\u2028two three four\u0085five six seven"'
    (folder / "p" / "title.parm").write_bytes(f"?\ntext 0 {text}\n?\n".encode("utf-8"))
    assert _values(folder, "/p/title") == {"text": text}


def test_a_comment_and_a_name_of_two_lines_do_not_stop_the_reading(tmp_path):
    folder = _built(tmp_path, NOISE)
    (folder / "p" / "noise1.n").write_bytes(
        b'TOP:noise\ntile 10 20 130 90\ncomment "for the show\ncolor grading\ntile it"\n'
        b'exports\n{\n"first name\nwith a break"\nsecond\n}\nend\n')
    answer = _ask(folder, mode="full")
    assert answer["ok"] is True and "incomplete" not in answer, answer
    noise = next(o for o in answer["data"]["operators"] if o["path"] == "/p/noise1")
    assert noise["position"]["tile"] == [10, 20, 130, 90] and "color" not in noise["custom_data"]
    assert noise["custom_data"]["exports"] == ['"first name\nwith a break"', "second"]


def test_a_line_the_reader_cannot_take_in_is_named(tmp_path):
    folder = _built(tmp_path, NOISE, {"name": "null1", "type": "null", "family": "TOP"})
    (folder / "p" / "noise1.n").write_bytes(b"TOP:noise\ntile here and there\nend\n")
    (folder / "p" / "null1.n").write_bytes(b"TOP:null\ninputs\n{\nfirst\tnoise1\n}\nend\n")
    answer = _ask(folder)
    assert answer["ok"] is True and answer["data"]["node_count"] == 3
    said = answer["incomplete"]
    assert "p/noise1.n" in said and "tile here and there" in said
    assert "p/null1.n" in said and "first" in said and "2 lines" in said


LONG = "x" * 40_000


@pytest.mark.parametrize("more", [{}, {"component": "/p/box"}], ids=["summary", "component"])
@pytest.mark.parametrize("line, named", [(f"zz {LONG}", "zz xxx"), (LONG, "xxx")],
                         ids=["a long word", "nothing else"])
def test_a_damaged_custom_parameter_is_named_by_its_beginning(tmp_path, line, named, more):
    """Its first three words came whole, and the answer had 41,273 bytes instead of the
    24,576 it may have."""
    folder = _built(tmp_path, {"name": "box", "type": "base", "family": "COMP"})
    _add(folder, "p/box.cparm", f"?\npages 0 Controls\n{line}\n?\n")
    text = asyncio.run(srv.call_tool("expand_toe_file", {"toe_path": str(folder), **more}))[0].text
    assert len(text.encode()) <= srv.ANSWER_MAX_BYTES
    said = json.loads(text)["incomplete"]
    assert named in said and "p/box.cparm" in said and len(said) < 400


def test_the_tool_says_what_incomplete_and_in_op_mean():
    """The skill explains both; a client without it has the tool's own text alone."""
    tool = next(t for t in asyncio.run(srv.list_tools()) if t.name == "expand_toe_file")
    assert "`incomplete`" in tool.description and "`in_op`" in tool.description


# --- the byte 13 -----------------------------------------------------------------------------

THIRTEEN = [
    {"name": "t", "type": "table", "family": "DAT", "rows": [[f"r{i}", str(i)] for i in range(13)]},
    {"name": "code", "type": "text", "family": "DAT", "text": "print('ok!!')"},
    {"name": "crlf", "type": "text", "family": "DAT", "text": "one\r\ntwo\r\n"}]


def test_lengths_and_line_ends_are_read_as_they_are(tmp_path):
    folder = _built(tmp_path, *THIRTEEN)
    files = _data(folder, mode="full")["lossless_data"]["raw_files"]
    for name in ("t.table", "code.text", "crlf.text"):
        written = (folder / "p" / name).read_bytes()
        assert b"\r" in written and not files[f"p/{name}"]["is_binary"]
        assert files[f"p/{name}"]["content"].encode("utf-8") == written, name


def _pipeline(monkeypatch, packed, out):
    monkeypatch.setattr(pipeline, "_find_td_tool", lambda name: Path(name.partition(".")[0]))

    def run(args, cwd=None, **kw):
        code, said = getattr(stand_in_tools, {"toeexpand": "expand", "toecollapse": "collapse"}[
            Path(args[0]).name])(Path(args[1]))
        return SimpleNamespace(returncode=code, stdout=b"", stderr=said.encode())

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(sys, "argv", ["td_fixture_pipeline.py", str(packed), "--out", str(out)])
    return pipeline.main()


def _files(folder):
    return {f.relative_to(folder).as_posix(): f.read_bytes()
            for f in folder.rglob("*") if f.is_file()}


@pytest.mark.requires_kb
def test_the_way_there_and_back_gives_the_same_bytes(tmp_path, monkeypatch):
    folder = _built(tmp_path, *THIRTEEN)
    stand_in_tools.collapse(folder.with_suffix(".toc"))
    out = tmp_path / "out"
    assert _pipeline(monkeypatch, folder.with_suffix(""), out) == 0
    assert _files(out / "p.rebuilt.tox.dir") == _files(folder)


def test_the_check_of_the_way_back_sees_a_changed_byte(tmp_path):
    """It compared the written files with the text the reader had already changed."""
    folder = _built(tmp_path, *THIRTEEN)
    network = parse_toe_lossless(folder, verbose=False)
    pipeline._verify_lossless_roundtrip(network, folder, tmp_path)
    file = network.lossless_data.raw_files["p/crlf.text"]
    file["content"] = file["content"].replace("\r\n", "\n")
    with pytest.raises(AssertionError, match="p/crlf.text"):
        pipeline._verify_lossless_roundtrip(network, folder, tmp_path)


def test_the_pipeline_stops_at_a_file_it_read_only_in_part(tmp_path, monkeypatch, capsys):
    folder = _built(tmp_path, NOISE)
    stand_in_tools.collapse(folder.with_suffix(".toc"))
    monkeypatch.setattr(stand_in_tools, "LONGEST_PATH", len(str(tmp_path / "out/p.tox.dir/p.n")))
    assert _pipeline(monkeypatch, folder.with_suffix(""), tmp_path / "out") != 0
    assert "Only a part of 'p.tox' was read" in capsys.readouterr().err
    assert not (tmp_path / "out" / "p.rebuilt.tox").exists()


# --- the project's own numbers and list ------------------------------------------------------

@pytest.mark.parametrize("written, read", [
    ("59.94", 59.94), ("29.97", 29.97), ("60.0", 60), ("60", 60), ("24", 24)])
def test_a_frame_rate_may_have_a_fraction(tmp_path, written, read):
    folder = _built(tmp_path, NOISE)
    _add(folder, ".start", f"cookrate {written}\nrealtime on\n")
    rate = _data(folder, mode="full")["metadata"]["cookrate"]
    assert rate == read and type(rate) is type(read)


def test_a_frame_rate_that_is_no_number_is_named(tmp_path):
    folder = _built(tmp_path, NOISE)
    _add(folder, ".start", "cookrate fast\nrealtime on\n")
    assert "cookrate fast" in _ask(folder)["incomplete"]


def test_the_list_of_another_project_is_not_taken(tmp_path):
    folder = _built(tmp_path, NOISE)
    folder.with_suffix(".toc").rename(tmp_path / "other.tox.toc")
    answer = _ask(folder)
    assert answer["ok"] is False and "p.tox.toc" in answer["error"]["message"]


def test_a_dot_and_an_n_in_a_name_are_no_ending(tmp_path):
    folder = _built(tmp_path, NOISE)
    _add(folder, "glow.new/noise1.n", "TOP:noise\nend\n")
    _add(folder, "glow.new/noise1.parm", "?\nperiod 0 2\n?\n")
    assert _values(folder, "/glow.new/noise1") == {"period": "2"}


# --- custom parameters -----------------------------------------------------------------------

CTL = {"name": "ctl", "type": "base", "family": "COMP", "customPars": [
    {"name": "Speed", "type": "Float", "default": 1.0, "min": 0, "max": 5, "page": "Motion"},
    {"name": "Tint", "type": "RGB", "default": [1, 0, 0], "page": "Look"},
    {"name": "Mode", "type": "Menu", "menuNames": ["slow", "fast"],
     "menuLabels": ["Slow", "Fast"], "default": "slow", "page": "Look"},
    {"name": "Steps", "type": "Int", "size": 2, "default": [1, 2], "page": "Look"}]}
LISTED = [{"name": "Speed", "type": "float", "page": "Motion"},
          {"name": "Tint", "type": "rgb", "page": "Look"},
          {"name": "Mode", "type": "menu", "page": "Look"},
          {"name": "Steps", "type": "int", "size": 2, "page": "Look"}]


def test_the_summary_says_how_many_custom_parameters_there_are(tmp_path):
    folder = _built(tmp_path, CTL, NOISE)
    assert _op(folder, "/p/ctl")["custom_param_count"] == 4
    assert "custom_param_count" not in _op(folder, "/p/noise1")
    assert "custom_params" not in _data(folder), "the list belongs to one component"


def test_opening_the_component_lists_them_with_type_and_page(tmp_path):
    folder = _built(tmp_path, CTL, NOISE)
    assert _data(folder, component="/p/ctl")["custom_params"] == LISTED
    assert "custom_params" not in _data(folder, component="/p/noise1")


@pytest.mark.requires_kb
def test_a_changed_custom_parameter_does_not_look_like_a_built_in_one(tmp_path):
    folder = _built(tmp_path, {**CTL, "parameters": {"Speed": 2.5, "Tint": [0, 1, 0], "w": 300}})
    marked = {p["name"]: p.get("custom", False) for p in _op(folder, "/p/ctl")["params"]}
    assert marked["Speed"] is True and marked["Tintg"] is True and marked["w"] is False


def test_a_help_text_of_two_lines_is_one_parameter(tmp_path):
    folder = _built(tmp_path, {**CTL, "customPars": [
        {**CTL["customPars"][0], "help": "first second third"}]})
    cparm = folder / "p" / "ctl.cparm"
    cparm.write_bytes(cparm.read_bytes().replace(b"first second", b"first\nsecond"))
    assert b"first\nsecond" in cparm.read_bytes()
    assert _op(folder, "/p/ctl")["custom_param_count"] == 1
    assert _data(folder, component="/p/ctl")["custom_params"] == LISTED[:1]


def test_the_overview_of_a_large_project_has_the_numbers_and_fits(tmp_path, monkeypatch):
    folder = _built(tmp_path, CTL, *[{**NOISE, "name": f"noise{i}"} for i in range(60)])
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 4 * 1024)
    answer = asyncio.run(srv.call_tool("expand_toe_file", {"toe_path": str(folder)}))[0].text
    assert len(answer.encode()) <= 4 * 1024
    data = json.loads(answer)["data"]
    assert "_truncated" in data
    assert {c["path"]: c.get("custom_param_count") for c in data["component_tree"]} == {
        "/p": None, "/p/ctl": 4}


def test_a_list_that_does_not_fit_says_how_many_it_leaves_out(tmp_path, monkeypatch):
    many = [{"name": f"Par{i}", "type": "Float", "page": "Controls"} for i in range(200)]
    folder = _built(tmp_path, {**CTL, "customPars": many})
    monkeypatch.setattr(srv, "ANSWER_MAX_BYTES", 6 * 1024)
    answer = asyncio.run(srv.call_tool(
        "expand_toe_file", {"toe_path": str(folder), "component": "/p/ctl"}))[0].text
    assert len(answer.encode()) <= 6 * 1024
    data = json.loads(answer)["data"]
    shown = data["custom_params"]
    assert 0 < len(shown) < 200 and shown[0]["name"] == "Par0"
    assert data["_truncated"]["custom_params_omitted"] == 200 - len(shown)
    assert "p/ctl.cparm" in data["_truncated"]["hint"]
    assert data["operators"][0]["custom_param_count"] == 200
