"""Every operator gets the helpers TouchDesigner gives it, of the right kind (ticket 280).

TouchDesigner makes some operators with helpers docked to them: the callbacks DAT of a
Timer CHOP, the shader DATs of a GLSL TOP, the key table of a Ramp TOP. A build writes
the same ones. In five places it wrote something else, and neither tool said a word:

  a link to the helper's own name   ``"parameters": {"callbacks": "timer1_callbacks"}`` and
                                    no operator of that name: the line was written and the
                                    DAT was not made, though the build makes both when the
                                    parameter is left out. So for each of the 78 helpers
                                    that hang on a parameter
  the map of a DMX Out POP          written as ``POP:dmxmap``, a type that does not exist,
                                    and switched on
  the status of an Engine COMP      its ``_info1`` is an Info CHOP; a second Info DAT was
                                    written in its place
  a GLSL Advanced POP               got ``outputattrs 0 P``, a parameter it does not have,
                                    so a shader that writes a point attribute did not compile
  a GLSL Select POP                 got an Info DAT that TouchDesigner does not make

Which helpers an operator gets and what each is written as stands in
``core/node_layout.py`` (``docked_children``, ``helper_token``, ``info_fallback``); the
layout, td_validate and both builds ask there. What TouchDesigner makes was read from its
own files, the samples it saved for the knowledge base; nothing was read from a running
TouchDesigner.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design_parts as parts  # noqa: E402
from core import node_layout as layout  # noqa: E402
from core.format_converter import DesignError  # noqa: E402
from paths import KB_DOCKED_DATS  # noqa: E402


@pytest.fixture(autouse=True)
def _only_a_linked_build_is_packed(request):
    """The tests read the unpacked folder. Those with a linked build ask for ``can_pack``:
    the files it links are written with the packed one (tests/README.md)."""
    if "can_pack" not in request.fixturenames:
        request.getfixturevalue("no_packing")


DOCKED = json.loads(Path(KB_DOCKED_DATS).read_text(encoding="utf-8"))
# Every helper that hangs on a parameter of its operator: (token, slot, table entry).
LINKED_HELPERS = [(token, slot, spec) for token, specs in sorted(DOCKED.items())
                  for slot, spec in enumerate(specs) if spec.get("host_param")]
EVERY = [pytest.param(token, slot, spec,
                      id=f"{token.replace(':', '-')}-{spec['host_param']}")
         for token, slot, spec in LINKED_HELPERS]


def _one_operator_per_parameter():
    """The first operator with each link parameter, text and table helpers apart."""
    first = {}
    for token, slot, spec in LINKED_HELPERS:
        first.setdefault((spec["host_param"], spec["dat"]), (token, slot, spec))
    return list(first.values())


SOME = [pytest.param(token, slot, spec, id=f"{token.replace(':', '-')}-{spec['host_param']}")
        for token, slot, spec in _one_operator_per_parameter()]

BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
PLACES = pytest.mark.parametrize("nested", [False, True], ids=["top level", "nested"])
SHADER = ("void main() {\n\tconst uint id = TDIndex();\n\tif (id >= TDNumElements())\n"
          "\t\treturn;\n\tP[id] = TDIn_P();\n}\n")


def _op(kind, family, name, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _host(token, **kw):
    """The operator of ``token``, called h1."""
    family, kind = token.split(":")
    return _op(kind, family, "h1", **kw)


def _design(*ops, nested=False, linked=False):
    """The operators at the top level, or inside a Base COMP called box."""
    design = ({"operators": [{"name": "box", "type": "base", "family": "COMP",
                              "operators": list(ops)}]}
              if nested else {"operators": list(ops)})
    if linked:
        design["standalone"] = False
    return design


def _build(tmp_path, design, tox=False, nested=False):
    """Build ``design`` up to the packing: (the builder, the folder the operators are in)."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    b = (ToxBuilder if tox else ToeBuilderBridge)(str(tmp_path), verbose=False)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return b, b.project_dir / ("p" if tox else "project1") / ("box" if nested else "")


def _lines(path) -> list:
    return path.read_text(encoding="utf-8").split("\n")


