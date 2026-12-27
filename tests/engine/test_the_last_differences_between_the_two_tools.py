"""Ticket 153: five places where ``td_validate`` and ``td_build_project`` still answered
one design differently, or unclearly.

  1. A wire to or from an operator that does not exist: one sentence, which names the
     wire, the missing operator and the operators there are. (A build stopped for a missing
     *target* had written its files by then.)
  2. An operator with no name: refused by both. The build wrote it as ``op0``, a name no
     wire of the design can know. A ``containers`` entry that leaves the name out keeps its
     default, ``container``.
  3. A wire sentence never holds an empty name (``'comp1//op3'``).
  4. A wire sentence names a nested component by its path, also the two that said its bare
     name: a component with no In ops, and an input number a component does not have.
  5. ``table_data`` that is no object (a list, JSON as text), and a table of it whose rows
     are no rows (``{"t": 5}``): refused. The rows were left out without a word.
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

from core import design_parts, wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from validation.reference_validator import ReferenceValidator  # noqa: E402


def T(name, **kw):
    return {"name": name, "type": "TOP:null", **kw}


def B(name, *ops, **kw):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(ops), **kw}


def W(src, dst, **kw):
    return {"from": src, "to": dst, **kw}


def ins(*names):
    return [{"name": n, "type": "TOP:in"} for n in names]


BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])


def _files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in Path(folder).rglob("*") if p.is_file())


def _build(tmp_path, design, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")


def _stopped(tmp_path, design, tox) -> str:
    with pytest.raises(ValueError) as stop:
        _build(tmp_path, design, tox)
    assert _files(tmp_path) == [], "refused before a file is written"
    return str(stop.value)


def _refused(design) -> list:
    with pytest.raises(DesignError) as stop:
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    return list(stop.value.problems)


def _references(design) -> list:
    """(sentence, place) of each finding of td_validate's reference stage."""
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    return [(e.message, e.location) for e in ReferenceValidator().validate(network).errors]


# ---------------------------------------------------------------------------
# 1. A wire to or from an operator that does not exist
# ---------------------------------------------------------------------------

# design, [(the wire, the end, the missing name, where, the operators there, the place)]
MISSING = {
    "a target": (
        {"operators": [T("a"), T("b")], "connections": [W("a", "zzz")]},
        [("'a' -> 'zzz'", "target", "zzz", "at the top level", "['a', 'b']", "connections[0].to")]),
    "a source": (
        {"operators": [T("a"), T("b")], "connections": [W("zzz", "b")]},
        [("'zzz' -> 'b'", "source", "zzz", "at the top level", "['a', 'b']", "connections[0].from")]),
    "both ends": (
        {"operators": [T("a")], "connections": [W("yyy", "zzz")]},
        [("'yyy' -> 'zzz'", "source", "yyy", "at the top level", "['a']", "connections[0].from"),
         ("'yyy' -> 'zzz'", "target", "zzz", "at the top level", "['a']", "connections[0].to")]),
    "two wires": (
        {"operators": [T("a")], "connections": [W("a", "y"), W("a", "z")]},
        [("'a' -> 'y'", "target", "y", "at the top level", "['a']", "connections[0].to"),
         ("'a' -> 'z'", "target", "z", "at the top level", "['a']", "connections[1].to")]),
    "a target with an In op's name": (
        {"operators": [T("a"), B("c", *ins("in1"))], "connections": [W("a", "d/in1")]},
        [("'a' -> 'd/in1'", "target", "d", "at the top level", "['a', 'c']", "connections[0].to")]),
    "the inputs of an operator": (
        {"operators": [T("b"), T("a", inputs=["zzz"])]},
        [("'zzz' -> 'a'", "source", "zzz", "at the top level", "['a', 'b']", "operators[1].inputs[0]")]),
    "a target inside a component": (
        {"operators": [B("c", T("a"), connections=[W("a", "zzz")])]},
        [("'a' -> 'zzz'", "target", "zzz", "inside 'c'", "['a']", "/project1/c.connections[0].to")]),
    "a source two levels down": (
        {"operators": [B("c", B("d", T("a"), connections=[W("zzz", "a")]))]},
        [("'zzz' -> 'a'", "source", "zzz", "inside 'c/d'", "['a']",
          "/project1/c/d.connections[0].from")]),
    "the inputs of an operator inside a component": (
        {"operators": [B("c", T("a", inputs=["zzz"]))]},
        [("'zzz' -> 'a'", "source", "zzz", "inside 'c'", "['a']", "/project1/c/a.inputs[0]")]),
    "a wire written in the list above": (
        {"operators": [B("c", T("a"))], "connections": [W("c/a", "c/zzz")]},
        [("'c/a' -> 'c/zzz'", "target", "zzz", "inside 'c'", "['a']", "connections[0].to")]),
}


