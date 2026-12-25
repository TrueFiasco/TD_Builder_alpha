"""Ticket 251: refusals whose advice does not work.

A model follows a sentence of td_validate or td_build_project word by word. Ticket 175
followed each one once; these ended in a loss nobody mentioned, or in the next refusal:

  a wire into a Select TOP or SOP, or an Object Merge SOP   "Remove the wire, or wire it
      into an operator that takes more inputs": no source at all. The sentence names the
      parameter that takes it (``core/wires.py``, beside the conversion operators of 305).
  a list of operators for one parameter   "Set each component by its own name": chops1 and
      chops2 do not exist. The names are written with a space between, as TouchDesigner
      writes several (``core/op_paths.py``); a list for a parameter of one value is told so.
  ``geo1/sphere1`` beside a component ``geo1``   "Name it 'geo1_sphere1'": both operators
      beside an empty geo1. It goes into the list of geo1 (``core/op_names.py``).
  ``"from_output": "out2"``   "leave it out to take the next free input": the first output.
  a wire with ``"type": "TOP"``   "remove this entry": the wire is gone.
  ``"position": "100, 200"``   "Write "position": [0, 0]": the node at 0, 0.
  two wires into a component with one In op   three sentences that lead to each other.
  ``Speed`` under ``params`` of a component that loads a .tox   refused by td_validate only.
  a list-form uniform whose value is an expression object   refused; the dict form took it.
  a type that does not exist   the near names were worked out and left out of the sentence;
      a palette name was sent to ``TOP:bloom``.
  a Feedback TOP with ``top`` set and no wire   "Fine while the network is being built".
  a second point attribute on a Line POP   only ``attr0name`` was ever named.

The first reading of the repair (pull request 337) followed each new sentence once more, and
these went wrong: ``"Noise"`` as a type was sent to the palette's noise component; a list of
names went unjudged, and two names for a Select TOP's one were joined; the advice for
``"from_output"`` named a path below an Out op, or below a Noise TOP; two missing Line POP
attributes were both given attr0name; ``geo1/sphere1`` beside children of the ``"parent"``
form was told to use the other form; ``a/b/n`` kept the underscore; the other select
operators kept "Remove the wire"; a palette component was told to get more In ops;
the near names of a type offered types TouchDesigner retired (``forcee``: ``force``).

Each row holds the design, words of the sentence, and the design made by following that
sentence word by word: it is valid, and built with the thing it was for in the file.
Both tools read the operator registry from the KB; no model run, no TouchDesigner.
"""
import asyncio
import contextlib
import copy
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

pytestmark = pytest.mark.requires_kb


def _op(name, kind, family, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, ops, wires=(), kind="base", **kw):
    return _op(name, kind, "COMP", operators=list(ops), connections=list(wires), **kw)


def _wire(src, dst, **kw):
    return {"from": src, "to": dst, **kw}


def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


@contextlib.contextmanager
def _no_collapse():
    """TouchDesigner's file tool is not called: the folder of files stays, beside a
    placeholder for the packed file."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge

    def collapse(self, name):
        path = Path(self.output_dir) / f"{name}.toe"
        path.write_bytes(b"placeholder for a collapsed file " * 4)
        return path

    keep = ToeBuilderBridge._collapse
    ToeBuilderBridge._collapse = collapse
    try:
        yield
    finally:
        ToeBuilderBridge._collapse = keep


def _build(server, folder, design):
    """td_build_project's answer, and the folder of the files it wrote (``project1``)."""
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(folder), "mode": "toe"}))[0].text)
    return answer, folder / "p.toe.dir" / "project1"


def _said(verdict):
    return [e["message"] for e in verdict.get("errors", []) + verdict.get("warnings", [])]


def _build_said(answer):
    return [answer.get("message") or ""] + [w if isinstance(w, str) else json.dumps(w)
                                            for w in answer.get("warnings") or []]


