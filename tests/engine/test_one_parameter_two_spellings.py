"""Ticket 211: a parameter the design gives in two spellings (``"SOP"`` and ``"sop"``).

The last one is written (ticket 156). Three things did not follow that:

* the wire of a conversion operator was compared with the first of the two, so a design was
  refused for a source the build would not write, and one whose wire would do nothing passed;
* a value and an expression from two spellings were written into one line, without a word;
* td_validate said nothing of any parameter given twice.

Now one reading (``menu_values.given_twice``, ``design.value_of``) serves td_validate and
both builds: a line holds what one spelling gives, and both tools name the spellings and
the one that counts in the same sentence. The tests run with a made-up knowledge base of a
few operators; the last ones ask td_validate, with the one in use.
"""
from __future__ import annotations

import asyncio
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

from core import design as design_reader  # noqa: E402
from core import design_parts, input_limits, menu_values, param_names, wires  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

both = pytest.mark.parametrize("mode", ["toe", "tox"])


def _record(name, token, *codes):
    return {"name": name, "build_token": token,
            "parameters": [{"code": c, "display_name": c} for c in codes]}


_FAKE_KB = {"operators": [
    _record("SOP to CHOP", "CHOP:sopto", "sop", "attribscope"),
    _record("CHOP to SOP", "SOP:chopto", "chop"),
    _record("Box SOP", "SOP:box", "sizex"),
    _record("Noise CHOP", "CHOP:noise", "seed"),
    _record("Noise TOP", "TOP:noise", "period", "type", "mono", "tx", "ty", "tz",
            "resolutionw", "resolutionh"),
    _record("Text DAT", "DAT:text", "file"),
    _record("Script CHOP", "CHOP:script", "callbacks"),
    _record("Base COMP", "COMP:base", "opacity"),
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step and the builder read ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _noise(**parameters):
    return {"operators": [_op("n1", "TOP", "noise", parameters=parameters)]}


def _sources(given, wired=True, deep=False):
    """Two boxes, a SOP to CHOP ``x`` with the source parameters ``given``, a wire s -> x."""
    ops = [_op("s", "SOP", "box"), _op("s2", "SOP", "box"),
           _op("x", "CHOP", "CHOP:sopto", parameters=given)]
    conns = [{"from": "s", "to": "x"}] if wired else []
    if deep:
        return {"operators": [_op("c", "COMP", "base", operators=ops, connections=conns)]}
    return {"operators": ops, "connections": conns}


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


def _lines(root, op, code):
    text = (root / f"{op}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.split(" ", 1)[0].lower() == code]


def _said(messages):
    return [m for m in messages if "more than once" in m]


def _checked(design):
    """What td_validate has to say of parameters given twice (it asks the same function)."""
    return menu_values.given_twice(design_reader.read(copy.deepcopy(design)))


def _refused(design):
    """The refusals of the design's wires, which td_validate and a build share."""
    return wires.design_wire_problems(copy.deepcopy(design), None, input_limits.limits_for_node)


# ---------------------------------------------------------------------------------------
# The source of a conversion operator: compared as written
# ---------------------------------------------------------------------------------------

FIRST = {"SOP": "s2", "sop": "s"}               # the last one is the wire's own source
SECOND = {"SOP": "s", "sop": "s2"}
THIRD = {"SOP": "s", "sop": {"expr": "op('s2')"}}
deep = pytest.mark.parametrize("deep", [False, True], ids=["top level", "one level down"])


@both
@deep
def test_the_wires_own_source_given_last_is_built(tmp_path, fake_kb, mode, deep):
    design = _sources(FIRST, deep=deep)
    assert _refused(design) == []
    said, = _checked(design)
    root, b = _build(tmp_path, design, mode)
    assert _lines(root, "c/x" if deep else "x", "sop") == ["sop 0 s"]
    assert _said(b.build_warnings) == [said]


@both
@deep
@pytest.mark.parametrize("given", [SECOND, THIRD], ids=["a value", "an expression"])
def test_another_source_given_last_is_refused_beside_the_wire(tmp_path, fake_kb, mode, deep,
                                                              given):
    design = _sources(given, deep=deep)
    problem, = _refused(design)
    assert "name two operators, 's' and 's2'" in problem
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    assert problem in str(stopped.value)


@pytest.mark.parametrize("given, compared", [
    (FIRST, "s"), (SECOND, "s2"), (THIRD, "s2"),
    ({"sop": "s2", "SOP": "s"}, "s"), ({"Sop": "s", "SOP": "s", "sop": "s2"}, "s2"),
    ({"SOP": "s2", "sop": {"raw": "s"}}, "s"), ({"SOP": "s2", "sop": "op('s')"}, "s")])
def test_what_is_compared_is_what_is_written(tmp_path, fake_kb, given, compared):
    """The same parameters without the wire, built: the line names what was compared."""
    problems = _refused(_sources(given))
    assert bool(problems) == (compared != "s"), problems
    root, _b = _build(tmp_path, _sources(given, wired=False), "toe")
    line, = _lines(root, "x", "sop")
    assert line in (f"sop 0 {compared}", f"sop 49 0 op('{compared}')")


@both
def test_an_empty_one_given_last_leaves_the_source_to_the_wire(tmp_path, fake_kb, mode):
    """As one empty value does (ticket 174), and the one that is lost is named."""
    design = _sources({"SOP": "s2", "sop": ""})
    said, = _checked(design)
    root, b = _build(tmp_path, design, mode)
    assert _lines(root, "x", "sop") == ["sop 49 0 op('s')"]
    assert _said(b.build_warnings) == [said] and '"SOP": "s2", "sop": ""' in said


# ---------------------------------------------------------------------------------------
# Any parameter: one spelling gives the line, and both tools name them
# ---------------------------------------------------------------------------------------

EXPR = {"expr": "absTime.seconds"}
CASES = [
    # a number, a menu, a toggle
    ({"Period": 5, "period": 3}, "period", "period 0 3", '"Period": 5, "period": 3', "period"),
    ({"type": "sparse", "Type": "random"}, "type", "type 0 random",
     '"type": "sparse", "Type": "random"', "Type"),
    ({"Mono": True, "mono": False}, "mono", "mono 0 off", '"Mono": true, "mono": false', "mono"),
    # a value and an expression, either way round
    ({"Period": 5, "period": EXPR}, "period", "period 49 0 absTime.seconds",
     '"Period": 5, "period": {"expr": "absTime.seconds"}', "period"),
    ({"Period": EXPR, "period": 5}, "period", "period 0 5",
     '"Period": {"expr": "absTime.seconds"}, "period": 5', "period"),
    # what one spelling gives stays together
    ({"Period": 5, "period": dict(EXPR, value=3)}, "period", "period 49 3 absTime.seconds",
     '"Period": 5, "period": {"expr": "absTime.seconds", "value": 3}', "period"),
    ({"Period": 5, "period": {"raw": 3}}, "period", "period 0 3",
     '"Period": 5, "period": {"raw": 3}', "period"),
    # a vector and one of its components are two names of one parameter as well
    ({"t": [1, 2, 3], "tx": 9}, "tx", "tx 0 9", '"t": [1, 2, 3], "tx": 9', "tx"),
    ({"tx": EXPR, "t": [1, 2, 3]}, "tx", "tx 0 1",
     '"tx": {"expr": "absTime.seconds"}, "t": [1, 2, 3]', "t"),
]


@both
@pytest.mark.parametrize("given, code, line, shown, counts", CASES, ids=[c[3] for c in CASES])
def test_one_spelling_gives_the_line_and_both_tools_say_which(tmp_path, fake_kb, mode, given,
                                                               code, line, shown, counts):
    sentence = (f"'n1': the parameter {code} is given more than once: {shown}. Only the last, "
                f'"{counts}", counts.')
    assert _checked(_noise(**given)) == [sentence]
    root, b = _build(tmp_path, _noise(**given), mode)
    assert _lines(root, "n1", code) == [line]
    assert _said(b.build_warnings) == [sentence]


@both
def test_two_vectors_are_one_sentence(tmp_path, fake_kb, mode):
    design = _noise(T=[1, 2, 3], t=[4, 5, 6])
    said, = _checked(design)
    assert said == ("'n1': the parameters tx, ty, tz are given more than once: \"T\": [1, 2, 3], "
                    '"t": [4, 5, 6]. Only the last, "t", counts.')
    root, b = _build(tmp_path, design, mode)
    assert [_lines(root, "n1", c) for c in ("tx", "ty", "tz")] == [["tx 0 4"], ["ty 0 5"], ["tz 0 6"]]
    assert _said(b.build_warnings) == [said]


@both
@pytest.mark.parametrize("node, code, line", [
    ({"parameters": {"Period": 5}, "expressions": {"period": "absTime.seconds"}}, "period",
     "period 49 0 absTime.seconds"),
    ({"params": {"Period": 5}, "parameters": {"period": 3}}, "period", "period 0 3")],
    ids=["expressions", "params and parameters"])
def test_wherever_the_design_gives_them(tmp_path, fake_kb, mode, node, code, line):
    design = {"operators": [_op("n1", "TOP", "noise", **node),
                            _op("c", "COMP", "base", operators=[_op("n2", "TOP", "noise", **node)])]}
    said = _checked(design)
    assert sorted(s.split(":")[0] for s in said) == ["'c/n2'", "'n1'"]     # its place, ticket 220
    root, b = _build(tmp_path, design, mode)
    assert _lines(root, "n1", code) == _lines(root, "c/n2", code) == [line]
    assert sorted(_said(b.build_warnings)) == sorted(said)


@both
def test_a_parameter_the_build_writes_another_way_is_named_too(tmp_path, fake_kb, mode):
    """The file of a Text DAT, and the link the build points at a helper DAT."""
    (tmp_path / "b.txt").write_text("the last one", encoding="utf-8")
    design = {"operators": [
        _op("t1", "DAT", "text", parameters={"File": "a.txt", "file": "b.txt"}),
        _op("c1", "CHOP", "script", parameters={"Callbacks": "t1", "callbacks": ""})]}
    said = _checked(design)
    assert [s.split(":")[0] for s in said] == ["'t1'", "'c1'"]
    root, b = _build(tmp_path, design, mode)
    assert _said(b.build_warnings) == said
    assert "the last one" in (root / "t1.text").read_text(encoding="utf-8", errors="replace")
    assert _lines(root, "c1", "callbacks") == ["callbacks 0 c1_callbacks"]


NULL = {"expr": None}


@both
@pytest.mark.parametrize("node", [
    {"parameters": {"Period": 5, "period": NULL}},
    {"parameters": {"Period": 5}, "expressions": {"period": None}},
    {"parameters": {"Period": NULL, "period": 5}}], ids=["last", "in expressions", "first"])
def test_a_spelling_with_no_value_is_refused_by_name(tmp_path, fake_kb, mode, node):
    """``null`` as an expression gives none (ticket 213). The value of the other spelling is
    not taken for it: the design is refused, in both tools by the same check."""
    design = {"operators": [_op("n1", "TOP", "noise", **node)]}
    name = "Period" if node["parameters"].get("period") == 5 else "period"
    said, = design_parts.settle(copy.deepcopy(design)).problems
    assert said.startswith(f"'n1': parameter '{name}' is {{'expr': None}}.")
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    assert said in str(stopped.value)


@both
def test_a_value_beside_a_null_expression_counts(tmp_path, fake_kb, mode):
    root, _b = _build(tmp_path / "a", _noise(Period=5, period=dict(NULL, value=3)), mode)
    assert _lines(root, "n1", "period") == ["period 0 3"]
    # empty beside it: the wire sets the source, as for one spelling (ticket 174)
    design = _sources({"SOP": "s2", "sop": dict(NULL, value="")})
    assert _refused(design) == []
    root, _b = _build(tmp_path / "b", design, mode)
    assert _lines(root, "x", "sop") == ["sop 49 0 op('s')"]


@both
def test_nothing_is_said_of_a_parameter_given_once(tmp_path, fake_kb, mode):
    """Nor of a component's own custom parameter beside a built-in one of its name."""
    design = {"operators": [
        _op("n1", "TOP", "noise", parameters={"Period": 5, "t": [1, 2, 3]},
            expressions={"Period": "absTime.seconds"}),
        _op("c", "COMP", "base", parameters={"Opacity": 2, "opacity": 1},
            customPars=[{"name": "Opacity", "style": "Float"}])]}
    assert _checked(design) == []
    root, b = _build(tmp_path, design, mode)
    assert _said(b.build_warnings) == []
    assert _lines(root, "n1", "period") == ["period 49 5 absTime.seconds"]
    assert len(_lines(root, "c", "opacity")) == 2


# ---------------------------------------------------------------------------------------
# The two tools, with the knowledge base in use
# ---------------------------------------------------------------------------------------

def _ask(server, tool, **arguments):
    return json.loads(asyncio.run(server.call_tool(tool, arguments))[0].text)


@pytest.mark.requires_kb
@pytest.mark.parametrize("design", [_sources(FIRST), _sources(FIRST, deep=True),
                                    _sources({"SOP": "s2", "sop": ""})]
                         + [_noise(**c[0]) for c in CASES])
def test_td_validate_says_what_the_build_says(server, tmp_path, design):
    answer = _ask(server, "td_validate", network=design)
    assert answer["valid"] is True, answer
    _root, b = _build(tmp_path, design, "toe")
    said = _said(w["message"] for w in answer["warnings"])
    assert len(said) == 1 and said == _said(b.build_warnings)


@pytest.mark.requires_kb
@pytest.mark.parametrize("given", [SECOND, THIRD], ids=["a value", "an expression"])
def test_td_validate_refuses_another_source_given_last(server, given):
    answer = _ask(server, "td_validate", network=_sources(given))
    assert answer["valid"] is False
    assert "name two operators, 's' and 's2'" in answer["errors"][0]["message"]


@pytest.mark.requires_kb
def test_a_source_parameter_has_no_name_but_its_own():
    """The wire rules and the build look it up by its name in any letter case. A label that
    is another word (ticket 172) would have to be looked up as well. A TOP to POP has one,
    "TOP", but its input block has it too, so the build writes neither for it."""
    for token, info in input_limits.conversion_params().items():
        code = info["required"]
        labels = [label for label, codes in param_names.labels_of(token).items() if code in codes]
        meant = [label for label in labels
                 if param_names.codes_given({label: "s"}, token)[label] == code]
        assert set(meant) <= {code}, (token, labels)
        assert set(labels) <= {code} or (token, labels) == ("POP:topto", ["top"])