def _sentences(rows):
    return [(f"Connection {wire}: the {end} '{name}' names no operator {where}, so "
             f"TouchDesigner would drop the wire. Operators there: {there}.", place)
            for wire, end, name, where, there, place in rows]


@pytest.mark.parametrize("case", list(MISSING))
def test_the_reference_stage_names_the_wire_and_the_missing_operator(case):
    design, rows = MISSING[case]
    assert _references(design) == _sentences(rows)


@BOTH
@pytest.mark.parametrize("case", list(MISSING))
def test_the_build_says_the_same_with_the_place_and_writes_nothing(case, tox, tmp_path):
    design, rows = MISSING[case]
    assert _stopped(tmp_path, design, tox) == " ".join(
        f"{said.rstrip('.')} ({place})." for said, place in _sentences(rows))


# ---------------------------------------------------------------------------
# A source that is not in the file (ticket 204)
# ---------------------------------------------------------------------------

G_OWN = {"name": "g", "type": "TOP:glsl", "parameters": {"pixeldat": "t"}}
DATS = [{"name": "t", "type": "DAT:text"}, {"name": "m", "type": "DAT:null"}]
LEVEL = pytest.mark.parametrize("level", [0, 1, 2], ids=["top", "in c", "in c/d"])
AS_LIST = pytest.mark.parametrize("as_list", [True, False], ids=["connections", "inputs"])


def _down(level, ops, wire, as_list):
    """``ops`` with the one ``wire``, in the list of connections or as an operator's inputs."""
    if as_list:
        design = {"operators": ops, "connections": [W(*wire)]}
    else:
        design = {"operators": [dict(o, inputs=[wire[0]]) if o["name"] == wire[1] else o
                                for o in ops]}
    for name in ("d", "c")[-level:] if level else ():
        design = {"operators": [dict(B(name), **design)]}
    return design


NOT_IN_THE_FILE = {     # the build wrote each of these, and TouchDesigner drops the wire
    "below an operator": ([T("a"), T("b")], ("a/x", "b"), "['a', 'b']"),
    "further below it": ([T("a"), T("b")], ("a/x/out1", "b"), "['a', 'b']"),
    "below a helper DAT": ([{"name": "g", "type": "TOP:glsl"}, *DATS], ("g_info/x", "m"),
                           "['g', 'm', 't']"),
    "a helper DAT of an operator that docks none": ([T("a"), T("b")], ("a_pixel", "b"), "['a', 'b']"),
    "a helper DAT this operator does not dock":
        ([{"name": "g", "type": "TOP:glsl"}, T("b")], ("g_callbacks", "b"), "['b', 'g']"),
    "the shader DAT of a GLSL TOP that names its own":
        ([G_OWN, *DATS], ("g_pixel", "m"), "['g', 'm', 't']"),
}


@BOTH
@LEVEL
@AS_LIST
@pytest.mark.parametrize("case", list(NOT_IN_THE_FILE))
def test_a_source_that_is_not_in_the_file_is_refused_by_both(case, as_list, level, tox, tmp_path):
    ops, wire, there = NOT_IN_THE_FILE[case]
    design = _down(level, ops, wire, as_list)
    ((said, place),) = _references(design)
    assert said == (
        f"Connection '{wire[0]}' -> '{wire[1]}': the source '{wire[0]}' names no operator "
        f"{('at the top level', 'inside {!r}'.format('c'), 'inside {!r}'.format('c/d'))[level]}, "
        f"so TouchDesigner would drop the wire. Operators there: {there}.")
    path = ("", "/project1/c", "/project1/c/d")[level]
    if as_list:
        assert place == (f"{path}.connections[0].from" if path else "connections[0].from")
    else:
        assert place.startswith(f"{path}/{wire[1]}.inputs[0]" if path else "operators[")
    assert _stopped(tmp_path, design, tox) == f"{said.rstrip('.')} ({place})."


