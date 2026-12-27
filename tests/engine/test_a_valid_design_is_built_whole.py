"""Ticket 97: a design td_validate calls valid is built whole, or both tools refuse it.

The build reads its own files back and stops when a part of the design is missing, with the
sentence "The fault is the builder's, not the design's". The code review of December 2026
(findings 31, 32 and 45) sent it designs that were fine, or that had a fault nobody had
looked for, and got that sentence, or a refusal, or SUCCESS with a part lost. The rule the
cases below are decided by:

  1. Said twice and the same, it is one thing: a list, a text, a component.
  2. A name is a name: the name of a DAT in a text field is the link to that DAT.
  3. Refused is only what has two meanings or none. Both tools say the same sentence,
     before a file is written, and it names the places in the design.
  4. The builder is blamed only by its own check of the files.

Each case goes through the two builders without the KB, and all of them, joined into a few
designs, through td_validate and td_build_project.
"""
import copy

import pytest

from design_tools import (BOTH, built, files_in, inputs, joined, parm, prefixed, refusal,
                          refused, run, said_by, shown, tree_of, validate, with_kb)
from core import dat_files, design_parts  # design_tools has set the paths up
from core.format_converter import FormatConverter

SHADER = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"
OTHER = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(0.5); }\n"
SCRIPT = "def onDone(timerOp, segment, interrupt):\n\treturn\n"


def _op(name, kind, **more):
    family, _, type_ = kind.partition(":")
    return {"name": name, "type": type_, "family": family, **more}


def _two(first, second):
    """Two components, each with a ``glsl1``: a linked build has one ``shaders`` folder."""
    return {"standalone": False, "containers": [
        {"name": "c1", "operators": [_op("glsl1", "TOP:glsl", **first)]},
        {"name": "c2", "operators": [_op("glsl1", "TOP:glsl", **second)]}]}


INNER = [{"name": "inner", "operators": [_op("n1", "TOP:noise")]}]
PAIR = [_op("n1", "TOP:noise"), _op("n2", "TOP:null")]

# label: (the design, the operators it has, what its DATs show, parameters that are set)
WHOLE = {
    # finding 32: said twice, and the same
    "a component described twice, its inside only containers": (
        {"operators": [_op("geo1", "COMP:geo", parameters={"instancing": "on"},
                           position=[100, 100]), _op("null1", "TOP:null")],
         "containers": [{"name": "geo1", "containers": INNER}]},
        {"geo1": "COMP:geo", "geo1/inner": "COMP:container", "geo1/inner/n1": "TOP:noise",
         "null1": "TOP:null"}, {}, {"geo1": {"instancing": "0 on"}}),
    "a component whose inside is only containers": (
        {"operators": [_op("c1", "COMP:base", containers=INNER)]},
        {"c1": "COMP:base", "c1/inner": "COMP:container", "c1/inner/n1": "TOP:noise"}, {}, {}),
    "one list under two keys": (
        {"operators": [_op("c1", "COMP:base", operators=PAIR, children=copy.deepcopy(PAIR))]},
        {"c1": "COMP:base", "c1/n1": "TOP:noise", "c1/n2": "TOP:null"}, {}, {}),
    "one list under two keys, a node of it changed by neither": (
        {"operators": [_op("c1", "COMP:base", children=PAIR[:1],
                           network={"operators": copy.deepcopy(PAIR[:1])})]},
        {"c1": "COMP:base", "c1/n1": "TOP:noise"}, {}, {}),
    # finding 32: a name is a name
    "the callbacks DAT named in the text field": (
        {"operators": [_op("timer1", "CHOP:timer", callbacks="timer1_callbacks"),
                       _op("timer1_callbacks", "DAT:text", content=SCRIPT)]},
        {"timer1": "CHOP:timer", "timer1_callbacks": "DAT:text"},
        {"timer1_callbacks": SCRIPT}, {"timer1": {"callbacks": "0 timer1_callbacks"}}),
    "a shader DAT named in the text field": (
        {"operators": [_op("g", "TOP:glsl", pixel_shader="my_frag"),
                       _op("my_frag", "DAT:text", content=SHADER)]},
        {"g": "TOP:glsl", "g_info": "DAT:info", "my_frag": "DAT:text"},
        {"my_frag": SHADER}, {"g": {"pixeldat": "0 my_frag"}}),
    "a shader DAT named in the field and in the parameter": (
        {"operators": [_op("g", "TOP:glsl", pixel_shader="my_frag",
                           parameters={"pixeldat": "my_frag"}),
                       _op("my_frag", "DAT:text", content=SHADER)]},
        {"g": "TOP:glsl", "g_info": "DAT:info", "my_frag": "DAT:text"},
        {"my_frag": SHADER}, {"g": {"pixeldat": "0 my_frag"}}),
    "a DAT that keeps no text, named in the text field": (          # (ticket 296)
        {"operators": [_op("g", "TOP:glsl", pixel_shader="sent"), _op("sent", "DAT:oscout")]},
        {"g": "TOP:glsl", "g_info": "DAT:info", "sent": "DAT:oscout"},
        {}, {"g": {"pixeldat": "0 sent"}}),
    # finding 31: one folder for the files of a linked build
    "two shaders for one name, linked": (
        _two({"shader": SHADER}, {"shader": OTHER}), None,
        {"c1/glsl1_pixel": SHADER, "c2/glsl1_pixel": OTHER}, {}),
    "one shader for one name, linked": (
        _two({"shader": SHADER}, {"shader": SHADER}), None,
        {"c1/glsl1_pixel": SHADER, "c2/glsl1_pixel": SHADER}, {}),
    "a shader and none, linked": (
        _two({"shader": SHADER}, {}), None, {"c1/glsl1_pixel": SHADER}, {}),
    "two DATs that name one file with one text, linked": (
        {"standalone": False, "operators": [
            _op("t1", "DAT:text", content="one", file="scripts/a.txt"),
            _op("t2", "DAT:text", content="one", file="scripts/a.txt")]},
        {"t1": "DAT:text", "t2": "DAT:text"}, {"t1": "one", "t2": "one"}, {}),
    # both tools said that a TOP:glsl has no DAT for its "pixel_shader"
    "a blank text beside the real one": (
        {"operators": [_op("g", "TOP:glsl", shader="  ", pixel_shader=SHADER),
                       _op("timer1", "CHOP:timer", callbacks="\n", script=SCRIPT),
                       _op("t1", "DAT:text", text=" ", content="abc")]}, None,
        {"g_pixel": SHADER, "timer1_callbacks": SCRIPT, "t1": "abc"}, {}),
}


