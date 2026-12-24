"""Every way a design writes a parameter reaches the file, or the caller is told.

Found with one design sent through the real server. All of these answered SUCCESS:
  * `params` (what td_convert returns) was ignored; only `parameters` was read;
  * {"value": 7} was written as the text "{'value': 7}";
  * on a GLSL TOP with uniforms every parameter was written raw, so {"expr": ...} and
    [1280, 720] became text, and the operator's `expressions` were dropped;
  * a container's `expressions` were dropped, and so was every expression listed at
    design level, in the very form the designer expert teaches;
  * a misspelled key ("custom_parameters") had no effect.
td_validate on its side refused every wire into a component that the design defines.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.logical_validator import LogicalValidator  # noqa: E402

pytestmark = [pytest.mark.requires_kb, pytest.mark.usefixtures("no_packing")]


def _build(tmp_path, *ops):
    b = ToxBuilder(str(tmp_path), verbose=False)
    design = {"operators": list(ops)}
    before = copy.deepcopy(design)
    b.build_tox(design, "p")
    assert design == before, "the builder wrote into the caller's design"
    return b


def _parm(tmp_path, name):
    text = (tmp_path / "p.tox.dir" / "p" / f"{name}.parm").read_text(encoding="utf-8")
    return {line.split()[0]: line.split(maxsplit=1)[1] for line in text.splitlines() if " " in line}


def _noise(**more):
    return {"name": "n1", "type": "noise", "family": "TOP", **more}


@pytest.mark.parametrize("op", [
    _noise(parameters={"period": 7}), _noise(params={"period": 7}),
    _noise(parameters={"period": {"value": 7}}),
    _noise(params={"period": {"value": 7, "mode": "constant", "language": "python"}}),
    _noise(params={"period": 3}, parameters={"period": 7})])
def test_a_constant_in_every_spelling(tmp_path, op):
    b = _build(tmp_path, op)
    assert _parm(tmp_path, "n1")["period"] == "0 7" and b.build_warnings == []


@pytest.mark.parametrize("op", [
    _noise(parameters={"period": {"expr": "me.digits"}}),
    _noise(params={"period": {"value": 0, "expression": "me.digits", "mode": "expression"}}),
    _noise(params={"period": {"value": "me.digits", "mode": "expression"}}),
    _noise(expressions={"period": "me.digits"}),
    _noise(parameters={"period": 0}, expressions={"period": "me.digits"})])
def test_an_expression_in_every_spelling(tmp_path, op):
    _build(tmp_path, op)
    assert _parm(tmp_path, "n1")["period"] == "49 0 me.digits"


def test_a_vector_may_hold_expressions(tmp_path):
    _build(tmp_path, _noise(parameters={"t": {"value": [1, {"expr": "me.digits"}, {"value": 3}]}}))
    got = _parm(tmp_path, "n1")
    assert (got["tx"], got["ty"], got["tz"]) == ("0 1", "49 0 me.digits", "0 3")


@pytest.mark.parametrize("bad", [{"x": 1, "y": 2}, {}, {"value": {"a": 1}}, {"value": None}])
def test_an_object_that_is_no_value_fails_in_words(tmp_path, bad):
    with pytest.raises(ValueError, match="'n1': parameter 'period'"):
        ToxBuilder(str(tmp_path), verbose=False)._param_lines(
            {"period": bad}, "TOP:noise", "noise", "p/n1", "p", "n1")


@pytest.mark.parametrize("key", ["parameters", "params"])
def test_parameters_that_are_a_list_fail_in_words(key):
    with pytest.raises(ValueError, match=f"'n1': \"{key}\" must be an object"):
        ToxBuilder(".", verbose=False)._parameters(_noise(**{key: [{"name": "period"}]}))


def test_a_list_for_a_plain_parameter_is_said(tmp_path):
    """The first value is written to the one field, and the rest is named (ticket 254)."""
    b = _build(tmp_path, _noise(parameters={"period": [1, 2]}))
    assert b.build_warnings == ["'n1': parameter 'period' has 1 field, period, and the list "
                                "gives 2 values. Left over: 2. Give it one value: "
                                "{\"period\": 1}."]
    assert _parm(tmp_path, "n1")["period"] == "0 1"


@pytest.mark.parametrize("kind", ["glsl", "glslmulti"])
def test_a_glsl_top_with_uniforms_takes_parameters_like_any_operator(tmp_path, kind):
    b = _build(tmp_path, {
        "name": "g1", "type": kind, "family": "TOP", "shader": "out vec4 c; void main(){c=vec4(1);}",
        "uniforms": {"uTime": 1.0}, "expressions": {"npasses": "me.digits"},
        "parameters": {"resolution": [1280, 720], "outputresolution": "custom",
                       "resmult": {"expr": "me.digits"}}})
    got = _parm(tmp_path, "g1")
    assert (got["resolutionw"], got["resolutionh"]) == ("0 1280", "0 720")
    assert got["outputresolution"] == "0 custom"
    assert got["resmult"] == "49 0 me.digits" and got["npasses"] == "49 0 me.digits"
    assert got["vec0name"] == "0 uTime" and got["pixeldat"] == "0 g1_pixel"
    assert b.build_warnings == []


def _nested(**on_container):
    return {"name": "c1", "type": "container", "family": "COMP", "operators": [_noise()], **on_container}


@pytest.mark.parametrize("entry", [
    {"operator": "c1/n1", "param": "period", "expression": "me.digits"},     # the expert's form
    {"operator": "/project1/c1/n1", "param": "period", "expression": "me.digits"},
    {"parameter": "c1/n1/period", "expression": "me.digits"},
    {"parameter": "p/c1/n1/period", "expr": "me.digits"}])
@pytest.mark.parametrize("kind", ["tox", "toe"])
def test_an_expression_listed_at_design_level_reaches_its_operator(tmp_path, entry, kind):
    design = {"operators": [_nested()], "expressions": [entry]}
    if kind == "tox":
        b, root = ToxBuilder(str(tmp_path), verbose=False), "p.tox.dir/p"
        b.build_tox(design, "p")
    else:
        b, root = ToeBuilderBridge(str(tmp_path), verbose=False), "p.toe.dir/project1"
        b.build_from_design(design, "p")
    text = (tmp_path / root / "c1" / "n1.parm").read_text(encoding="utf-8")
    assert "period 49 0 me.digits" in text and b.build_warnings == []


@pytest.mark.parametrize("entry", [
    {"operator": "n1", "param": "period", "expression": "me.digits"},
    {"parameter": "c1/n1/period", "expression": "me.digits"}])
def test_a_list_on_a_container_names_the_operators_inside(tmp_path, entry):
    b = _build(tmp_path, _nested(expressions=[entry, {"param": "w", "expression": "me.digits"}]))
    assert "period 49 0 me.digits" in (
        tmp_path / "p.tox.dir/p/c1/n1.parm").read_text(encoding="utf-8")
    assert _parm(tmp_path, "c1")["w"] == "49 0 me.digits" and b.build_warnings == []


@pytest.mark.parametrize("entry, why", [
    ({"operator": "nobody", "param": "period", "expression": "me.digits"}, "no operator"),
    ({"operator": "n1", "expression": "me.digits"}, "cannot be read"), ("n1.period", "cannot be read")])
def test_an_expression_for_nobody_is_said(tmp_path, entry, why):
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox({"operators": [_noise()], "expressions": [entry]}, "p")
    assert len(b.build_warnings) == 1 and why in b.build_warnings[0]


def test_a_wrong_path_never_lands_on_another_operator_of_the_same_name(tmp_path):
    """"c9/n1" must not reach the top-level n1, nor a container's list leave it."""
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox({"operators": [_noise(), dict(_noise(), name="n2"),
                               _nested(expressions=[{"operator": "n2", "param": "period",
                                                     "expression": "me.digits"}])],
                 "expressions": [{"operator": "c9/n1", "param": "period",
                                  "expression": "me.digits"}]}, "p")
    said = [w for w in b.build_warnings if not w.startswith("Advisory")]
    assert len(said) == 2 and all("no operator" in w for w in said)
    # No node has a position, so the builder places them apart and no overlap advisory
    # is given.
    assert [w for w in b.build_warnings if w.startswith("Advisory")] == []
    top = b._placed[""]
    assert len({top[n][:2] for n in ("c1", "n1", "n2")}) == 3
    assert "period" not in _parm(tmp_path, "n1") and "period" not in _parm(tmp_path, "n2")


