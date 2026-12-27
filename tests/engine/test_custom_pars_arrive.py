"""Ticket 258: what a design declares as a custom parameter is in the file with its type, menu,
limits and value, or both tools refuse it.

  ``"speed": 3`` for a declared ``Speed``, ``"Amount": 2`` for one labelled so: written as a
                 parameter that does not exist, and the declared one kept its default
  ``"op('n1')"`` for a TOP reference: a plain text, which finds no operator
  ``{"value": 3}``  refused, though a built-in parameter takes it
  a Python parameter's text: written where TouchDesigner reads nothing
  ``menuLabels`` beside ``menuItems``: dropped; menu names without ``"type": "menu"``: a number
  ``"clampMax": 10``: clamped at 1; ``"clampMin": "off"``: clamped
  ``customPars`` at the top of the design, as the guide printed them: lost with the component
  ``customPars`` on a Script CHOP: "only a COMP carries them", which is not so

Every row goes through ``td_validate`` and ``td_build_project`` by itself, and all of them in one
design on components at the top, inside another and in ``containers``, as a ``.toe`` and as a
``.tox``. The files are read back.
"""
import asyncio
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import custom_pars, design as design_reader, operator_flags  # noqa: E402
from core import starting_values  # noqa: E402

pytestmark = pytest.mark.requires_kb

SPEED = {"name": "Speed", "type": "float", "default": 1}
SRC = {"name": "Src", "type": "top"}
MODE = {"name": "Mode", "type": "menu", "menuNames": ["soft", "hard"]}
NUMBER = "1 1 0 0 1 1 1"                 # the range of a number that gives none


def _ctl(pars, parameters=None, name="ctl", **more):
    return {"name": name, "type": "base", "family": "COMP", "customPars": pars,
            **({"parameters": parameters} if parameters is not None else {}), **more}


def _null(name="n1"):
    return {"name": name, "type": "null", "family": "TOP"}


INSIDE = [{"name": "in_it", "type": "constant", "family": "CHOP"}]
PLACES = {
    "at the top": lambda *c: {"operators": list(c)},
    "inside another": lambda *c: {"operators": [
        {"name": "box", "type": "base", "family": "COMP", "operators": list(c)}]},
    "in containers": lambda *c: {"containers": [{**one, "operators": INSIDE} for one in c]},
}
EVERYWHERE = [pytest.param(place, mode, id=f"{place}-{mode}")
              for place in PLACES for mode in ("toe", "tox")]


def _in_turn(rows):
    """Each row once, the six places and modes in turn."""
    kinds = [(place, mode) for mode in ("toe", "tox") for place in PLACES]
    return [pytest.param(label, *kinds[i % 6], id=f"{label}-{kinds[i % 6][0]}-{kinds[i % 6][1]}")
            for i, label in enumerate(rows)]


both_modes = pytest.mark.parametrize("mode", ["toe", "tox"])


