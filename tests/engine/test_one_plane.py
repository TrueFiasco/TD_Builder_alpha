"""Ticket 291: an operator that turns in one plane gets its one angle.

A Transform TOP has one parameter for its turn, ``rotate``. The build wrote ``rx`` and ``ry``
from ordinary designs (``"rotate": [0, 0, 45]``), and TouchDesigner 2025.33550 answers a file
with such a line with a window "Backwards Compatibility Issue": loaded by a script, it stops
the live connection until a person clicks it. On a Circle, Rectangle and Mirror TOP the same
lines set nothing (both read live on 24 December 2026).

Nineteen operators are like that (``core/one_plane.py`` finds them in the knowledge base):

  a list    ``[x, y, z]`` is written as the one angle, z. x and y other than 0 are named
  a name    ``rz``, ``rotatez``, ``rotate`` and ``r`` are the angle; ``rx``, ``ry``, ``rotatex``, ``rotatey`` are
            left out and named

in the same words by td_validate and both builders, and no line under another name is written.
"""
from __future__ import annotations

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

from core import design_parts, menu_values, node_layout, one_plane, param_names  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
PLACES = {"top level": lambda ops: {"operators": ops},
          "in a component": lambda ops: {"operators": [
              {"name": "c", "type": "base", "family": "COMP", "operators": ops}]}}
EVERYWHERE = pytest.mark.parametrize("place", list(PLACES))
EXPR = "absTime.seconds"


def _op(token="TOP:transform", name="t1", **kw):
    family, _, kind = token.partition(":")
    return {"name": name, "type": kind, "family": family, **kw}


def _list(token, name, angle, left):
    return (f"'t1': parameter '{name}' is a list for x, y and z, and {token} turns in one plane "
            f"only: its one angle, {one_plane.code_of(token)}, gets {angle}. Left out: {left}.")


def _name(token, name, value, axis):
    return (f"\"{name}\" turns an operator round {axis}, and {token} turns in one plane only, by "
            f"its one angle, {one_plane.code_of(token)}, so {value} was left out.")


