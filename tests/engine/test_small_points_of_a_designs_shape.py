"""Ticket 281: small points about the shape of a design, each in both tools.

What a design says and a build does otherwise without a word: the type of a component
loaded from a file, a third number of a position, a value on a pulse, a table given with
commas, a parameter without a name; a warning only one of the tools gave; and an answer that
named the wrong place, or ended in an error with the file written.
"""
import copy
import functools
import json

import pytest

from design_tools import build, cells, parm, refusal, run, validate
from core.format_converter import DesignError, FormatConverter  # design_tools set the paths up
from validation.td_rules_validator import TDRulesValidator

pytestmark = pytest.mark.usefixtures("no_packing")

NOISE = {"name": "n1", "type": "noise", "family": "TOP"}


def _op(kind, name="x", **more):
    family, _, type_ = kind.partition(":")
    return {"name": name, "type": type_, "family": family, **more}


@functools.cache
def _stack():
    """The converter and the validator, made once: each reads the KB."""
    return FormatConverter(), TDRulesValidator()


def both(folder, *operators, **design):
    """(the folder of the .toe's top level, its builder, the warnings td_validate gives) of
    a design whose two builds say the same."""
    design = {"operators": list(operators), **design}
    top, b = run(folder / "toe", design, False)
    assert run(folder / "tox", design, True)[1].build_warnings == b.build_warnings
    converter, validator = _stack()
    report = validator.validate(converter.from_builder(copy.deepcopy(design)))
    assert not report.errors, report.errors
    return top, b, [w.message for w in report.warnings]


def one(folder, about, *operators, **design):
    """(the folder, the one sentence with ``about`` in it, which both tools say)."""
    top, b, words = both(folder, *operators, **design)
    mine = [w for w in b.build_warnings if about in w]
    assert len(mine) == 1 and mine == [w for w in words if about in w], (b.build_warnings, words)
    return top, mine[0]


# ---------------------------------------------------------------------------
# An external .tox
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("given, token", [
    ({"type": "geometry"}, "COMP:geo"), ({"type": "geometryCOMP"}, "COMP:geo"),
    ({"type": "COMP:container"}, "COMP:container"),
    ({"type": "container", "family": "COMP"}, "COMP:container"),
    ({}, "COMP:base"), ({"type": "noise", "family": "TOP"}, "COMP:base")])
@pytest.mark.requires_kb
def test_a_component_loaded_from_a_file_keeps_its_type(tmp_path, given, token):
    design = {"operators": [{"name": "x", "external_tox": "parts/x.tox", **given}]}
    # Not ``both``: each build names the missing file by its own project, so the two say
    # different words here.
    for tox in (False, True):
        top, _b = run(tmp_path / ("tox" if tox else "toe"), design, tox)
        assert (top / "x.n").read_text().split("\n")[0] == token
        assert parm(top / "x.parm")["externaltox"] == "0 parts/x.tox"
    converter, validator = _stack()
    assert not validator.validate(converter.from_builder(copy.deepcopy(design))).errors


# ---------------------------------------------------------------------------
# The answer of a build
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_a_container_without_operators_is_built(server, tmp_path, mode):
    answer = build(server, tmp_path, {"containers": [
        {"name": "c1", "operators": None}, {"name": "c2", "operators": [NOISE]}]}, mode)
    assert answer["status"] == "SUCCESS", answer
    assert answer["features_used"] == {"containers": True, "palette": False, "external_tox": False}


@pytest.mark.requires_kb
def test_a_component_deep_in_the_design_is_a_feature_used(server, tmp_path):
    inner = [{"name": "p", "palette": "bloom"}, {"name": "e", "external_tox": "a.tox"}]
    answer = build(server, tmp_path, {"operators": [_op("COMP:base", operators=[
        _op("COMP:base", "y", children=inner)])]}, "toe")
    assert answer["features_used"] == {"containers": False, "palette": True, "external_tox": True}


@pytest.mark.requires_kb
# ---------------------------------------------------------------------------
# Warnings only one of the tools gave
# ---------------------------------------------------------------------------
def test_an_expression_for_an_operator_that_is_not_there(tmp_path):
    entry = {"operator": "nosuch", "param": "tz", "expression": "absTime.seconds"}
    _top, sentence = one(tmp_path, "had no effect", NOISE, expressions=[entry])
    assert "'nosuch'" in sentence and "no operator of the design has that path" in sentence


