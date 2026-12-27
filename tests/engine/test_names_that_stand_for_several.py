"""Ticket 248: a value given under a name that stands for several parameters.

The KB lists three kinds of names in one table. A parameter (``radx``). A group, one row of
TouchDesigner's dialog that stands for several parameters (``rad`` of the Sphere SOP is
``radx``, ``rady``, ``radz``; ``tuple_group`` with its parts). And the name of a sequence of
blocks, which only counts the blocks (``expr`` of the Expression CHOP, beside ``expr0expr``).
A file line under a group's name sets nothing, and a text or an expression under a
counter's name is no number of blocks: the value was lost, and both tools said SUCCESS.

Now one rule (``core/param_groups.py``), asked by the parameter walk both builders and
td_validate share (``core/menu_values.py``):

  a group      one value goes to every part where one value has one meaning (a scale, a
               size or a radius whose parts start at one default, a group of one part), to
               the first part of a uniform's or an attribute's value (``vec0value`` is
               ``vec0valuex``), else it is left out and both tools name the parts, by the
               operator's place below the root (``c/n1``)
  a counter    a whole number is the number of blocks and is written as given; any other
               value goes to the one field of a block that has one, else it is left out and
               both tools name the fields
  a parameter  of the same name wins (``scale`` of a Geometry COMP)
  block N      a name of a later block is a parameter where block 0 has it
               (``vec1name``), for td_validate too; the Constant CHOP's own case is gone

The first part runs on a made-up knowledge base shaped like the real records; the tests
marked ``requires_kb`` ask the real one and the tool.
"""
from __future__ import annotations

import asyncio
import copy
import json
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import design as design_reader  # noqa: E402
from core import menu_values, param_groups, param_names  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.semantic_validator import SemanticValidator  # noqa: E402

both = pytest.mark.parametrize("mode", ["toe", "tox"])
deep = pytest.mark.parametrize("deep", [False, True], ids=["top level", "in a component"])


def _p(code, label=None, **kw):
    return {"code": code, "display_name": label if label is not None else code, **kw}


def _group(code, label, *parts):
    return _p(code, label, tuple_group=True, tuple_components=list(parts))


def _head(code, label):
    """The name of a sequence: it counts the blocks."""
    return _p(code, label, type="int", description=f"Sequence of {label}")


def _record(name, token, *params):
    return {"name": name, "build_token": token, "parameters": list(params)}