# label -> (the parameters, the lines of the turn in the file, what is said)
TRANSFORM = "TOP:transform"
TURNS = {
    "a list": ({"rotate": [0, 0, 45]}, ["rotate 0 45"], []),
    "a list for r": ({"r": [0, 0, 45]}, ["rotate 0 45"], []),
    "a list of decimals": ({"rotate": [0.0, 0.0, 12.5]}, ["rotate 0 12.5"], []),
    "a list with an expression": ({"rotate": [0, 0, {"expr": EXPR}]}, [f"rotate 49 0 {EXPR}"], []),
    "an expression as a text in the list": ({"r": [0, 0, EXPR]}, [f"rotate 49 0 {EXPR}"], []),
    "a list and one expression": ({"rotate": {"expr": EXPR, "value": [0, 0, 45]}},
                                  [f"rotate 49 45 {EXPR}"], []),
    "a list with a raw angle": ({"rotate": [0, 0, {"raw": 45}]}, ["rotate 0 45"], []),
    "zeros as texts and objects": ({"rotate": ["0", {"value": 0}, 45]}, ["rotate 0 45"], []),
    "a list of one": ({"r": [45]}, ["rotate 0 45"], []),
    "a list of two zeros": ({"rotate": [0, 0]}, ["rotate 0 0"], []),
    "a list that turns round x and y too": (
        {"rotate": [10, 20, 45]}, ["rotate 0 45"],
        [_list(TRANSFORM, "rotate", "45", "10 (x) and 20 (y)")]),
    "a list for x alone": ({"r": [45, 0, 0]}, ["rotate 0 0"],
                           [_list(TRANSFORM, "r", "0", "45 (x)")]),
    "a list of two": ({"rotate": [0, 20]}, ["rotate 0 0"],
                      [_list(TRANSFORM, "rotate", "0", "20 (y)")]),
    "an expression for x": ({"rotate": [{"expr": EXPR}, 0, 45]}, ["rotate 0 45"],
                            [_list(TRANSFORM, "rotate", "45", f'{{"expr": "{EXPR}"}} (x)')]),
    "three names": ({"rotatex": 10, "rotatey": 20, "rotatez": 45}, ["rotate 0 45"],
                    [_name(TRANSFORM, "rotatex", "10", "x"),
                     _name(TRANSFORM, "rotatey", "20", "y")]),
    "rx and ry": ({"rx": 0, "ry": 0}, [],
                  [_name(TRANSFORM, "rx", "0", "x"), _name(TRANSFORM, "ry", "0", "y")]),
    "rx as an expression": ({"rx": {"expr": EXPR}}, [],
                            [_name(TRANSFORM, "rx", f'the expression "{EXPR}"', "x")]),
    "ry unchecked": ({"ry": {"raw": 20}}, [], [_name(TRANSFORM, "ry", "20", "y")]),
    "a list under rx": ({"rx": [10]}, [], [_name(TRANSFORM, "rx", "[10]", "x")]),
    "capitals": ({"RX": 10, "RotateZ": 45}, ["rotate 0 45"],
                 [_name(TRANSFORM, "RX", "10", "x")]),
    "rotatez": ({"rotatez": 45}, ["rotate 0 45"], []),
    "rz": ({"rz": 45}, ["rotate 0 45"], []),
    "rz as an expression": ({"rz": {"expr": EXPR}}, [f"rotate 49 0 {EXPR}"], []),
    "a list of one under rz": ({"rz": [45]}, ["rotate 0 45"], []),
    "a list under rz": ({"rz": [0, 0, 45]}, ["rotate 0 45"], []),
    "a list under rotatez that turns round x too": (
        {"rotatez": [10, 0, 45]}, ["rotate 0 45"],
        [_list(TRANSFORM, "rotatez", "45", "10 (x)")]),
    "r": ({"r": 45}, ["rotate 0 45"], []),
    "R": ({"R": 45}, ["rotate 0 45"], []),
    "r as an expression": ({"r": {"expr": EXPR}}, [f"rotate 49 0 {EXPR}"], []),
    "r as an expression in a text": ({"r": EXPR}, [f"rotate 49 0 {EXPR}"], []),
    "r unchecked": ({"r": {"raw": 45}}, ["rotate 0 45"], []),
    "rotate": ({"rotate": 45}, ["rotate 0 45"], []),
}
# "rotate" alone is an ordinary name, and no build finds the name of one without a KB.
EVERY_TURN = pytest.mark.parametrize("label", [
    pytest.param(label, marks=pytest.mark.requires_kb if label == "rotate" else ())
    for label in TURNS])
_TURN_LINE = re.compile(r"^(r|rx|ry|rz|rotate\w*) ", re.IGNORECASE)


def _build(folder, design, mode):
    """-> ({file: its text}, the build's warnings)"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = ToeBuilderBridge(str(folder), verbose=False)
        b.build_from_design(copy.deepcopy(design), "p")
    return ({p.relative_to(folder).as_posix(): p.read_bytes().decode()
             for p in sorted(Path(folder).rglob("*.parm"))}, list(b.build_warnings))


def _turn_lines(files, name="t1"):
    texts = [text for path, text in files.items() if path.endswith(f"/{name}.parm")]
    return [line for text in texts for line in text.splitlines() if _TURN_LINE.match(line)]


def _about_turns(sentences):
    return [s for s in sentences if "turns in one plane only" in s]


def _checked(design, mode):
    """What td_validate says of the turns, without the tool in front of it."""
    parts = design_parts.settle(copy.deepcopy(design), as_tox=mode == "tox",
                                specs=node_layout.load_docked_specs(), toe=mode == "toe")
    assert parts.problems == []
    return _about_turns(parts.left_over) + _about_turns(menu_values.stands_for_several(parts))


def _placed(said, place):
    """A sentence begins with the operator's place below the root: a list's, as every warning
    of a list does since tickets 254 and 245, and a name's."""
    at = "c/t1" if place == "in a component" else "t1"
    return [f"'{at}': {s[len(chr(39) + 't1' + chr(39) + ': '):]}" if s.startswith("'t1': ")
            else f"'{at}': {s}" for s in said]