def _text(root, rel):
    return (root / rel).read_text(encoding="utf-8")


def _inputs(root, op):
    block = re.search(r"\ninputs\n\{\n(.*?)\n\}", _text(root, f"{op}.n"), re.S)
    return block[1].splitlines() if block else []


# ---------------------------------------------------------------------------
# The rows: (design, words of the sentence, who says it, the design followed, its check)
# ---------------------------------------------------------------------------

def _select(family, source, kind="select"):
    return lambda **kw: {"operators": [_op("a", source, family), _op("sel1", kind, family, **kw)]}


def _named_its_source(design_of, parameter):
    return (dict(design_of(), connections=[_wire("a", "sel1")]),
            f"Remove the wire, and name its source in the \"{parameter}\" parameter.", "both",
            design_of(parameters={parameter: "a"}),
            lambda root: f"{parameter} 0 a" in _text(root, "sel1.parm"))


def _stoner(*wires):
    return {"operators": [{"name": "st", "palette": "stoner"}, _op("noise1", "noise", "TOP"),
                          _op("null1", "null", "TOP")],
            "connections": [_wire("noise1", "st"), *wires]}


def _sphere_and_null():
    return [_op("sphere1", "sphere", "SOP"), _op("null1", "null", "SOP")]


def _one_in(*more):
    return _comp("c", [_op("in1", "in", "TOP"), *more, _op("out1", "out", "TOP")],
                 [_wire("in1", "out1")])


def _two_into_one_in(*wires):
    return {"operators": [_op("a", "noise", "TOP"), _op("b", "ramp", "TOP"), _one_in()],
            "connections": list(wires)}


# Followed: "combine the wires into one before it (a Composite TOP, ...)", wired to c/in1
COMBINED = {"operators": [_op("a", "noise", "TOP"), _op("b", "ramp", "TOP"),
                          _op("k", "composite", "TOP"), _one_in()],
            "connections": [_wire("a", "k"), _wire("b", "k"), _wire("k", "c/in1")]}
# Followed: "or give each wire an In op of its own"
OWN_IN_OPS = {"operators": [_op("a", "noise", "TOP"), _op("b", "ramp", "TOP"),
                            _one_in(_op("in2", "in", "TOP"))],
              "connections": [_wire("a", "c/in1"), _wire("b", "c/in2")]}
COMBINE = "combine the wires into one before it (a Composite TOP, or a Merge CHOP, SOP or POP)"

_FEEDBACK = [_op("noise1", "noise", "TOP"),
             _op("feedback1", "feedback", "TOP", parameters={"top": "level1"}),
             _op("comp1", "composite", "TOP", parameters={"operand": "over"}),
             _op("level1", "level", "TOP", parameters={"opacity": 0.9})]
_LOOP = [_wire("noise1", "comp1", to_input=0), _wire("feedback1", "comp1", to_input=1),
         _wire("comp1", "level1")]
_SHADER = ("uniform float uSpeed; out vec4 fragColor; "
           "void main(){ fragColor = vec4(uSpeed); }")