def _judge(top, folder, case, prefix=""):
    """The files of one case, whose names stand behind ``prefix``."""
    _design, tree, dats, parameters = WHOLE[case]

    def path(p):
        return prefixed(p, prefix, "name")
    if tree is not None:
        got = {p: t for p, t in tree_of(top).items() if p.startswith(prefix)}
        assert got == {path(p): token for p, token in tree.items()}, case
    for dat, text in dats.items():
        assert shown(top, path(dat), folder) == text, (case, dat)
    for op, lines in parameters.items():
        got = parm(top / f"{path(op)}.parm")
        mode_and_name = {p: line.split(" ", 1) for p, line in lines.items()}
        for p, (mode, value) in mode_and_name.items():
            value = path(value) if value in (tree or ()) else value
            assert got[p] == f"{mode} {value}", (case, op, p)


@BOTH
@pytest.mark.parametrize("case", with_kb(
    WHOLE, "a component described twice, its inside only containers",
    "the callbacks DAT named in the text field", "a shader DAT named in the text field",
    "a shader DAT named in the field and in the parameter",
    "a DAT that keeps no text, named in the text field"))
def test_it_is_built_whole(tmp_path, case, tox):
    top, _b = run(tmp_path, WHOLE[case][0], tox)
    _judge(top, tmp_path, case)


@pytest.mark.requires_kb
@pytest.mark.parametrize("linked", [False, True], ids=["embedded", "linked"])
def test_the_tools_call_it_valid_and_build_it_whole(server, tmp_path, linked):
    cases = {f"k{i}_": case for i, case in enumerate(WHOLE)
             if ("standalone" in WHOLE[case][0]) is linked}
    assert len(cases) >= 4
    tops = built(server, tmp_path, joined({p: WHOLE[case][0] for p, case in cases.items()}))
    for mode, top in tops.items():
        for prefix, case in cases.items():
            _judge(top, tmp_path / mode, case, prefix)


@BOTH
def test_one_list_of_wires_under_two_keys_is_one(tmp_path, tox):
    wires = [{"from": "n1", "to": "n2"}]
    top, _b = run(tmp_path, {"operators": [
        _op("c1", "COMP:base", operators=PAIR, connections=wires,
            network={"connections": copy.deepcopy(wires)})]}, tox)
    assert inputs(top / "c1" / "n2.n") == {0: "n1"}


@BOTH
def test_an_entry_that_leaves_its_name_out_takes_its_inputs(tmp_path, tox):
    """It is ``container``. Its own ``inputs`` ended both tools in a Python error (review of
    December 2026, finding 76)."""
    entry = {"inputs": ["s"], "operators": [_op("in1", "TOP:in")]}
    designs = [{"operators": [_op("s", "TOP:noise")], "containers": [{**entry, **named}]}
               for named in ({}, {"name": "container"})]
    folders = []
    for i, design in enumerate(designs):
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))   # td_validate's
        top, b = run(tmp_path / str(i), design, tox)
        folders.append(files_in(b.project_dir))
    assert folders[0] == folders[1]
    assert "compinputs\n{\n0 \ts" in (top / "container.network").read_text(encoding="utf-8")