def _values(path) -> dict:
    """{parameter: the value written} of a ``.parm`` file."""
    return {line.split(" ", 2)[0]: line.split(" ", 2)[2]
            for line in _lines(path) if line and line != "?"}


def _files(folder) -> dict:
    """Every file of a built folder; a ``.parm`` file as its lines in any order."""
    return {p.name: (sorted(_lines(p)) if p.suffix == ".parm" else p.read_bytes())
            for p in sorted(folder.iterdir()) if p.is_file()}


def _td_validate(design):
    """(valid, the sentences td_validate refuses with, the sentences it warns with)."""
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as refused:
        return False, list(refused.problems), []
    report = pipeline.validate(network, "t")
    return (report.valid, [e.message for stage in report.stages for e in stage.errors],
            [w.message for stage in report.stages for w in stage.warnings])


def _but_switched_off(warnings) -> list:
    """``warnings`` without the one for a parameter TouchDesigner has switched off (ticket
    220). It is said of a parameter the design gives, and true of this one: the shader of
    the primitives of a GLSL Copy POP counts only with ``primcomputemethod`` at custom."""
    return [w for w in warnings if "has no effect" not in w]


def _places(host, token):
    """Where the layout puts ``host`` of ``token``, its helpers and the node after it."""
    design = {"operators": [host, _op("null", "TOP", "after")]}
    return layout.design_layout(
        design, lambda node, path: token if node.get("name") == "h1" else "TOP:null",
        DOCKED)


# ---------------------------------------------------------------------------
# A link that is the helper's own name
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("key", ["parameters", "params"])
@pytest.mark.parametrize("token, slot, spec", EVERY)
def test_a_link_to_the_helpers_own_name_is_no_link(token, slot, spec, key):
    """The design has no operator of that name: the build makes the helper, as it does
    when the parameter is left out."""
    usual = "h1" + spec["suffix"]
    plain = layout.docked_children(_host(token), "h1", token, DOCKED, beside={"h1"})
    named = _host(token, **{key: {spec["host_param"]: usual}})
    assert (slot, usual) in plain
    assert layout.docked_children(named, "h1", token, DOCKED, beside={"h1"}) == plain


@pytest.mark.parametrize("token, slot, spec", EVERY)
def test_the_space_reckoned_for_the_operator_agrees(token, slot, spec):
    """The helper is placed under its operator and the next node stands clear of it."""
    usual = "h1" + spec["suffix"]
    named = _host(token, parameters={spec["host_param"]: usual})
    assert _places(named, token) == _places(_host(token), token)
    assert _places(named, token)[""][usual][4] == "h1"
    assert layout.docked_slots(named, token, DOCKED) == layout.docked_slots(_host(token), token, DOCKED)
    assert layout.auto_positions({"operators": [named, _op("null", "TOP", "after")]}, DOCKED,
                                 lambda node, path: token) == \
        layout.auto_positions({"operators": [_host(token), _op("null", "TOP", "after")]},
                              DOCKED, lambda node, path: token)


@pytest.mark.parametrize("token, slot, spec", EVERY)
def test_a_dat_of_the_design_under_that_name_is_the_designs_own(token, slot, spec):
    """As before: the design's operator of the helper's name takes its place."""
    usual = "h1" + spec["suffix"]
    named = _host(token, parameters={spec["host_param"]: usual})
    docked = layout.docked_children(named, "h1", token, DOCKED, beside={"h1", usual})
    assert slot not in [s for s, _name in docked]


@pytest.mark.parametrize("other", ["mine", "./{usual}", "../{usual}", "/project1/{usual}",
                                   "{upper}", {"expr": "op('{usual}')"}],
                         ids=["another name", "with ./", "with ../", "a full path",
                              "in capitals", "an expression"])
@pytest.mark.parametrize("token, slot, spec", SOME)
def test_any_other_link_is_still_the_designs_business(token, slot, spec, other):
    usual = "h1" + spec["suffix"]
    fill = lambda text: text.format(usual=usual, upper=usual.upper())      # noqa: E731
    value = {"expr": fill(other["expr"])} if isinstance(other, dict) else fill(other)
    named = _host(token, parameters={spec["host_param"]: value})
    docked = layout.docked_children(named, "h1", token, DOCKED, beside={"h1"})
    assert slot not in [s for s, _name in docked]