IN_THE_FILE = {
    "a helper DAT the build docks": ([{"name": "g", "type": "TOP:glsl"}, *DATS], ("g_info", "m")),
    "the one that is left when the design names its own": ([G_OWN, *DATS], ("g_info", "m")),
    "a helper DAT under the name its own link gives":
        ([dict(G_OWN, parameters={"pixeldat": "shade"}, pixel_shader="void main(){}"), *DATS],
         ("shade", "m")),
    "a DAT of the design with a helper's name":
        ([T("a"), {"name": "a_pixel", "type": "DAT:text"}, *DATS], ("a_pixel", "m")),
    "an operator's own output": ([T("a"), T("b")], ("a/out1", "b")),
    "what a .tox given as a parameter holds":
        ([{"name": "f", "type": "COMP:base", "parameters": {"externaltox": "fx.tox"}}, T("b")],
         ("f/image", "b")),
    "what a clone holds":
        ([{"name": "f", "type": "COMP:base", "parameters": {"clone": "../master"}}, T("b")],
         ("f/image", "b")),
}


@BOTH
@LEVEL
@AS_LIST
@pytest.mark.parametrize("case", [    # the build looks a parameter up in the KB
    pytest.param(c, marks=pytest.mark.requires_kb) if any("parameters" in o for o in ops) else c
    for c, (ops, _wire) in IN_THE_FILE.items()])
def test_a_source_that_is_in_the_file_stays_right(case, as_list, level, tox, tmp_path):
    ops, wire = IN_THE_FILE[case]
    design = _down(level, ops, wire, as_list)
    assert _references(design) == []
    _build(tmp_path, design, tox)
    assert _files(tmp_path)


@BOTH
@pytest.mark.parametrize("wire", [("*n", "k"), ("n", "*k")], ids=["from", "to"])
@pytest.mark.parametrize("root", ["project1/", "/project1/"])
def test_a_component_of_the_design_named_project1_is_that_component(root, wire, tox, tmp_path):
    """Ticket 205: "project1/n" is n only where no component of the design has that name."""
    ops, wire = [T("n"), T("k")], W(*(end.replace("*", root) for end in wire))
    assert _references({"operators": ops, "connections": [wire]}) == []
    _build(tmp_path / "root", {"operators": ops, "connections": [wire]}, tox)
    design = {"operators": [B("project1", T("n"), T("k")), *ops], "connections": [wire]}
    from core.wires import design_wire_problems
    assert design_wire_problems(design), "a wire into or out of a component has no such way in"
    _stopped(tmp_path / "own", design, tox)


@BOTH
@pytest.mark.parametrize("wire", [("p/n", "k"), ("n", "p/k")], ids=["from", "to"])
def test_the_name_of_the_file_is_not_the_root(wire, tox, tmp_path):
    """Both tools read ``project1``, also in a .tox whose component gets the file's name."""
    design = {"operators": [T("n"), T("k")], "connections": [W(*wire)]}
    ((said, place),) = _references(design)
    assert "'p' names no operator at the top level" in said
    assert place in _stopped(tmp_path, design, tox)


@BOTH
def test_a_helper_dat_of_the_level_above_is_no_source(tox, tmp_path):
    design = {"operators": [{"name": "g", "type": "TOP:glsl"},
                            B("c", *DATS, connections=[W("g_info", "m")])]}
    ((said, place),) = _references(design)
    assert "the source 'g_info' names no operator inside 'c'" in said
    assert place in _stopped(tmp_path, design, tox)


# The "parent" form: the operators of p stand in the design's own list, and are inside p in
# a .toe as in a .tox (ticket 97), so their wires follow the rules of the nested design.

