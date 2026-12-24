"""Ticket 186: td_convert converts a design whole, or refuses it and names the parts.

The canonical form is a table of top-level operators (type, path, flags, position, the
values under ``params``) and the wires between them. Builder to canonical dropped every
other part of a design without a word, and the command line ended with 0: containers with
all inside them, ``parameters``, expressions, shader text, table rows.

Now ``FormatConverter.convert``, which the tool and the command line both ask, refuses such
a design in one answer that names each part with the nodes that have it and, where the
form has a place for it, how to write it there. What it refuses is everything it does not
carry, so a key the build learns later is refused too, and never dropped. td_validate reads
a design with the same class and is not touched.
"""
import asyncio
import contextlib
import copy
import io
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


FRAG = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"
INSIDE = {"operators": [_op("n1"), _op("out1", "out")],
          "connections": [{"from": "n1", "to": "out1"}]}

# A part of a design the conversion dropped -> (the design, what the refusal says of it).
# The first five are the rows of the ticket's table.
LOST = {
    "a value under parameters": (
        {"operators": [_op("t1", "text", parameters={"text": "hello"})]},
        ['"parameters" (t1)', '"params"']),
    "expressions of an operator": (
        {"operators": [_op("n1", expressions={"tx": "absTime.seconds"})]},
        ['"expressions" (n1)', '{"expr": "absTime.seconds"}']),
    "shader text": (
        {"operators": [_op("g1", "glsl", pixel_shader=FRAG)]}, ['"pixel_shader" (g1)']),
    "a container and what is inside it": (
        {"operators": [_op("n1")], "containers": [{"name": "c", **INSIDE}]},
        ['"containers" (c)']),
    "a wire out of a container": (
        {"operators": [_op("l1", "level")], "containers": [{"name": "c", **INSIDE}],
         "connections": [{"from": "c/out1", "to": "l1"}]}, ['"containers" (c)']),
    "operators inside a component": (
        {"operators": [_op("b1", "base", "COMP", **INSIDE)]},
        ['"operators" (b1)', '"connections" (b1)']),
    "operators under children": (
        {"operators": [_op("b1", "base", "COMP", children=[_op("n1")])]}, ['"children" (b1)']),
    "expressions listed apart": (
        {"operators": [_op("n1")], "expressions": [
            {"operator": "n1", "parameter": "tx", "expression": "absTime.seconds"}]},
        ['"expressions" of the design']),
    "rows listed apart": (
        {"operators": [_op("t", "table", "DAT")], "table_data": {"t": [["a"]]}},
        ['"table_data" of the design']),
    "text of a DAT": ({"operators": [_op("t", "text", "DAT", text="hi")]}, ['"text" (t)']),
    "a palette component": (
        {"operators": [{"name": "fx", "palette": "bloom"}]}, ['"palette" (fx)']),
    "a component file": (
        {"operators": [_op("fx", "base", "COMP", external_tox="fx.tox")]},
        ['"external_tox" (fx)']),
    "custom parameters": (
        {"operators": [_op("b1", "base", "COMP", customPars=[{"name": "Speed"}])]},
        ['"customPars" (b1)']),
    "the parent it is in": (
        {"operators": [_op("b1", "base", "COMP"), _op("n1", parent="b1")]},
        ['"parent" (n1)', '"path": "/project1/b1/n1"']),
    "what is inside a component, in an entry that only names it": (
        {"operators": [_op("b2", "base", "COMP"), _op("n2")],
         "containers": [{"parent": "b2", "operators": [_op("n3")]}]}, ['"containers" (b2)']),
    "a position given as a list": (
        {"operators": [_op("n1", position=[200, 100])]},
        ['"position" (n1)', '{"tile": [200, 100]}']),
    "a flag the form is not given": (
        {"operators": [_op("n1", flags={"display": True, "viewer": True})]},
        ['"flags" viewer (n1)']),
    "linked files": ({"operators": [_op("n1")], "standalone": False},
                     ['"standalone" of the design']),
    "the project's name": ({"operators": [_op("n1")], "project": "show"},
                           ['"project" of the design', '"meta": {"project_name": "show"}']),
    "an operator with no type, which the build makes a null": (
        {"operators": [{"name": "g", "family": "TOP"}]}, ['the type (g)', '"type": "TOP:null"']),
    "a key nobody knows": ({"operators": [_op("n1", paramters={"seed": 2})]},
                           ['"paramters" (n1)']),
}
# Everything the form carries, and what only remarks on a design
WHOLE = {
    "meta": {"project_name": "show", "mode": "tox", "root_comp": "show"},
    "operators": [
        _op("n1", flags={"display": True, "bypass": True}, position={"tile": [200, 100, 130, 90]},
            params={"seed": 2, "tx": {"expr": "absTime.seconds"}, "type": {"raw": "Word"}}),
        _op("c1", "composite", params={"operand": "over"},
            inputs=[{"index": 1, "src": "n1"}], comment="a remark", role="mix"),
        {"name": "n2", "type": "TOP:noise", "text": "", "uniforms": [], "_seen": 1},
    ],
    "connections": [{"from": "n2", "to": "c1", "to_input": 0, "reason": "a remark"}],
    "containers": [], "notes": "why it is so",
}