@BOTH
def test_a_text_as_network_is_named_in_a_warning(tmp_path, tox):
    """And a field that says there is no text in it is not."""
    top, b = run(tmp_path, {"operators": [
        _op("n1", "TOP:noise", content="", data=None, rows=[], text=False),
        _op("n2", "TOP:null", network="main")]}, tox)
    assert tree_of(top) == {"n1": "TOP:noise", "n2": "TOP:null"}
    said = " ".join(b.build_warnings)
    assert "'n2': the builder does not read 'network'" in said and "'n1'" not in said, said


@BOTH
def test_false_says_that_there_is_no_text(tmp_path, tox):
    kinds = {"CHOP:timer": "callbacks", "TOP:glsl": "shader", "DAT:text": "content",
             "DAT:table": "rows"}
    folders = []
    for given in (True, False):
        design = {"operators": [_op(f"o{i}", kind, **({field: False} if given else {}))
                                for i, (kind, field) in enumerate(kinds.items())]}
        folders.append(files_in(run(tmp_path / str(given), design, tox)[1].project_dir))
    assert folders[0] == folders[1]


@BOTH
@pytest.mark.parametrize("entries", ["tx = 1", 5])
def test_expressions_that_are_no_list_get_one_warning(tmp_path, entries, tox):
    """A text got a warning for each of its letters, a number ended in a Python error."""
    _top, b = run(tmp_path, {"operators": [_op("n1", "TOP:noise")], "expressions": entries}, tox)
    said = [w for w in b.build_warnings if "expression" in w]
    assert len(said) == 1 and f"expression {entries} had no effect" in said[0], said


@BOTH
def test_a_second_text_of_one_name_gets_a_file_under_its_component(tmp_path, tox):
    """The first keeps the name it had, in a .tox in its component's folder. A shader that is
    the same is one file."""
    own = "p/" if tox else ""
    run(tmp_path / "two", _two({"shader": SHADER}, {"shader": OTHER}), tox)
    pixel = sorted(p for p in files_in(tmp_path / "two" / "shaders") if "pixel" in p)
    assert pixel == [f"{own}c2/glsl1_pixel.glsl", f"{own}glsl1_pixel.glsl"]
    run(tmp_path / "one", _two({"shader": SHADER}, {"shader": SHADER}), tox)
    pixel = sorted(p for p in files_in(tmp_path / "one" / "shaders") if "pixel" in p)
    assert pixel == [f"{own}glsl1_pixel.glsl"]


@BOTH
def test_an_operator_without_a_shader_does_not_show_another_s(tmp_path, tox):
    """It showed the shader of the ``glsl1`` in the component before it, behind SUCCESS."""
    top, _b = run(tmp_path / "two", _two({"shader": SHADER}, {}), tox)
    alone, _b = run(tmp_path / "alone", {"standalone": False, "operators": [
        _op("glsl1", "TOP:glsl")]}, tox)
    assert shown(top, "c2/glsl1_pixel", tmp_path / "two") == \
        shown(alone, "glsl1_pixel", tmp_path / "alone") != SHADER


# ---------------------------------------------------------------------------
# Refused by both tools, in a sentence about the design
# ---------------------------------------------------------------------------
NO_TABLES = [("DAT:text", "rows"), ("DAT:text", "content"), ("DAT:text", "data"),
             ("DAT:execute", "tableData"), ("DAT:select", "rows"), ("DAT:null", "text")]