def _parented(*wires, inputs=None):
    ops = [B("p"), T("n"), T("k"), B("q"), T("c", parent="q")]
    ops += [dict(o, parent="p") for o in (
        T("a"), T("b"), {"name": "i", "type": "TOP:in"}, {"name": "o", "type": "TOP:out"},
        {"name": "g", "type": "TOP:glsl"}, *DATS)]
    for o in ops:
        if o["name"] in (inputs or {}):
            o["inputs"] = [inputs[o["name"]]]
    return {"operators": ops, "connections": [W(*w) for w in wires]}


def _wire_rows(folder, name) -> list:
    """The input rows of the one operator called ``name``, as the build wrote them."""
    (found,) = Path(folder).rglob(f"{name}.n")
    body = re.search(r"\ninputs\n\{\n(.*?)\n\}", found.read_text(encoding="utf-8"), re.S)
    return body.group(1).split("\n") if body else []


@pytest.mark.parametrize("wire,row", [
    (("a", "b"), "0\ta"), (("p/a", "p/b"), "0\ta"), (("p/a", "b"), "0\ta"),
    (("a", "p/b"), "0\ta"), (("/project1/p/a", "p/b/in1"), "0\ta"),
    (("g_info", "m"), "0\tg_info"), (("p/g_info", "p/m"), "0\tg_info"),
    (("p/o", "k"), "0\tp/o"), (("p", "k"), "0\tp/o"),
])
@AS_LIST
@BOTH
def test_operators_of_one_parent_are_joined_under_either_spelling(wire, row, as_list, tox, tmp_path):
    target = [p for p in wire[1].split("/") if p not in ("p", "in1")][0]
    design = _parented(wire) if as_list else _parented(inputs={target: wire[0]})
    assert _references(design) == []
    _build(tmp_path, design, tox)
    assert _wire_rows(tmp_path, target) == [row]


@pytest.mark.parametrize("target", ["p", "p/i"])
@BOTH
def test_a_wire_enters_a_parent_through_its_in_op(target, tox, tmp_path):
    design = _parented(("n", target))
    assert _references(design) == []
    _build(tmp_path, design, tox)
    (found,) = tmp_path.rglob("p.network")
    assert "compinputs\n{\n0 \tn\n\ti\n\tTOP\n}" in found.read_text(encoding="utf-8")


@pytest.mark.parametrize("wire,words", [
    (("a", "k"), ["takes its source from inside component 'p'"]),
    (("p/a", "k"), ["takes its source from inside component 'p'"]),
    (("p/x", "k"), ["takes its source from inside component 'p'"]),
    (("o", "k"), ["It is inside 'p', and a wire from outside names it by its path: 'p/o'"]),
    (("n", "i"), ["It is inside 'p', and a wire from outside names it by its path: 'p/i'"]),
    (("q", "k"), ["'q' contains no Out operators"]),
    (("n", "b"), ["a wire enters a component only through one of its In ops"]),
    (("p", "b"), ["wires component 'p' into itself"]),
    (("a", "c"), ["takes its source from inside component 'p'", "reaches inside component 'q'"]),
])
@BOTH
def test_a_wire_across_the_border_of_a_parent_is_refused(wire, words, tox, tmp_path):
    """The build wrote it, and TouchDesigner drops a wire between two components."""
    design = _parented(wire)
    said = _refused(design)
    assert len(said) == len(words) and all(w in s for w, s in zip(words, said)), said
    stop = _stopped(tmp_path, design, tox)
    assert all(s.rstrip(".") in stop for s in said), stop


@pytest.mark.parametrize("wire,end,name", [
    (("p/x", "b"), "from", "x"), (("p/n", "b"), "from", "n"),
    (("a", "p/x"), "to", "x"), (("p/a", "p/x"), "to", "x"),
])
@BOTH
def test_a_name_that_is_not_in_the_parent_is_refused(wire, end, name, tox, tmp_path):
    design = _parented(wire)
    ((said, place),) = _references(design)
    assert f"'{name}' names no operator inside 'p'" in said and place == f"connections[0].{end}"
    assert "Operators there: ['a', 'b', 'g', 'i', 'm', 'o', 't']." in said
    assert _stopped(tmp_path, design, tox) == f"{said.rstrip('.')} ({place})."