ROWS = {
    "a wire into a Select TOP": _named_its_source(_select("TOP", "noise"), "top"),
    "a wire into a Select SOP": _named_its_source(_select("SOP", "sphere"), "sops"),
    "a wire into an Object Merge SOP": _named_its_source(
        _select("SOP", "sphere", "objectmerge"), "merge0sop"),
    "a name with a slash beside its component": (
        {"operators": [_op("geo1", "geometry", "COMP"), _op("geo1/sphere1", "sphere", "SOP"),
                       _op("geo1/null1", "null", "SOP")],
         "connections": [_wire("geo1/sphere1", "geo1/null1")]},
        "List it as 'sphere1' under \"operators\" of 'geo1'; a wire may still name it "
        "'geo1/sphere1'.", "both",
        {"operators": [_comp("geo1", _sphere_and_null(), kind="geometry")],
         "connections": [_wire("geo1/sphere1", "geo1/null1")]},
        lambda root: (_inputs(root, "geo1/null1") == ["0\tsphere1"]
                      and not (root / "geo1_sphere1.n").exists())),
    "a name with a slash beside a containers entry": (
        {"operators": [_op("geo1/sphere1", "sphere", "SOP"), _op("geo1/null1", "null", "SOP")],
         "containers": [{"name": "geo1", "type": "geometry", "family": "COMP"}],
         "connections": [_wire("geo1/sphere1", "geo1/null1")]},
        "List it as 'null1' under \"operators\" of 'geo1'", "both",
        {"containers": [{"name": "geo1", "type": "geometry", "family": "COMP",
                         "operators": _sphere_and_null()}],
         "connections": [_wire("geo1/sphere1", "geo1/null1")]},
        lambda root: _inputs(root, "geo1/null1") == ["0\tsphere1"]),
    "a name with a slash two components down": (
        {"operators": [_comp("a", [_op("b", "base", "COMP")]), _op("a/b/n", "noise", "TOP")]},
        "List it as 'n' under \"operators\" of 'b' inside 'a'; a wire may still name it "
        "'a/b/n'.", "both",
        {"operators": [_comp("a", [_comp("b", [_op("n", "noise", "TOP")])])]},
        lambda root: _text(root, "a/b/n.n").startswith("TOP:noise")),
    "a wire into a Render Select TOP": _named_its_source(
        _select("TOP", "noise", "renderselect"), "top"),
    "a wire into a Substance Select TOP": _named_its_source(
        _select("TOP", "noise", "substanceselect"), "substance"),
    "two names for the one operator of a Select TOP": (
        {"operators": [_op("a", "noise", "TOP"), _op("n2", "noise", "TOP"),
                       _op("sel1", "select", "TOP", parameters={"top": ["a", "n2"]})]},
        # the first name is written, and both tools say what is left over (tickets 254, 245)
        "'sel1': parameter 'top' has 1 field, top, and the list gives 2 values. Left over: "
        "\"n2\". Give it one name: {\"top\": \"a\"}.", "both",
        {"operators": [_op("a", "noise", "TOP"), _op("n2", "noise", "TOP"),
                       _op("sel1", "select", "TOP", parameters={"top": "a"})]},
        lambda root: "top 0 a" in _text(root, "sel1.parm").splitlines()),
    "a type in another letter case": (
        {"operators": [_op("x", "Noise", "TOP")]},
        "Operator type 'TOP:Noise' does not exist. Did you mean one of: noise,", "both",
        {"operators": [_op("x", "noise", "TOP")]},
        lambda root: _text(root, "x.n").startswith("TOP:noise")),
    "two wires into a palette component with one In op": (
        {"operators": [{"name": "cc", "palette": "changeColor"}, _op("a", "noise", "TOP"),
                       _op("b", "ramp", "TOP")],
         "connections": [_wire("a", "cc"), _wire("b", "cc")]},
        f"one wire each. Name the In op of each wire explicitly, e.g. \"to\": \"cc/in1\"; "
        f"when wires outnumber its In ops, {COMBINE}", "both",
        {"operators": [{"name": "cc", "palette": "changeColor"}, _op("a", "noise", "TOP"),
                       _op("b", "ramp", "TOP"), _op("k", "composite", "TOP")],
         "connections": [_wire("a", "k"), _wire("b", "k"), _wire("k", "cc/in1")]},
        lambda root: "\tk\n\tin1\n" in _text(root, "cc.network")),
    "an output given as a word": (
        _stoner(_wire("st", "null1", from_output="out2")),
        "(0 = the first output), got 'out2', and only 0 can be built: leave \"from_output\" "
        "out. If 'st' is a component, its other outputs are its Out ops: name one in "
        "\"from\", e.g. \"from\": \"st/out2\".", "both",
        _stoner(_wire("st/out2", "null1")),
        lambda root: _inputs(root, "null1") == ["0\tst/out2"]),
    "an output given as a word beside an Out op": (
        _stoner(_wire("st/out1", "null1", from_output="out2")),
        "If 'st/out1' is an Out op of component 'st', another output of 'st' is another of "
        "its Out ops, named in \"from\", e.g. \"from\": \"st/out2\".", "both",
        _stoner(_wire("st/out2", "null1")),
        lambda root: _inputs(root, "null1") == ["0\tst/out2"]),
    "an output of an operator given as a word": (
        {"operators": [_op("noise1", "noise", "TOP"), _op("null1", "null", "TOP")],
         "connections": [_wire("noise1", "null1", from_output="color")]},
        "got 'color', and only 0 can be built: leave \"from_output\" out. If 'noise1' is a "
        "component,", "both",
        {"operators": [_op("noise1", "noise", "TOP"), _op("null1", "null", "TOP")],
         "connections": [_wire("noise1", "null1")]},
        lambda root: _inputs(root, "null1") == ["0\tnoise1"]),
    "a wire with a family as its type": (
        {"operators": [_op("noise1", "noise", "TOP"), _op("null1", "null", "TOP")],
         "connections": [_wire("noise1", "null1", type="TOP")]},
        "To keep the wire, leave \"type\" out (or write \"wire\").", "both",
        {"operators": [_op("noise1", "noise", "TOP"), _op("null1", "null", "TOP")],
         "connections": [_wire("noise1", "null1")]},
        lambda root: _inputs(root, "null1") == ["0\tnoise1"]),
    "a position as a text": (
        {"operators": [_op("n1", "noise", "TOP", position="100, 200")]},
        'Write "position": [100, 200].', "both",
        {"operators": [_op("n1", "noise", "TOP", position=[100, 200])]},
        lambda root: "tile 100 200 " in _text(root, "n1.n")),
    "two wires into a component with one In op": (
        _two_into_one_in(_wire("a", "c"), _wire("b", "c")),
        f"'c' has one In op, 'in1', so it takes one wire, and 2 come. Wire one of them to "
        f"it, e.g. \"to\": \"c/in1\"; for the others, {COMBINE}", "both",
        COMBINED, lambda root: "\tk\n\tin1\n" in _text(root, "c.network")),
    "two wires on the one In op": (
        _two_into_one_in(_wire("a", "c/in1"), _wire("b", "c/in1")),
        f"an In op takes one wire: remove one, or {COMBINE}, or give each wire an In op of "
        f"its own.",
        "both", OWN_IN_OPS,
        lambda root: ("\ta\n\tin1\n" in _text(root, "c.network")
                      and "\tb\n\tin2\n" in _text(root, "c.network"))),
    "a second wire numbered past the one In op": (
        _two_into_one_in(_wire("a", "c", to_input=0), _wire("b", "c", to_input=1)),
        f"one wire each. Use a number below 1 or name the In op, e.g. \"to\": \"c/in1\"; when "
        f"wires outnumber its In ops, {COMBINE}", "both",
        COMBINED, lambda root: "\tk\n\tin1\n" in _text(root, "c.network")),
    "a type that does not exist": (
        {"operators": [_op("m1", "moviefile", "TOP")]},
        "Did you mean one of: moviefilein, moviefileout?", "both",
        {"operators": [_op("m1", "moviefilein", "TOP")]},
        lambda root: _text(root, "m1.n").startswith("TOP:moviefilein")),
    "a palette name as a type": (
        {"operators": [_op("glow", "bloom", "COMP")]},
        "'bloom' is a component of the palette: write \"palette\": \"bloom\" in place of "
        "\"type\" and \"family\"", "both",
        {"operators": [{"name": "glow", "palette": "bloom"}]},
        lambda root: "bloom.tox" in _text(root, "glow.parm")),
    "a Feedback TOP with its top set and no wire": (
        {"operators": copy.deepcopy(_FEEDBACK), "connections": copy.deepcopy(_LOOP)},
        "'feedback1' (feedbackTOP) has 0 of the 1 input wire(s) it needs; TouchDesigner shows "
        "it with an error until it is wired. Its \"top\" parameter names the end of the loop "
        "only: wire what the loop starts from into input 0 as well.", "validate",
        {"operators": copy.deepcopy(_FEEDBACK),
         "connections": copy.deepcopy(_LOOP) + [_wire("noise1", "feedback1", to_input=0)]},
        lambda root: (_inputs(root, "feedback1") == ["0\tnoise1"]
                      and "top 0 level1" in _text(root, "feedback1.parm"))),
    "a second point attribute on a Line POP": (
        {"operators": [_op("line1", "line", "POP", parameters={
            "pt0pos": [0, 0, 0], "pt1pos": [1, 1, 0], "attr0name": "tex", "pt0tex": [1, 0, 0],
            "pt0color": [1, 0, 0, 1]})]},
        "give it an attribute: attr1name \"color\".", "both",
        {"operators": [_op("line1", "line", "POP", parameters={
            "pt0pos": [0, 0, 0], "pt1pos": [1, 1, 0], "attr0name": "tex", "pt0tex": [1, 0, 0],
            "pt0color": [1, 0, 0, 1], "attr1name": "color"})]},
        lambda root: ("pt0colorr 67108928 1" in _text(root, "line1.parm")
                      and "pt0tex1 67108928 1" in _text(root, "line1.parm"))),
    "two missing point attributes on a Line POP": (
        {"operators": [_op("line1", "line", "POP", parameters={
            "pt0pos": [0, 0, 0], "pt1pos": [1, 1, 0], "pt0color": [1, 0, 0, 1],
            "pt0tex": [1, 0, 0]})]},
        "give it an attribute: attr1name \"tex\".", "both",
        {"operators": [_op("line1", "line", "POP", parameters={
            "pt0pos": [0, 0, 0], "pt1pos": [1, 1, 0], "pt0color": [1, 0, 0, 1],
            "pt0tex": [1, 0, 0], "attr0name": "color", "attr1name": "tex"})]},
        lambda root: ("pt0colorr 67108928 1" in _text(root, "line1.parm")
                      and "pt0tex1 67108928 1" in _text(root, "line1.parm"))),
}