def _tool(server, design, source="builder", target="canonical"):
    return json.loads(asyncio.run(server.call_tool("td_convert", {
        "network": copy.deepcopy(design), "source_layer": source,
        "target_layer": target}))[0].text)


def _command(tmp_path, monkeypatch, design, *more, source="builder", target="canonical"):
    """(exit code, stdout, stderr, whether it wrote its --output) of the command line."""
    from cli import td_convert
    given, out = tmp_path / "design.json", tmp_path / "out.json"
    given.write_text(json.dumps(design), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["td_convert", str(given), "--from", source,
                                      "--to", target, *more])
    said, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(err):
        code = td_convert.main()
    return code, said.getvalue(), err.getvalue(), out.exists()


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(LOST))
def test_a_design_the_form_cannot_hold_is_refused_and_its_parts_named(server, case):
    design, words = LOST[case]
    given = copy.deepcopy(design)
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(design, "builder", "canonical")
    for word in words:
        assert word in str(refused.value)
    assert design == given
    answer = _tool(server, design)
    assert list(answer) == ["error"]
    assert answer["error"] == f"Conversion error: {refused.value}"


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(LOST)[:5])
def test_the_command_line_refuses_it_with_its_exit_code(case, tmp_path, monkeypatch):
    design, words = LOST[case]
    for more in ((), ("--output", str(tmp_path / "out.json"))):
        code, said, err, wrote = _command(tmp_path, monkeypatch, design, *more)
        assert (code, said, wrote) == (2, "", False)
        assert all(word in err for word in words)
        assert "Traceback" not in err       # a refusal, not a fault


@pytest.mark.requires_kb
def test_one_answer_names_every_part_with_the_nodes_that_have_it():
    many = [_op(f"n{i}", parameters={"seed": i}) for i in range(9)]
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(
            {"operators": many + [_op("g1", "glsl", pixel_shader=FRAG)],
             "containers": [{"name": "c", **INSIDE}]}, "builder", "canonical")
    said = str(refused.value)
    assert '"parameters" (n0, n1, n2, n3, n4 and 4 more)' in said
    assert '"pixel_shader" (g1)' in said and '"containers" (c)' in said
    # and nothing that is not lost: the type of a component is its file's business
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(LOST["a palette component"][0], "builder", "canonical")
    assert "the type" not in str(refused.value)