# ---------------------------------------------------------------------------
# The Transform TOP, with and without a knowledge base
# ---------------------------------------------------------------------------
@BOTH_MODES
@EVERYWHERE
@EVERY_TURN
def test_a_transform_top_gets_its_one_angle(tmp_path, label, place, mode):
    params, lines, said = TURNS[label]
    design = PLACES[place]([_op(parameters=params)])
    files, warnings = _build(tmp_path / "out", design, mode)
    assert _turn_lines(files) == lines
    assert _about_turns(warnings) == _placed(said, place) == _checked(design, mode)


@pytest.mark.parametrize("label", [label for label in TURNS if label != "rotate"])
def test_it_never_gets_rx_or_ry_without_a_knowledge_base(tmp_path, monkeypatch, label):
    """These two lines open a window in TouchDesigner, so the one operator known to do so is
    known by name (``one_plane.MEASURED``). Nothing an earlier test read may answer here."""
    def no_kb(path=None):
        raise OSError("no knowledge base")
    monkeypatch.setattr(param_names, "load_kb", no_kb)
    monkeypatch.setattr(param_names, "_param_cache", {})
    params, lines, said = TURNS[label]
    design = PLACES["top level"]([_op(parameters=params)])
    files, warnings = _build(tmp_path / "out", design, "tox")
    assert _turn_lines(files) == lines and _about_turns(warnings) == _placed(said, "top level")


@pytest.mark.parametrize("spelled", [{"type": "transform", "family": "TOP"},
                                     {"type": "transformTOP"}, {"type": "TOP:transform"},
                                     pytest.param({"type": "Transform", "family": "TOP"},
                                                  marks=pytest.mark.requires_kb)])
def test_however_the_type_is_spelled(tmp_path, spelled):
    design = {"operators": [{"name": "t1", **spelled, "parameters": {
        "rotatex": 10, "rotatez": 45}}]}
    files, warnings = _build(tmp_path / "out", design, "tox")
    assert _turn_lines(files) == ["rotate 0 45"] and len(_about_turns(warnings)) == 1


def test_the_expressions_of_a_design_are_read_the_same_way(tmp_path):
    design = {"operators": [_op(expressions={"rz": EXPR, "rx": EXPR})]}
    files, warnings = _build(tmp_path / "out", design, "tox")
    assert _turn_lines(files) == [f"rotate 49 0 {EXPR}"] and len(_about_turns(warnings)) == 1


TWICE = pytest.mark.parametrize("params", [
    {"rotate": [0, 0, 45], "rz": 30}, {"rotate": [0, 0, 45], "r": 30},
    pytest.param({"rotate": 45, "r": 30}, marks=pytest.mark.requires_kb),
    pytest.param({"r": 45, "rotate": 30}, marks=pytest.mark.requires_kb),
    {"r": 45, "rotate": [30]}, {"rz": 45, "R": 30}, {"r": 45, "rz": [0, 0, 30]},
], ids=json.dumps)


@BOTH_MODES
@TWICE
def test_the_angle_given_twice_is_written_once_and_named(tmp_path, params, mode):
    design = {"operators": [_op(parameters=params)]}
    files, warnings = _build(tmp_path / "out", design, mode)
    assert _turn_lines(files) == ["rotate 0 30"]
    twice, = [w for w in warnings if "is given more than once" in w]
    assert "the parameter rotate" in twice and f'Only the last, "{list(params)[1]}"' in twice
    settled = design_parts.settle(copy.deepcopy(design), as_tox=mode == "tox")
    assert menu_values.given_twice(settled.design) == [twice]