# The records as KB 0.2.2 has them, in its order: a group stands before its parts.
_FAKE_KB = {"operators": [
    _record("Sphere SOP", "SOP:sphere", _group("rad", "Radius", "radx", "rady", "radz"),
            _p("radx", "Radius", default=1.0), _p("rady", "Radius", default=1.0),
            _p("radz", "Radius", default=1.0)),
    # The radius of the torus and of its inner ring: one row, two meanings.
    _record("Torus SOP", "SOP:torus", _group("rad", "Radius", "radx", "rady"),
            _p("radx", "Radius", default=1.0), _p("rady", "Radius", default=0.5)),
    _record("Geometry COMP", "COMP:geo", _group("s", "Scale", "sx", "sy", "sz"),
            _p("sx", "Scale"), _p("sy", "Scale"), _p("sz", "Scale"),
            _p("scale", "Uniform Scale"),
            _group("t", "Translate", "tx", "ty", "tz"),
            _p("tx", "Translate"), _p("ty", "Translate"), _p("tz", "Translate"),
            _p("instance", "Custom Instance", type="unknown"),
            _p("instance0customop", "Custom Instance OP"),
            _p("instance0customx", "Custom Instance X")),
    _record("GLSL TOP", "TOP:glsl", _head("vec", "Vector"), _p("vec0name", "Name"),
            _group("vec0value", "Value", "vec0valuex", "vec0valuey", "vec0valuez",
                   "vec0valuew"),
            _p("vec0valuex", "Value"), _p("vec0valuey", "Value"), _p("vec0valuez", "Value"),
            _p("vec0valuew", "Value"),
            _group("dispatchsize", "Dispatch Size", "dispatchsizex", "dispatchsizey",
                   "dispatchsizez"),
            _p("dispatchsizex"), _p("dispatchsizey"), _p("dispatchsizez")),
    _record("Expression CHOP", "CHOP:express", _p("expr0expr", "Expression"),
            _head("expr", "Expression")),
    _record("Object Merge SOP", "SOP:objectmerge", _head("merge", "Merge"),
            _p("merge0sop", "SOP")),
    _record("Pulse CHOP", "CHOP:pulse", _head("pulse", "Pulse"),
            _p("pulse0value", "Value")),
    _record("Switch POP", "POP:switch", _head("input", "Input"), _p("input0pop", "POP"),
            _p("index", "Index")),
    _record("Noise TOP", "TOP:noise", _p("period", "Period"),
            _group("t", "Translate", "tx", "ty", "tz"),
            _p("tx", "Translate"), _p("ty", "Translate"), _p("tz", "Translate"),
            _group("resolution", "Resolution", "resolutionw", "resolutionh"),
            _p("resolutionw", "Resolution"), _p("resolutionh", "Resolution"),
            _p("outputresolution", "Output Resolution")),
    _record("Constant TOP", "TOP:constant", _group("color", "Color", "colorr", "colorg",
                                                   "colorb"),
            _p("colorr", "Color"), _p("colorg", "Color"), _p("colorb", "Color"),
            _p("alpha", "Alpha")),
    _record("Attribute POP", "POP:attribute", _head("attr", "Attribute"),
            _p("attr0name", "Name"),
            _group("attr0value", "Value", "attr0value0", "attr0value1", "attr0value2",
                   "attr0value3"),
            _p("attr0value0", "Value"), _p("attr0value1", "Value"),
            _p("attr0value2", "Value"), _p("attr0value3", "Value")),
    _record("Noise POP", "POP:noise", _group("amp", "Amplitude", "amp0"),
            _p("amp0", "Amplitude")),
    _record("Constant CHOP", "CHOP:constant", _head("const", "Constant"),
            _p("const0name", "Name"), _p("const0value", "Value")),
    _record("Transform CHOP", "CHOP:transform", _p("input0preop", "Pre-Operation"),
            _p("input1preop", "Pre-Operation")),
    _record("Wave CHOP", "CHOP:wave", _p("rate", "Rate")),
    _record("Null POP", "POP:null"),
    _record("Line POP", "POP:line", _group("pt0pos", "Position", "pt0posx", "pt0posy",
                                           "pt0posz"),
            _p("pt0posx", "Position"), _p("pt0posy", "Position"), _p("pt0posz", "Position")),
    _record("Base COMP", "COMP:base", _p("opacity", "Opacity")),
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step, this rule and the builder read ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)
    # nor the starting values the KB in use may hold (0.3.0 has them, 0.2.2 had none)
    monkeypatch.setattr(tb._STARTS, "load", lambda source=None: tb._STARTS.read(_FAKE_KB))


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _design(*ops, deep=False):
    if deep:
        return {"operators": [_op("c", "COMP", "base", operators=list(ops))]}
    return {"operators": list(ops)}


def _build(folder, design, mode):
    """-> (the folder of the design's files, the builder)."""
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        return folder / "p.tox.dir" / "p", b
    b = tb.ToeBuilderBridge(folder, verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(copy.deepcopy(design), "p")
    return folder / "p.toe.dir" / "project1", b


# The links a build writes itself to the helper DATs it docks beside a GLSL TOP.
_OWN_LINKS = ("computedat", "pixeldat")


def _parm(root, op):
    """The parameter lines of ``op``, without the two '?' around them and the links."""
    text = (root / f"{op}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines()
            if ln not in ("?", "") and ln.split(" ", 1)[0] not in _OWN_LINKS]


def _said(messages):
    return [m for m in messages if "stands for" in m or "number of blocks" in m]


class _Registry:
    """The operator types of ``_FAKE_KB`` for the converter and the semantic stage."""

    def _codes(self, family, type_name):
        token = f"{family.value}:{type_name}"
        for op in _FAKE_KB["operators"]:
            if op["build_token"] == token:
                return {p["code"] for p in op["parameters"]}
        return None

    def validate_operator_type(self, family, type_name):
        return self._codes(family, type_name) is not None

    def get_parameters(self, family, type_name):
        return [types.SimpleNamespace(code=c) for c in self._codes(family, type_name) or ()]

    def has_parameter(self, family, type_name, name):
        return name in (self._codes(family, type_name) or ())

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def _converted(design):
    return FormatConverter(registry=_Registry(), component_registry=lambda: {
        "components": {}, "skipped": []}).from_builder(copy.deepcopy(design))


def _checked(design):
    """What td_validate says of the design's values under a name that stands for several
    (its converter asks the same function as the build)."""
    return _said(getattr(_converted(design), "several_findings", None) or [])


def _unknown(design):
    """The names the semantic stage calls unknown, for ``params`` of a top-level operator."""
    report = SemanticValidator(_Registry()).validate(_converted(design))
    return [e.message for e in report.errors if e.code == "UNKNOWN_PARAMETER"]


# ---------------------------------------------------------------------------------------
# A group: one value where it has one meaning
# ---------------------------------------------------------------------------------------

EVERY_PART = [
    ("sphere", "SOP", "sphere1", {"radius": 0.5}, ["radx 0 0.5", "rady 0 0.5", "radz 0 0.5"]),
    ("sphere", "SOP", "sphere1", {"rad": 0.5}, ["radx 0 0.5", "rady 0 0.5", "radz 0 0.5"]),
    ("geo", "COMP", "geo1", {"s": 2}, ["sx 0 2", "sy 0 2", "sz 0 2"]),
    ("sphere", "SOP", "sphere1", {"rad": {"expr": "absTime.seconds"}},
     ["radx 49 0 absTime.seconds", "rady 49 0 absTime.seconds",
      "radz 49 0 absTime.seconds"]),
    ("glsl", "TOP", "glsl1", {"vec0name": "uGain", "vec0value": 2},
     ["vec0name 0 uGain", "vec0valuex 0 2"]),
    ("glsl", "TOP", "glsl1", {"vec0name": "uGain", "vec0value": {"expr": "absTime.seconds"}},
     ["vec0name 0 uGain", "vec0valuex 49 0 absTime.seconds"]),
    ("glsl", "TOP", "glsl1", {"vec1name": "uTime", "vec1value": 3},
     ["vec1name 0 uTime", "vec1valuex 0 3"]),
    # "color", a word of that menu: "Cd" is none, and stops a build with the installed
    # knowledge base since the menu check (tickets 106 and 107).
    ("attribute", "POP", "a1", {"attr0name": "color", "attr0value": 1},
     ["attr0name 0 color", "attr0value0 0 1"]),
    ("noise", "POP", "n1", {"amp": 0.5}, ["amp0 0 0.5"]),
]


@both
@deep
@pytest.mark.parametrize("kind, family, name, given, lines", EVERY_PART,
                         ids=[f"{c[0]} {list(c[3])}" for c in EVERY_PART])
def test_one_value_goes_where_it_has_one_meaning(tmp_path, fake_kb, mode, deep, kind, family,
                                                 name, given, lines):
    design = _design(_op(name, family, kind, parameters=given), deep=deep)
    assert _checked(design) == []
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, f"c/{name}" if deep else name) == lines
    assert _said(b.build_warnings) == []


@both
def test_the_build_says_where_it_wrote_it(tmp_path, fake_kb, mode):
    _root, b = _build(tmp_path, _design(_op("sphere1", "SOP", "sphere",
                                             parameters={"radius": 0.5})), mode)
    assert "sphere1: radius written as radx, rady, radz" in b.adjusted()


@both
def test_a_parameter_of_the_same_name_wins(tmp_path, fake_kb, mode):
    """``scale`` of a Geometry COMP is a parameter of its own (Uniform Scale)."""
    root, b = _build(tmp_path, _design(_op("geo1", "COMP", "geo", parameters={"scale": 2})),
                     mode)
    assert _parm(root, "geo1") == ["scale 0 2"]
    assert _said(b.build_warnings) == []


@both
def test_a_raw_value_goes_to_the_parts_as_it_is(tmp_path, fake_kb, mode):
    root, _b = _build(tmp_path, _design(_op("sphere1", "SOP", "sphere",
                                             parameters={"rad": {"raw": "0.5"}})), mode)
    assert _parm(root, "sphere1") == ["radx 0 0.5", "rady 0 0.5", "radz 0 0.5"]


@both
def test_a_part_given_after_its_group_counts_and_both_tools_say_so(tmp_path, fake_kb, mode):
    design = _design(_op("sphere1", "SOP", "sphere", parameters={"rad": 0.5, "radx": 1}))
    twice = menu_values.given_twice(design_reader.read(copy.deepcopy(design)))
    assert twice == ["'sphere1': the parameter radx is given more than once: \"rad\": 0.5, "
                     "\"radx\": 1. Only the last, \"radx\", counts."]
    root, b = _build(tmp_path, design, mode)
    assert sorted(_parm(root, "sphere1")) == ["radx 0 1", "rady 0 0.5", "radz 0 0.5"]
    assert twice[0] in b.build_warnings


# ---------------------------------------------------------------------------------------
# A group where one value has no one meaning: left out, and both tools name the parts
# ---------------------------------------------------------------------------------------

NO_MEANING = [
    ("noise", "TOP", "n1", {"t": 0.5}, "t", "tx, ty and tz", "0.5"),
    ("noise", "TOP", "n1", {"resolution": {"raw": "64x32"}}, "resolution",
     "resolutionw and resolutionh", '"64x32"'),
    ("constant", "TOP", "c1", {"color": "red"}, "color", "colorr, colorg and colorb",
     '"red"'),
    ("glsl", "TOP", "glsl1", {"dispatchsize": 8}, "dispatchsize",
     "dispatchsizex, dispatchsizey and dispatchsizez", "8"),
    ("torus", "SOP", "t1", {"rad": 1}, "rad", "radx and rady", "1"),
    ("torus", "SOP", "t1", {"rad": {"expr": "absTime.seconds"}}, "rad",
     "radx and rady", 'the expression "absTime.seconds"'),
    ("noise", "TOP", "n1", {"t": {"raw": 1}}, "t", "tx, ty and tz", "1"),
]


@both
@deep
@pytest.mark.parametrize("kind, family, name, given, code, parts, shown", NO_MEANING,
                         ids=[f"{c[0]} {c[3]}" for c in NO_MEANING])
def test_a_value_with_no_one_meaning_is_left_out_by_name(tmp_path, fake_kb, mode, deep, kind,
                                                         family, name, given, code, parts,
                                                         shown):
    design = _design(_op(name, family, kind, parameters=given), deep=deep)
    said, = _checked(design)
    place = f"c/{name}" if deep else name
    assert said.startswith(f"'{place}': \"{code}\" stands for {parts} together")
    assert f"so {shown} was left out" in said
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, f"c/{name}" if deep else name) == []
    assert _said(b.build_warnings) == [said]
    assert not any("written as" in a for a in b.adjusted())