# label: (the design, what the sentence has to say)
REFUSED = {
    # finding 31: two names that are one file
    "two types": (
        {"operators": [_op("Noise1", "TOP:noise"), _op("noise1", "CHOP:noise")]},
        ["'Noise1' and 'noise1' at the top level", "upper and lower case"]),
    "one type": (
        {"operators": [_op("Blur1", "TOP:blur"), _op("blur1", "TOP:blur")]},
        ["'Blur1' and 'blur1' at the top level", "upper and lower case"]),
    "two components": (
        {"containers": [{"name": "Box", "operators": [_op("a", "TOP:noise")]},
                        {"name": "box", "operators": [_op("b", "TOP:noise")]}]},
        ["'Box' and 'box' at the top level", "upper and lower case"]),
    "an operator and another's helper DAT": (
        {"operators": [_op("g", "TOP:glsl", shader=SHADER), _op("G_Pixel", "TOP:noise")]},
        ["'G_Pixel'", "'g_pixel'", "the helper DAT the build makes for 'g'",
         "upper and lower case"]),
    # finding 31: a link nobody can follow
    "a shader linked to the operator itself": (
        {"operators": [_op("h1", "TOP:glsl", pixel_shader=SHADER, parameters={"pixeldat": "h1"})]},
        ["'h1'", '"pixeldat" to its own name', "Remove the parameter"]),
    "callbacks linked to the operator itself": (
        {"operators": [_op("timer1", "CHOP:timer", callbacks=SCRIPT,
                           parameters={"callbacks": "timer1"})]},
        ["'timer1'", '"callbacks" to its own name', "Remove the parameter"]),
    # names in the place of operators: the build ended in a Python error
    "children given as names": (
        {"operators": [_op("c1", "COMP:base", children=["n8", "n9"]), _op("n8", "TOP:noise"),
                       _op("n9", "TOP:noise")]},
        ["children[0] is not an object", "children[1] is not an object",
         '"parent": "<the component\'s name>" on \'n8\'']),
    "an operator given as a name": (
        {"operators": [_op("n7", "TOP:noise"), "n6"]}, ["] is not an object"]),
    # td_validate ended in a Python error where the build said what is wrong (finding 76)
    "an operator with inputs and no name": (
        {"operators": [_op("n5", "TOP:noise"), {"type": "TOP:null", "inputs": ["n5"]}]},
        ['has no "name". Give every operator a unique name']),
    # given where no build reads it: it was left out, and the build said SUCCESS
    "rows given as a number": (
        {"operators": [_op("t3", "DAT:table", rows=3)]},
        ["'t3' gives \"rows\" as a number", "a list of rows"]),
    # one row of a table for the writer, lines of a text for the author: the script was gone
    # behind SUCCESS
    "a script given as a list of its lines": (
        {"operators": [_op(f"s{i}", kind, **{field: ["def onStart():", "\treturn"]})
                       for i, (kind, field) in enumerate((
                           ("DAT:execute", "content"), ("DAT:text", "rows"), ("DAT:text", "data"),
                           ("DAT:chopexec", "tableData"), ("DAT:text", "text"),
                           ("DAT:text", "script")))]},
        [f"'s{i}' gives \"{field}\" as a list, and only a Table DAT holds rows. Give its text "
         f"in \"content\" as one string" for i, field in enumerate(
             ("content", "rows", "data", "tableData", "text", "script"))]),
    # their rows were in the file, and TouchDesigner 2025.33550 shows such a Text DAT empty
    "rows on a DAT that is no Table DAT": (
        {"operators": [_op(f"r{i}", kind, **{field: [["a", "b"], ["1", "2"]]})
                       for i, (kind, field) in enumerate(NO_TABLES)] + [
            _op("r9", "COMP:base", operators=[_op("r8", "DAT:text", rows=[["a"]])])]},
        ["'r8' gives \"rows\" as a list"] + [
            f"'r{i}' gives \"{field}\" as a list, and only a Table DAT holds rows"
            for i, (_kind, field) in enumerate(NO_TABLES)]),
    "rows in table_data for a Text DAT": (
        {"operators": [_op("r6", "DAT:text")], "table_data": {"r6": [["a", "b"], ["1", "2"]]}},
        ["\"table_data\" gives rows for 'r6', which is a DAT:text and holds a text"]),
    "rows for a helper table, linked to a Text DAT": (
        {"operators": [_op("rt", "TOP:ramp", keys=[["pos", "r"], ["0", "1"]],
                           parameters={"dat": "r7"}), _op("r7", "DAT:text")]},
        ["'rt' carries the text of its keys DAT in \"keys\"",
         "'r7', which is a DAT:text and cannot hold rows. Name a Table DAT"]),
    "one line of a script in a list, and rows as objects": (
        {"operators": [_op("s7", "DAT:text", content=["one"]), _op("s8", "DAT:text", rows=[{"a": 1}])]},
        ["'s7' gives \"content\" as a list", "'s8' gives \"rows\" as a list"]),
    # (whether this one keeps its rows is not read, ticket 296: rows alone are written and said)
    "what is no rows alone on an Art-Net DAT": (
        {"operators": [_op("n0", "DAT:artnet", rows=[["a"]], content="x"),
                       _op("n1", "DAT:artnet", script=["a", "b"])]},
        ["'n0' gives \"rows\" as a list", "'n1' gives \"script\" as a list"]),
    "a script given as a list of its lines in table_data": (
        {"operators": [_op("s9", "DAT:text")], "table_data": {"s9": ["a = 1", "b = 2"]}},
        ["\"table_data\" gives rows for 's9', which is a DAT:text and holds a text"]),
    "a text given as an object": (
        {"operators": [_op("t4", "DAT:text", content={"a": 1})]},
        ["'t4' gives \"content\" as an object", "one string"]),
    "a shader given as an object": (
        {"operators": [_op("h2", "TOP:glsl", shader={"pixel": SHADER})]},
        ["'h2' gives the text of its pixel DAT in \"shader\" as an object", "one string"]),
    "a shader given as a number": (
        {"operators": [_op("h3", "TOP:glsl", pixel_shader=5)]},
        ["'h3' gives the text of its pixel DAT in \"pixel_shader\" as a number", "one string"]),
    "operators inside an entry that is no component": (
        {"containers": [{"name": "k1", "type": "noise", "family": "TOP",
                         "operators": [_op("k2", "TOP:null")]}]},
        ["'k1' is a TOP:noise, not a component", "'k2'"]),
    # (the design names no family: the sentence says which one was read, and what to give.
    # A word a component has too, "null", is that component here: ticket 257, R162)
    "operators inside an entry whose type is also an operator's": (
        {"containers": [{"name": "k0", "type": "noise", "operators": [_op("k01", "TOP:null")]}]},
        ["'k0'", "\"type\": \"noise\"", "no \"family\"", "read as TOP:noise", "'k01'",
         "Make 'k0' a component"]),
    "wires in an operator that is no component": (
        {"operators": [_op("k3", "TOP:noise"),
                       _op("k4", "TOP:null", connections=[{"from": "k3", "to": "k4"}])]},
        ["'k4' is a TOP:null, not a component", '"connections"', '"inputs"']),
    "wires in a component with nothing inside": (
        {"operators": [_op("k5", "TOP:noise"), _op("k6", "TOP:null"),
                       _op("k7", "COMP:base", operators=[],
                           connections=[{"from": "k5", "to": "k6"}])]},
        ["'k7' lists wires and no operators"]),
    "wires in a component that loads its inside from a file": (
        {"operators": [{"name": "k8", "external_tox": "lib/x.tox",
                        "connections": [{"from": "in1", "to": "out1"}]}]},
        ["'k8' loads its inside from 'lib/x.tox'", "wires"]),
    # td_validate called it valid, and the build stopped after it had begun to write
    "files that are not below the output folder": (
        {"operators": [_op("f1", "DAT:text", content="x", file="../x.txt"),
                       _op("f2", "DAT:text", file="C:\\x.txt"),
                       _op("f3", "DAT:table", rows=[["a"]], parameters={"file": "/x.tsv"}),
                       _op("f4", "COMP:base", operators=[_op("f5", "DAT:text", file=".")])]},
        ["'f1': file path '../x.txt' refused (it contains '..')",
         "'f2': file path 'C:\\x.txt' refused (it names a drive)",
         "'f3': file path '/x.tsv' refused (it is absolute)",
         "'f5': file path '.' refused (it names a folder)"]),
    "two lists of wires": (
        {"operators": [_op("k9", "COMP:base", operators=[_op("a", "TOP:noise"),
                                                         _op("b", "TOP:null")],
                           connections=[{"from": "a", "to": "b"}],
                           network={"connections": [{"from": "b", "to": "a"}]})]},
        ["'k9' lists its wires under both \"connections\" and \"network\""]),
}