@pytest.mark.requires_kb
def test_an_expression_by_the_name_of_the_file_is_no_mistake(tmp_path):
    """td_validate does not know what the file will be called (here ``p``)."""
    top, b, words = both(tmp_path, NOISE, expressions=[
        {"operator": "p/n1", "param": "period", "expression": "me.digits"}])
    assert not b.build_warnings and not [w for w in words if "no effect" in w]
    assert parm(top / "n1.parm")["period"] == "49 0 me.digits"


@pytest.mark.requires_kb
@pytest.mark.parametrize("comp", [
    _op("COMP:base", operators=[NOISE]), _op("COMP:geometry", operators=[NOISE]),
    _op("COMP:base"), {"name": "x", "palette": "bloom"}],
    ids=["with children", "another name of a type", "empty", "palette"])
def test_uniforms_on_a_component(tmp_path, comp):
    one(tmp_path, "`uniforms` has no effect", {**comp, "uniforms": {"uA": 0.7}})


@pytest.mark.requires_kb
def test_uniforms_on_a_palette_component_among_the_containers(tmp_path):
    one(tmp_path, "`uniforms` has no effect",
        containers=[{"name": "x", "palette": "bloom", "uniforms": {"uA": 0.7}}])


# ---------------------------------------------------------------------------
# The place in the network, and the one in the scene
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.parametrize("tile", [[700, 800], [700, 800, 130, 90], [700, 800, 130]])
def test_a_tile_may_leave_its_size_out(server, tmp_path, tile):
    op = _op("TOP:noise", position={"tile": tile})
    verdict = validate(server, {"operators": [op]})
    assert verdict["valid"] is True, verdict
    top, _b, _words = both(tmp_path, op)
    assert "\ntile 700 800 130 90\n" in (top / "x.n").read_text()
    assert _stack()[0].from_builder({"operators": [op]}).operators[0].position.tile == \
        [700, 800, 130, 90]


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind, at", [
    ("COMP:camera", [0, 2, 8]), ("COMP:light", {"x": 0, "y": 2, "z": 8}),
    ("COMP:ambient", [0, 2, 8])])
def test_a_place_in_the_scene_goes_under_tx_ty_and_tz(tmp_path, kind, at):
    _top, sentence = one(tmp_path / "a", "place in the network", _op(kind, position=at))
    assert '"parameters": "tx": 0, "ty": 2, "tz": 8.' in sentence, sentence
    top, b, _words = both(tmp_path / "b", _op(kind, parameters={"tx": 0, "ty": 2, "tz": 8}))
    assert parm(top / "x.parm")["tz"] == "0 8" and not b.build_warnings


@pytest.mark.requires_kb
def test_a_third_number_has_no_place_on_another_operator(tmp_path):
    _top, sentence = one(tmp_path, "place in the network", _op("TOP:noise", position=[100, 200, 5]))
    assert "5 is not read" in sentence and "tx" not in sentence, sentence


@pytest.mark.requires_kb
@pytest.mark.parametrize("at", [[100, 200, 0], [100, 200, 130, 90], {"tile": [1, 2, 130, 90]},
                                {"x": 1, "y": 2}, [100, 200]])
def test_a_position_that_loses_nothing_is_quiet(tmp_path, at):
    _top, b, words = both(tmp_path, _op("TOP:noise", position=at))
    assert not b.build_warnings and not [w for w in words if "place in" in w]


# ---------------------------------------------------------------------------
# Parameters without a line
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.parametrize("kind, code, value", [
    ("COMP:window", "winopen", True), ("CHOP:timer", "start", 1), ("CHOP:timer", "Start", "on"),
    ("TOP:moviefilein", "reloadpulse", {"value": 1})])
def test_a_pulse_has_no_line(tmp_path, kind, code, value):
    top, sentence = one(tmp_path, "is a pulse", _op(kind, parameters={code: value}))
    assert f"op('x').par.{code.lower()}.pulse()" in sentence, sentence
    assert code.lower() not in parm(top / "x.parm")


@pytest.mark.requires_kb
def test_a_pulse_that_is_off_or_runs_on_an_expression(tmp_path):
    top, b, words = both(tmp_path, _op("CHOP:timer", parameters={
        "start": 0, "cuepulse": False, "initialize": {"expr": "me.digits"}, "play": 1}))
    lines = parm(top / "x.parm")
    assert "start" not in lines and "cuepulse" not in lines
    assert lines["initialize"] == "49 0 me.digits" and lines["play"] == "0 1"
    assert not [w for w in b.build_warnings + words if "pulse" in w]