@both
@deep
@pytest.mark.parametrize("given", [{"resolution": "64x32"}, {"resolution": 512},
                                   {"Resolution": {"expr": "[64, 32]"}}],
                         ids=["a text", "a number", "an expression"])
def test_one_value_for_the_size_of_a_top_is_refused_before_this_rule(tmp_path, fake_kb, mode,
                                                                      deep, given):
    """Ticket 290's rule (``menu_values.size_in_one``) refuses it in both tools, before the
    walk gets to it: this rule neither leaves it out nor warns."""
    design = _design(_op("n1", "TOP", "noise", parameters=given), deep=deep)
    with pytest.raises(DesignError, match="The size of a TOP is two numbers"):
        _converted(design)
    with pytest.raises(ValueError, match="The size of a TOP is two numbers") as refused:
        _build(tmp_path, design, mode)
    assert "stands for" not in str(refused.value)


def test_one_value_for_parts_of_different_defaults_has_no_one_meaning(fake_kb):
    """The label "Radius" does not decide it: where the KB starts the parts at different
    values, they are different things (the torus and its inner ring)."""
    assert param_groups.place("SOP:torus", "rad", 1).kind == param_groups.NO_PLACE
    assert param_groups.place("SOP:sphere", "rad", 1).kind == param_groups.PARTS