def _of_another_kind():
    """[(a node with something else where a list, an object or a name belongs, what the
    sentence about it says)]. td_validate called nearly all of them valid; the build ended
    in a Python error, or left the part out."""
    found = []

    def one(said, kind="COMP:base", **more):
        name = f"q{len(found)}"
        found.append((_op(name, kind, **more), said.format(name=name)))

    kinds = {"an object": {"a": 1}, "text": "n1", "a number": 5, "true or false": True}
    for key in ("operators", "children", "containers", "connections"):
        for kind, value in kinds.items():
            one(f"'{{name}}' gives \"{key}\" as {kind}", **{key: value})
            if key != "children":
                one(f"'{{name}}' gives \"network.{key}\" as {kind}", network={key: value})
    one("'{name}' gives \"network\" as a list", network=[_op("a", "TOP:noise")])
    for key in ("params", "parameters", "expressions"):
        for value in ("x", 5) if key == "expressions" else ("x", 5, [1]):
            one(f"'{{name}}': \"{key}\" must be an object of parameter names", "TOP:noise",
                **{key: value})
    for key in ("palette", "external_tox"):
        for value in (5, [1], {"a": 1}):
            one(f"('in{len(found)}'): \"{key}\" must be a string",
                operators=[{"name": f"in{len(found)}", key: value}])
    return found


REFUSED["something else than what is read there"] = (
    {"operators": [node for node, _said in _of_another_kind()]},
    [said for _node, said in _of_another_kind()])