@BOTH
def test_a_parent_nobody_describes_holds_its_operators_too(tox, tmp_path):
    ops = [T("a", parent="p"), T("b", parent="p")]
    _build(tmp_path / "in", {"operators": ops, "connections": [W("p/a", "p/b")]}, tox)
    assert _wire_rows(tmp_path / "in", "b") == ["0\ta"]
    assert "wires component 'p' into itself" in _stopped(
        tmp_path / "out", {"operators": ops, "connections": [W("p", "b")]}, tox)


def test_a_design_with_no_operator_at_all_says_none():
    design = {"operators": [], "connections": [W("x", "y")]}
    said = [s for s, _ in _references(design)]
    assert len(said) == 2 and all(s.endswith("Operators there: none.") for s in said), said


@BOTH
@pytest.mark.parametrize("design", [
    {"operators": [T("a"), T("b")], "connections": [W("/project1/a", "project1/b")]},
    {"operators": [T("a"), T("b")], "connections": [W("a/out1", "b/in1")]},
    {"operators": [T("a"), B("c", *ins("in1"), {"name": "out1", "type": "TOP:out"},
                             connections=[W("in1", "out1")]), T("b")],
     "connections": [W("a", "c/in1"), W("c/out1", "b")]},
    {"operators": [B("c", T("a"), T("b"))], "connections": [W("c/a", "c/b")]},
    {"operators": [{"name": "g", "type": "TOP:glsl"},
                   {"name": "t", "type": "DAT:text"}, {"name": "m", "type": "DAT:null"}],
     "connections": [W("g_info", "m")]},
], ids=["with the root's name", "with a connector's name", "through In and Out ops",
        "written in the list above", "from a helper DAT the build docks"])
def test_a_wire_whose_ends_exist_is_still_right(design, tox, tmp_path):
    assert _references(design) == []
    _build(tmp_path, design, tox)
    assert _files(tmp_path)


# ---------------------------------------------------------------------------
# 2. An operator with no name
# ---------------------------------------------------------------------------

NO_NAME = {"no key": {}, "empty": {"name": ""}, "spaces": {"name": "  "}, "null": {"name": None},
           "a number": {"name": 5}, "a slash": {"name": "/"}}
OPERATOR = {"type": "TOP:noise"}
COMPONENT = {"type": "base", "family": "COMP", "operators": [T("a")]}
PLACES = {
    "at the top": (lambda n: {"operators": [T("n1"), n]}, "operators[1]"),
    "in a component": (lambda n: {"operators": [B("c", T("n1"), n)]}, "operators[0].operators[1]"),
    "in a containers entry": (lambda n: {"containers": [{"name": "k", "operators": [n]}]},
                              "containers[0].operators[0]"),
}


@pytest.mark.parametrize("node", [OPERATOR, COMPONENT], ids=["an operator", "a component"])
@pytest.mark.parametrize("where", list(PLACES))
@pytest.mark.parametrize("name", list(NO_NAME))
def test_an_operator_with_no_name_is_refused_with_its_place(name, where, node, tmp_path):
    round_it, place = PLACES[where]
    design = round_it({**copy.deepcopy(node), **NO_NAME[name]})
    said = [p for p in _refused(design) if 'has no "name"' in p]
    assert len(said) == 1 and said[0].startswith(f'{place} has no "name". Give every operator'), said
    for tox in (False, True):
        assert said[0] in _stopped(tmp_path, design, tox)


@pytest.mark.parametrize("name", [k for k in NO_NAME if k != "no key"])
def test_a_containers_entry_with_a_name_that_is_none_is_refused(name, tmp_path):
    design = {"containers": [{"operators": [T("a")], **NO_NAME[name]}]}
    said = [p for p in _refused(design) if 'has no "name"' in p]
    assert len(said) == 1 and said[0].startswith('containers[0] has no "name"'), said
    assert said[0] in _stopped(tmp_path, design, False)


@BOTH
def test_a_containers_entry_that_leaves_the_name_out_is_still_container(tox, tmp_path):
    design = {"containers": [{"operators": [T("a")]}]}
    FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    _build(tmp_path, design, tox)
    assert any(f.endswith("/container/a.n") for f in _files(tmp_path)), _files(tmp_path)