@pytest.fixture
def tools(server, monkeypatch, tmp_path):
    """tools(design, mode) -> (td_validate's answer, the build's answer, {file: its lines})"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))

    def ask(tool, **arguments):
        return json.loads(asyncio.run(server.call_tool(tool, copy.deepcopy(arguments)))[0].text)

    def both(design, mode="tox"):
        out = tmp_path / mode
        verdict = ask("td_validate", network=design)
        answer = ask("td_build_project", design=design, project_name="p",
                     output_dir=str(out), mode=mode)
        files = {p.name: p.read_bytes().decode("utf-8", "replace").splitlines()
                 for p in sorted(out.rglob("*")) if p.suffix in (".cparm", ".parm", ".n", ".text")}
        return verdict, answer, files
    return both


def _said(verdict, answer):
    """The sentences of td_validate and of the build that speak of the component."""
    return ([e["message"] for e in verdict["errors"]], [w["message"] for w in verdict["warnings"]],
            str(answer.get("message") or ""), list(answer.get("warnings") or []))


def _built(tools, design, mode):
    """The files of a design neither tool has a word for, but the ``adjusted`` lines."""
    verdict, answer, files = tools(design, mode)
    errors, warnings, message, built_warnings = _said(verdict, answer)
    assert (verdict["valid"], errors, warnings) == (True, [], []), verdict
    assert (answer["status"], built_warnings) == ("SUCCESS", []), answer
    return files, list(answer.get("adjusted") or [])


def _of_the_design(lines, token, expected):
    """``lines`` of a .parm file without those the build adds for a parameter the design
    leaves out (``core/starting_values.py``; the KB has the values since 0.3.0). A line
    under such a name that ``expected`` holds stays, so a wrong value there still shows."""
    codes = starting_values.load().values.get(token, {})
    return [x for x in lines if x in expected or x.split(" ", 1)[0] not in codes]


def _refused(tools, design, mode):
    """The one sentence both tools refuse the design with; no file is written."""
    verdict, answer, files = tools(design, mode)
    errors, _warnings, message, _w = _said(verdict, answer)
    assert not verdict["valid"] and len(errors) == 1, verdict
    assert answer["status"] == "ERROR" and errors[0] in message, (errors, message)
    assert not files
    return errors[0]


def _control(files, name="ctl"):
    """(the lines of its .cparm between the page line and "?", those of its .parm)"""
    return files[f"{name}.cparm"][2:-1], files[f"{name}.parm"][1:-1]


# ---------------------------------------------------------------------------
# The rows of the ticket that are built
# ---------------------------------------------------------------------------
# label -> (the declaration, the values, the end of its .cparm line or None, the .parm lines,
# the names an ``adjusted`` line says)
ARRIVES = {
    "a small letter": ([SPEED], {"speed": 3}, None, ["Speed 64 3"], ["speed written as Speed"]),
    "all capitals": ([SPEED], {"SPEED": 3}, None, ["Speed 64 3"], ["SPEED written as Speed"]),
    "by its label": ([{"name": "Amt", "label": "Amount"}], {"Amount": 2}, None, ["Amt 64 2"],
                     ["Amount written as Amt"]),
    "by a label of two words": ([{"name": "Amt", "label": "Total Amount"}], {"Total Amount": 2},
                                None, ["Amt 64 2"], ["Total Amount written as Amt"]),
    "one value of a colour": ([{"name": "Tint", "type": "rgb"}], {"tintr": 0.5}, None,
                              ["Tintr 64 0.5"], ["tintr written as Tintr"]),
    "a list under a small letter": ([{"name": "Tint", "type": "rgb"}], {"tint": [1, 0, 0]}, None,
                                    ["Tintr 64 1", "Tintg 64 0", "Tintb 64 0"],
                                    ["tint written as Tint"]),
    "an operator by an expression": ([SRC], {"Src": "op('n1')"}, None,
                                     ["Src 113 \"\" op('n1')"], []),
    "an operator by its path": ([SRC], {"Src": "n1"}, None, ["Src 64 n1"], []),
    "a text that looks like an expression": (
        [{"name": "Title", "type": "str"}], {"Title": "parent().name"}, None,
        ["Title 64 parent().name"], []),
    "a value in an object": ([SPEED], {"Speed": {"value": 3}}, None, ["Speed 64 3"], []),
    "a value with its mode": ([SPEED], {"Speed": {"value": 3, "mode": "constant"}}, None,
                              ["Speed 64 3"], []),
    "an expression by its mode": (
        [SPEED], {"Speed": {"value": "absTime.seconds", "mode": "expression"}}, None,
        ["Speed 113 0 absTime.seconds"], []),
    "a constant that would be an expression": (
        [SRC], {"Src": {"value": "op('n1')", "mode": "constant"}}, None,
        ["Src 64 op('n1')"], []),
    "a menu word in an object": ([MODE], {"Mode": {"value": "hard"}}, None, ["Mode 64 hard"], []),
    "a list in an object": ([{"name": "Tint", "type": "rgb"}], {"Tint": {"value": [1, 0, 0]}},
                            None, ["Tintr 64 1", "Tintg 64 0", "Tintb 64 0"], []),
    "a Python value": ([{"name": "Lst", "type": "python"}], {"Lst": "[1, 2, 3]"},
                       'Lst Lst 1 1 0 0 1 1 1 2 0 "" None Custom 0',
                       ['Lst 113 "" "[1, 2, 3]"'], []),
    "a Python default": ([{"name": "Lst", "type": "python", "default": "[1, 2]"}], None,
                         'Lst Lst 1 1 0 0 1 1 1 2 0 "" "[1, 2]" Custom 0',
                         ['Lst 113 "" "[1, 2]"'], []),
    "an operator's default by an expression": (
        [{**SRC, "default": "op('n1')"}], None,
        "Src Src 1 1 0 0 1 1 1 2 0 \"\" op('n1') Custom 0", ["Src 113 \"\" op('n1')"], []),
    "labels beside items": (
        [{"name": "Mode", "type": "menu", "menuItems": ["soft", "hard"],
          "menuLabels": ["Soft Edge", "Hard Edge"]}], None,
        'Custom 4097 2 soft "Soft Edge" hard "Hard Edge" 0', [], []),
    "labels beside items, free text": (
        [{"name": "Mode", "type": "strmenu", "menuItems": ["a", "b"], "menuLabels": ["A 1", "B"]}],
        None, 'Custom 1 2 a "A 1" b B 0', [], []),
    "menu names that are numbers": (
        [{"name": "Size", "type": "menu", "menuNames": [256, 512], "default": 512}],
        {"Size": 256}, "2 0 512 \"\" Custom 4097 2 256 256 512 512 0", ["Size 64 256"], []),
    "a clamp that is off": ([{**SPEED, "clampMin": "off", "clampMax": "no"}], None,
                            f'Speed Speed {NUMBER} 2 1 "" "" Custom 0', [], []),
    "a clamp that is on": ([{**SPEED, "clampMin": "yes", "clampMax": "on", "max": 10}], None,
                           'Speed Speed 1 3 0 0 3 10 10 2 1 "" "" Custom 0', [], []),
    "an expression with a line break in it": (
        [{"name": "Title", "type": "str"}], {"Title": {"expr": "'one\\ntwo'"}}, None,
        ["Title 113 \"\" 'one\\\\ntwo'"], []),       # a backslash is written as two (ticket 260)
    "a page under params": ([{"name": "Controls", "params": [SPEED]}], None,
                            f'Speed Speed {NUMBER} 2 1 "" "" Controls 0', [], []),
}


def _arrived(label, files, name):
    pars, _values, declared, lines, _adjusted = ARRIVES[label]
    cparm, parm = _control(files, name)
    return len(cparm) == len(pars) and parm == lines and cparm[0].endswith(declared or "")


@pytest.mark.parametrize("label,place,mode", _in_turn(ARRIVES))
def test_what_is_declared_is_in_the_file(tools, label, place, mode):
    pars, values, _declared, _lines, adjusted = ARRIVES[label]
    files, said = _built(tools, PLACES[place](_ctl(pars, values)), mode)
    assert _arrived(label, files, "ctl"), _control(files)
    assert [s.partition(": ")[2] for s in said] == adjusted


@pytest.mark.parametrize("place,mode", EVERYWHERE)
def test_every_row_arrives_at_every_place(tools, place, mode):
    comps = [_ctl(row[0], row[1], name=f"c{i}") for i, row in enumerate(ARRIVES.values())]
    files, said = _built(tools, PLACES[place](*comps), mode)
    assert [n for i, n in enumerate(ARRIVES) if not _arrived(n, files, f"c{i}")] == []
    assert sorted(said) == sorted(f"c{i}: {line}" for i, row in enumerate(ARRIVES.values())
                                  for line in row[4])


# ---------------------------------------------------------------------------
# The rows that are refused
# ---------------------------------------------------------------------------
LIMIT = "the limit goes in"
REFUSED = {
    "a limit as a clamp": ([{**SPEED, "clampMax": 10}], None, f"{LIMIT} \"max\""),
    "a lower limit as a clamp": ([{**SPEED, "clampMin": -2}], None, f"{LIMIT} \"min\""),
    "one as a clamp": ([{**SPEED, "clampMax": 1}], None, f"{LIMIT} \"max\""),
    "zero as a clamp": ([{**SPEED, "clampMin": 0}], None, f"{LIMIT} \"min\""),
    "a word that is no clamp": ([{**SPEED, "clampMin": "banana"}], None, "true or false"),
    "a list as a clamp": ([{**SPEED, "clampMin": [True]}], None, "true or false"),
    "menu names and no type": ([{"name": "Shape", "menuNames": ["a", "b"]}], None,
                               '"type": "menu"'),
    "menu items on a text": ([{"name": "Shape", "type": "str", "menuItems": ["a", "b"]}], None,
                             '"type": "menu"'),
    "menu labels on a switch": ([{"name": "On", "type": "toggle", "menuLabels": ["a", "b"]}],
                                None, '"type": "menu"'),
    "too few labels for the items": (
        [{"name": "Mode", "type": "menu", "menuItems": ["a", "b"], "menuLabels": ["A"]}], None,
        "menuLabels must be a list as long as menuItems (2)"),
    "labels twice": (
        [{"name": "Mode", "type": "menu", "menuItems": [{"name": "a", "label": "A"}],
          "menuLabels": ["B"]}], None, "menuLabels"),
    "two parameters fit": ([SPEED, {"name": "Rate", "label": "SPEED"}], {"speed": 3},
                           "'Speed' and 'Rate'"),
    "two spellings of one key": ([{"name": "Tint", "type": "float", "style": "RGB"}], None,
                                 "'type' and 'style'"),
    "a page without a name": ([{"name": None, "parameters": [SPEED]}], None, "page"),
    "a page with one key more": ([{"name": "Look", "label": "L", "parameters": [SPEED]}], None,
                                 "page \"Look\""),
    "a value of a button": ([{"name": "Go", "type": "pulse"}], {"Go": 1}, "holds no value"),
    "a word for a number": ([SPEED], {"Speed": "fast"}, "not a number"),
}


@pytest.mark.parametrize("label,place,mode", _in_turn(REFUSED))
def test_what_cannot_be_kept_is_refused_by_both_tools(tools, label, place, mode):
    pars, values, words = REFUSED[label]
    sentence = _refused(tools, PLACES[place](_ctl(pars, values)), mode)
    assert words in sentence and "'ctl'" in sentence, sentence


@pytest.mark.parametrize("place,mode", EVERYWHERE)
def test_every_fault_is_named_at_every_place(tools, place, mode):
    """All of them at once, by both tools, before a file is written."""
    comps = [_ctl(row[0], row[1], name=f"c{i}") for i, row in enumerate(REFUSED.values())]
    verdict, answer, files = tools(PLACES[place](*comps), mode)
    errors, _warnings, message, _w = _said(verdict, answer)
    assert len(errors) == len(REFUSED) and answer["status"] == "ERROR" and not files
    for (label, row), said in zip(REFUSED.items(), errors):
        assert row[2] in said and said in message, label


# What a refusal says to write, written: label -> (the declaration, the values, a line)
FOLLOWED = {
    "a limit as a clamp": ([{**SPEED, "max": 10, "clampMax": True}], None,
                           'Speed Speed 1 1 0 0 3 10 10 2 1 "" "" Custom 0'),
    "a lower limit as a clamp": ([{**SPEED, "min": -2, "clampMin": True}], None,
                                 'Speed Speed 1 3 -2 -2 1 1 1 2 1 "" "" Custom 0'),
    "menu names and no type": ([{"name": "Shape", "menuNames": ["a", "b"], "type": "menu"}], None,
                               'Custom 4097 2 a a b b 0'),
    "an expression for a number": ([SPEED], {"Speed": {"expr": "absTime.seconds"}},
                                   "Speed 113 0 absTime.seconds"),
}


@both_modes
@pytest.mark.parametrize("label", list(FOLLOWED))
def test_the_advice_of_a_refusal_works(tools, label, mode):
    pars, values, line = FOLLOWED[label]
    files, _adjusted = _built(tools, PLACES["at the top"](_ctl(pars, values)), mode)
    assert any(got.endswith(line) for got in sum(_control(files), [])), files


def test_a_plain_expression_for_a_number_is_told_the_form(tools):
    sentence = _refused(tools, {"operators": [_ctl([SPEED], {"Speed": "me.digits"})]}, "tox")
    assert '{"expr": "me.digits"}' in sentence


# ---------------------------------------------------------------------------
# A built-in parameter beside a declared one
# ---------------------------------------------------------------------------
def _panel(kind, pars, parameters):
    shape = [{"name": "ball", "type": "sphere", "family": "SOP",
              "flags": {"render": True, "display": True}}]       # an empty one draws nothing
    return {"operators": [{"name": "ctl", "type": kind, "family": "COMP", "customPars": pars,
                           "parameters": parameters,
                           **({"operators": shape} if kind == "geometry" else {})}]}


@both_modes
def test_a_built_in_parameter_of_that_exact_name_wins(tools, mode):
    files, adjusted = _built(tools, _panel("container", [{"name": "W"}, {"name": "Opacity"}],
                                           {"w": 300, "W": 2, "opacity": 0.5}), mode)
    assert sorted(files["ctl.parm"][1:-1]) == ["W 64 2", "opacity 0 0.5", "w 0 300"]
    assert adjusted == []
    # a name for a list of built-in ones, too: ``t`` of a Camera COMP
    files, _ = _built(tools, _panel("camera", [{"name": "T"}], {"t": [1, 2, 3], "T": 4}), mode)
    assert {"tx 0 1", "ty 0 2", "tz 0 3", "T 64 4"} <= set(files["ctl.parm"])


XYZ = {"name": "Translate", "type": "xyz"}
MOVED = ["tx 0 1", "ty 0 2", "tz 0 3"]
# A name the build splits a list for. label -> (the component, the declaration, the values, the
# lines of its .parm file, the names an ``adjusted`` line says)
GROUPS = {
    "translate": ("geometry", [XYZ], {"translate": [1, 2, 3]}, MOVED, []),
    "rotate on a camera": ("camera", [{"name": "Rotate", "type": "xyz"}], {"rotate": [1, 2, 3]},
                           ["rx 0 1", "ry 0 2", "rz 0 3"], []),
    "by the label": ("geometry", [{"name": "Tr", "label": "Translate", "type": "xyz"}],
                     {"translate": [1, 2, 3]}, MOVED, []),
    "both": ("geometry", [XYZ], {"translate": [1, 2, 3], "Translate": [4, 5, 6]},
             MOVED + ["Translatex 64 4", "Translatey 64 5", "Translatez 64 6"], []),
    "a label of one number": ("geometry", [{"name": "Spin", "label": "Rotate"}],
                              {"rotate": [0, 45, 0]}, ["rx 0 0", "ry 0 45", "rz 0 0"], []),
    "in an object": ("geometry", [XYZ], {"translate": {"value": [1, 2, 3], "mode": "constant"}},
                     MOVED, []),
    "two of the three": ("geometry", [{"name": "Translate", "type": "xy"}],
                         {"translate": [1, 2]}, MOVED[:2], []),
    "a colour with its alpha": ("container", [{"name": "Bgcolor", "type": "rgba"}],
                                {"bgcolor": [1, 0, 0, 0.5]},
                                ["bgcolorr 0 1", "bgcolorg 0 0", "bgcolorb 0 0", "bgalpha 0 0.5"],
                                []),
    # no built-in parameter of that name: the declared one is meant
    "a component that does not move": ("base", [XYZ], {"translate": [1, 2, 3]},
                                       ["Translatex 64 1", "Translatey 64 2", "Translatez 64 3"],
                                       ["translate written as Translate"]),
    "fields it does not have": ("geometry", [{"name": "Pivot", "type": "xyz"}],
                                {"pivot": [1, 2, 3]},
                                ["Pivotx 64 1", "Pivoty 64 2", "Pivotz 64 3"],
                                ["pivot written as Pivot"]),
    "one number": ("geometry", [{"name": "Translate"}], {"translate": 5}, ["Translate 64 5"],
                   ["translate written as Translate"]),
}


TOKENS = {"geometry": "COMP:geo", "camera": "COMP:cam", "container": "COMP:container",
          "base": "COMP:base"}


@both_modes
@pytest.mark.parametrize("label", list(GROUPS))
def test_a_built_in_name_for_a_list_wins_too(tools, label, mode):
    """``translate`` is ``tx``, ``ty`` and ``tz`` of a Geometry COMP when it is given a list,
    whatever the component declares: it moved the object before."""
    kind, pars, values, lines, renamed = GROUPS[label]
    files, adjusted = _built(tools, _panel(kind, pars, values), mode)
    asked = re.compile(r"[rt][xyz] |bg|[A-Z]")
    got = [x for x in files["ctl.parm"] if asked.match(x)]
    assert sorted(_of_the_design(got, TOKENS[kind], lines)) == sorted(lines)
    assert len(adjusted) == len(renamed) and all(a in b for a, b in zip(renamed, adjusted))


@both_modes
def test_a_list_name_that_fits_a_declared_and_a_built_in_one_is_refused(tools, mode):
    """As a single name is: "Translate" is the label of the declared one and, but for the
    letter case, the built-in one. Both names the sentence gives work."""
    pars = [{"name": "Tr", "label": "Translate", "type": "xyz"}]
    sentence = _refused(tools, _panel("geometry", pars, {"Translate": [1, 2, 3]}), mode)
    assert "'Tr'" in sentence and "the built-in 'translate'" in sentence, sentence
    for name, line in (("Tr", "Trx 64 1"), ("translate", "tx 0 1")):
        files, _ = _built(tools, _panel("geometry", pars, {name: [1, 2, 3]}), mode)
        assert line in files["ctl.parm"]


@both_modes
def test_a_built_in_name_for_a_list_is_kept_where_nothing_can_be_declared(tools, mode):
    noise = {"name": "ctl", "type": "noise", "family": "TOP", "customPars": [XYZ],
             "parameters": {"translate": [1, 2, 3]}}
    _verdict, answer, files = tools({"operators": [noise]}, mode)
    assert answer["status"] == "SUCCESS" and set(MOVED) <= set(files["ctl.parm"]), answer


@both_modes
@pytest.mark.parametrize("value", [3, 0, 2.5, {"value": 3}, {"value": 3, "mode": "constant"}])
def test_a_number_for_a_python_parameter_is_an_expression(tools, value, mode):
    """As its default is: TouchDesigner reads nothing where a constant stands."""
    files, _ = _built(tools, {"operators": [_ctl([{"name": "Lst", "type": "python"}],
                                                 {"Lst": value})]}, mode)
    number = value["value"] if isinstance(value, dict) else value
    assert _control(files)[1] == [f'Lst 113 "" {number}']


@both_modes
@pytest.mark.parametrize("given,advice,clamped", [
    ({"max": 10, "clampMax": 1}, {"clampMax": True}, "1 0 0 3 10 10"),
    ({"min": -5, "clampMin": -2}, {"clampMin": True}, "3 -5 -5 1 1 1"),
    ({"min": -5, "clampMin": 0}, {"clampMin": False}, "1 -5 -5 1 1 1"),
    ({"clampMax": 10}, {"max": 10, "clampMax": True}, "1 0 0 3 10 10"),
])
def test_the_advice_for_a_clamp_keeps_the_limit_that_is_given(tools, given, advice, clamped, mode):
    """``"max": 10, "clampMax": 1`` was told to write ``"max": 1``."""
    par = {"name": "Speed", "type": "float", "default": 1}
    sentence = _refused(tools, {"operators": [_ctl([{**par, **given}])]}, mode)
    assert sentence.endswith(f": {json.dumps(advice)}."), sentence
    files, _ = _built(tools, {"operators": [_ctl([{**par, **given, **advice}])]}, mode)
    assert f" {clamped} 2 1 " in _control(files)[0][0]


@both_modes
def test_a_name_for_a_declared_and_a_built_in_parameter_is_refused(tools, mode):
    """"width" is the declared ``Width`` in another letter case and the word for the built-in
    ``w``. Both names the sentence gives work."""
    wide = [{"name": "Width"}]
    sentence = _refused(tools, _panel("container", wide, {"width": 300}), mode)
    assert "'Width'" in sentence and "'w'" in sentence and "built-in" in sentence, sentence
    for name, line in (("Width", "Width 64 300"), ("w", "w 0 300")):
        files, _ = _built(tools, _panel("container", wide, {name: 300}), mode)
        assert files["ctl.parm"][1:-1] == [line]
    # and with a value for the declared one, "width" can only mean the other
    files, _ = _built(tools, _panel("container", wide, {"width": 300, "Width": 2}), mode)
    assert sorted(files["ctl.parm"][1:-1]) == ["Width 64 2", "w 0 300"]


@pytest.mark.parametrize("values,shown,line,place,mode", [
    ({"Speed": 1, "speed": 3}, '"Speed": 1, "speed": 3', "Speed 64 3", "at the top", "toe"),
    ({"speed": 3, "Speed": 1}, '"speed": 3, "Speed": 1', "Speed 64 1", "inside another", "tox"),
    ({"Speed": 1, "speed": 3}, '"Speed": 1, "speed": 3', "Speed 64 3", "in containers", "tox"),
])
def test_one_value_twice_is_said_by_both_tools(tools, values, shown, line, place, mode):
    verdict, answer, files = tools(PLACES[place](_ctl([SPEED], values)), mode)
    errors, warnings, _message, built = _said(verdict, answer)
    assert errors == [] and answer["status"] == "SUCCESS"
    assert len(warnings) == 1 and shown in warnings[0] and warnings == built
    assert files["ctl.parm"][1:-1] == [line]


@both_modes
def test_an_equals_sign_is_left_out_and_said_wherever_an_expression_stands(tools, mode):
    """Ticket 259 leaves the "=" of a spreadsheet out and says so. It counts for every value and
    default here that is written as an expression; a text that is only a text keeps it."""
    pars = [SPEED, SRC, {"name": "Py", "type": "Python"}, {"name": "Tint", "type": "rgb"},
            {"name": "Say", "type": "str"},
            {"name": "Home", "type": "OP", "default": "=me.parent()"},
            {"name": "Pd", "type": "Python", "default": "=me.name"}]
    noise = {"name": "n1", "type": "noise", "family": "TOP"}     # needs no wire
    design = {"operators": [noise, _ctl(pars, {
        "Speed": {"expr": "=me.digits"}, "Src": "=op('n1')", "Py": "=me.path",
        "Tint": [{"expr": "=me.digits"}, 0, 1], "Say": "=me.digits"})]}
    verdict, answer, files = tools(design, mode)
    errors, warnings, _message, built = _said(verdict, answer)
    assert (errors, answer["status"]) == ([], "SUCCESS"), (verdict, answer)
    lines = files["ctl.parm"][1:-1]
    expressions = {line.split()[0] for line in lines if line.split()[1] == "113"}
    assert expressions == {"Speed", "Src", "Py", "Tintr", "Home", "Pd"}, lines
    assert not [line for line in lines if "=" in line and not line.startswith("Say ")], lines
    assert "Say 64 =me.digits" in lines
    assert not [line for line in files["ctl.cparm"] if "=" in line]
    assert {re.search(r"parameter '(\w+)'", said)[1] for said in warnings} == expressions
    assert len(warnings) == len(expressions) and sorted(warnings) == sorted(built)


@both_modes
def test_the_names_of_a_components_params_are_not_unknown(tools, mode):
    """Under ``params`` td_validate looks each name up; one that goes to a declared parameter
    is not looked up."""
    comp = {k: v for k, v in _ctl([SPEED]).items()}
    files, adjusted = _built(tools, {"operators": [{**comp, "params": {"speed": 3}}]}, mode)
    assert files["ctl.parm"][1:-1] == ["Speed 64 3"] and len(adjusted) == 1


# ---------------------------------------------------------------------------
# The guide's example, and a component given as the design
# ---------------------------------------------------------------------------
GUIDE = _REPO_ROOT / "Agents" / "experts" / "td_designer" / "build.md"


def _guide_example():
    text = GUIDE.read_text(encoding="utf-8")
    part = text[text.index("## Custom Parameters"):]
    return json.loads(re.search(r"```json\n(.*?)^```", part, re.S | re.M)[1])


@both_modes
def test_the_guides_example_is_a_design_with_every_control(tools, mode):
    design = _guide_example()
    assert [op["family"] for op in design["operators"]] == ["COMP"]
    files, adjusted = _built(tools, design, mode)
    cparm, parm = _control(files, "myComponent")
    assert adjusted == []
    assert files["myComponent.cparm"][1] == "pages 1 Controls"
    assert [line.split(" ", 1)[1] for line in cparm] == [
        'Speed Speed 1 1 0 0 1 10 10 2 1 "" "" Controls 0',
        f'Active Active {NUMBER} 2 1 "" "" Controls 1',
        f'Mode Mode {NUMBER} 2 0 soft "" Controls 4097 2 soft Soft hard Hard 2']
    assert parm == ["Speed 64 2.5", "Mode 64 hard"]
    lines = ["frequency 49 0 parent().par.Speed"]
    assert _of_the_design(files["lfo1.parm"][1:-1], "CHOP:lfo", lines) == lines


@both_modes
@pytest.mark.parametrize("wrap", [lambda d: d, lambda d: {"network_design": d}])
@pytest.mark.parametrize("key", ["customPars", "customPages", "custom_pars"])
def test_a_component_given_as_the_design_is_refused(tools, key, wrap, mode):
    """It was built without the component, its controls and its values, with SUCCESS."""
    component = _guide_example()["operators"][0]
    pars = component.pop("customPars")
    component.pop("family")
    component[key] = pars
    sentence = _refused(tools, wrap(component), mode)
    assert f'"{key}"' in sentence and '"operators"' in sentence and '"family": "COMP"' in sentence
    assert '"name": "myComponent", "type": "base"' in sentence
    # and as the sentence says
    files, _ = _built(tools, {"operators": [{**component, "family": "COMP"}]}, mode)
    assert len(_control(files, "myComponent")[0]) == 3


def test_an_empty_list_at_the_top_is_no_reason_to_refuse():
    for key in custom_pars.KEYS:
        design = {"operators": [_null()], key: []}
        assert design_reader.wrapper_problems(design) == []


def test_parameters_at_the_top_belong_on_an_operator():
    note, = design_reader.unread_notes({"operators": [_null()], "parameters": {"Speed": 2}})
    assert '"parameters"' in note and "on an operator" in note and "did you mean" not in note


# ---------------------------------------------------------------------------
# On an operator that carries none
# ---------------------------------------------------------------------------
@both_modes
@pytest.mark.parametrize("family", ["CHOP", "TOP", "SOP", "DAT", "POP"])
def test_a_script_operator_is_told_the_way_that_works(tools, family, mode):
    script = {"name": "script1", "type": "script", "family": family, "customPars": [SPEED],
              "parameters": {"Speed": 2.5}}
    verdict, answer, files = tools({"operators": [script]}, mode)
    errors, warnings, _message, built = _said(verdict, answer)
    assert errors == [] and len(warnings) == 1 and warnings == built
    sentence = warnings[0]
    assert "only a COMP carries them" not in sentence and "no effect" in sentence
    assert f"{family}:script" in sentence and "Speed" in sentence
    assert "script1.cparm" not in files
    assert not [line for line in files["script1.parm"] if line.startswith("Speed")]
    # the advice, word by word
    text = re.search(r'"callbacks": ("(?:[^"\\]|\\.)*")', sentence)
    assert re.findall(r"def (\w+)\(scriptOp\)", json.loads(text[1])) == ["onCook",
                                                                        "onSetupParameters"]
    compile(json.loads(text[1]), "callbacks", "exec")
    files, _ = _built(tools, {"operators": [
        {"name": "script2", "type": "script", "family": family,
         "callbacks": json.loads(text[1])}]}, mode)
    assert "appendFloat('Speed')" in "\n".join(files["script2_callbacks.text"])


@both_modes
def test_another_operator_leaves_the_declared_values_out(tools, mode):
    """But not a value for a parameter it has, whatever the design declares beside it."""
    noise = {"name": "n1", "type": "noise", "family": "TOP",
             "customPars": [SPEED, {"name": "Period"}],
             "parameters": {"Speed": 2.5, "Period": 3, "amp": 0.5}}
    verdict, answer, files = tools({"operators": [noise]}, mode)
    _errors, warnings, _message, built = _said(verdict, answer)
    assert len(warnings) == 1 and warnings == built and "no effect" in warnings[0]
    assert "Speed" in warnings[0] and "Period" not in warnings[0]
    assert files["n1.parm"][1:-1] == ["period 0 3", "amp 0 0.5"]


@both_modes
def test_a_palette_component_is_said_to_bring_its_own(tools, mode):
    verdict, answer, _files = tools({"operators": [
        {"name": "glow", "palette": "bloom", "customPars": [SPEED]}]}, mode)
    _errors, warnings, _message, built = _said(verdict, answer)
    mine = [w for w in warnings if "no effect" in w]
    assert len(mine) == 1 and mine[0] in built and "its own" in mine[0]
    assert "only a COMP" not in mine[0]


# ---------------------------------------------------------------------------
# One rule
# ---------------------------------------------------------------------------
def test_the_words_for_a_clamp_are_the_ones_for_a_flag():
    for word, on in (("on", True), ("Yes", True), ("TRUE", True), ("off", False), ("no", False),
                     ("False", False)):
        assert operator_flags.yes_or_no(word) is on
        pars, _pages, problems = custom_pars.check_custom_pars(
            {"customPars": [{**SPEED, "clampMin": word}]}, "c")
        assert problems == [] and pars[0]["range"][0][0] == (3 if on else 1)
    assert operator_flags.yes_or_no("banana") is None and operator_flags.yes_or_no(5) is None


def test_reading_a_design_writes_nothing_to_it():
    comp = _ctl([SPEED], {"speed": 3})
    before = copy.deepcopy(comp)
    taken = custom_pars.take(comp, comp["parameters"], "ctl", "COMP:base")
    assert comp == before
    assert taken.entries == [("Speed", 64, 3, None)] and taken.rest == {}
    assert taken.renamed == [("speed", "Speed")]


def test_without_a_knowledge_base_only_the_exact_name_is_taken(monkeypatch):
    """Nobody can say then whether ``tx`` is a built-in parameter beside a declared ``Tx``."""
    from core import param_names

    def no_kb(*_args, **_kw):
        raise OSError("no KB")
    monkeypatch.setattr(param_names, "load_kb", no_kb)
    taken = custom_pars.take(_ctl([{"name": "Tx"}]), {"tx": 5, "Tx": 7}, "ctl", "COMP:geo")
    assert taken.entries == [("Tx", 64, 7, None)] and taken.rest == {"tx": 5}


def test_any_module_of_the_engine_can_be_the_first_one_loaded():
    """Two modules that need each other load only in one order, and the reader of this module's
    rule changed that order: ``operator_flags`` first failed on a name ``built_empty`` took
    out of it before it was there."""
    core = Path(custom_pars.__file__).parent
    names = sorted(p.stem for p in core.glob("*.py") if p.stem != "__init__")
    script = (
        "import importlib, sys\n"
        "for name in sys.argv[1:]:\n"
        "    for loaded in [m for m in sys.modules if m == 'core' or m.startswith('core.')]:\n"
        "        del sys.modules[loaded]\n"
        "    try:\n"
        "        importlib.import_module('core.' + name)\n"
        "    except ImportError as e:\n"
        "        print(name, e)\n")
    done = subprocess.run([sys.executable, "-c", script, *names], cwd=core.parent,
                          capture_output=True, text=True, timeout=120)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