# A sentence proposes only what works. label: (the design, the words that propose something,
# the design with that done word by word)
_N8, _ROWS, _TABLE = _op("n8", "TOP:noise"), [["a", "b"]], _op("t1", "DAT:table", rows=[["a", "b"]])
_CALLED = _op("d1", "DAT:script", callbacks="def onCook(scriptOp):\n\treturn\n")
_TEXT = _op("d1", "DAT:text", content="x = 1")
ADVICE = {
    "a name in a component's own list": (
        {"operators": [_op("c1", "COMP:base", children=["n8"]), _N8]},
        ['"parent": "<the component\'s name>" on \'n8\'', "take its name out of this list"],
        {"operators": [_op("c1", "COMP:base", children=[]), {**_N8, "parent": "c1"}]}),
    "rows beside the script, the rows out": (
        {"operators": [{**_CALLED, "rows": _ROWS}]},
        ['Its script is the one in "callbacks"', 'Take "rows" out'], {"operators": [_CALLED]}),
    "rows beside the script, in a table of their own": (
        {"operators": [{**_CALLED, "rows": _ROWS}]},
        ['give the rows to a Table DAT of their own ("type": "table")'],
        {"operators": [_CALLED, _TABLE]}),
    "rows beside the text": (
        {"operators": [{**_TEXT, "rows": _ROWS}]},
        ['Its text is the one in "content"', 'Take "rows" out'], {"operators": [_TEXT]}),
    "rows beside a script in \"content\"": (       # (which is a Script DAT's script: ticket 270)
        {"operators": [_op("d1", "DAT:script", content=_CALLED["callbacks"], rows=_ROWS)]},
        ['Its script is the one in "content"', 'Take "rows" out'],
        {"operators": [_op("d1", "DAT:script", content=_CALLED["callbacks"])]}),
    "rows in table_data beside the script": (
        {"operators": [_CALLED], "table_data": {"d1": _ROWS}},
        ['Its script is the one in "callbacks"', "Take 'd1' out of \"table_data\""],
        {"operators": [_CALLED]}),
    "rows in table_data beside the text": (
        {"operators": [_TEXT], "table_data": {"d1": _ROWS}},
        ['Its text is the one in "content"', "Take 'd1' out of \"table_data\""],
        {"operators": [_TEXT]}),
    "rows alone, a script instead": (
        {"operators": [_op("d1", "DAT:script", rows=_ROWS)]},
        ['Give its script in "callbacks" as one string'], {"operators": [_CALLED]}),
    "rows alone, a Table DAT instead": (
        {"operators": [_op("d1", "DAT:script", rows=_ROWS)]},
        ['make \'d1\' a Table DAT ("type": "table")'],
        {"operators": [_op("d1", "DAT:table", rows=_ROWS)]}),
}


@BOTH
@pytest.mark.parametrize("case", list(ADVICE))
def test_what_a_refusal_proposes_is_built(tmp_path, case, tox):
    """(reviews of 24 December 2026: with the "parent" added the same refusal came again, and a
    Script DAT was told to give the script it gives)"""
    design, words, done = ADVICE[case]
    said = refusal(tmp_path / "refused", design, tox)
    assert all(word in said for word in words), said
    assert "holds rows. Give" not in said or "alone" in case, said
    _top, b = run(tmp_path / "done", done, tox)
    assert not b.build_warnings, b.build_warnings


@pytest.mark.requires_kb
def test_both_tools_propose_it(server, tmp_path):
    for i, (design, words, done) in enumerate(ADVICE.values()):
        said = refused(server, tmp_path / f"r{i}", design)
        assert all(word in said for word in words), said
        built(server, tmp_path / f"d{i}", done)


TWO_TEXTS = {"standalone": False, "operators": [
    _op("t1", "DAT:text", content="one", file="scripts/a.txt"),
    _op("t2", "DAT:text", content="two", file="scripts/a.txt")]}


@pytest.mark.parametrize("case", list(REFUSED))
def test_it_is_refused_before_a_file_is_written(tmp_path, case):
    design, words = REFUSED[case]
    said = refusal(tmp_path / "toe", design, False)
    assert refusal(tmp_path / "tox", design, True) == said
    assert all(word in said for word in words), said


@pytest.mark.requires_kb
def test_both_tools_refuse_all_of_it_in_one_go(server, tmp_path):
    """Every sentence at once: a caller mends the design in one round."""
    design = {"operators": [], "containers": []}
    for one, _words in REFUSED.values():
        design["operators"] += copy.deepcopy(one.get("operators", []))
        design["containers"] += copy.deepcopy(one.get("containers", []))
        design.setdefault("table_data", {}).update(one.get("table_data", {}))
    said = refused(server, tmp_path, design)
    for case, (_design, words) in REFUSED.items():
        assert all(word in said for word in words), (case, said)


A_NUMBER = ("'g' gives the text of its pixel DAT in \"shader\" as a number: no build writes it. "
            "Give it as one string.")