def test_a_path_is_no_name_the_build_reads(tmp_path):
    """td_validate took ``"path"`` for the name; the build wrote the operator as ``op0``."""
    design = {"operators": [{"path": "/project1/x", "type": "TOP:noise"}]}
    said = _refused(design)
    assert len(said) == 1 and said[0].startswith('operators[0] has no "name"'), said
    assert _stopped(tmp_path, design, False) == said[0]


# ---------------------------------------------------------------------------
# 3 and 4. A component in a wire sentence is named by its path
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("unnamed", [{"name": ""}, {"name": None}, {}], ids=["empty", "null", "no key"])
@pytest.mark.parametrize("key", ["operators", "containers"])
def test_a_wire_sentence_holds_no_empty_name(key, unnamed):
    inner = {"operators": [B("op3", *ins("in1", "in2")), T("n")], "connections": [W("n", "op3")]}
    if key == "operators":
        inner.update(type="base", family="COMP")
    design = {"containers": [{"name": "comp1", "operators": [T("z")],
                              **{key: [{**inner, **unnamed}]}}]}
    said = wires.design_wire_problems(design)
    assert len(said) == 1, said
    part = "container" if key == "containers" and not unnamed else f"{key}[0]"
    assert f"'comp1/{part}/op3'" in said[0], said
    assert not re.search(r"//|None/", said[0]), said


# the wire into 'd', a component of 'c'; what the sentence says of 'c/d'
BY_PATH = {
    "no In ops": (B("d", T("x")), W("n", "d"), "into component 'c/d': 'c/d' contains no In"),
    "no In ops, a number": (B("d", T("x")), W("n", "d", to_input=0),
                            "input 0 of component 'c/d', which has no In ops"),
    "a number too high": (B("d", *ins("in1")), W("n", "d", to_input=4),
                          "input 4 of component 'c/d', which has 1 input(s): ['in1']"),
    "a name and another number": (B("d", *ins("in1", "in2")), W("n", "d/in1", to_input=1),
                                  "which is 'in2' on component 'c/d'"),
}


@pytest.mark.parametrize("case", list(BY_PATH))
def test_a_nested_component_is_named_by_its_path(case, tmp_path):
    comp, wire, says = BY_PATH[case]
    design = {"operators": [B("c", comp, T("n"), connections=[wire])]}
    said = _refused(design)
    assert len(said) == 1 and says in said[0], said
    for tox in (False, True):
        assert _stopped(tmp_path, design, tox) == said[0]
    # what to write stays as the wire writes it: beside the component, by its own name
    if '"to": "' in said[0]:
        assert '"to": "d/in1"' in said[0], said


@pytest.mark.parametrize("case", list(BY_PATH))
def test_at_the_top_level_the_name_is_the_path(case):
    comp, wire, says = BY_PATH[case]
    said = _refused({"operators": [comp, T("n")], "connections": [wire]})
    assert len(said) == 1 and says.replace("c/d", "d") in said[0], said


# ---------------------------------------------------------------------------
# 5. table_data that is no object
# ---------------------------------------------------------------------------

TABLE = {"operators": [{"name": "t", "type": "DAT:table"}]}
ROWS = {"a list": [["a", 1]], "text": '{"t": [["a"]]}', "a number": 3}
NO_ROWS = {"a number": 5, "a number (zero)": 0, "true or false": True, "an object": {"a": 1}}


@pytest.mark.parametrize("value", list(ROWS))
def test_table_data_in_the_design_that_is_no_object_is_refused(value, tmp_path):
    design = {**TABLE, "table_data": ROWS[value]}
    said = _refused(design)
    assert len(said) == 1 and said[0].startswith(f'"table_data" is {value}. '), said
    assert "{table name: rows}" in said[0] and '"table_data": {"table1": [' in said[0], said
    for tox in (False, True):
        assert _stopped(tmp_path, design, tox) == said[0]


@pytest.mark.parametrize("value", list(NO_ROWS))
def test_a_table_whose_rows_are_no_rows_is_refused(value, tmp_path):
    design = {**TABLE, "table_data": {"t": NO_ROWS[value]}}
    said = _refused(design)
    kind = value.partition(" (")[0]
    assert said == [f'"table_data" gives \'t\' {kind} and no rows. Write them as a list of '
                    f'rows, e.g. "t": [["name", "value"], ["a", 1]].']
    for tox in (False, True):
        assert _stopped(tmp_path, design, tox) == said[0]