def test_a_label_given_for_the_group_is_named_with_its_code(fake_kb):
    said, = _checked(_design(_op("n1", "TOP", "noise", parameters={"Translate": 1})))
    assert said.startswith("'n1': \"Translate\" (t) stands for tx, ty and tz together")


def test_a_list_is_not_judged_here(fake_kb):
    """A list for a group is split by another step (ticket 254), not by this rule."""
    assert _checked(_design(_op("n1", "TOP", "noise", parameters={"t": [1, 2, 3]}))) == []
    assert param_groups.place("SOP:sphere", "rad", [1, 2, 3]) is None


def test_an_item_of_a_list_operator_is_not_judged_here(fake_kb):
    """``pt0pos`` of a Line POP is a point's field: core/item_lists.py judges it, also when
    it refuses the value, and says it once."""
    assert param_groups.place("POP:line", "pt0pos", 0.5) is None
    assert _checked(_design(_op("l1", "POP", "line", parameters={"pt0pos": "0"}))) == []


# ---------------------------------------------------------------------------------------
# A counter: a whole number counts the blocks, anything else goes to the one field
# ---------------------------------------------------------------------------------------

ONE_FIELD = [
    ("express", "CHOP", "x1", {"expr": "me.inputVal*2"}, ["expr0expr 49 0 me.inputVal*2"]),
    ("express", "CHOP", "x1", {"expr": {"expr": "me.inputVal*2"}},
     ["expr0expr 49 0 me.inputVal*2"]),
    ("objectmerge", "SOP", "m1", {"merge": "geo1/box1"}, ["merge0sop 0 geo1/box1"]),
    ("pulse", "CHOP", "p1", {"pulse": 0.5}, ["pulse0value 0 0.5"]),
    ("switch", "POP", "s1", {"input": "null1"}, ["input0pop 0 null1"]),
]