@pytest.mark.parametrize("path", ["s1", "g1/s1"])
def test_the_flat_parent_form_is_found_by_name_or_path(tmp_path, path):
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox({"operators": [{"name": "g1", "type": "geometry", "family": "COMP"},
                               {"name": "s1", "type": "sphere", "family": "SOP", "parent": "g1",
                                "flags": {"render": True},
                                "parameters": {"type": "poly"}}],    # where "freq" counts
                 "expressions": [{"operator": path, "param": "freq", "expression": "me.digits"}]}, "p")
    assert "freq 49 0 me.digits" in (
        tmp_path / "p.tox.dir/p/g1/s1.parm").read_text(encoding="utf-8")
    assert b.build_warnings == []


def test_an_expression_for_the_shader_dat_of_a_glsl_top(tmp_path):
    _build(tmp_path, {"name": "g1", "type": "glsl", "family": "TOP", "uniforms": {"uTime": 1.0},
                      "expressions": {"pixeldat": "me.digits"}})
    assert _parm(tmp_path, "g1")["pixeldat"] == "49 0 me.digits"


def test_an_expression_keeps_the_constant_beside_it(tmp_path):
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox({"operators": [_noise(parameters={"period": 3})],
                 "expressions": [{"operator": "n1", "param": "period", "expression": "me.digits"}]}, "p")
    assert _parm(tmp_path, "n1")["period"] == "49 3 me.digits"