@pytest.mark.parametrize("params,said", [
    ({"rotate": [0, 0, 45, 1]}, "'t1': parameter 'rotate' has 1 field, rotate, and the list "
                                "gives 4 values. Left over: 0, 45, 1."),
    ({"r": [0, 0, 45, 1]}, "'t1': parameter 'r' has 1 field, rotate, and the list gives 4 "
                           "values. Left over: 0, 45, 1."),
    ({"r": []}, "'t1': parameter 'r' is []. TOP:transform turns in one plane: write its one "
                "angle without the list: {\"rotate\": 45}."),
    ({"rotate": [0, 0, None]}, None),
    ({"rz": []}, "'t1': parameter 'rz' is []. TOP:transform turns in one plane: write its one "
                 "angle without the list: {\"rotate\": 45}."),
    ({"rz": [0, 0, 45, 1]}, "'t1': parameter 'rz' is [0, 0, 45, 1]. TOP:transform turns in one "
                            "plane: write its one angle without the list: {\"rotate\": 45}."),
    *[({name: value}, f"'t1': parameter '{name}' is {value}. TOP:transform turns in one plane: "
                      "write its one angle without the list: {\"rotate\": 45}.")
      for name, value in [("rotate", [0, 0, [45]]), ("r", [[45]]), ("rz", [[0, 0, 45]]),
                          ("rotate", [0, 0, {"value": [45]}])]],
])
def test_a_list_no_build_can_use_is_refused_with_the_one_name(params, said):
    parts = design_parts.settle({"operators": [_op(parameters=params)]}, as_tox=True,
                                specs=node_layout.load_docked_specs(), toe=False)
    problem, = parts.problems
    assert "rx" not in problem and (said is None or problem == said)


@pytest.mark.parametrize("token", ["COMP:geo", "COMP:base", "TOP:noise", "SOP:transform",
                                   "CHOP:noise"])
def test_an_operator_that_turns_in_space_is_built_as_before(tmp_path, token):
    design = {"operators": [_op(token, parameters={"r": [10, 20, 45]})]}
    files, warnings = _build(tmp_path / "out", design, "tox")
    assert _turn_lines(files) == ["rx 0 10", "ry 0 20", "rz 0 45"]
    assert _about_turns(warnings) == []


# ---------------------------------------------------------------------------
# The other operators, which the knowledge base knows
# ---------------------------------------------------------------------------
ONE_ANGLE = {
    **dict.fromkeys(("CHOP:blobtrack", "CHOP:laser", "TOP:circle", "TOP:layout", "TOP:mirror",
                     "TOP:rectangle", "TOP:transform"), "rotate"),
    **dict.fromkeys(("TOP:add", "TOP:comp", "TOP:cross", "TOP:diff", "TOP:fit", "TOP:inside",
                     "TOP:multiply", "TOP:outside", "TOP:over", "TOP:screen", "TOP:sub",
                     "TOP:under"), "r"),
}


@pytest.mark.requires_kb
def test_these_operators_turn_in_one_plane_by_the_knowledge_base():
    """TouchDesigner 2025.33550's own parameters say the same nineteen: ``rotate`` or ``r``, and
    none of ``rx``, ``ry``, ``rz``. Three more have one of the two names for another thing (a
    switch of the Object CHOP, the red channel of the TOP to CHOP)."""
    tokens = param_names._by_token()[0]
    assert {t: one_plane.code_of(t) for t in tokens if one_plane.code_of(t)} == ONE_ANGLE
    for token in ONE_ANGLE:     # none has a name this rule takes for another one
        assert not set(one_plane._AXIS) & set(param_names.codes_of(token)), token