@both
@deep
@pytest.mark.parametrize("kind, family, name, given, lines", ONE_FIELD,
                         ids=[f"{c[0]} {c[3]}" for c in ONE_FIELD])
def test_a_value_under_a_counter_goes_to_the_one_field(tmp_path, fake_kb, mode, deep, kind,
                                                       family, name, given, lines):
    design = _design(_op(name, family, kind, parameters=given), deep=deep)
    assert _checked(design) == []
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, f"c/{name}" if deep else name) == lines
    assert _said(b.build_warnings) == []


@both
@pytest.mark.parametrize("kind, family, given, line", [
    ("express", "CHOP", {"expr": 2}, "expr 0 2"),
    ("glsl", "TOP", {"vec": 1, "vec0name": "uGain"}, "vec 0 1"),
    ("glsl", "TOP", {"vec": 2.0}, "vec 0 2.0"),
    ("constant", "CHOP", {"const": 3}, "const 0 3"),
    ("pulse", "CHOP", {"pulse": "2"}, "pulse 0 2"),
])
def test_a_whole_number_is_the_number_of_blocks(tmp_path, fake_kb, mode, kind, family, given,
                                                line):
    design = _design(_op("o1", family, kind, parameters=given))
    assert _checked(design) == []
    root, _b = _build(tmp_path, design, mode)
    assert line in _parm(root, "o1")


@both
@deep
@pytest.mark.parametrize("kind, family, name, given, fields, shown", [
    ("geo", "COMP", "geo1", {"instance": True}, "instance0customop and instance0customx",
     "true"),
    ("constant", "CHOP", "k1", {"const": 0.5}, "const0name and const0value", "0.5"),
    ("glsl", "TOP", "glsl1", {"vec": "uGain"},
     "vec0name, vec0valuex, vec0valuey, vec0valuez and vec0valuew", '"uGain"'),
])
def test_a_value_under_a_counter_of_several_fields_is_left_out_by_name(
        tmp_path, fake_kb, mode, deep, kind, family, name, given, fields, shown):
    design = _design(_op(name, family, kind, parameters=given), deep=deep)
    said, = _checked(design)
    code = next(iter(given))
    place = f"c/{name}" if deep else name
    assert said.startswith(f"'{place}': \"{code}\" is the number of blocks of a sequence")
    assert f"and {shown} is no whole number, so it was left out" in said
    assert f"block 0 has {fields}" in said
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, f"c/{name}" if deep else name) == []
    assert _said(b.build_warnings) == [said]


# ---------------------------------------------------------------------------------------
# Block N: a parameter where block 0 has it
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, family, params", [
    ("glsl", "TOP", {"vec0name": "uTime", "vec0valuex": 1, "vec1name": "uGain",
                     "vec1valuex": 2, "vec12valuew": 3}),
    ("constant", "CHOP", {"const4name": "e", "const4value": 5, "const10name": "f"}),
    ("attribute", "POP", {"attr1name": "N", "attr1value2": 1}),
])
def test_a_name_of_a_later_block_is_known_under_params(fake_kb, kind, family, params):
    assert _unknown(_design(_op("o1", family, kind, params=params))) == []