@pytest.mark.requires_kb
@BOTH
@PLACES
@pytest.mark.parametrize("token, slot, spec", SOME)
def test_the_build_writes_the_helper_the_link_names(tmp_path, token, slot, spec, tox, nested):
    """File for file what the build writes when the parameter is left out."""
    usual, param = "h1" + spec["suffix"], spec["host_param"]
    named, where = _build(tmp_path / "named", _design(
        _host(token, parameters={param: usual}), nested=nested), tox, nested)
    plain, there = _build(tmp_path / "plain", _design(_host(token), nested=nested), tox, nested)
    assert (where / f"{usual}.n").exists()
    assert _files(where) == _files(there)
    assert [ln for ln in _lines(where / "h1.parm") if ln.split(" ")[0] == param] == [
        f"{param} 0 {usual}"]
    assert _but_switched_off(named.build_warnings) == plain.build_warnings


@pytest.mark.requires_kb
@pytest.mark.parametrize("token, slot, spec", SOME)
def test_td_validate_says_nothing_of_a_name_the_build_makes(token, slot, spec):
    """The warning for a name that finds no operator was the only word about it."""
    named = _design(_host(token, parameters={spec["host_param"]: "h1" + spec["suffix"]}))
    valid, errors, warnings = _td_validate(named)
    assert (valid, errors, _but_switched_off(warnings)) == _td_validate(_design(_host(token)))


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("token, suffix, param", [("CHOP:timer", "_callbacks", "callbacks"),
                                                  ("TOP:glsl", "_pixel", "pixeldat"),
                                                  ("TOP:ramp", "_keys", "dat")])
def test_a_linked_build_links_the_helpers_file(tmp_path, can_pack, token, suffix, param, tox):
    usual = "h1" + suffix
    named, where = _build(tmp_path / "named", _design(
        _host(token, parameters={param: usual}), linked=True), tox)
    plain, there = _build(tmp_path / "plain", _design(_host(token), linked=True), tox)
    assert _values(where / f"{usual}.parm")["file"] == _values(there / f"{usual}.parm")["file"]
    assert sorted(named._linked_files) == sorted(plain._linked_files) != []


@pytest.mark.requires_kb
@BOTH
def test_a_name_that_finds_nothing_is_still_said(tmp_path, tox):
    """Another name than the helper's own: no helper is to be expected, and both tools
    go on saying that the name finds no operator."""
    design = _design(_op("timer", "CHOP", "timer1", parameters={"callbacks": "mine"}))
    b, where = _build(tmp_path, design, tox)
    assert not (where / "timer1_callbacks.n").exists() and not (where / "mine.n").exists()
    assert _values(where / "timer1.parm")["callbacks"] == "mine"
    assert len([w for w in b.build_warnings if "finds no operator" in w]) == 1
    assert len([w for w in _td_validate(design)[2] if "finds no operator" in w]) == 1


# ---------------------------------------------------------------------------
# The kind a helper is written as
# ---------------------------------------------------------------------------
def test_every_helper_is_of_a_kind_touchdesigner_makes():
    """Every helper is a DAT, but for the status of an Engine COMP: an Info CHOP."""
    kinds = {}
    for token, specs in DOCKED.items():
        for spec in specs:
            kinds.setdefault(layout.helper_token(spec), []).append(token + spec["suffix"])
    assert set(kinds) == {"DAT:text", "DAT:table", "DAT:info", "DAT:dmxmap", "CHOP:info"}
    assert kinds["DAT:dmxmap"] == ["POP:dmxout_dmxmap"]
    assert kinds["CHOP:info"] == ["COMP:engine_info1"]


@pytest.mark.requires_kb
@pytest.mark.parametrize("token", ["DAT:text", "DAT:table", "DAT:info", "DAT:dmxmap",
                                   "CHOP:info"])
def test_td_validate_knows_the_type_of_every_helper(token):
    """It refused ``POP:dmxmap``, the very type the build wrote."""
    family, kind = token.split(":")
    valid, errors, _warnings = _td_validate(_design(_op(kind, family, "x1")))
    assert valid, errors