@pytest.mark.requires_kb
def test_a_design_the_form_holds_comes_back_whole(server):
    converter = FormatConverter()
    canonical = json.loads(json.dumps(converter.convert(WHOLE, "builder", "canonical")))
    back = json.loads(json.dumps(converter.convert(canonical, "canonical", "builder")))
    assert _tool(server, WHOLE) == canonical
    assert _tool(server, canonical, "canonical", "builder") == back
    assert back["meta"] == WHOLE["meta"]
    was, now = reader.read(WHOLE), reader.read(back)
    assert [(n.name, n.token, n.params) for n in now.walk()] == \
        [(n.name, n.token, n.params) for n in was.walk()]
    n1 = back["operators"][0]
    assert {k for k, v in n1["flags"].items() if v} == {"display", "bypass"}
    assert n1["position"]["tile"] == [200, 100, 130, 90]
    wires = [(c.source, c.target, c.target_input) for d in (WHOLE, back)
             for c in converter.from_builder(d).connections]
    assert sorted(wires[:2]) == sorted(wires[2:]) and len(wires) == 4
    # and what it gives back it takes again
    assert converter.convert(back, "builder", "canonical") == canonical


@pytest.mark.requires_kb
def test_a_design_converted_to_its_own_form_is_given_back_as_it_is(server):
    design = LOST["a container and what is inside it"][0]
    assert _tool(server, design, "builder", "builder") == design


@pytest.mark.requires_kb
def test_a_design_in_its_wrapper_is_judged_by_what_is_inside():
    converter = FormatConverter()
    assert converter.convert({"network_design": WHOLE}, "builder", "canonical") == \
        converter.convert(WHOLE, "builder", "canonical")
    with pytest.raises(DesignError, match='"parameters" \\(t1\\)'):
        converter.convert({"network_design": LOST["a value under parameters"][0]},
                          "builder", "canonical")


# ---------------------------------------------------------------------------
# Ticket 239: what comes back builds the same files
# ---------------------------------------------------------------------------
A, C = _op("a"), _op("c", "composite")
G, S = _op("g", "glsl"), _op("s", "null", "DAT")


def _wired(src, dst, *ops, **more):
    return {**more, "operators": list(ops or (A, C)), "connections": [{"from": src, "to": dst}]}


def _filled(name):
    """A component that TouchDesigner fills from a file, so that a wire may name its ``out1``:
    from an empty one it is refused (ticket 236)."""
    return _op(name, "base", "COMP", params={"externaltox": "x.tox"})


# Designs that build. The first three are the ticket's.
BUILDS = {
    "the root at the source": _wired("project1/a", "c"),
    "the root at the target": _wired("a", "project1/c"),
    "a path that ends with another name": {"operators": [_op("n", path="/project1/m")]},
    "... and a wire from the name": _wired("n", "c", _op("n", path="/project1/m"), C),
    "the root at both ends": _wired("/project1/a", "project1/c"),
    "the root in front of a connector": _wired("project1/a/out1", "project1/c/in2"),
    "the root in front of a helper DAT": _wired("project1/g_info", "s", G, S),
    "the root in inputs, at a path": {"operators": [
        A, _op("c", "composite", path="/project1/c", inputs=["project1/a"])]},
    "a design with a root of its own": _wired("project1/a", "c", meta={"root_comp": "show"}),
    "... that wires a helper DAT": _wired("g_info", "s", G, S, meta={"root_comp": "show"}),
    "... whose paths begin with it": _wired(
        "a", "c", _op("a", path="/show/a"), _op("c", "composite", path="/show/c"),
        meta={"root_comp": "show"}),
    "an operator called project1": _wired("project1/out1", "c", _op("project1"), C),
    "... beside a helper DAT": _wired("g_info", "s", G, S, _op("project1")),
    "... beside operators with a path": _wired(
        "a", "c", _op("a", path="/project1/a"), _op("c", "composite", path="/project1/c"),
        _op("project1")),
    # a component is not an ordinary operator: its wires keep the connector they name
    "a component called project1": _wired("/project1/out1", "c", _filled("project1"), C),
    "... without the slash": _wired("project1/out1", "c", _filled("project1"), C),
    "... in inputs": {"operators": [
        _filled("project1"), _op("c", "composite", inputs=["/project1/out1"])]},
    "... in inputs, beside an operator with that path": {"operators": [
        _filled("project1"), _op("out1", path="/project1/out1"),
        _op("c", "composite", inputs=["/project1/out1"])]},
    "a component called like the design's own root": _wired(
        "/show/out1", "c", _filled("show"), C, meta={"root_comp": "show"}),
    "an operator called project1, another root, and paths": _wired(
        "a", "c", _op("a", path="/project1/a"), _op("c", "composite", path="/project1/c"),
        _op("project1"), meta={"root_comp": "show"}),
    "a path that is no path": _wired("a", "c", _op("a", path=5), C),
}