@pytest.mark.parametrize("label", list(ROWS))
def test_the_sentence_says_what_to_do(server, tmp_path, label):
    design, words, who, _followed, _check = ROWS[label]
    if who in ("both", "validate"):
        said = _said(_validate(server, design))
        assert any(words in s for s in said), said
    if who in ("both", "build"):
        answer, _root = _build(server, tmp_path, design)
        assert any(words in s for s in _build_said(answer)), answer


@pytest.mark.parametrize("label", list(ROWS))
def test_the_design_made_by_following_it_is_valid_and_built(server, tmp_path, label):
    design, words, _who, followed, check = ROWS[label]
    verdict = _validate(server, followed)
    assert verdict["valid"] is True, verdict
    assert not any(words in s for s in _said(verdict)), _said(verdict)
    answer, root = _build(server, tmp_path, followed)
    assert answer["status"] == "SUCCESS", answer
    assert not any(words in s for s in _build_said(answer)), answer
    assert check(root), sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


# ---------------------------------------------------------------------------
# Taken as given now: the advice is no longer needed
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("operator, lines", [
    (_op("sel", "select", "CHOP", parameters={"chops": ["a", "b"]}), ['chops 0 "a b"']),
    (_op("render1", "render", "TOP", parameters={
        "geometry": ["geo1", "geo2"], "lights": ["light1", "light2"], "camera": ["cam1"]}),
     ['geometry 0 "geo1 geo2"', 'lights 0 "light1 light2"', "camera 0 cam1"]),
], ids=["the chops of a Select CHOP", "the scene of a Render TOP"])
def test_a_list_of_operators_is_written_as_touchdesigner_writes_several(
        server, tmp_path, operator, lines):
    design = {"operators": [_op("a", "noise", "CHOP"), _op("b", "lfo", "CHOP"),
                            _comp("geo1", [_op("s1", "sphere", "SOP")], kind="geometry"),
                            _comp("geo2", [_op("s2", "box", "SOP")], kind="geometry"),
                            _op("light1", "light", "COMP"), _op("light2", "light", "COMP"),
                            _op("cam1", "camera", "COMP"), operator]}
    assert _validate(server, design)["valid"] is True
    answer, root = _build(server, tmp_path, design)
    assert answer["status"] == "SUCCESS", answer
    assert not any("was given a list" in w for w in _build_said(answer)), answer
    written = _text(root, f"{operator['name']}.parm").splitlines()
    assert all(line in written for line in lines), written