@pytest.mark.requires_kb
def test_td_validate_knows_no_dmx_map_pop():
    valid, errors, _warnings = _td_validate(_design(_op("dmxmap", "POP", "x1")))
    assert not valid and "POP:dmxmap" in " ".join(errors)


@pytest.mark.requires_kb
@BOTH
@PLACES
def test_the_map_of_a_dmx_out_pop_is_a_dat_and_starts_switched_off(tmp_path, tox, nested):
    """As TouchDesigner makes it: a DMX Map DAT that names the POP, not yet running."""
    _b, where = _build(tmp_path, _design(_op("dmxout", "POP", "dmxout1"), nested=nested),
                       tox, nested)
    node = _lines(where / "dmxout1_dmxmap.n")
    assert node[0] == "DAT:dmxmap" and "dock dmxout1" in node
    assert _values(where / "dmxout1_dmxmap.parm") == {
        "active": "off", "dmxpop": "dmxout1", "excludeunused": "on"}
    assert _lines(where / "dmxout1_routingtable.n")[0] == "DAT:table"
    assert _values(where / "dmxout1.parm") == {"routingtable": "dmxout1_routingtable"}


@pytest.mark.requires_kb
@BOTH
@PLACES
def test_the_status_of_an_engine_comp_is_an_info_chop(tmp_path, tox, nested):
    """Its ``_info1`` reads the engine's status; ``_info2`` is the Info DAT."""
    _b, where = _build(tmp_path, _design(_op("engine", "COMP", "engine1"), nested=nested),
                       tox, nested)
    status = _lines(where / "engine1_info1.n")
    assert status[0] == "CHOP:info" and "dock engine1" in status
    assert _values(where / "engine1_info1.parm") == {"op": "engine1",
                                                     "infotype": "enginestatus"}
    assert _lines(where / "engine1_info2.n")[0] == "DAT:info"
    assert _values(where / "engine1_info2.parm") == {"op": "engine1", "language": "text"}
    assert _lines(where / "engine1_callbacks.n")[0] == "DAT:text"
    assert _values(where / "engine1.parm") == {"callbacks": "engine1_callbacks"}


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("order", ["before", "after"])
def test_the_designs_own_info_chop_is_that_helper(tmp_path, tox, order):
    """An Info CHOP of the helper's name is the helper, not a reason to warn."""
    host = _op("engine", "COMP", "engine1")
    own = _op("info", "CHOP", "engine1_info1",
              parameters={"op": "engine1", "infotype": "enginestatus"})
    b, where = _build(tmp_path, _design(*([own, host] if order == "before" else [host, own])),
                      tox)
    node = _lines(where / "engine1_info1.n")
    assert node[0] == "CHOP:info" and "dock engine1" not in node
    assert not [w for w in b.build_warnings if "has no" in w], b.build_warnings


# ---------------------------------------------------------------------------
# The output of a GLSL POP
# ---------------------------------------------------------------------------
def _outputs(folder, name="g1") -> list:
    """The lines of the parameters that list what a shader writes."""
    return [ln for ln in _lines(folder / f"{name}.parm")
            if ln.split(" ")[0].endswith("outputattrs")]


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("kind", ["glsladv", "glsladvanced"])
def test_a_glsl_advanced_pop_lists_p_in_its_own_parameter(tmp_path, tox, kind):
    """``outputattrs`` is the GLSL POP's; this operator has ``ptoutputattrs``."""
    _b, where = _build(tmp_path, _design(_op(kind, "POP", "g1")), tox)
    assert _outputs(where) == ["ptoutputattrs 0 P"]


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("given", ["ptoutputattrs", "primoutputattrs", "vertoutputattrs"])
def test_an_output_the_design_names_stands_alone(tmp_path, tox, given):
    """A shader may write primitives only: the build adds no point attribute then."""
    design = _design(_op("glsladv", "POP", "g1", parameters={given: "Cd"}))
    _b, where = _build(tmp_path, design, tox)
    assert _outputs(where) == [f"{given} 0 Cd"]