def _built(design, folder, tox):
    """{file: its bytes} of the unpacked folder a build of ``design`` writes."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    folder.mkdir()
    if tox:
        ToxBuilder(str(folder), verbose=False).build_tox(copy.deepcopy(design), "p")
    else:
        ToeBuilderBridge(folder, verbose=False).build_from_design(copy.deepcopy(design), "p")
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in folder.rglob("*") if p.is_file()}


def _there_and_back(design):
    converter = FormatConverter()
    canonical = json.loads(json.dumps(converter.convert(design, "builder", "canonical")))
    back = json.loads(json.dumps(converter.convert(canonical, "canonical", "builder")))
    assert json.loads(json.dumps(converter.convert(back, "builder", "canonical"))) == canonical
    return back


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("case", list(BUILDS))
def test_what_comes_back_builds_the_same_files(case, tox, tmp_path):
    design = BUILDS[case]
    was = _built(design, tmp_path / "was", tox)
    assert len(was) > 4
    assert _built(_there_and_back(design), tmp_path / "now", tox) == was


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
def test_a_wire_that_names_nothing_still_names_nothing(tmp_path):
    """The name counts, so a wire from the path's own last part is refused before and after."""
    design = _wired("m", "c", _op("n", path="/project1/m"), C)
    for n, one in enumerate((design, _there_and_back(design))):
        with pytest.raises(ValueError, match="the source 'm' names no operator"):
            _built(one, tmp_path / str(n), False)
    # the build knows the root as project1 only, whatever root_comp says
    design = {"meta": {"root_comp": "show"},
              "operators": [A, _op("c", "composite", inputs=["show/a"])]}
    for n, one in enumerate((design, _there_and_back(design))):
        with pytest.raises(ValueError, match="the source 'show' names no operator"):
            _built(one, tmp_path / f"show{n}", False)
    # an operator is called project1, so the path goes into it and finds nothing there
    design = _wired("/project1/project1", "c", _op("project1"), C)
    for n, one in enumerate((design, _there_and_back(design))):
        with pytest.raises(ValueError, match="the source 'project1/project1' names no operator"):
            _built(one, tmp_path / f"project{n}", False)


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
def test_a_path_into_another_component_is_converted(tmp_path):
    """It was refused, because a build put the operator at the top level (ticket 266). ``k`` has
    a path that ends in another name: it keeps its name, and stands in the component."""
    design = {"operators": [_op("b", "base", "COMP"), _op("n", path="/project1/b/n"),
                            _op("k", path="/project1/b/m")]}
    there, back = (_built(one, tmp_path / f"build{n}", False)
                   for n, one in enumerate((design, _there_and_back(design))))
    assert there == back
    assert {"p.toe.dir/project1/b/n.n", "p.toe.dir/project1/b/k.n"} <= set(there)