BESIDE = {      # the value beside a text, and all that is said of the two
    "an object beside the text of a DAT": (
        _op("t", "DAT:text", text={"a": 1}, content="abc"),
        "'t' gives one text twice, in \"content\" and in \"text\", with two contents: only "
        "\"content\" would be built. Give it once."),
    "a list beside the text of a DAT": (
        _op("t", "DAT:text", text=["a"], content="abc"),
        "'t' gives one text twice, in \"content\" and in \"text\", with two contents: only "
        "\"content\" would be built. Give it once."),
    "a number beside a shader": (
        _op("g", "TOP:glsl", shader=5, pixel_shader=SHADER),
        "'g' gives one text twice, in \"pixel_shader\" and in \"shader\", with two contents: "
        "only \"pixel_shader\" would be built. Give it once."),
    "a number alone": (_op("g", "TOP:glsl", shader=5), A_NUMBER),
    "nought alone": (_op("g", "TOP:glsl", shader=0), A_NUMBER),
    "a blank text beside a number": (_op("g", "TOP:glsl", pixel=" ", shader=5), A_NUMBER),
    "a blank text beside a list": (
        _op("g", "TOP:glsl", shader=" ", pixel=[SHADER]),
        "'g' gives the text of its pixel DAT in \"pixel\" as a list: no build writes it. Give it "
        "as one string."),
    # ticket 242's rule: a DAT came out empty behind SUCCESS, or the build ended in a Python
    # error, on a design td_validate called valid (finding 90)
    "a number as the text of a DAT": (
        _op("t", "DAT:text", content=0),
        "'t' gives \"content\" as a number, and no build writes it there: the text of a DAT goes "
        "in \"content\" as one string, the rows of a table in \"rows\" as a list of rows."),
    "true as the rows of a table": (
        _op("t", "DAT:table", rows=True),
        "'t' gives \"rows\" as true or false, and no build writes it there: the text of a DAT "
        "goes in \"content\" as one string, the rows of a table in \"rows\" as a list of rows."),
    "true as the callbacks": (
        _op("t", "CHOP:timer", callbacks=True),
        "'t' gives the text of its callbacks DAT in \"callbacks\" as true or false: no build "
        "writes it. Give it as one string."),
    "an object where no DAT is": (
        _op("t", "CHOP:constant", data={"value0": 1}),
        "'t' carries an object in \"data\", and a CHOP:constant has no DAT for it: no build "
        "writes it. Put it in a Text DAT (\"content\"); if it is the value of a parameter, give "
        "it under \"parameters\"."),
}


@BOTH
@pytest.mark.parametrize("case", list(BESIDE))
def test_one_sentence_says_what_is_wrong_with_a_value_beside_a_text(tmp_path, case, tox):
    """The first field that held anything was read, so a second sentence said of the real text
    that no build writes it. A shader given as ``0`` was the default one, without a word."""
    node, said = BESIDE[case]
    assert refusal(tmp_path, {"operators": [node]}, tox) == said


@pytest.mark.parametrize("key", ["operators", "containers", "connections"])
def test_a_list_of_the_design_that_is_none(tmp_path, key):
    """A build said of ``"connections": {"from": "a", "to": "b"}`` that ``connections[0]``
    is no object."""
    for i, value in enumerate(({"from": "a", "to": "b"}, "a -> b", 5)):
        design = {"operators": [_op("a", "TOP:noise"), _op("b", "TOP:null")], key: value}
        for tox in (False, True):
            assert refusal(tmp_path / f"{i}{tox}", design, tox) == f'"{key}" must be a list.'


@pytest.mark.requires_kb
def test_both_tools_refuse_wires_that_are_no_list(server, tmp_path):
    assert refused(server, tmp_path, {
        "operators": [_op("a", "TOP:noise"), _op("b", "TOP:null")],
        "connections": {"from": "a", "to": "b"}}) == '"connections" must be a list.'


@BOTH
def test_two_texts_for_one_file_name_both_dats(tmp_path, tox):
    said = refusal(tmp_path / "linked", TWO_TEXTS, tox)
    assert "'t1' and 't2' both name the file 'scripts/a.txt'" in said, said
    # embedded, each DAT holds its own text and no file is shared
    top, _b = run(tmp_path / "embedded", {**TWO_TEXTS, "standalone": True}, tox)
    assert (shown(top, "t1"), shown(top, "t2")) == ("one", "two")


@pytest.mark.requires_kb
def test_both_tools_refuse_two_texts_for_one_file(server, tmp_path):
    assert "both name the file" in refused(server, tmp_path, TWO_TEXTS)


def test_the_script_a_dat_gives_in_content_is_not_asked_for_again():
    """A Script DAT keeps its script in the DAT beside it, also one given in "content" (ticket
    270). Where the design names a "file" too, which no build reads there (ticket 237), the
    sentence told it to give the script it has given."""
    op = _op("s1", "DAT:script", content="def onCook(dat):\n\treturn\n", file="scripts/s.py")
    (_code, said), = dat_files.findings(design_parts.settle({"operators": [op]}))
    assert said == ("'s1' (DAT:script) has no parameter \"file\", so \"file\" beside \"name\" "
                    "has no effect here. Its text is the one in \"content\".")