@pytest.mark.requires_kb
@pytest.mark.parametrize("token", list(ONE_ANGLE))
def test_each_of_them_gets_its_angle_and_no_other_line(tmp_path, token):
    code = ONE_ANGLE[token]
    for i, (params, count) in enumerate([
            ({"rotate": [0, 0, 45]}, 0), ({"r": [0, 0, 45]}, 0), ({"rz": 45}, 0),
            ({"rotatez": 45}, 0), ({"r": 45}, 0), ({"R": 45}, 0), ({"rotate": 45}, 0),
            ({"rz": [45]}, 0), ({"r": [1, 2, 45]}, 1), ({"rx": 1, "rotatey": 2, "rz": 45}, 2)]):
        design = {"operators": [_op(token, parameters=params)]}
        files, warnings = _build(tmp_path / str(i), design, "tox")
        assert _turn_lines(files) == [f"{code} 0 45"], params
        assert len(_about_turns(warnings)) == count and _about_turns(warnings) == _checked(
            design, "tox"), params


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@BOTH_MODES
@EVERYWHERE
@pytest.mark.parametrize("key", ["parameters", "params"])
@EVERY_TURN
def test_both_tools_say_the_same(server, tmp_path, monkeypatch, label, key, place, mode):
    """Under ``params`` too, where td_validate checks each name against the knowledge base:
    a former name that has a place is no unknown one."""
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
    params, lines, said = TURNS[label]
    design = PLACES[place]([_op(**{key: params})])

    def ask(tool, **arguments):
        return json.loads(asyncio.run(
            server.call_tool(tool, copy.deepcopy(arguments)))[0].text)

    verdict = ask("td_validate", network=design)
    assert verdict["valid"] is True, verdict
    assert _about_turns([w["message"] for w in verdict["warnings"]]) == _placed(said, place)
    folder = tmp_path / "out"
    answer = ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                 mode=mode)
    assert answer["status"] == "SUCCESS", answer
    assert _about_turns(answer.get("warnings", [])) == _placed(said, place)
    files = {p.relative_to(folder).as_posix(): p.read_bytes().decode()
             for p in folder.rglob("*.parm")}
    assert _turn_lines(files) == lines


@pytest.mark.requires_kb
@pytest.mark.parametrize("token", ["TOP:transform", "TOP:circle", "TOP:comp"])
def test_a_list_and_one_expression_is_said_of_by_neither_tool(server, tmp_path, monkeypatch,
                                                               token):
    """The expression is the one angle's, and written: no sentence of either tool says it was
    lost. Every warning is read, not only those about turns (the sentence for a list and one
    expression that is split is ``design_parts``'s, from ``main``)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge

    def packed(self, name):
        path = Path(self.output_dir) / f"{name}.toe"
        path.write_bytes(b"packed " * 60)
        return path

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed)
    code = ONE_ANGLE[token]
    # one wire in, as a Transform TOP needs, so that no warning is left about its input
    design = {"operators": [_op("TOP:noise", "n1"),
                            _op(token, parameters={code: {"expr": EXPR, "value": [0, 0, 45]}})],
              "connections": [{"from": "n1", "to": "t1"}]}

    def ask(tool, **arguments):
        return json.loads(asyncio.run(
            server.call_tool(tool, copy.deepcopy(arguments)))[0].text)

    verdict = ask("td_validate", network=design)
    assert verdict["valid"] is True and verdict["warnings"] == [], verdict["warnings"]
    folder = tmp_path / "out"
    answer = ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                 mode="toe")
    assert answer["status"] == "SUCCESS" and not answer.get("warnings"), answer
    files = {p.relative_to(folder).as_posix(): p.read_bytes().decode()
             for p in folder.rglob("*.parm")}
    assert _turn_lines(files) == [f"{code} 49 45 {EXPR}"]


@BOTH_MODES
@pytest.mark.parametrize("name", [pytest.param("rotate", marks=pytest.mark.requires_kb), "r"])
def test_the_angle_s_own_expression_comes_before_one_for_the_whole_list(tmp_path, mode, name):
    """As on ``main`` (``inline_expression or for_all``): an expression in the list, in the
    place of the angle, is the angle's, before one given for all of the list."""
    design = {"operators": [_op(parameters={name: [0, 0, {"expr": "me.digits"}]},
                                expressions={name: EXPR})]}
    files, _warnings = _build(tmp_path / "out", design, mode)
    assert _turn_lines(files) == ["rotate 49 0 me.digits"]