def test_a_list_for_a_parameter_of_one_value_is_told_so(server, tmp_path):
    """The first value is written, as if given alone, and the warning gives the one value
    (tickets 254 and 245: the KB says ``period`` has one field)."""
    design = {"operators": [_op("n1", "noise", "TOP", parameters={"period": [1, 2]})]}
    answer, root = _build(server, tmp_path / "list", design)
    assert ("'n1': parameter 'period' has 1 field, period, and the list gives 2 values. Left "
            "over: 2. Give it one value: {\"period\": 1}.") in answer["warnings"], answer
    assert "period 0 1" in _text(root, "n1.parm").splitlines()
    followed = {"operators": [_op("n1", "noise", "TOP", parameters={"period": 2})]}
    answer, root = _build(server, tmp_path / "followed", followed)
    assert answer["status"] == "SUCCESS" and not answer.get("warnings"), answer
    assert "period 0 2" in _text(root, "n1.parm").splitlines()


def test_a_custom_parameter_of_a_loaded_tox_is_not_looked_up(server, tmp_path):
    """The .tox declares its custom parameters; no design lists them. A built-in name with
    a typing mistake (small letters only) is still named."""
    loaded = {"name": "x1", "type": "base", "family": "COMP", "external_tox": "x.tox"}
    design = {"operators": [dict(loaded, params={"Speed": 2})]}
    assert _validate(server, design)["valid"] is True, _validate(server, design)
    answer, root = _build(server, tmp_path, design)
    assert answer["status"] == "SUCCESS" and "Speed 0 2" in _text(root, "x1.parm"), answer
    typo = {"operators": [dict(loaded, params={"resolutonw": 2})]}
    assert any("Parameter 'resolutonw' does not exist" in s
               for s in _said(_validate(server, typo)))