def test_expressions_of_a_container_are_written(tmp_path):
    _build(tmp_path, {"name": "c1", "type": "container", "family": "COMP",
                      "expressions": {"w": "me.digits"}, "operators": [_noise()]})
    assert _parm(tmp_path, "c1")["w"] == "49 0 me.digits"


def test_a_key_the_builder_does_not_read_is_named(tmp_path):
    b = _build(tmp_path, {"name": "c1", "type": "container", "family": "COMP",
                          "custom_parameters": [{"name": "Speed"}],
                          "operators": [_noise(paramaters={"period": 2}, notes="a remark", _x=1)]})
    assert len(b.build_warnings) == 2
    assert "'c1'" in b.build_warnings[0] and "'custom_parameters' (did you mean 'customPars'?)" in b.build_warnings[0]
    assert "did you mean 'parameters'?" in b.build_warnings[1]


# ---------------------------------------------------------------------------
# td_validate: a wire into or out of a component that the design defines
# ---------------------------------------------------------------------------

def _comp(shape, in_family="TOP", out_family="TOP", extra=()):
    inner = [{"name": "in1", "type": "in", "family": in_family},
             {"name": "out1", "type": "out", "family": out_family}, *extra]
    body = {"network": {"operators": inner}} if shape == "network" else {shape: inner}
    return {"name": "c1", "type": "container", "family": "COMP", **body}


def _logical(comp, *wires):
    design = {"operators": [_noise(), comp, {"name": "l1", "type": "level", "family": "TOP"}],
              "connections": [{"from": a, "to": b} for a, b in wires]}
    return [e.message for e in LogicalValidator().validate(
        FormatConverter().from_builder(design)).errors]


@pytest.mark.parametrize("shape", ["operators", "children", "network"])
def test_fitting_wires_of_a_design_component_pass(shape):
    assert _logical(_comp(shape), ("n1", "c1"), ("c1", "l1")) == []
    assert _logical(_comp(shape), ("n1", "c1/in1"), ("c1/out1", "l1")) == []


def test_a_family_mismatch_names_the_operator_inside():
    got = _logical(_comp("operators", in_family="CHOP"), ("n1", "c1"))
    assert len(got) == 1 and "Cannot connect TOP to CHOP" in got[0] and "in1" in got[0]


def test_a_bare_wire_into_a_component_with_two_in_operators_is_refused():
    """By the wire rules td_validate shares with the build (ticket 88). td_validate called
    it valid and left it to the build, which refused it in this sentence."""
    from core.format_converter import DesignError
    comp = _comp("operators", extra=[{"name": "in2", "type": "in", "family": "CHOP"}])
    with pytest.raises(DesignError) as refused:
        _logical(comp, ("n1", "c1"))
    assert refused.value.problems == [
        "Cannot wire 'n1' -> 'c1' into component 'c1': 'c1' has 2 In ops: ['in1', 'in2']. "
        "Name the target explicitly, e.g. \"to\": \"c1/in1\"."]
    assert _logical(comp, ("n1", "c1/in1")) == []


