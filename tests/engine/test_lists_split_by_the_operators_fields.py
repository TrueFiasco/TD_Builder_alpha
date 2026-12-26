"""Tickets 254 and 245: a list for several parameters is split by the operator's own fields.

One table of 20 names split every list, for all operators (``menu_values.VECTOR_PARAMS``).
Most groups are not in it, so their list was written as one text under a name that is no
parameter (``"lag": [0.05, 0.6]`` on a Lag CHOP), and some names it wrote do not exist
(``pivotx`` for the Geometry COMP's ``px``, ``const1`` for the Constant CHOP's
``const0value``). Both tools said SUCCESS.

Now the KB says where a list goes, for both builds and td_validate (``core/menu_values.py``,
``split_list``):

  a group      its parts, in the dialog's order (``tuple_components``), also under its
               label (``"pivot"`` is ``p``; of two groups with one label, the first); a
               colour's fourth value is the alpha the operator has (``alpha``, ``fontalpha``)
  a counter    a list of blocks, each an object with the fields of block 0 without its
               prefix: ``[{"name": "speed", "value": 0.5}]`` is ``const0name``,
               ``const0value``; each field is then written as if given by itself
  else         the table, for names the operator has no record of (``translate``, ``rgb``)

A list beside one expression for all of it lost the expression (ticket 245): both tools
refuse it now, whatever the KB says, since no build writes both.

The first part runs on a made-up knowledge base shaped like the real records; the tests
marked ``requires_kb`` ask the real one and the tools.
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

from core import design_parts, menu_values, param_groups, param_names  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
both = pytest.mark.parametrize("mode", ["toe", "tox"])
deep = pytest.mark.parametrize("deep", [False, True], ids=["top level", "in a component"])


def _p(code, label=None, **kw):
    return {"code": code, "display_name": label if label is not None else code, **kw}


def _group(code, label, *parts):
    return _p(code, label, tuple_group=True, tuple_components=list(parts))


def _parts(label, *codes):
    return [_p(code, label, type="float") for code in codes]


def _head(code, label):
    """The name of a sequence: it counts the blocks."""
    return _p(code, label, type="int", description=f"Sequence of {label}")


def _record(name, token, *params):
    flat = []
    for p in params:
        flat += p if isinstance(p, list) else [p]
    return {"name": name, "build_token": token, "parameters": flat}


# The records as KB 0.2.2 has them, in its order: a group stands before its parts.
_FAKE_KB = {"operators": [
    _record("Lag CHOP", "CHOP:lag", _group("lag", "Lag", "lag1", "lag2"),
            _parts("Lag", "lag1", "lag2")),
    _record("Text COMP", "COMP:text",
            _group("fontcolor", "Font Color", "fontcolorr", "fontcolorg", "fontcolorb"),
            _parts("Font Color", "fontcolorr", "fontcolorg", "fontcolorb"),
            _p("fontalpha", "Font Alpha", type="float")),
    _record("Sphere SOP", "SOP:sphere", _group("rad", "Radius", "radx", "rady", "radz"),
            _parts("Radius", "radx", "rady", "radz"),
            _group("t", "Center", "tx", "ty", "tz"), _parts("Center", "tx", "ty", "tz")),
    _record("Circle TOP", "TOP:circle", _group("radius", "Radius", "radiusx", "radiusy"),
            _parts("Radius", "radiusx", "radiusy")),
    _record("Phong MAT", "MAT:phong",
            _group("diff", "Diffuse", "diffr", "diffg", "diffb"),
            _parts("Diffuse", "diffr", "diffg", "diffb"),
            _group("spec", "Specular", "specr", "specg", "specb"),
            _parts("Specular", "specr", "specg", "specb"),
            _head("color", "Color Buffer"), _p("color0output", "Output", type="menu")),
    _record("Geometry COMP", "COMP:geo",
            _group("t", "Translate", "tx", "ty", "tz"), _parts("Translate", "tx", "ty", "tz"),
            _group("p", "Pivot", "px", "py", "pz"), _parts("Pivot", "px", "py", "pz"),
            _group("pt", "Translate", "ptx", "pty", "ptz"),
            _parts("Translate", "ptx", "pty", "ptz"),
            _group("pp", "Pivot", "ppx", "ppy", "ppz"), _parts("Pivot", "ppx", "ppy", "ppz")),
    _record("Constant TOP", "TOP:constant",
            _group("color", "Color", "colorr", "colorg", "colorb"),
            _parts("Color", "colorr", "colorg", "colorb"), _p("alpha", "Alpha", type="float")),
    _record("Text TOP", "TOP:text",
            _group("bgcolor", "Background Color", "bgcolorr", "bgcolorg", "bgcolorb"),
            _parts("Background Color", "bgcolorr", "bgcolorg", "bgcolorb"),
            _p("bgalpha", "Background Alpha", type="float")),
    _record("Edge TOP", "TOP:edge",
            _group("offset", "Sample Step", "offset1", "offset2", "offset3"),
            _parts("Sample Step", "offset1", "offset2", "offset3")),
    _record("Texture SOP", "SOP:texture",
            _group("offset", "Offset", "offsetu", "offsetv", "offsetw"),
            _parts("Offset", "offsetu", "offsetv", "offsetw")),
    _record("Constant CHOP", "CHOP:constant", _p("const0name", "Name", type="string"),
            _p("const0value", "Value", type="float"), _head("const", "Constant")),
    _record("Table DAT", "DAT:table", _p("fills0names", "Names", type="string"),
            _p("fills0expr", "Cell Expression", type="string"), _head("fills", "Fills")),
    _record("GLSL TOP", "TOP:glsl", _head("vec", "Vector"), _p("vec0name", "Name"),
            _group("vec0value", "Value", "vec0valuex", "vec0valuey", "vec0valuez",
                   "vec0valuew"),
            _parts("Value", "vec0valuex", "vec0valuey", "vec0valuez", "vec0valuew")),
    _record("Noise TOP", "TOP:noise", _p("period", "Period", type="float"),
            _group("t", "Translate", "tx", "ty", "tz"), _parts("Translate", "tx", "ty", "tz"),
            _group("resolution", "Resolution", "resolutionw", "resolutionh"),
            _parts("Resolution", "resolutionw", "resolutionh")),
    _record("Base COMP", "COMP:base", _p("opacity", "Opacity", type="float")),
    # a record that says nothing of any field, as the SVG TOP's in KB 0.2.2
    _record("SVG TOP", "TOP:svg", _p("t", "Translate"), _p("period", "Period")),
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step, the split and the builder read ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)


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
        b.build_tox(copy.deepcopy(design), "p")
        return folder / "p.tox.dir" / "p", b
    b = tb.ToeBuilderBridge(folder, verbose=False)
    b.build_from_design(copy.deepcopy(design), "p")
    return folder / "p.toe.dir" / "project1", b


def _parm(root, op):
    """The parameter lines of ``op``, without the two '?' around them."""
    text = (root / f"{op}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln not in ("?", "")]


def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _about_lists(messages):
    """What a tool says of a list: that it was written as a text, or has values left over
    (not "a parameter the knowledge base does not list": ticket 247's last look)."""
    return [m for m in messages if re.search(r"\b(a|the) list\b", m)]


# ---------------------------------------------------------------------------------------
# A list goes to the operator's own fields
# ---------------------------------------------------------------------------------------

# (type, family, name, the parameters given, the lines that must be written)
OWN_FIELDS = [
    ("lag", "CHOP", "l1", {"lag": [0.05, 0.6]}, ["lag1 0 0.05", "lag2 0 0.6"]),
    ("lag", "CHOP", "l1", {"Lag": [0.05, 0.6]}, ["lag1 0 0.05", "lag2 0 0.6"]),
    ("text", "COMP", "t1", {"fontcolor": [1, 0, 0]},
     ["fontcolorr 0 1", "fontcolorg 0 0", "fontcolorb 0 0"]),
    ("sphere", "SOP", "s1", {"rad": [1, 2, 3]}, ["radx 0 1", "rady 0 2", "radz 0 3"]),
    ("sphere", "SOP", "s1", {"center": [0, 1, 0]}, ["tx 0 0", "ty 0 1", "tz 0 0"]),
    ("circle", "TOP", "c1", {"radius": [0.3, 0.2]}, ["radiusx 0 0.3", "radiusy 0 0.2"]),
    ("phong", "MAT", "m1", {"diff": [1, 0.5, 0.2], "spec": [0.1, 0.2, 0.3]},
     ["diffr 0 1", "diffg 0 0.5", "diffb 0 0.2", "specr 0 0.1", "specg 0 0.2",
      "specb 0 0.3"]),
    ("geo", "COMP", "g1", {"pivot": [0, 1, 0]}, ["px 0 0", "py 0 1", "pz 0 0"]),
    ("geo", "COMP", "g1", {"Pivot": [0, 1, 0]}, ["px 0 0", "py 0 1", "pz 0 0"]),
    ("geo", "COMP", "g1", {"translate": [1, 2, 3]}, ["tx 0 1", "ty 0 2", "tz 0 3"]),
    ("edge", "TOP", "e1", {"offset": [1, 2, 3]}, ["offset1 0 1", "offset2 0 2", "offset3 0 3"]),
    ("texture", "SOP", "t1", {"offset": [1, 2, 3]},
     ["offsetu 0 1", "offsetv 0 2", "offsetw 0 3"]),
    ("lag", "CHOP", "l1", {"lag": [{"expr": "absTime.seconds"}, 0.6]},
     ["lag1 49 0 absTime.seconds", "lag2 0 0.6"]),
]
# The colours whose fourth value is an alpha of its own name.
ALPHAS = [
    ("constant", "TOP", "c1", {"color": [1, 0, 0, 0.5]},
     ["colorr 0 1", "colorg 0 0", "colorb 0 0", "alpha 0 0.5"]),
    ("text", "TOP", "t1", {"bgcolor": [0, 0, 0, 1]},
     ["bgcolorr 0 0", "bgcolorg 0 0", "bgcolorb 0 0", "bgalpha 0 1"]),
    ("text", "COMP", "t1", {"fontcolor": [1, 0, 0, 0.5]},
     ["fontcolorr 0 1", "fontcolorg 0 0", "fontcolorb 0 0", "fontalpha 0 0.5"]),
]
# A list of blocks under a counter: each field of each block, under its own name.
BLOCKS = [
    ("constant", "CHOP", "k1", {"const": [{"name": "speed", "value": 0.5},
                                          {"name": "size", "value": 2}]},
     ["const0name 0 speed", "const0value 0 0.5", "const1name 0 size", "const1value 0 2"]),
    ("constant", "CHOP", "k1", {"const": [{"value": {"expr": "absTime.seconds"}}]},
     ["const0value 49 0 absTime.seconds"]),
    ("table", "DAT", "d1", {"fills": [{"names": "a"}, {"names": "b"}]},
     ["fills0names 0 a", "fills1names 0 b"]),
    ("glsl", "TOP", "g1", {"vec": [{"name": "uGain", "valuex": 2}, {"name": "uTime",
                                                                    "value": 3}]},
     ["vec0name 0 uGain", "vec0valuex 0 2", "vec1name 0 uTime", "vec1valuex 0 3"]),
]


@both
@deep
@pytest.mark.parametrize("kind, family, name, given, lines", OWN_FIELDS + ALPHAS + BLOCKS,
                         ids=[f"{c[0]} {c[3]}"[:60] for c in OWN_FIELDS + ALPHAS + BLOCKS])
def test_a_list_goes_to_the_fields_the_operator_has(tmp_path, fake_kb, mode, deep, kind,
                                                    family, name, given, lines):
    design = _design(_op(name, family, kind, parameters=given), deep=deep)
    network = _converted(design)
    said = [w for w in getattr(network, "left_over_findings", None) or []]
    assert said == []
    root, b = _build(tmp_path, design, mode)
    written = _parm(root, f"c/{name}" if deep else name)
    for line in lines:
        assert line in written, (line, written)
    given_names = {str(k).lower() for k in given}
    assert not [ln for ln in written if ln.split(" ", 1)[0].lower() in given_names], written
    assert _about_lists(b.build_warnings) == []


@both
def test_a_label_of_two_groups_takes_the_first_and_says_so(tmp_path, fake_kb, mode):
    """``pivot`` is the label of ``p`` and of ``pp`` (the pre-transform's pivot): the dialog's
    first, as the table did for ``translate``, and ``adjusted`` names the parts."""
    root, b = _build(tmp_path, _design(_op("g1", "COMP", "geo",
                                           parameters={"pivot": [0, 1, 0]})), mode)
    assert "g1: pivot written as px, py, pz" in b.adjusted()


@both
def test_a_list_of_blocks_is_named_in_adjusted_once(tmp_path, fake_kb, mode):
    _root, b = _build(tmp_path, _design(_op("k1", "CHOP", "constant", parameters={
        "const": [{"name": "a", "value": 1}, {"name": "b", "value": 2}]})), mode)
    assert [a for a in b.adjusted() if "const" in a] == [
        "k1: const written as const0name, const0value, const1name, const1value"]


@both
def test_a_list_by_the_group_s_own_name_is_not_named_in_adjusted(tmp_path, fake_kb, mode):
    _root, b = _build(tmp_path, _design(_op("l1", "CHOP", "lag",
                                            parameters={"lag": [0.05, 0.6]})), mode)
    assert not [a for a in b.adjusted() if "lag" in a]


def test_a_part_given_beside_its_list_is_given_twice(fake_kb):
    """The parts a list goes to are the ones "given more than once" compares."""
    from core import design as design_reader
    said = menu_values.given_twice(design_reader.read(_design(_op(
        "g1", "COMP", "geo", parameters={"pivot": [0, 1, 0], "px": 5}))))
    assert said == ["'g1': the parameter px is given more than once: \"pivot\": [0, 1, 0], "
                    "\"px\": 5. Only the last, \"px\", counts."]


@both
def test_a_field_of_a_block_given_by_itself_too_is_given_twice(tmp_path, fake_kb, mode):
    from core import design as design_reader
    design = _design(_op("k1", "CHOP", "constant", parameters={
        "const": [{"name": "a", "value": {"raw": 1}}], "const0name": "b"}))
    said = ("'k1': the parameter const0name is given more than once: \"const\": [{\"name\": "
            "\"a\", \"value\": {\"raw\": 1}}], \"const0name\": \"b\". Only the last, "
            "\"const0name\", counts.")
    assert menu_values.given_twice(design_reader.read(copy.deepcopy(design))) == [said]
    root, b = _build(tmp_path, design, mode)
    assert said in b.build_warnings
    assert _parm(root, "k1") == ["const0value 0 1", "const0name 0 b"]
    assert "Written unchecked, as asked: k1.const." in b.build_warnings


def test_the_split_names_the_fields(fake_kb):
    assert menu_values.split_list("lag", [1, 2], "CHOP:lag") == (menu_values.VECTOR,
                                                                ("lag1", "lag2"), "lag")
    assert menu_values.split_list("pivot", [1, 2, 3], "COMP:geo") == (
        menu_values.VECTOR, ("px", "py", "pz"), "p")
    assert menu_values.split_list("resolution", [64, 32], "TOP:noise") == (
        menu_values.RESOLUTION, ("resolutionw", "resolutionh"), "resolution")
    assert menu_values.split_list("color", [1, 0, 0, 1], "TOP:constant")[1] == (
        "colorr", "colorg", "colorb", "alpha")
    assert menu_values.split_list("lag", 1, "CHOP:lag") is None


def test_a_name_with_no_record_keeps_the_table(fake_kb):
    """``rgb`` has no record on a Constant TOP: the table's names, its fourth the alpha."""
    assert menu_values.split_list("rgba", [1, 0, 0, 1], "TOP:constant")[1] == (
        "colorr", "colorg", "colorb", "alpha")
    assert menu_values.split_list("translate", [1, 2, 3], "TOP:noise")[1] == ("tx", "ty", "tz")


def test_a_record_that_says_no_fields_keeps_the_table(fake_kb):
    """The KB lists ``t`` and ``period`` of the SVG TOP without a type or parts: it does not
    say how many fields they have, so the table splits as before, and nothing is said of a
    name it does not have."""
    assert menu_values.split_list("t", [1, 2], "TOP:svg") == menu_values.Split(
        menu_values.VECTOR, ("tx", "ty", "tz"))
    assert menu_values.split_list("period", [1, 2], "TOP:svg") is None
    assert menu_values.left_over("t", [1, 2], "TOP:svg") is None


def test_without_a_knowledge_base_the_table_splits(monkeypatch):
    def gone(*_a, **_k):
        raise FileNotFoundError("operators.json")
    monkeypatch.setattr(param_names, "load_kb", gone)
    assert menu_values.split_list("pivot", [0, 1, 0], "COMP:geo")[1] == (
        "pivotx", "pivoty", "pivotz")
    assert menu_values.split_list("lag", [1, 2], "CHOP:lag") is None


# ---------------------------------------------------------------------------------------
# What only the KB says does not fit: a warning in both tools, the rest left out
# (ticket 242's line: the KB's lists of parameters refuse no design yet, ruling of
# 23 December 2026 for ticket 83)
# ---------------------------------------------------------------------------------------

_BLOCKS_OF_CONST = ("Give a list of blocks, one object for each, as in [{\"name\": ..., "
                    "\"value\": ...}], or give the field meant its own value: block 0 has "
                    "const0name and const0value; block 1 is const1name and so on.")
# (type, family, name, parameters, the sentence after the place, the lines written)
WARNED = [
    ("lag", "CHOP", "l1", {"lag": [0.1, 0.2, 7]},
     "parameter 'lag' has 2 fields, lag1, lag2, and the list gives 3 values. Left over: 7. "
     "Give one value for each field: {\"lag\": [0.1, 0.2]}.",
     ["lag1 0 0.1", "lag2 0 0.2"]),
    ("noise", "TOP", "n1", {"period": [1, 2]},
     "parameter 'period' has 1 field, period, and the list gives 2 values. Left over: 2. "
     "Give it one value: {\"period\": 1}.",
     ["period 0 1"]),
    # A null or an object left over is never written: named as the design gives it
    ("noise", "TOP", "n1", {"period": [1, None]},
     "parameter 'period' has 1 field, period, and the list gives 2 values. Left over: null. "
     "Give it one value: {\"period\": 1}.",
     ["period 0 1"]),
    ("noise", "TOP", "n1", {"period": [1, {"x": 1}]},
     "parameter 'period' has 1 field, period, and the list gives 2 values. Left over: "
     "{\"x\": 1}. Give it one value: {\"period\": 1}.",
     ["period 0 1"]),
    ("constant", "CHOP", "k1", {"const": [1, 2]},
     "\"const\" is the number of blocks of a sequence (Constant), and [1, 2] is no whole "
     "number, so it was left out. " + _BLOCKS_OF_CONST, []),
    ("phong", "MAT", "m1", {"color": [1, 0.5, 0.2]},
     "\"color\" is the number of blocks of a sequence (Color Buffer), and [1, 0.5, 0.2] is no "
     "whole number, so it was left out. Give a list of blocks, one object for each, as in "
     "[{\"output\": ...}], or give the field meant its own value: block 0 has color0output; "
     "block 1 is color1output and so on.", []),
    ("constant", "CHOP", "k1", {"const": [{"name": "a"}, {"nam": "b"}]},
     "\"const\" is the number of blocks of a sequence (Constant), and [{\"name\": \"a\"}, "
     "{\"nam\": \"b\"}] is no whole number, so it was left out. " + _BLOCKS_OF_CONST, []),
]


@both
@deep
@pytest.mark.parametrize("kind, family, name, given, said, lines", WARNED,
                         ids=[f"{c[0]} {c[3]}"[:60] for c in WARNED])
def test_what_only_the_kb_says_does_not_fit_is_named(tmp_path, fake_kb, mode, deep, kind,
                                                     family, name, given, said, lines):
    design = _design(_op(name, family, kind, parameters=given), deep=deep)
    network = _converted(design)
    place = f"c/{name}" if deep else name
    found = list(network.left_over_findings) + list(network.several_findings)
    assert found == [f"'{place}': {said}"]
    root, b = _build(tmp_path, design, mode)
    assert [w for w in b.build_warnings if w in found] == found
    of_it = [ln for ln in _parm(root, f"c/{name}" if deep else name)
             if ln.split(" ", 1)[0].startswith(tuple(given))]
    assert of_it == lines


# ---------------------------------------------------------------------------------------
# A list beside one expression for all of it (ticket 245): refused by both tools
# ---------------------------------------------------------------------------------------

BESIDE = [
    {"parameters": {"t": [1, 2, 3]}, "expressions": {"t": "absTime.seconds"}},
    {"parameters": {"t": {"expr": "absTime.seconds", "value": [1, 2, 3]}}},
]


@both
@deep
@pytest.mark.parametrize("given", BESIDE, ids=["in expressions", "in one object"])
def test_a_list_beside_one_expression_is_refused(tmp_path, fake_kb, mode, deep, given):
    design = _design(_op("n1", "TOP", "noise", **given), deep=deep)
    said = ("'n1': parameter 't' is a list, [1, 2, 3], with one expression for all of it, "
            "\"absTime.seconds\", and no build writes both. Put the expression in the list "
            "in the place of the field it is for, as in [{\"expr\": \"absTime.seconds\"}, 2, "
            "3], or leave out one of the two.")
    with pytest.raises(DesignError) as refused:
        _converted(design)
    assert said in refused.value.problems
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    assert said in str(stopped.value)


# A list of expressions beside the list, one for each field: (parameters, expressions, said)
# A list of expressions beside a list is an expression that is no text: refused in ticket 253's
# sentence (param_values), before any rule of lists. (parameters, expressions, the sentence)
_NO_TEXT = ("An expression is one line of Python, {\"expr\": \"absTime.seconds\"}; for a list, give "
            "each component its own: [{\"expr\": \"me.digits\"}, 0, 0].")
EXPRESSIONS_BESIDE = [
    ({"t": [1, 2, 3]}, {"t": ["absTime.seconds", "0", "0"]},
     "'n1': parameter 't' has an expression that is no text: "),
    ({"t": [1, 2, 3]}, {"t": ["absTime.seconds", None, ""]},
     "'n1': parameter 't' has an expression that is no text: "),
    ({"period": [1, 2]}, {"period": ["absTime.seconds", "0"]},
     "'n1': parameter 'period' has an expression that is no text: "),
]


@both
@pytest.mark.parametrize("params, exprs, said", EXPRESSIONS_BESIDE,
                         ids=["three", "one and two empty", "one field"])
def test_a_list_of_expressions_beside_a_list_is_refused(tmp_path, fake_kb, mode, params, exprs,
                                                        said):
    """It was built with the constants and no expression, silently. Both tools refuse it, in
    the one sentence of ticket 253, whose advice builds (the test below)."""
    design = _design(_op("n1", "TOP", "noise", parameters=params, expressions=exprs))
    with pytest.raises(DesignError) as refused:
        _converted(design)
    found = [s for s in refused.value.problems if s.startswith(said)]
    assert len(found) == 1 and found[0].endswith(_NO_TEXT), refused.value.problems
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    assert found[0] in str(stopped.value)


@both
def test_the_advice_for_a_list_of_expressions_builds(tmp_path, fake_kb, mode):
    root, _b = _build(tmp_path, _design(_op("n1", "TOP", "noise", parameters={
        "t": [{"expr": "absTime.seconds"}, {"expr": "0"}, {"expr": "0"}]})), mode)
    assert _parm(root, "n1")[:3] == ["tx 49 0 absTime.seconds", "ty 49 0 0", "tz 49 0 0"]


@both
def test_one_expression_beside_a_list_for_one_field_is_that_field_s(tmp_path, fake_kb, mode):
    """``period`` has one field: the expression is written on it, as before, with the first
    value beside it; the rest is named."""
    design = _design(_op("n1", "TOP", "noise", parameters={"period": [1, 2]},
                         expressions={"period": "absTime.seconds"}))
    network = _converted(design)
    said = ["'n1': parameter 'period' has 1 field, period, and the list gives 2 values. Left "
            "over: 2. Give it one value: {\"period\": 1}."]
    assert network.left_over_findings == said
    root, b = _build(tmp_path, design, mode)
    assert _parm(root, "n1") == ["period 49 1 absTime.seconds"]
    assert [w for w in b.build_warnings if "period" in w] == said


@pytest.mark.parametrize("given, advice", [
    ([[1, 2], 3], 'Give it one value: {"period": 1}.'),
    ([[[0.5]], 3], 'Give it one value: {"period": 0.5}.'),
    ([[], 3], "Give it one value in place of the list."),
], ids=["a list first", "a list in a list first", "an empty list first"])
def test_the_advice_for_one_field_is_never_a_list(fake_kb, given, advice):
    """Followed, the advice must not give a list again."""
    said = _converted(_design(_op("n1", "TOP", "noise", parameters={"period": given})))
    assert [s.rsplit(". ", 1)[-1] if s.endswith("list.") else s[s.index("Give"):]
            for s in said.left_over_findings] == [advice]


@pytest.mark.parametrize("kind, family, given, advice", [
    ("noise", "TOP", {"period": [None, 1]}, "Give it one value in place of the list."),
    ("noise", "TOP", {"period": [{"x": 1}, 1]}, "Give it one value in place of the list."),
    ("noise", "TOP", {"period": [{}, 1]}, "Give it one value in place of the list."),
    ("lag", "CHOP", {"lag": [None, 0.2, 7]},
     "Give one value for each field, lag1 and lag2, in one list."),
], ids=["null first", "an object first", "an empty object first", "null in a group"])
def test_the_advice_never_gives_a_value_that_is_refused(fake_kb, kind, family, given, advice):
    """A first value the build refuses stays refused, in its own sentence; the warning about
    the list beside it does not give that value back as the one to write."""
    parts = design_parts.settle(_design(_op("n1", family, kind, parameters=given)))
    assert len(parts.problems) == 1 and " is " in parts.problems[0], parts.problems
    said, = parts.left_over
    assert said.endswith(f"Left over: {said.split('Left over: ', 1)[1].split('. ', 1)[0]}. "
                         f"{advice}"), said


def test_an_expression_inside_the_list_is_written(tmp_path, fake_kb):
    root, _b = _build(tmp_path, _design(_op("n1", "TOP", "noise", parameters={
        "t": [{"expr": "absTime.seconds"}, 2, 3]})), "toe")
    assert _parm(root, "n1")[:3] == ["tx 49 0 absTime.seconds", "ty 0 2", "tz 0 3"]


# ---------------------------------------------------------------------------------------
# The real knowledge base, and the tools
# ---------------------------------------------------------------------------------------

def _ask(server, tool, **arguments):
    return json.loads(asyncio.run(server.call_tool(tool, copy.deepcopy(arguments)))[0].text)


@pytest.fixture
def packed(monkeypatch):
    """A build's packed file, without the packing program (as in ticket 242's tests)."""
    def stand_in(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write
    monkeypatch.setattr(tb.ToeBuilderBridge, "_collapse", stand_in("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", stand_in("tox"))


# The rows of ticket 254, by the real KB: (type, family, parameters, lines written).
REAL = [
    ("lag", "CHOP", {"lag": [0.05, 0.6]}, ["lag1 0 0.05", "lag2 0 0.6"]),
    ("text", "COMP", {"fontcolor": [1, 0, 0]},
     ["fontcolorr 0 1", "fontcolorg 0 0", "fontcolorb 0 0"]),
    ("sphere", "SOP", {"rad": [1, 2, 3]}, ["radx 0 1", "rady 0 2", "radz 0 3"]),
    ("sphere", "SOP", {"center": [0, 1, 0]}, ["tx 0 0", "ty 0 1", "tz 0 0"]),
    ("circle", "TOP", {"radius": [0.3, 0.2]}, ["radiusx 0 0.3", "radiusy 0 0.2"]),
    ("phong", "MAT", {"diff": [1, 0.5, 0.2], "spec": [0.1, 0.2, 0.3]},
     ["diffr 0 1", "diffg 0 0.5", "diffb 0 0.2", "specr 0 0.1", "specg 0 0.2", "specb 0 0.3"]),
    ("geo", "COMP", {"pivot": [0, 1, 0]}, ["px 0 0", "py 0 1", "pz 0 0"]),
    ("constant", "TOP", {"color": [1, 0, 0, 0.5]},
     ["colorr 0 1", "colorg 0 0", "colorb 0 0", "alpha 0 0.5"]),
    ("text", "TOP", {"bgcolor": [0, 0, 0, 1]},
     ["bgcolorr 0 0", "bgcolorg 0 0", "bgcolorb 0 0", "bgalpha 0 1"]),
    ("container", "COMP", {"bgcolor": [0, 0, 0, 1]},
     ["bgcolorr 0 0", "bgcolorg 0 0", "bgcolorb 0 0", "bgalpha 0 1"]),
    ("edge", "TOP", {"offset": [1, 2, 3]}, ["offset1 0 1", "offset2 0 2", "offset3 0 3"]),
    ("emboss", "TOP", {"offset": [1, 2]}, ["offset1 0 1", "offset2 0 2"]),
    ("texture", "SOP", {"offset": [1, 2, 3]}, ["offsetu 0 1", "offsetv 0 2", "offsetw 0 3"]),
    ("constant", "CHOP", {"const": [{"name": "speed", "value": 0.5},
                                    {"name": "size", "value": 2}]},
     ["const0name 0 speed", "const0value 0 0.5", "const1name 0 size", "const1value 0 2"]),
    ("table", "DAT", {"fills": [{"names": "a"}]}, ["fills0names 0 a"]),
]


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
@pytest.mark.parametrize("kind, family, given, lines", REAL,
                         ids=[f"{c[0]} {list(c[2])}" for c in REAL])
def test_the_rows_of_the_ticket_through_both_tools(server, packed, tmp_path, mode, kind, family,
                                                   given, lines):
    design = _design(_op("n1", family, kind, parameters=given))
    verdict = _ask(server, "td_validate", network=design)
    assert verdict["valid"] is True, verdict
    assert _about_lists(w["message"] for w in verdict["warnings"]) == []
    answer = _ask(server, "td_build_project", design=design, project_name="p",
                  output_dir=str(tmp_path / "out"), mode=mode)
    assert answer["status"] == "SUCCESS", answer
    assert _about_lists(answer.get("warnings") or []) == []
    folder = tmp_path / "out" / ("p.toe.dir/project1" if mode == "toe" else "p.tox.dir/p")
    written = _parm(folder, "n1")
    for line in lines:
        assert line in written, (line, written)


# The same by the real KB: (type, family, parameters, the warning, lines written)
REAL_WARNED = [
    ("noise", "TOP", {"period": [1, 2]}, "'n1': parameter 'period' has 1 field, period, and the "
     "list gives 2 values. Left over: 2. Give it one value: {\"period\": 1}.", ["period 0 1"]),
    ("lag", "CHOP", {"lag": [0.1, 0.2, 7]}, "'n1': parameter 'lag' has 2 fields, lag1, lag2, and "
     "the list gives 3 values. Left over: 7. Give one value for each field: {\"lag\": [0.1, "
     "0.2]}.", ["lag1 0 0.1", "lag2 0 0.2"]),
    # A parameter that takes one operator keeps ticket 253's rule, as on main: the list is
    # written as text, and both tools say so (a list for one that takes several is one text,
    # ticket 251: FOLLOWED)
    ("select", "TOP", {"top": ["a", "b"]}, "'n1': parameter 'top' is ['a', 'b']. It is written "
     "as the text \"['a', 'b']\", which names no operator. 'top' takes one operator: give it one "
     "name. Write {\"top\": \"a\"}.", ['top 0 "[\'a\', \'b\']"']),
    ("select", "CHOP", {"channames": ["chan1", "chan2"]}, "'n1': parameter 'channames' has 1 "
     "field, channames, and the list gives 2 values. Left over: \"chan2\". Give one name, "
     "{\"channames\": \"chan1\"}; where the parameter takes several, give them in one text with "
     "a space between: {\"channames\": \"chan1 chan2\"}.", ["channames 0 chan1"]),
    ("constant", "CHOP", {"const": [1, 2]}, "'n1': \"const\" is the number of blocks of a "
     "sequence (Constant), and [1, 2] is no whole number, so it was left out. Give a list of "
     "blocks, one object for each, as in [{\"name\": ..., \"value\": ...}], or give the field "
     "meant its own value: block 0 has const0name and const0value; block 1 is const1name and "
     "so on.", []),
]
# The advice of each warning above, followed: (type, family, parameters, lines written)
FOLLOWED = [
    ("noise", "TOP", {"period": 1}, ["period 0 1"]),
    ("lag", "CHOP", {"lag": [0.1, 0.2]}, ["lag1 0 0.1", "lag2 0 0.2"]),
    ("select", "TOP", {"top": "a"}, ["top 0 a"]),
    ("render", "TOP", {"geometry": "geo1 geo2"}, ['geometry 0 "geo1 geo2"']),
    # A list of operators for a parameter that takes several is that text (op_paths.names_as_
    # text, ticket 251), before the rule of one field: no name of it is lost
    ("render", "TOP", {"geometry": ["geo1", "geo2"]}, ['geometry 0 "geo1 geo2"']),
    ("select", "CHOP", {"channames": "chan1 chan2"}, ['channames 0 "chan1 chan2"']),
    ("constant", "CHOP", {"const": [{"name": "chan1", "value": 1}, {"name": "chan2", "value": 2}]},
     ["const0name 0 chan1", "const0value 0 1", "const1name 0 chan2", "const1value 0 2"]),
]


def _lines_of(folder, given):
    return [ln for ln in _parm(folder, "n1") if ln.split(" ", 1)[0].startswith(tuple(given))]


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
@pytest.mark.parametrize("kind, family, given, said, lines", REAL_WARNED,
                         ids=[f"{c[0]} {list(c[2])}" for c in REAL_WARNED])
def test_what_does_not_fit_is_named_by_both_tools(server, packed, tmp_path, mode, kind, family,
                                                  given, said, lines):
    design = _design(_op("n1", family, kind, parameters=given))
    verdict = _ask(server, "td_validate", network=design)
    assert verdict["valid"] is True, verdict
    assert said in [w["message"] for w in verdict["warnings"]], verdict["warnings"]
    answer = _ask(server, "td_build_project", design=design, project_name="p",
                  output_dir=str(tmp_path / "out"), mode=mode)
    assert answer["status"] == "SUCCESS", answer
    assert said in answer["warnings"]
    folder = tmp_path / "out" / ("p.toe.dir/project1" if mode == "toe" else "p.tox.dir/p")
    assert _lines_of(folder, given) == lines


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
@pytest.mark.parametrize("kind, family, given, lines", FOLLOWED,
                         ids=[f"{c[0]} {c[2]}"[:50] for c in FOLLOWED])
def test_the_advice_builds_as_it_reads(server, packed, tmp_path, mode, kind, family, given, lines):
    """What each warning above says to write instead is valid, builds without a word about
    a list, and is written so: several names as one text with a space between."""
    design = _design(_op("n1", family, kind, parameters=given))
    verdict = _ask(server, "td_validate", network=design)
    assert verdict["valid"] is True, verdict
    quiet = lambda said: [s for s in said if "list" in s or "blocks" in s]  # noqa: E731
    assert quiet(w["message"] for w in verdict["warnings"]) == []
    answer = _ask(server, "td_build_project", design=design, project_name="p",
                  output_dir=str(tmp_path / "out"), mode=mode)
    assert answer["status"] == "SUCCESS", answer
    assert quiet(answer.get("warnings") or []) == []
    folder = tmp_path / "out" / ("p.toe.dir/project1" if mode == "toe" else "p.tox.dir/p")
    assert _lines_of(folder, given) == lines


@pytest.mark.requires_kb
@pytest.mark.parametrize("given", BESIDE, ids=["in expressions", "in one object"])
def test_a_list_beside_one_expression_is_refused_by_both_tools(server, packed, tmp_path, given):
    design = _design(_op("n1", "TOP", "noise", **given))
    verdict = _ask(server, "td_validate", network=design)
    assert verdict["valid"] is False
    found, = [e["message"] for e in verdict["errors"] if "one expression for all" in e["message"]]
    answer = _ask(server, "td_build_project", design=design, project_name="p",
                  output_dir=str(tmp_path / "out"), mode="tox")
    assert answer["status"] != "SUCCESS" and found in json.dumps(answer, ensure_ascii=False) \
        .replace("\\\"", "\""), answer
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").rglob("*.parm"))


@pytest.mark.requires_kb
def test_every_group_splits_into_parameters_of_its_operator():
    """For each group of every operator, under its code: the names a list goes to are
    parameters that operator has (its parts, and an alpha of its own). The items of a list
    operator (``pt0pos`` of a Line POP) are ``core/item_lists.py``'s."""
    from core import item_lists
    seen = 0
    for op in param_names.load_kb()["operators"]:
        token = op.get("build_token")
        if not token:
            continue
        codes = param_names.codes_of(token)
        for code, record in param_names.records_of(token):
            parts = record.get("tuple_components") or ()
            if not (record.get("tuple_group") and len(parts) > 1) \
                    or item_lists.is_item(token, code):
                continue
            split = menu_values.split_list(code, [0] * (len(parts) + 1), token)
            names = split[1] if split else ()
            assert set(names) <= {c for found in codes.values() for c in found}, (token, code)
            assert tuple(names[:len(parts)]) == tuple(parts), (token, code, names)
            seen += 1
    assert seen > 1000


# ---------------------------------------------------------------------------------------
# The read of a3f5f690: a list of blocks says what its fields say by themselves
# ---------------------------------------------------------------------------------------

_SECONDS = "absTime.seconds"
# (type, family, a list of blocks, the same fields given by themselves)
IN_A_BLOCK = [
    ("glsl", "TOP", {"vec": [{"name": "a", "value": [1, None]}]},
     {"vec0name": "a", "vec0value": [1, None]}),
    ("glsl", "TOP", {"vec": [{"name": "a", "value": [1, {"x": 1}, 3]}]},
     {"vec0name": "a", "vec0value": [1, {"x": 1}, 3]}),
    ("glsl", "TOP", {"vec": [{"name": "a", "value": [1, 2, 3, 4, 5]}]},
     {"vec0name": "a", "vec0value": [1, 2, 3, 4, 5]}),
    ("constant", "CHOP", {"const": [{"value": [1, 2]}]}, {"const0value": [1, 2]}),
    ("glsl", "TOP", {"vec": [{"name": "a", "value": {"expr": _SECONDS, "value": [1, 2]}}]},
     {"vec0name": "a", "vec0value": {"expr": _SECONDS, "value": [1, 2]}}),
    ("glsl", "TOP", {"vec": [{"name": "a", "valuex": {"expr": _SECONDS, "foo": 2}}]},
     {"vec0name": "a", "vec0valuex": {"expr": _SECONDS, "foo": 2}}),
    ("constant", "CHOP", {"const": [{"value": {"expr": _SECONDS, "foo": 2}}]},
     {"const0value": {"expr": _SECONDS, "foo": 2}}),
    ("constant", "CHOP", {"const": [{"value": None}]}, {"const0value": None}),
]


def _heard(folder, design, mode, name="n1"):
    """What both tools say of a design, and what the build writes of it."""
    parts = design_parts.settle(copy.deepcopy(design))
    try:
        root, b = _build(folder, design, mode)
    except ValueError as e:
        built = ("refused", str(e))
    else:
        built = ("built", sorted(w for w in b.build_warnings if f"{name}'" in w),
                 [ln for ln in _parm(root, name) if ln.startswith(("vec0", "const0"))])
    return sorted(parts.problems), sorted(parts.left_over), built


@both
@deep
@pytest.mark.parametrize("kind, family, block, by_itself", IN_A_BLOCK,
                         ids=[json.dumps(c[2])[:50] for c in IN_A_BLOCK])
def test_a_field_in_a_block_is_said_of_as_given_by_itself(tmp_path, fake_kb, mode, deep, kind,
                                                          family, block, by_itself):
    """A list of blocks walks its fields as if each were given by itself (``_walk``): both
    tools judge each the same way, so the two forms say the same, and none is silent."""
    heard = [_heard(tmp_path / str(i), _design(_op("n1", family, kind, parameters=given),
                                               deep=deep), mode, "c/n1" if deep else "n1")
             for i, given in enumerate((block, by_itself))]
    assert heard[0] == heard[1]
    assert heard[0][0] or heard[0][1], heard[0]


# Correct blocks, under "parameters" and under "params": (type, family, given, lines)
BLOCKS_RIGHT = [
    ("glsl", "TOP", {"vec": [{"name": "a", "valuex": 1}]}, ["vec0name 0 a", "vec0valuex 0 1"]),
    ("table", "DAT", {"fills": [{"names": "a"}]}, ["fills0names 0 a"]),
    ("constant", "CHOP", {"const": [{"name": "c", "value": {"expr": _SECONDS}}]},
     ["const0name 0 c", f"const0value 49 0 {_SECONDS}"]),
]


@pytest.mark.requires_kb
@pytest.mark.parametrize("key", ["parameters", "params"])
@pytest.mark.parametrize("kind, family, given, lines", BLOCKS_RIGHT,
                         ids=[c[0] for c in BLOCKS_RIGHT])
def test_blocks_are_valid_under_either_key(server, packed, tmp_path, key, kind, family, given,
                                          lines):
    """td_validate called them "not valid under any of the given schemas" under "params",
    and the build wrote them."""
    design = _design(_op("n1", family, kind, **{key: given}))
    verdict = _ask(server, "td_validate", network=design)
    assert verdict["valid"] is True, verdict
    answer = _ask(server, "td_build_project", design=design, project_name="p",
                  output_dir=str(tmp_path / "out"), mode="tox")
    assert answer["status"] == "SUCCESS", answer
    written = _parm(tmp_path / "out" / "p.tox.dir" / "p", "n1")
    assert [ln for ln in written if ln.startswith(("vec0", "fills0", "const0"))] == lines


# A list beside one expression for all of it, and the list its advice gives, followed word
# by word: also longer than the sentence shows a list (type, family, parameters, lines written)
BESIDE_FOLLOWED = [
    ("noise", "TOP", {"t": [1, 2, 3]}, [f"tx 49 0 {_SECONDS}", "ty 0 2", "tz 0 3"]),
    ("constant", "TOP", {"color": [1, 0, 0, 1]},
     [f"colorr 49 0 {_SECONDS}", "colorg 0 0", "colorb 0 0", "alpha 0 1"]),
    ("glsl", "TOP", {"vec0value": [1, 2, 3, 4]},
     [f"vec0valuex 49 0 {_SECONDS}", "vec0valuey 0 2", "vec0valuez 0 3", "vec0valuew 0 4"]),
    ("constant", "CHOP", {"const": [{"value": 2}]}, [f"const0value 49 2 {_SECONDS}"]),
    ("constant", "CHOP", {"const": [{"name": "a", "value": 1}, {"name": "b", "value": 2},
                                    {"name": "c", "value": 3}]},
     ["const0name 0 a", f"const0value 49 1 {_SECONDS}", "const1name 0 b", "const1value 0 2",
      "const2name 0 c", "const2value 0 3"]),
    ("glsl", "TOP", {"vec": [{"name": "a", "valuex": 1}]},
     ["vec0name 0 a", f"vec0valuex 49 1 {_SECONDS}"]),
]


@both
@pytest.mark.parametrize("kind, family, given, lines", BESIDE_FOLLOWED,
                         ids=[json.dumps(c[2])[:40] for c in BESIDE_FOLLOWED])
def test_the_advice_for_a_list_beside_one_expression_builds(tmp_path, fake_kb, mode, kind,
                                                            family, given, lines):
    """Followed word by word, the list the refusal gives is valid, builds with no word about
    the list, and writes the expression and every value: the advice is never shortened."""
    name = next(iter(given))
    design = _design(_op("n1", family, kind, parameters=given, expressions={name: _SECONDS}))
    with pytest.raises(DesignError) as refused:
        _converted(design)
    said, = [s for s in refused.value.problems if "one expression for all of it" in s]
    advice = json.loads(said.split(", as in ", 1)[1].rsplit(", or leave out", 1)[0])
    assert "..." not in advice
    followed = _design(_op("n1", family, kind, parameters={name: advice}))
    parts = design_parts.settle(copy.deepcopy(followed))
    assert parts.problems == [] and _about_lists(parts.left_over) == [] \
        and not [s for s in parts.left_over if "blocks" in s], parts.left_over
    root, b = _build(tmp_path, followed, mode)
    prefix = tuple({ln.split(" ", 1)[0][:4] for ln in lines})
    assert [ln for ln in _parm(root, "n1") if ln.startswith(prefix)] == lines
    assert not [w for w in _about_lists(b.build_warnings) + [w for w in b.build_warnings
                                                            if "blocks" in w] if "n1'" in w]


# An empty list for a group the KB lists, outside the old table: one warning, and nothing is
# written (the ruling: what only the KB says does not fit warns). A shorter list says nothing,
# as on main: which groups may not be shorter is ticket 334's.
@both
@deep
def test_an_empty_list_is_named(tmp_path, fake_kb, mode, deep):
    design = _design(_op("n1", "CHOP", "lag", parameters={"lag": []}), deep=deep)
    place = "c/n1" if deep else "n1"
    said = f"'{place}': parameter 'lag' is an empty list: nothing is written for it."
    parts = design_parts.settle(copy.deepcopy(design))
    assert parts.problems == []
    assert [s for s in parts.left_over if f"'{place}'" in s] == [said]
    root, b = _build(tmp_path, design, mode)
    assert said in b.build_warnings
    assert [ln for ln in _parm(root, place) if ln.startswith("lag")] == []


# (type, family, parameters, the lines written)
SHORTER = [
    ("text", "COMP", {"fontcolor": [1]}, ["fontcolorr 0 1"]),
    ("sphere", "SOP", {"rad": [1, 2]}, ["radx 0 1", "rady 0 2"]),
    ("glsl", "TOP", {"vec0value": [1, 2, 3]}, ["vec0valuex 0 1", "vec0valuey 0 2",
                                               "vec0valuez 0 3"]),
    ("glsl", "TOP", {"vec": [{"name": "a", "value": [1, 2, 3]}]},
     ["vec0name 0 a", "vec0valuex 0 1", "vec0valuey 0 2", "vec0valuez 0 3"]),
    ("text", "COMP", {"fontcolor": [1, 0, 0]}, ["fontcolorr 0 1", "fontcolorg 0 0",
                                                "fontcolorb 0 0"]),
    ("constant", "TOP", {"color": [1, 0, 0]}, ["colorr 0 1", "colorg 0 0", "colorb 0 0"]),
    ("geo", "COMP", {"t": [1, 2]}, ["tx 0 1", "ty 0 2"]),
]


@both
@pytest.mark.parametrize("kind, family, given, lines", SHORTER,
                         ids=[json.dumps(c[2])[:40] for c in SHORTER])
def test_a_shorter_list_writes_its_values_and_says_nothing(tmp_path, fake_kb, mode, kind,
                                                           family, given, lines):
    """As on main: the values given are written, the other fields keep theirs, and neither
    tool says a word of the list (a vec3 in a group of four fields is the normal form)."""
    design = _design(_op("n1", family, kind, parameters=given))
    parts = design_parts.settle(copy.deepcopy(design))
    assert parts.problems == [] and _about_lists(parts.left_over) == [], parts.left_over
    root, b = _build(tmp_path, design, mode)
    assert not [w for w in _about_lists(b.build_warnings) if "n1'" in w]
    prefix = tuple({ln.split(" ", 1)[0][:4] for ln in lines})
    assert [ln for ln in _parm(root, "n1") if ln.startswith(prefix)] == lines