def test_a_list_form_uniform_takes_the_object_the_dict_form_takes(server, tmp_path):
    def glsl(uniforms):
        return {"operators": [_op("sim", "glsl", "TOP", shader=_SHADER, uniforms=uniforms)]}

    design = glsl([{"name": "uSpeed", "value": {"expr": "absTime.seconds"}}])
    assert _validate(server, design)["valid"] is True, _validate(server, design)
    answer, root = _build(server, tmp_path / "list", design)
    assert answer["status"] == "SUCCESS", answer
    _answer, root_dict = _build(server, tmp_path / "dict",
                                glsl({"uSpeed": {"expr": "absTime.seconds"}}))
    assert _text(root, "sim.parm") == _text(root_dict, "sim.parm")
    assert "absTime.seconds" in _text(root, "sim.parm")
    both = glsl([{"name": "uSpeed", "expr": "a", "value": {"expr": "absTime.seconds"}}])
    words = "gives 'expr' inside its value and beside it, with another value. Give it once."
    assert any(words in s for s in _said(_validate(server, both)))
    answer, _root = _build(server, tmp_path / "both", both)
    assert answer["status"] == "ERROR" and words in answer["message"], answer


def test_a_slash_name_beside_no_component_keeps_the_underscore(server):
    """No component of that name, or one whose inside the design does not write: the
    grouping is all that is lost, and an underscore keeps the operator."""
    for design, better in (({"operators": [_op("viz/noise1", "noise", "TOP")]}, "viz_noise1"),
                           ({"operators": [{"name": "pal", "palette": "bloom"},
                                           _op("pal/noise1", "noise", "TOP")]}, "pal_noise1")):
        said = _said(_validate(server, design))
        assert any(f"Name it '{better}'" in s for s in said), said