@pytest.mark.parametrize("kind, family, name", [
    ("glsl", "TOP", "vec1nosuch"),          # block 0 has no such field
    ("transform", "CHOP", "input2preop"),   # a number alone does not make a sequence
    ("constant", "CHOP", "const1"),         # no field after the number
])
def test_a_later_block_needs_the_field_in_block_0_and_a_sequence(fake_kb, kind, family, name):
    unknown, = _unknown(_design(_op("o1", family, kind, params={name: 1})))
    assert f"'{name}' does not exist" in unknown


def test_block_zero_is_the_name_of_block_0(fake_kb):
    assert param_groups.block_zero("TOP:glsl", "vec3valuey") == "vec0valuey"
    assert param_groups.block_zero("TOP:glsl", "vec0valuey") is None
    assert param_groups.block_zero("CHOP:transform", "input2preop") is None


def test_no_kb_leaves_every_name_as_given(monkeypatch):
    """Without a knowledge base to ask the rule says nothing and changes nothing."""
    def no_kb(path=None):
        raise OSError("no KB")
    monkeypatch.setattr(param_names, "load_kb", no_kb)
    assert param_groups.place("SOP:sphere", "rad", 0.5) is None
    assert param_groups.block_zero("TOP:glsl", "vec1name") is None


# ---------------------------------------------------------------------------------------
# The real knowledge base, and the tools
# ---------------------------------------------------------------------------------------

@pytest.mark.requires_kb
def test_every_place_a_value_goes_is_a_parameter_of_the_operator():
    """Each part of a group and each field of a counter the rule writes to is a parameter
    the KB lists for that operator, never another group or counter."""
    seen = 0
    for op in param_names.load_kb()["operators"]:
        token = op.get("build_token")
        if not token:
            continue
        records = param_names.records_of(token)
        real = {c for c, r in records if not r.get("tuple_group")}
        for code, _r in records:
            for value in (0.5, "a text"):
                place = param_groups.place(token, code, value)
                if place is not None:
                    seen += 1
                    assert set(place.names) <= real, (token, code, place)
    assert seen > 1000


@pytest.mark.requires_kb
@pytest.mark.parametrize("token, name, kind", [
    ("SOP:torus", "rad", param_groups.NO_PLACE),
    ("POP:torus", "rad", param_groups.NO_PLACE),
    ("SOP:sphere", "rad", param_groups.PARTS),
    ("COMP:geo", "s", param_groups.PARTS),
])
def test_a_radius_of_the_torus_and_its_ring_is_two_values(token, name, kind):
    assert param_groups.place(token, name, 1).kind == kind


@pytest.mark.requires_kb
def test_the_constant_chop_has_no_names_of_its_own_in_the_registry():
    from core.models import OperatorFamily
    from core.operator_registry import OperatorRegistry
    registry = OperatorRegistry()
    assert not registry.has_parameter(OperatorFamily.CHOP, "constant", "const1name")
    assert registry.has_parameter(OperatorFamily.CHOP, "constant", "const0name")


def _ask(server, tool, **arguments):
    return json.loads(asyncio.run(server.call_tool(tool, arguments))[0].text)


@pytest.mark.requires_kb
@pytest.mark.parametrize("design, said", [
    (_design(_op("sphere1", "SOP", "sphere", parameters={"radius": 0.5})), 0),
    (_design(_op("x1", "CHOP", "express", parameters={"expr": "me.inputVal*2"})), 0),
    (_design(_op("n1", "TOP", "noise", parameters={"t": 0.5})), 1),
    (_design(_op("t1", "SOP", "torus", parameters={"radius": 1})), 1),
    (_design(_op("t1", "POP", "torus", parameters={"rad": 1}), deep=True), 1),
    (_design(_op("n1", "TOP", "noise", parameters={"t": 0.5}), deep=True), 1),
    (_design(_op("g1", "TOP", "glsl", params={"vec0name": "a", "vec1name": "b",
                                               "vec1valuex": 2})), 0),
    (_design(_op("k1", "CHOP", "constant", params={"const1name": "a", "const12value": 2})),
     0),
])
def test_td_validate_says_what_the_build_says(server, tmp_path, design, said):
    answer = _ask(server, "td_validate", network=design)
    assert answer["valid"] is True, answer
    checked = _said(w["message"] for w in answer["warnings"])
    _root, b = _build(tmp_path, design, "toe")
    assert len(checked) == said and checked == _said(b.build_warnings)