@pytest.mark.parametrize("value", [None, {}, [], {"t": None}, {"t": []}, {"t": {}}, {"t": ""}],
                         ids=["null", "no tables", "an empty list", "null rows", "no rows",
                              "an empty object as rows", "empty text as rows"])
def test_table_data_with_nothing_in_it_loses_nothing(value):
    assert design_parts.settle({**copy.deepcopy(TABLE), "table_data": value}).problems == []


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------

@pytest.fixture
def server(monkeypatch):
    sys.path.insert(0, str(_REPO_ROOT / "MCP" / "server_core"))
    import mcp_server
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder " * 8)
            return path
        return collapse
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", placeholder("tox"))
    monkeypatch.setattr(ToeBuilderBridge, "_collapse", placeholder("toe"))
    return mcp_server


def _ask(server, tool, args):
    return json.loads(asyncio.run(server.call_tool(tool, copy.deepcopy(args)))[0].text)


THROUGH = {
    "1 a target": (MISSING["a target"][0], {}, "the target 'zzz' names no operator"),
    "1 a source": (MISSING["a source"][0], {}, "the source 'zzz' names no operator"),
    "1 inside a component": (MISSING["a target inside a component"][0], {},
                             "the target 'zzz' names no operator inside 'c'"),
    "2 at the top": ({"operators": [T("n1"), dict(OPERATOR)]}, {}, 'operators[1] has no "name"'),
    "2 in a component": ({"operators": [B("c", dict(OPERATOR))]}, {},
                         'operators[0].operators[0] has no "name"'),
    "4 no In ops": ({"operators": [B("c", B("d", T("x")), T("n"), connections=[W("n", "d")])]},
                    {}, "into component 'c/d'"),
    "4 a number": ({"operators": [B("c", B("d", *ins("in1")), T("n"),
                                    connections=[W("n", "d", to_input=4)])]},
                   {}, "input 4 of component 'c/d'"),
    "5 the argument": (TABLE, {"table_data": [["a", 1]]}, '"table_data" is a list'),
    "5 the argument, beside the design's own": (
        {**TABLE, "table_data": {"t": [["b", 2]]}}, {"table_data": [["a", 1]]},
        '"table_data" is a list'),
    "5 in the design": ({**TABLE, "table_data": [["a", 1]]}, {}, '"table_data" is a list'),
    "5 JSON as text": (TABLE, {"table_data": '{"t": [["a"]]}'}, '"table_data" is text'),
    "5 no rows": (TABLE, {"table_data": {"t": 5}}, "\"table_data\" gives 't' a number"),
    "5 no rows, in the design": ({**TABLE, "table_data": {"t": 5}}, {},
                                 "\"table_data\" gives 't' a number"),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(THROUGH))
def test_both_tools_refuse_in_one_sentence_and_no_file(case, server, tmp_path):
    design, args, says = THROUGH[case]
    checked = _ask(server, "td_validate", {"network": design, **args})
    found = [e for e in checked["errors"] if says in e["message"]]
    assert checked["valid"] is False and len(found) == 1, checked
    sentence, place = found[0]["message"], found[0].get("location")
    if place:
        sentence = f"{sentence.rstrip('.')} ({place})."
    for key in ("network_design", "design"):
        for mode in ("toe", "tox"):
            built = _ask(server, "td_build_project", {
                key: design, "project_name": "p", "output_dir": str(tmp_path), "mode": mode, **args})
            assert built["status"] == "ERROR" and sentence in built["message"], (key, mode, built)
    assert _files(tmp_path) == []


@pytest.mark.parametrize("key", ["network_design", "design"])
def test_the_argument_is_refused_before_a_background_build_starts(key, server, tmp_path):
    built = _ask(server, "td_build_project", {
        key: TABLE, "table_data": [["a", 1]], "project_name": "p", "output_dir": str(tmp_path),
        "async_build": True})
    assert built["status"] == "ERROR" and "job_id" not in built, built
    assert "{table name: rows}" in built["message"]