def test_a_palette_name_as_a_type_is_not_sent_to_another_family(server):
    said = _said(_validate(server, {"operators": [_op("glow", "bloom", "COMP")]}))
    assert not any("Did you mean 'TOP:bloom'" in s for s in said), said


@pytest.mark.parametrize("kind", ["Noise", "Bloom", "Feedback", "Convolve"])
def test_a_type_in_another_letter_case_is_not_sent_to_the_palette(server, kind):
    """The palette has a component of each name, and the family a type: the type is meant."""
    said = _said(_validate(server, {"operators": [_op("x", kind, "TOP")]}))
    sentence = next(s for s in said if "does not exist" in s)
    assert "palette" not in sentence, sentence
    assert f"Did you mean one of: {kind.lower()}" in sentence, sentence


def test_the_names_of_a_list_are_judged_one_by_one(server, tmp_path):
    """A list is written as the names with a space between, and a name that finds no
    operator is said as it is for a text."""
    design = {"operators": [_comp("geo1", [_op("s1", "sphere", "SOP")], kind="geometry"),
                            _op("cam1", "camera", "COMP"),
                            _op("r", "render", "TOP", parameters={
                                "geometry": ["geo1", "nosuch"], "camera": ["nocam"]})]}
    for said in (_said(_validate(server, design)),
                 _build_said(_build(server, tmp_path, design)[0])):
        assert any("\"geometry\" is 'nosuch', which finds no operator" in s for s in said), said
        assert any("\"camera\" is 'nocam', which finds no operator" in s for s in said), said
        assert not any("'geo1', which finds" in s for s in said), said


@pytest.mark.parametrize("wires", [
    [_wire("a", "cc"), _wire("b", "cc")],
    [_wire("a", "cc/in1"), _wire("b", "cc/in1")],
    [_wire("a", "cc", to_input=0), _wire("b", "cc", to_input=1)],
], ids=["two bare wires", "two wires on its In op", "a number past its In op"])
def test_a_palette_component_is_never_told_to_get_more_in_ops(server, tmp_path, wires):
    """Its In ops are the file's: no design gives it another."""
    design = {"operators": [{"name": "cc", "palette": "changeColor"}, _op("a", "noise", "TOP"),
                            _op("b", "ramp", "TOP")], "connections": wires}
    said = _said(_validate(server, design))
    answer, _root = _build(server, tmp_path, design)
    assert answer["status"] == "ERROR", answer
    for sentence in said + [answer["message"]]:
        assert "In op of its own" not in sentence, sentence
    assert any(COMBINE in s for s in said) and COMBINE in answer["message"], (said, answer)


def test_a_slash_name_beside_children_of_the_parent_form_takes_that_form(server, tmp_path):
    """The "parent" form puts an operator into a component of the top level: the advice keeps
    to the form the design uses. (Beside a list inside the component both are read, ticket 97.)"""
    geo = _op("geo1", "geometry", "COMP")
    design = {"operators": [geo, _op("null1", "null", "SOP", parent="geo1"),
                            _op("geo1/sphere1", "sphere", "SOP")]}
    words = ("Give it \"name\": \"sphere1\" and \"parent\": \"geo1\", as the other operators "
             "of 'geo1' have it; a wire may still name it 'geo1/sphere1'.")
    assert any(words in s for s in _said(_validate(server, design)))
    followed = {"meta": {"mode": "tox"},
                "operators": [geo, _op("null1", "null", "SOP", parent="geo1"),
                              _op("sphere1", "sphere", "SOP", parent="geo1")]}
    verdict = _validate(server, followed)
    assert verdict["valid"] is True, verdict
    from meta_agentic.execution.tox_builder import ToxBuilder
    builder = ToxBuilder(str(tmp_path), verbose=False)
    builder._collapse_tox = lambda name: None
    builder.build_tox(copy.deepcopy(followed), "t")
    below = tmp_path / "t.tox.dir" / "t"
    assert (below / "geo1" / "sphere1.n").read_text(encoding="utf-8").startswith("SOP:sphere")