@pytest.mark.requires_kb
@BOTH
def test_a_glsl_pop_keeps_its_parameter(tmp_path, tox):
    _b, where = _build(tmp_path, _design(_op("glsl", "POP", "g1")), tox)
    assert _outputs(where) == ["outputattrs 0 P"]
    _b, where = _build(tmp_path / "given", _design(
        _op("glsl", "POP", "g1", parameters={"outputattrs": "P N"})), tox)
    assert _outputs(where) == ['outputattrs 0 "P N"']


@pytest.mark.requires_kb
@pytest.mark.parametrize("kind, wanted", [("glsladv", "ptoutputattrs"), ("glsl", "outputattrs")])
def test_a_check_of_the_design_reads_the_same_parameter(kind, wanted):
    """What td_validate reads is what the build writes (``design_parts.writer_params``)."""
    settled = parts.settle(_design(_op(kind, "POP", "g1", shader=SHADER)))
    node, = [n for n in settled.design.walk() if n.name == "g1"]
    written = parts.writer_params(node, settled)
    assert {k: v for k, v in written.items() if k.endswith("outputattrs")} == {wanted: "P"}


@pytest.mark.requires_kb
@BOTH
def test_a_glsl_copy_pop_gets_none_of_the_two(tmp_path, tox):
    """It has three shaders and the build cannot tell which of them writes what."""
    _b, where = _build(tmp_path, _design(_op("glslcopy", "POP", "g1")), tox)
    assert _outputs(where) == []


# ---------------------------------------------------------------------------
# The three shaders of a GLSL Copy POP, and the Info DAT of a GLSL Select POP
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("field", ["ptCompute", "vertCompute", "primCompute"])
def test_each_shader_of_a_glsl_copy_pop_is_written_from_its_field(tmp_path, tox, field):
    """The fields the refusal for ``shader`` names (ticket 270) do what it says."""
    _b, where = _build(tmp_path, _design(_op("glslcopy", "POP", "g1", **{field: SHADER})), tox)
    assert parts.read_text_file(where / f"g1_{field}.text") == SHADER
    others = {"ptCompute", "vertCompute", "primCompute"} - {field}
    assert all(parts.read_text_file(where / f"g1_{o}.text") != SHADER for o in others)


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("field", ["shader", "compute_shader"])
def test_the_refusal_for_another_field_names_those_three(tmp_path, tox, field):
    with pytest.raises(ValueError) as stop:
        _build(tmp_path, _design(_op("glslcopy", "POP", "g1", **{field: SHADER})), tox)
    for word in ('"ptCompute"', '"vertCompute"', '"primCompute"'):
        assert word in str(stop.value)
    assert "has no DAT for it" not in str(stop.value)


def test_a_glsl_select_pop_gets_no_info_dat_in_the_plan():
    """TouchDesigner makes it without a helper: it has no shader of its own."""
    select = _op("glslselect", "POP", "sel1")
    assert layout.docked_children(select, "sel1", "POP:glslselect", DOCKED) == []
    assert layout.docked_slots(select, "POP:glslselect", DOCKED) == []
    assert not layout.info_fallback("POP:glslselect")


@pytest.mark.parametrize("token", ["MAT:glsl", "POP:glsl", "TOP:glslmulti", "COMP:glsl"])
def test_a_glsl_operator_the_table_lacks_keeps_its_info_dat(token):
    """The fallback serves a build that cannot read the helper table."""
    assert layout.info_fallback(token)
    assert layout.docked_children(_host(token), "h1", token, {}) == [
        (layout.INFO_FALLBACK_SLOT, "h1_info")]


@pytest.mark.requires_kb
@BOTH
@PLACES
def test_the_build_writes_no_info_dat_for_a_glsl_select_pop(tmp_path, tox, nested):
    b, where = _build(tmp_path, _design(_op("glsl", "POP", "g1"),
                                        _op("glslselect", "POP", "sel1"), nested=nested),
                      tox, nested)
    assert _lines(where / "sel1.n")[0] == "POP:glslselect"
    assert not (where / "sel1_info.n").exists() and not (where / "sel1_info.parm").exists()
    assert (where / "g1_info.n").exists()
