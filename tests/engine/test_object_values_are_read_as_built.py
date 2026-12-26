"""td_validate reads a parameter value the way the build does (ticket 166).

A design spells a node's parameters ``params`` or ``parameters``; the build merges both. The
schema stage of td_validate saw only ``params``, and there it refused every value that is an
object, ``{"expr": "me.digits"}`` included: the schema lists the ways to write a value under
``oneOf`` and any object fits two of them. Under ``parameters`` nothing was checked, so an
object no build reads was valid.

Now the stage judges what the build reads out of the value (core/param_values.py), and an
object no build reads is a problem of the design: td_validate and the build refuse it with
one sentence, whichever key it stands under and at whatever depth.
"""
import copy
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design_parts  # noqa: E402

kb = pytest.mark.requires_kb
KEYS = ("params", "parameters")
E = {"expr": "me.digits"}
RGB = [{"name": "Tint", "type": "rgb"}, {"name": "Speed", "type": "float"}]


def op(name, kind, family, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def noise(key, params):
    return {"operators": [op("n1", "noise", "TOP", **{key: params})]}


def problems(design):
    return design_parts.settle(copy.deepcopy(design)).problems


@pytest.fixture(scope="module")
def stack():
    from api.validate import build_validation_stack
    _registry, converter, validator = build_validation_stack()
    return converter, validator


def errors(stack, design):
    """What td_validate says: [] when valid, else its sentences."""
    from core.format_converter import DesignError
    converter, validator = stack
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as e:
        return list(e.problems)
    return [e.message for e in validator.validate(network, "p").get_errors()]


def built(tmp_path, design, name="n1"):
    """The .parm lines of ``name``; raises what the build raises."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b._collapse = lambda *_a: None
    b.build_from_design(copy.deepcopy(design), "p")
    text = (tmp_path / "p.toe.dir" / "project1" / f"{name}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln != "?"]


READ = [
    ({"period": E}, ["period 49 0 me.digits"]),
    ({"period": {"expression": "me.digits"}}, ["period 49 0 me.digits"]),
    ({"period": {"expression": "me.digits", "mode": "expression"}}, ["period 49 0 me.digits"]),
    ({"period": {"expr": "me.digits", "value": 3}}, ["period 49 3 me.digits"]),
    ({"period": {"value": 2}}, ["period 0 2"]),
    ({"period": {"value": 2, "mode": "constant"}}, ["period 0 2"]),
    ({"period": {"value": "me.digits", "mode": "expression"}}, ["period 49 0 me.digits"]),
    ({"period": {"raw": 2}}, ["period 0 2"]),
    ({"mono": {"value": True}}, ["mono 0 on"]),
    ({"t": [1, E, 0]}, ["tx 0 1", "ty 49 0 me.digits", "tz 0 0"]),
    ({"t": [1, {"value": 2}, 0]}, ["tx 0 1", "ty 0 2", "tz 0 0"]),
    ({"t": [{"raw": 1}, 2, 0]}, ["tx 0 1", "ty 0 2", "tz 0 0"]),
    ({"t": {"value": [1, 2, 3]}}, ["tx 0 1", "ty 0 2", "tz 0 3"]),
    ({"t": [1, True, 0]}, ["tx 0 1", "ty 0 on", "tz 0 0"]),
    # each component of a resolution is read like a component of any other list
    ({"resolution": [E, 32]}, ["resolutionw 49 0 me.digits", "resolutionh 0 32"]),
    ({"resolution": [{"value": 64}, 32]}, ["resolutionw 0 64", "resolutionh 0 32"]),
    ({"resolution": [64, 32]}, ["resolutionw 0 64", "resolutionh 0 32"]),
]


@kb
@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("params, lines", READ, ids=[str(p) for p, _l in READ])
def test_each_form_the_build_reads_is_valid(stack, tmp_path, key, params, lines):
    design = noise(key, params)
    assert problems(design) == []
    assert errors(stack, design) == []
    wrote = built(tmp_path, design)
    assert [ln for ln in wrote if ln in lines] == lines, wrote


# (the parameters, the name the sentence gives, the value it shows)
NOT_READ = [
    ({"period": {"x": 1}}, "period", "{'x': 1}"),
    ({"period": {}}, "period", "{}"),
    ({"period": {"expr": ""}}, "period", "{'expr': ''}"),
    ({"period": {"value": None}}, "period", "{'value': None}"),
    ({"period": {"value": {"value": 1}}}, "period", "{'value': {'value': 1}}"),
    ({"t": {"0": 1, "1": 2, "2": 3}}, "t", "{'0': 1, '1': 2, '2': 3}"),
    ({"t": [1, {"x": 1}, 0]}, "ty", "{'x': 1}"),
    ({"resolution": [{"x": 1}, 32]}, "resolutionw", "{'x': 1}"),
]


@kb
@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("params, name, shown", NOT_READ, ids=[str(c[0]) for c in NOT_READ])
def test_an_object_no_build_reads_is_refused_with_the_builds_sentence(
        stack, tmp_path, key, params, name, shown):
    design = noise(key, params)
    said = errors(stack, design)
    assert len(said) == 1 and said[0].startswith(f"'n1': parameter '{name}' is {shown}. "), said
    assert '{"expr": "absTime.seconds"}' in said[0]
    assert "valid under" not in said[0]
    with pytest.raises(ValueError) as e:
        built(tmp_path, design)
    assert str(e.value) == said[0]
    assert not list(tmp_path.rglob("*.parm"))       # refused before anything is written


@pytest.mark.parametrize("inner", [{"x": 1}, E, {"value": 1}, {"raw": 1}], ids=str)
def test_an_object_in_a_list_the_build_does_not_split(inner):
    """A name the noise TOP has no record of: its list is written as Python text, objects and
    all. (``period``'s list goes to its one field since tickets 254 and 245, and an object left
    over is named in a warning: test_lists_split_by_the_operators_fields.py.)"""
    said, = problems(noise("parameters", {"nosuchpar": [1, inner]}))
    assert said.startswith("'n1': parameter 'nosuchpar' is a list with an object in it")
    assert "[1, " in said and "its own name" in said
    assert problems(noise("parameters", {"nosuchpar": [1, 2]})) == []     # as before


def test_an_indexed_parameter_names_the_component():
    design = {"operators": [op("m1", "math", "CHOP", parameters={"fromrange": [0, {"x": 1}]})]}
    said, = problems(design)
    assert said.startswith("'m1': parameter 'fromrange2' is {'x': 1}. ")
    design["operators"][0]["parameters"] = {"fromrange": [0, E]}
    assert problems(design) == []


def test_every_fault_is_said_and_at_any_depth():
    bad = op("n1", "noise", "TOP", parameters={"period": {"x": 1}, "seed": {"expr": ""}})
    for design in ({"operators": [bad]},
                   {"operators": [op("b1", "base", "COMP", operators=[bad])]},
                   {"containers": [{"name": "c1", "operators": [bad]}]}):
        assert [s.split(" is ")[0] for s in problems(design)] == [
            "'n1': parameter 'period'", "'n1': parameter 'seed'"]


def test_what_the_build_does_not_write_from_the_value_is_not_judged():
    # a palette component loads with its saved values: its parameters are dropped with a warning
    assert problems({"operators": [{"name": "p1", "palette": "noise",
                                    "parameters": {"a": {"x": 1}}}]}) == []


@kb
@pytest.mark.parametrize("key", KEYS)
def test_a_components_own_parameters(stack, tmp_path, key):
    def base(params):
        return {"operators": [op("n1", "base", "COMP", customPars=RGB, **{key: params})]}
    for good in ({"Speed": E}, {"Tint": [E, 0, 0]}, {"Tint": [{"raw": 1}, 0, 0]}):
        assert errors(stack, base(good)) == [], good
    # its values are read as a built-in one's are, and get that sentence (ticket 258): said
    # once, with no piece of the schema
    for bad, code in (({"Speed": {"x": 1}}, "Speed"), ({"Tint": [{"x": 1}, 0, 0]}, "Tintr")):
        assert problems(base(bad)) == []
        said, = errors(stack, base(bad))
        assert f"custom parameter '{code}' is {{'x': 1}}. Write the value itself" in said
        with pytest.raises(ValueError) as e:
            built(tmp_path, base(bad))
        assert str(e.value) in said


@kb
@pytest.mark.parametrize("key", KEYS)
def test_the_points_of_a_line(stack, tmp_path, key):
    def line(params):
        return {"operators": [op("n1", "line", "POP", **{key: params})]}
    assert errors(stack, line({"pt0pos": [1, E, 0]})) == []
    for params, code in (({"pt0pos": [1, {"x": 1}, 0]}, "pt0posy"),
                         ({"pt0posx": {"x": 1}}, "pt0posx")):
        said, = errors(stack, line(params))
        assert said.startswith(f"'n1': parameter '{code}' is {{'x': 1}}. ")
        with pytest.raises(ValueError) as e:
            built(tmp_path, line(params))
        assert str(e.value) == said


@kb
def test_a_name_that_is_no_parameter_stays_as_ruled(stack):
    """Ruling 2 of 23 December 2026: an unknown name is reported under ``params`` at the top
    level only."""
    said, = errors(stack, noise("params", {"nosuch": 1}))
    assert "nosuch" in said and "does not exist" in said
    said, = errors(stack, noise("params", {"nosuch": E}))
    assert "nosuch" in said and "does not exist" in said
    assert errors(stack, noise("parameters", {"nosuch": 1})) == []