@pytest.mark.requires_kb
def test_a_pulse_given_unchecked_is_written(tmp_path):
    top, _b, words = both(tmp_path, _op("CHOP:timer", parameters={"start": {"raw": "1"}}))
    assert parm(top / "x.parm")["start"] == "0 1" and not [w for w in words if "is a pulse" in w]


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", ["", "  "])
def test_a_parameter_without_a_name_is_left_out(tmp_path, name):
    top, _sentence = one(tmp_path, "without a name", _op("TOP:noise", parameters={
        name: 1, "period": 2}))
    assert (top / "x.parm").read_text().split("\n")[:3] == ["?", "period 0 2", "?"]


@pytest.mark.requires_kb
# ---------------------------------------------------------------------------
# A table with commas
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["a,b\n1,2", 'a,b\n"x, y",2\n', "a, b, c\n1, 2, 3"])
def test_a_table_with_commas_has_one_column(tmp_path, text):
    top, sentence = one(tmp_path, "has commas and no tab", _op("DAT:table", content=text))
    assert {len(row) for row in cells(top / "x.table")} == {1}
    example = sentence.partition('"rows": ')[2].partition(", or put")[0]
    rows = json.loads(example)
    top, b, _words = both(tmp_path / "b", _op("DAT:table", rows=rows))
    assert cells(top / "x.table") == rows and not b.build_warnings
    assert len(rows) == 2 and len(rows[0]) == len(rows[1]) > 1


@pytest.mark.requires_kb
@pytest.mark.parametrize("op", [
    _op("DAT:table", content="a\tb,c\n1\t2,5"), _op("DAT:table", content="a,b\nplain"),
    _op("DAT:table", content="Hello, World\nBye, World"), _op("DAT:text", content="a,b\n1,2"),
    _op("DAT:table", rows=[["a,b"], ["1,2"]])],
    ids=["tabs", "not every line", "sentences", "a text", "rows"])
def test_commas_that_belong_to_the_cells_are_quiet(tmp_path, op):
    _top, b, words = both(tmp_path, op)
    assert not [w for w in b.build_warnings + words if "commas" in w]


# ---------------------------------------------------------------------------
# The place a sentence names
# ---------------------------------------------------------------------------
def _refused(folder, design) -> str:
    with pytest.raises(DesignError) as stop:
        _stack()[0].from_builder(copy.deepcopy(design))
    assert refusal(folder / "toe", design, False) == refusal(folder / "tox", design, True) \
        == str(stop.value)
    return str(stop.value)


@pytest.mark.requires_kb
def test_two_lists_are_named_by_their_places(tmp_path):
    lost = {"name": "lost", "operators": [NOISE]}
    kept = {"name": "kept", "operators": [NOISE]}
    sentence = _refused(tmp_path / "a", {"containers": [{
        "name": "a", "containers": [kept], "network": {"containers": [lost]}}]})
    assert 'both "containers" and "network.containers"' in sentence, sentence
    sentence = _refused(tmp_path / "b", {"containers": [{
        "name": "a", "network": {"operators": [NOISE]}, "children": [_op("TOP:null")]}]})
    assert 'both "network.operators" and "children"' in sentence, sentence


@pytest.mark.requires_kb
def test_the_two_descriptions_that_list_the_inside_are_named(tmp_path):
    sentence = _refused(tmp_path, {
        "operators": [_op("COMP:base", "a")],
        "containers": [{"name": "a", "operators": [NOISE]},
                       {"name": "a", "operators": [_op("TOP:null")]}]})
    assert "(containers[0] and containers[1])" in sentence, sentence


@pytest.mark.requires_kb
def test_two_operators_of_one_name_have_a_line_each(tmp_path):
    def comp(name, value):
        return _op("COMP:base", name, operators=[
            _op("TOP:level", "t1", parameters={"brightness": value}),
            _op("TOP:level", f"of_{name}", parameters={"brightness": value})])
    _top, b, _words = both(tmp_path, comp("a", 0.5), comp("b", 0.7))
    assert b.adjusted() == [f"{owner}: brightness written as brightness1"
                            for owner in ("a/t1", "of_a", "b/t1", "of_b")]


def test_a_build_without_the_kb_keeps_the_type_of_a_loaded_component(tmp_path):
    top, _b = run(tmp_path, {"operators": [
        {"name": "x", "type": "COMP:geo", "external_tox": "comps/x.tox"}]}, False)
    assert (top / "x.n").read_text(encoding="utf-8").startswith("COMP:geo")