def test_one_rule_takes_the_root_off():
    from core import wires
    assert wires.below_root(["project1", "a"], {"a"}) == ["a"]
    assert wires.below_root(["project1", "a"], {"a", "project1"}) == ["project1", "a"]
    assert wires.below_root(["project1"], ()) == ["project1"]
    assert wires.below_root(["box", "a"], {"a"}, "outer/box") == ["a"]
    assert wires.below_root(["project1", "a"], {"a"}, "outer/box") == ["project1", "a"]


# ---------------------------------------------------------------------------
# Ticket 293: a canonical file is converted whole, or refused, in this direction too
# ---------------------------------------------------------------------------
def _file(*operators, wires=(), root="project1"):
    """A canonical file with ``operators`` as (path, parent, name, family, type)."""
    table = []

    def at(text):
        if text not in table:
            table.append(text)
        return table.index(text)

    nodes = [[*map(at, five), None, None, 0, {}] for five in operators]
    wires = [{"from": at(a), "to": at(b), "to_input": 0} for a, b in wires]
    return {"format_version": "2.0.0", "format_layer": "canonical",
            "metadata": {"project_name": "p", "mode": "toe", "root_comp": root},
            "string_table": table, "compressed_nodes": nodes, "connections": wires}


BOX = ("/project1/b", "/project1", "b", "COMP", "base")
IN_BOX = (("/project1/b/n", "/project1/b", "n", "TOP", "noise"),
          ("/project1/b/m", "/project1/b", "m", "TOP", "null"))
FLAT = (("/project1/n", "/project1", "n", "TOP", "noise"),
        ("/project1/m", "/project1", "m", "TOP", "null"))
INTO = '"path" into another component (n at /project1/b/n, m at /project1/b/m)'

# Files whose design would build something else than the file says. The first two are the
# ticket's; the others were found beside them.
NOT_FLAT = {
    # (one the file lists is built with them in it: ticket 266)
    "operators inside a component that is not in the file": (
        _file(*IN_BOX), [INTO, "does not list as a component"]),
    "... that is no component": (
        _file(("/project1/b", "/project1", "b", "TOP", "noise"), *IN_BOX), [INTO]),
    "... of a root of its own": (
        _file(("/show/b/n", "/show/b", "n", "TOP", "noise"), root="show"), ["n at /show/b/n"]),
    "... that only the parent names": (
        _file(BOX, ("/project1/n", "/project1/b", "n", "TOP", "noise")),
        ['"parent" into another component (n in /project1/b)']),
    "a root that is not the file's": (
        _file(("/show/n", "/show", "n", "TOP", "noise")), ["n at /show/n"]),
    # the wire leaves the noise, which a build calls n; m is the ramp there
    "a name that is not the end of the path": (
        _file(("/project1/m", "/project1", "n", "TOP", "noise"),
              ("/project1/n", "/project1", "m", "TOP", "ramp"),
              ("/project1/k", "/project1", "k", "TOP", "null"),
              wires=[("/project1/m", "/project1/k")]),
        ["n at /project1/m, m at /project1/n", 'the end of its "path"']),
    "the root as an operator": (
        _file(("/project1", "/", "project1", "COMP", "base"), *FLAT),
        ["project1 at /project1", "leave it out"]),
    "... that only the parents name": (
        _file(("/project1", "", "project1", "COMP", "base"),
              *((name, "/project1", name, *more) for _, _, name, *more in FLAT)),
        ["project1 at /project1", "leave it out"]),
    "what is above the root": (
        _file(("/", "", "top", "COMP", "base"), *FLAT), ["top at /", "leave it out"]),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(NOT_FLAT))