@pytest.mark.requires_kb
def test_a_list_given_to_a_menu_is_no_python_error(server, tmp_path):
    """The builder knows other words for the entries of some menus and looked the list up
    among them: td_validate said valid, and the build ended in "unhashable type: 'list'". A
    list for a parameter that has no components is written as text, and the build says so."""
    design = {"operators": [_op("n1", "TOP:noise", parameters={"type": [1]})]}
    for top in built(server, tmp_path, design).values():
        assert parm(top / "n1.parm")["type"] == "0 [1]"
    _top, b = run(tmp_path / "alone", design, True)
    assert any("'type'" in w and "a list" in w for w in b.build_warnings), b.build_warnings


# ---------------------------------------------------------------------------
# A component that is a file of its own (finding 45 and the two notes)
# ---------------------------------------------------------------------------
SPEED = [{"name": "Speed", "page": "Custom", "style": "Float", "default": 1.0}]


@BOTH
@pytest.mark.parametrize("listed", ["operators", "containers"])
def test_an_external_component_is_built_wherever_it_is_listed(tmp_path, listed, tox):
    """Under ``containers`` it was built as an empty Container COMP, without the path and
    without a word."""
    top, b = run(tmp_path, {listed: [{"name": "e", "external_tox": "lib/x.tox",
                                      "position": [200, 0]}]}, tox)
    assert tree_of(top) == {"e": "COMP:base"}
    lines = parm(top / "e.parm")
    assert lines["externaltox"] == "0 lib/x.tox" and lines["enableexternaltox"] == "0 on"
    other, _b = run(tmp_path / "other", {"operators": [
        {"name": "e", "external_tox": "lib/x.tox", "position": [200, 0]}]}, tox)
    assert files_in(b.project_dir) == files_in(other.parent)


@BOTH
def test_what_it_lists_inside_is_refused_wherever_it_is_listed(tmp_path, tox):
    """The file is its inside. An entry of ``containers`` was built with the operators and
    without the file."""
    for i, listed in enumerate(("operators", "containers")):
        said = refusal(tmp_path / str(i), {listed: [{
            "name": "e", "external_tox": "lib/x.tox", "operators": PAIR}]}, tox)
        assert "'e' loads its inside from 'lib/x.tox'" in said and "'n1', 'n2'" in said, said


EXTERNALS = {"operators": [
    {"name": "e1", "external_tox": "lib/x.tox", "custom_pars": SPEED, "parameters": {"Speed": 2}},
    _op("c1", "COMP:base")],
    "containers": [
        {"name": "e2", "external_tox": "lib/x.tox", "custom_pars": SPEED, "parameters": {"Speed": 2}},
        {"name": "c1", "operators": [_op("a", "TOP:noise")]}]}


@pytest.mark.requires_kb
def test_the_tools_build_external_components_with_their_custom_parameters(server, tmp_path):
    """The builder writes the declaration and the value beside the path. td_validate said
    "custom parameters have no effect here" of the declaration. What it says now is that the
    values saved in the file replace these (read in TouchDesigner, ticket 267)."""
    said = [w["message"] for w in validate(server, EXTERNALS)["warnings"]]
    assert not [s for s in said if "custom parameters have no effect here" in s]
    lost = [s for s in said if "['Speed'] have no effect" in s]
    assert [s.split(" ")[0] for s in lost] == ["'e1'", "'e2'"], said
    for mode, top in built(server, tmp_path, EXTERNALS).items():
        for e in ("e1", "e2"):
            lines = parm(top / f"{e}.parm")
            assert lines["externaltox"] == "0 lib/x.tox", (mode, e)
            assert lines["Speed"] == "64 2", (mode, e)      # 64: a custom parameter
            assert "Speed" in (top / f"{e}.cparm").read_text(encoding="utf-8"), (mode, e)
        assert tree_of(top) == {"e1": "COMP:base", "e2": "COMP:base", "c1": "COMP:base",
                                "c1/a": "TOP:noise"}


@pytest.mark.requires_kb
def test_where_a_parameter_name_is_looked_up(server):
    """Finding 45: what ``docs/KNOWN_ISSUES.md`` says about names the KB does not list. Of
    the ``containers`` entries two kinds are looked at, both because the reader hands them
    on as a top-level operator: one with ``external_tox``, and one that carries the name of
    a top-level operator."""
    def unknown(design):
        return [s for s in said_by(validate(server, design)) if "does not exist for" in s]
    bad = {"params": {"nosuchpar": 1}}
    assert unknown({"operators": [_op("c1", "COMP:base", **bad)]})
    assert unknown({"containers": [{"name": "c1", "external_tox": "lib/x.tox", **bad}]})
    assert unknown({"operators": [_op("c1", "COMP:base")], "containers": [{"name": "c1", **bad}]})
    # and not: an entry of its own, an operator inside, the other spelling
    assert not unknown({"containers": [
        {"name": "c1", **bad, "operators": [_op("a", "TOP:noise", **bad)]}]})
    assert not unknown({"operators": [_op("c1", "COMP:base", parameters=bad["params"],
                                          operators=[_op("a", "TOP:noise", **bad)])]})