# The types TouchDesigner retired, as the KB marks them (pull request 341, ticket 278):
# seven that td_validate refuses, twelve it warns of.
RETIRED_REFUSED = [("CHOP", "freed"), ("CHOP", "stype"), ("POP", "force"), ("POP", "glslcreate"),
                   ("TOP", "cuda"), ("TOP", "layer"), ("TOP", "simplerender")]
RETIRED_WARNED = [("CHOP", "bandeq"), ("CHOP", "etherdream"), ("CHOP", "heliosdac"),
                  ("CHOP", "parametriceq"), ("CHOP", "realsense"), ("CHOP", "scan"),
                  ("DAT", "indices"), ("DAT", "udtin"), ("DAT", "udtout"), ("DAT", "web"),
                  ("SOP", "font"), ("TOP", "svg")]


def test_the_retired_types_are_those_of_the_kb(server):
    from core import op_types
    table = op_types.retired_table()
    assert sorted(k for k, r in table.items() if r.refused) == sorted(RETIRED_REFUSED)
    assert sorted(k for k, r in table.items() if not r.refused) == sorted(RETIRED_WARNED)


@pytest.mark.parametrize("family, kind", RETIRED_REFUSED + RETIRED_WARNED)
def test_a_near_name_is_never_a_retired_type(server, family, kind):
    """A type one letter too long (``forcee``) is near the retired one: the sentence offers
    only types that are not retired, and the first of them, followed, is a type td_validate
    neither refuses nor warns of as retired."""
    from core import op_types
    said = _said(_validate(server, {"operators": [_op("x", kind + kind[-1], family)]}))
    sentence = next(s for s in said if "does not exist" in s)
    offered = re.search(r"Did you mean one of: ([^?]*)\?", sentence)
    names = offered.group(1).split(", ") if offered else []
    assert not [n for n in names if op_types.retired(f"{family}:{n}")], sentence
    if names:
        verdict = _validate(server, {"operators": [_op("x", names[0], family)]})
        codes = {e.get("code") for e in verdict.get("errors", [])}
        assert not codes & {"UNKNOWN_OPERATOR_TYPE", "RETIRED_OPERATOR_TYPE"}, verdict
        assert not any("deprecated" in s or "renamed" in s for s in _said(verdict)), verdict


def test_a_near_name_of_a_retired_type_is_what_replaced_it(server):
    """Where the KB names a successor in the same family, it stands where the retired type
    would: ``forcee`` is offered ``forceradial``, in the word the retired type's own
    sentence gives (``glsladv``, not ``glsladvanced``)."""
    from core import op_types
    offered = {}
    for family, kind in RETIRED_REFUSED + RETIRED_WARNED:
        gone = op_types.retired(f"{family}:{kind}")
        if not gone.successor_type or gone.successor_family != family:
            continue
        said = _said(_validate(server, {"operators": [_op("x", kind + kind[-1], family)]}))
        sentence = next(s for s in said if "does not exist" in s)
        offered[kind] = (gone.successor_type, sentence)
    assert len(offered) >= 10, sorted(offered)
    missing = {k: s for k, (after, s) in offered.items()
               if f"Did you mean one of: {after}" not in s}
    assert not missing, missing