def test_a_component_with_no_in_operator_is_still_refused():
    """By the wire rules td_validate shares with the build, in the build's own words and
    before the stages run (ticket 74). It was the logical stage's "Cannot connect TOP to
    COMP", which the stage could say only at the top level."""
    from core.format_converter import DesignError
    comp = {"name": "c1", "type": "container", "family": "COMP", "operators": [_noise()]}
    with pytest.raises(DesignError) as refused:
        _logical(comp, ("n1", "c1"))
    assert refused.value.problems == [
        "Cannot wire 'n1' -> 'c1' into component 'c1': 'c1' contains no In operators, so "
        "it has no inputs. Add an In op inside 'c1' and wire to it."]


def test_an_empty_component_takes_no_wire_of_another_family():
    """It was left alone, and TouchDesigner drops the wire (ticket 216)."""
    comp = _comp("operators")
    design = {"operators": [comp, {"name": "c2", "type": "base", "family": "COMP"}],
              "connections": [{"from": "c1", "to": "c2"}]}
    said, = LogicalValidator().validate(FormatConverter().from_builder(design)).errors
    assert said.message.startswith("Cannot connect TOP to COMP: 'c1' (Out op ")


# ---------------------------------------------------------------------------
# Operator types: every spelling the tool's description offers, at every depth
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def srv():
    import mcp_server
    if not mcp_server.UNIFIED_SYSTEM_ENABLED:
        pytest.skip("validation stack unavailable")
    return mcp_server


@pytest.mark.parametrize("spelling", [
    {"type": "noise", "family": "TOP"}, {"type": "TOP:noise"}, {"type": "noiseTOP"},
    {"type": "noiseTOP", "family": "TOP"}, {"type": "noise", "family": "top"}])
def test_every_spelling_of_a_type_is_known_and_builds_the_same(srv, tmp_path, spelling):
    op = {"name": "n1", **spelling}
    assert srv._type_refusal({"operators": [op]}) is None
    assert FormatConverter().from_builder({"operators": [op]}).operators[0].type == "noise"
    _build(tmp_path, op)
    first = (tmp_path / "p.tox.dir" / "p" / "n1.n").read_text(encoding="utf-8").splitlines()[0]
    assert first == "TOP:noise"


@pytest.mark.parametrize("wrap", [
    lambda o: {"operators": [o]},
    lambda o: {"operators": [{"name": "c", "type": "base", "family": "COMP", "operators": [o]}]},
    lambda o: {"operators": [{"name": "c", "type": "base", "family": "COMP", "children": [o]}]},
    lambda o: {"containers": [{"name": "c", "network": {"operators": [o]}}]},
    lambda o: {"containers": [{"name": "c", "containers": [{"name": "d", "operators": [o]}]}]}])
def test_an_invented_type_is_found_at_every_depth(srv, wrap):
    refused = srv._type_refusal(wrap({"name": "x", "type": "TOP:sparkle"}))
    assert refused["unknown_types"] == ["TOP:sparkle"]
    assert "Operator type 'TOP:sparkle' does not exist" in refused["message"]
    assert srv._type_refusal(wrap({"name": "x", "type": "noiseCHOP", "family": "TOP"}))[
        "unknown_types"] == ["TOP:noiseCHOP"]
    assert srv._type_refusal(wrap({"name": "x", "type": "TOP:noise"})) is None


def test_a_missing_family_is_named_at_the_top_level_and_placed_inside_a_component(srv):
    # Ticket 84: the tool's answer is td_validate's. Inside a component the builder places
    # a type with no family (here on TOP:noise, which exists), in a containers entry too.
    bare = {"name": "x", "type": "noise"}
    refused = srv._type_refusal({"operators": [bare]})
    assert refused["unknown_types"] == ["noise"]
    assert "operators[0] ('x') has no operator family" in refused["message"]
    assert "Give the family" in refused["hint"]
    inside = {"operators": [{"name": "c", "type": "base", "family": "COMP", "operators": [bare]}]}
    assert srv._type_refusal(inside) is None
    assert srv._type_refusal({"containers": [{"name": "c", "operators": [bare]}]}) is None


def test_a_component_needs_no_type(srv):
    assert srv._type_refusal({"operators": [
        {"name": "g", "palette": "bloom", "type": "whatever"}, {"name": "e", "external_tox": "a.tox"}]}) is None