def test_a_file_a_design_cannot_say_is_refused_and_its_operators_named(
        server, case, tmp_path, monkeypatch):
    given, words = NOT_FLAT[case]
    was = copy.deepcopy(given)
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(given, "canonical", "builder")
    said = str(refused.value)
    assert all(word in said for word in words), said
    assert given == was
    assert _tool(server, given, "canonical", "builder") == {"error": f"Conversion error: {said}"}
    for more in ((), ("--output", str(tmp_path / "out.json"))):
        code, out, err, wrote = _command(
            tmp_path, monkeypatch, given, *more, source="canonical", target="builder")
        assert (code, out, wrote) == (2, "", False)
        assert said in err and "Traceback" not in err


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@pytest.mark.parametrize("given", [
    _file(*FLAT, wires=[("/project1/n", "/project1/m")]),
    _file(*((path, "", *more) for path, _, *more in FLAT)),
    _file(*((f"/{name}", "", name, *more) for _, _, name, *more in FLAT), wires=[("/n", "/m")]),
    _file(*((name, "/project1", name, *more) for _, _, name, *more in FLAT)),
    _file(*((f"/show/{name}", "/show", name, *more) for _, _, name, *more in FLAT),
          wires=[("/show/n", "/show/m")], root="show"),
], ids=["path and parent", "no parent", "no root", "a relative path", "another root"])
def test_a_file_of_top_level_operators_is_read_as_before(given, tmp_path):
    design = FormatConverter().convert(given, "canonical", "builder")
    files = _built(design, tmp_path / "out", False)
    assert {name for name in files if name.count("/") == 2 and name.endswith(".n")} == \
        {"p.toe.dir/project1/n.n", "p.toe.dir/project1/m.n"}
    wires = files["p.toe.dir/project1/m.n"].count(b"inputs")
    assert wires == (1 if given["connections"] else 0)


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
@pytest.mark.parametrize("root", ["project1", "show"])
def test_a_file_with_a_component_is_built_with_what_is_in_it(tmp_path, root):
    """A build put them at the top level (ticket 293) until it read a "path" (ticket 266)."""
    file = json.loads(json.dumps(_file(
        BOX, *IN_BOX, wires=[("/project1/b/n", "/project1/b/m")], root=root)).replace(
            "/project1", f"/{root}"))
    files = _built(FormatConverter().convert(file, "canonical", "builder"), tmp_path / "build", False)
    assert {"p.toe.dir/project1/b/n.n", "p.toe.dir/project1/b/m.n"} <= set(files)
    assert b"inputs" in files["p.toe.dir/project1/b/m.n"]


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
def test_the_advice_followed_builds_what_the_file_says(tmp_path):
    with pytest.raises(DesignError, match='each of these in the "operators" of its component'):
        FormatConverter().convert(
            NOT_FLAT["operators inside a component that is not in the file"][0],
            "canonical", "builder")
    files = _built({"operators": [_op("b", "base", "COMP", operators=[
        _op("n"), _op("m", "null")])]}, tmp_path / "nested", False)
    assert {"p.toe.dir/project1/b/n.n", "p.toe.dir/project1/b/m.n"} <= set(files)
    # and the root left out
    root, *rest = NOT_FLAT["the root as an operator"][0]["compressed_nodes"]
    design = FormatConverter().convert(
        dict(NOT_FLAT["the root as an operator"][0], compressed_nodes=rest),
        "canonical", "builder")
    assert [o["name"] for o in design["operators"]] == ["n", "m"]


@pytest.mark.requires_kb
def test_an_operator_called_like_the_root_is_not_written_as_the_root():
    """"/project1" beside "/project1/a" is a file that lists its root. The design had an
    operator of that name in the root, so the file says "/project1/project1"."""
    for root in ("project1", "show"):
        for called in {"project1", root}:
            design = {"meta": {"root_comp": root}, "operators": [
                _op(called), _op("a", path=f"/{called}/a")]}
            file = FormatConverter().convert(design, "builder", "canonical")
            paths = [file["string_table"][node[0]] for node in file["compressed_nodes"]]
            assert paths == [f"/{root}/{called}", f"/{called}/a"]
            # in the file only: td_validate reads a design by the same class, and as before
            assert FormatConverter().from_builder(design).operators[0].path == f"/{called}"
            _there_and_back(design)
