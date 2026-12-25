"""Ticket 84: td_build_project refuses an operator type exactly when td_validate does.

The build tool had a type check of its own in front of the builder (``_unknown_types``).
It walked a design by its own rule, so the two tools gave two answers for one design:

  refused by the tool, valid in td_validate   a type with no family inside a component
                                              that the builder places on an operator
                                              (``glsl_top``, ``timer`` in ``audio_in``)
  built by the tool, refused by td_validate   a type with no family the builder places on
                                              an operator that does not exist (``timer``
                                              in a Base COMP: the file held ``TOP:timer``;
                                              since ticket 257 ``timer`` is the Timer CHOP
                                              there, and a word no operator has stands in);
                                              a ``containers`` entry of a made-up type;
                                              a top-level operator with no type at all

Now the tool asks what td_validate asks: the nodes of ``core/design.py`` with the token
``core/op_types.py`` gives each, judged by the semantic stage's own rule. One answer, in
td_validate's sentence.

The decision (the ticket leaves it to this change): a type with no family inside a
component is ACCEPTED when the operator the builder writes for it exists, and refused
when it does not, in both tools. At the top level a type with no family stays refused,
in both tools.
"""
import asyncio
import copy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

# Both tools ask the operator registry, which is read from the KB.
pytestmark = pytest.mark.requires_kb

# The sentences td_validate has for an operator's type.
NO_FAMILY = "has no operator family"
TYPE_SENTENCE = re.compile(
    r"has no operator family"
    r"|is not an operator family"
    r"|\"type\" '.*' and \"family\" '.*' disagree"
    r"|\"(type|family)\" must be a string"
    r"|Operator type '.*' does not exist"
    r"|Operator missing 'type' field")


def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


def _build(server, tmp_path, design, mode="toe"):
    """td_build_project's answer. The collapse step, which needs TouchDesigner's file
    tool, is replaced by a placeholder file: these tests read the answer and the folder
    of files, and run where TouchDesigner is not installed."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        return json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(tmp_path / mode), "mode": mode}))[0].text)
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _type_sentences(answer):
    return [e["message"] for e in answer.get("errors", []) if TYPE_SENTENCE.search(e["message"])]


def _one_answer(server, tmp_path, design):
    """Both tools on one design. Returns (td_validate's type sentences, the two build
    answers) after checking that the tool refuses a type exactly when td_validate does,
    and says each of td_validate's sentences."""
    verdict = _validate(server, design)
    sentences = _type_sentences(verdict)
    built = {mode: _build(server, tmp_path, design, mode) for mode in ("toe", "tox")}
    for mode, answer in built.items():
        if sentences:
            assert answer["status"] == "ERROR", (mode, answer)
            for sentence in sentences:
                assert sentence in answer["message"], (mode, sentence, answer["message"])
        else:
            assert "unknown_types" not in answer, (mode, answer)
            assert not TYPE_SENTENCE.search(str(answer.get("message") or "")), (mode, answer)
    return sentences, built


def _top(name, **kw):
    return {"name": name, "type": "null", "family": "TOP", **kw}


def _base(*kids, name="c"):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(kids)}


def _tokens(tmp_path, mode="toe"):
    return {f.stem: f.read_text(encoding="utf-8").split("\n")[0].split()[0]
            for f in (tmp_path / mode).rglob("*.n")}


# ---------------------------------------------------------------------------
# The tool's own walk is gone
# ---------------------------------------------------------------------------
def test_the_tool_has_no_type_walk_of_its_own(server):
    assert not hasattr(server, "_unknown_types")


# ---------------------------------------------------------------------------
# The rows of the review's table (range 4, finding 23)
# ---------------------------------------------------------------------------
_GLSL_TWICE = [{"name": "a", "type": "glsl_top"}, {"name": "b", "type": "glsl_top"}]
_148_TEST = {"operators": [{"name": "c", "type": "base", "family": "COMP", "operators": [
    {"name": "n1", "type": "noise", "family": "TOP"},
    {"name": "g", "type": "glsl_top"},
    {"name": "deep", "type": "container", "children": [{"name": "m", "type": "mathCHOP"}]}]}],
    "containers": [{"name": "box", "operators": [{"name": "l", "type": "POP:line"}]}]}
REVIEW_ROWS = {
    # row: (the design, the tokens the build writes; None when both tools refuse it)
    "two glsl_top in a containers entry": (
        {"containers": [{"name": "box", "operators": _GLSL_TWICE}]},
        {"a": "TOP:glsl", "b": "TOP:glsl"}),
    "two glsl_top in a base COMP": (
        {"operators": [_base(*_GLSL_TWICE)]}, {"a": "TOP:glsl", "b": "TOP:glsl"}),
    "glsltop, glslTop, glslmulti in a container": (
        {"containers": [{"name": "box", "operators": [
            {"name": "a", "type": "glsltop"}, {"name": "b", "type": "glslTop"},
            {"name": "m", "type": "glslmulti"}]}]},
        {"a": "TOP:glsl", "b": "TOP:glsl", "m": "TOP:glslmulti"}),
    "timer and math in a container named audio_in": (
        {"containers": [{"name": "audio_in", "operators": [
            {"name": "t", "type": "timer"}, {"name": "m", "type": "math"}]}]},
        {"t": "CHOP:timer", "m": "CHOP:math"}),
    "the design of test_a_real_type_inside_a_component_is_no_finding": (
        _148_TEST, {"g": "TOP:glsl", "m": "CHOP:math", "l": "POP:line"}),
    "two glsl in a base COMP": (
        {"operators": [_base({"name": "a", "type": "glsl"}, {"name": "b", "type": "glsl"})]},
        {"a": "TOP:glsl", "b": "TOP:glsl"}),
    "baseCOMP with a made-up type inside": (
        {"operators": [{"name": "c", "type": "baseCOMP",
                        "operators": [{"name": "x", "type": "TOP:madeup"}]}]}, None),
    "a made-up type under the children of a null TOP": (
        {"operators": [_top("n", children=[{"name": "x", "type": "TOP:madeup"}])]}, None),
}


@pytest.mark.parametrize("row", list(REVIEW_ROWS))
def test_the_rows_of_the_review_give_one_answer_in_both_tools(server, tmp_path, row):
    design, tokens = REVIEW_ROWS[row]
    verdict = _validate(server, design)
    _sentences, built = _one_answer(server, tmp_path, design)
    if tokens is None:
        assert verdict["valid"] is False
        for mode, answer in built.items():
            assert answer["status"] == "ERROR", (mode, answer)
            # the first thing td_validate says is what the build tool says
            assert verdict["errors"][0]["message"] in answer["message"], (mode, answer)
        return
    assert verdict["valid"] is True, verdict["errors"]
    for mode, answer in built.items():
        assert answer["status"] == "SUCCESS", (mode, answer)
        written = _tokens(tmp_path, mode)
        assert {name: written[name] for name in tokens} == tokens, mode


def test_a_made_up_type_the_build_never_writes_is_not_named(server, tmp_path):
    """The children of a Null TOP are not built. Both tools refuse the design for that
    (ticket 78), in one sentence; neither names the type of a node nobody writes."""
    design = REVIEW_ROWS["a made-up type under the children of a null TOP"][0]
    verdict = _validate(server, design)
    assert [e["message"] for e in verdict["errors"] if "madeup" in e["message"]] == []
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path, design, mode)
        assert "unknown_types" not in answer and "madeup" not in answer["message"], answer
        assert "not a component" in answer["message"]


# ---------------------------------------------------------------------------
# The designs of ticket 59's property test, and its made-up types at every depth
# ---------------------------------------------------------------------------
def _ticket_59():
    spec = importlib.util.spec_from_file_location(
        "_t59_designs", Path(__file__).with_name("test_design_one_reading.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    designs = {}
    for case, design in module.DESIGNS.items():
        if isinstance(design, Path):
            design = json.loads(design.read_text(encoding="utf-8"))
        designs[case] = design
    for where, (design, _location) in module.MADE_UP_TYPES.items():
        designs[f"a made-up type {where}"] = design
    return designs


TICKET_59 = _ticket_59()


@pytest.mark.parametrize("case", list(TICKET_59))
def test_for_the_designs_of_ticket_59_the_tool_refuses_a_type_when_td_validate_does(
        server, tmp_path, case):
    design = TICKET_59[case]
    sentences, built = _one_answer(server, tmp_path, design)
    if case.startswith("a made-up type"):
        assert len(sentences) == 1 and "does not exist" in sentences[0], sentences
    else:
        assert sentences == []
        if _validate(server, design)["valid"]:
            assert [a["status"] for a in built.values()] == ["SUCCESS", "SUCCESS"], built


# ---------------------------------------------------------------------------
# What the tool built and td_validate refused
# ---------------------------------------------------------------------------
BUILT_BEFORE = {
    # case: (the design, the sentence both tools say)
    "a name the builder places on a TOP that does not exist": (
        {"operators": [_base({"name": "t", "type": "stopwatch"}, name="logic")]},
        "Operator type 'TOP:stopwatch' does not exist"),
    "a containers entry of a made-up type": (
        {"containers": [{"name": "box", "type": "nosuchcomp", "operators": []}]},
        "Operator type 'COMP:nosuch' does not exist"),
    "a top-level operator with a family and no type": (
        {"operators": [{"name": "g", "family": "TOP"}]}, "Operator missing 'type' field"),
    "a top-level operator with no type and no family": (
        {"operators": [{"name": "g"}]}, "operators[0] ('g') has no operator family"),
}


@pytest.mark.parametrize("case", list(BUILT_BEFORE))
def test_a_type_td_validate_refuses_is_not_built(server, tmp_path, case):
    design, sentence = BUILT_BEFORE[case]
    sentences, built = _one_answer(server, tmp_path, design)
    assert len(sentences) == 1 and sentence in sentences[0], sentences
    for mode, answer in built.items():
        assert answer["status"] == "ERROR" and sentence in answer["message"], (mode, answer)
        assert not list((tmp_path / mode).rglob("*.n")), mode       # nothing was written


def test_a_placed_type_that_does_not_exist_is_named_as_the_design_wrote_it(server, tmp_path):
    """td_validate's sentence names the operator the builder would write (``TOP:stopwatch``).
    The design wrote ``stopwatch``: the tool's hint says so, and says to give the family."""
    design = BUILT_BEFORE["a name the builder places on a TOP that does not exist"][0]
    answer = _build(server, tmp_path, design)
    assert answer["unknown_types"] == ["TOP:stopwatch"]
    assert "'stopwatch'" in answer["hint"] and "family" in answer["hint"]


# ---------------------------------------------------------------------------
# What both tools refused already: one sentence now
# ---------------------------------------------------------------------------
REFUSED_BEFORE = {
    "a type with no family at the top level": (
        {"operators": [{"name": "g", "type": "noise"}]}, "operators[0] ('g') has no operator family"),
    # the design ticket 65 was reported with: the builder class builds it without an
    # overlap (test_layout_reads_as_builder.py); a tool call never gets that far
    "ticket 65's design, two GLSL TOPs with no family at the top level": (
        {"operators": [{"name": "g1", "type": "glsl_top"}, {"name": "g2", "type": "glsltop"}],
         "connections": [{"from": "g1", "to": "g2"}]},
        "operators[0] ('g1') has no operator family"),
    "a made-up type at the top level": (
        {"operators": [{"name": "g", "type": "TOP:sparkle"}]},
        "Operator type 'TOP:sparkle' does not exist"),
    "a prefix that is no family": (
        {"operators": [{"name": "g", "type": "XYZ:noise"}]}, "'XYZ' is not an operator family"),
    "a type and a family that disagree": (
        {"operators": [{"name": "g", "type": "CHOP:noise", "family": "TOP"}]}, "disagree"),
    "a type that is not text": (
        {"operators": [{"name": "g", "type": ["noise"], "family": "TOP"}]},
        "\"type\" must be a string"),
    "a made-up type inside a component": (
        {"operators": [_base({"name": "x", "type": "TOP:madeup"})]},
        "Operator type 'TOP:madeup' does not exist"),
    "a made-up name with no family inside a component": (
        {"operators": [_base({"name": "x", "type": "foo"})]},
        "Operator type 'TOP:foo' does not exist"),
    "a type in a case the registry does not have, inside a component": (
        {"operators": [_base({"name": "x", "type": "glslMulti", "family": "TOP"})]},
        "Operator type 'TOP:glslMulti' does not exist"),
    "the parent form, a child with no family": (
        {"operators": [{"name": "geo1", "type": "geo", "family": "COMP"},
                       {"name": "s", "type": "sphere", "parent": "geo1"}]},
        "operators[1] ('s') has no operator family"),
}


@pytest.mark.parametrize("case", list(REFUSED_BEFORE))
def test_a_refused_type_is_refused_in_td_validate_s_sentence(server, tmp_path, case):
    design, sentence = REFUSED_BEFORE[case]
    sentences, built = _one_answer(server, tmp_path, design)
    assert sentences and sentence in sentences[0], sentences
    for mode, answer in built.items():
        assert answer["status"] == "ERROR" and sentence in answer["message"], (mode, answer)


# ---------------------------------------------------------------------------
# A type that is not text, below the top level
# ---------------------------------------------------------------------------
# td_validate left such a node "to the build, which names it" and called the design valid.
# The tool's old walk refused it; without that walk the builder met it and stopped on an
# internal error. Both tools now say the sentence a top-level node gets.
NOT_TEXT = {
    "true, in a base COMP": (
        {"operators": [_base({"name": "x", "type": True})]},
        "'c/x': \"type\" must be a string", "True"),
    "a list, in a base COMP": (
        {"operators": [_base({"name": "x", "type": ["noise"]})]},
        "'c/x': \"type\" must be a string", "['noise']"),
    "a number, in a containers entry": (
        {"containers": [{"name": "c", "operators": [{"name": "x", "type": 5}]}]},
        "'c/x': \"type\" must be a string", "5"),
    "true with a family": (
        {"operators": [_base({"name": "x", "type": True, "family": "TOP"})]},
        "'c/x': \"type\" must be a string", "True"),
    "two levels down": (
        {"operators": [_base(_base({"name": "x", "type": {"a": 1}}, name="d"))]},
        "'c/d/x': \"type\" must be a string", "{'a': 1}"),
    "a family that is not text": (
        {"operators": [_base({"name": "x", "type": "noise", "family": 3})]},
        "'c/x': \"family\" must be a string", "noise"),
    "the type of a containers entry": (
        {"containers": [{"name": "c", "type": 5,
                         "operators": [{"name": "x", "type": "TOP:noise"}]}]},
        "'c': \"type\" must be a string", "5"),
}


@pytest.mark.parametrize("case", list(NOT_TEXT))
def test_a_type_that_is_not_text_is_refused_at_any_depth(server, tmp_path, case):
    """The answer is the one a top-level node gets: the sentence, and the type as the
    design wrote it under ``unknown_types``."""
    design, sentence, written = NOT_TEXT[case]
    sentences, built = _one_answer(server, tmp_path, design)
    assert len(sentences) == 1 and sentences[0].startswith(sentence), sentences
    assert sentences[0].endswith('e.g. "type": "TOP:noise" or "type": "noise" with "family": "TOP".')
    for mode, answer in built.items():
        assert answer["status"] == "ERROR" and answer["message"] == sentences[0], (mode, answer)
        assert "internal error" not in answer["message"]
        assert answer["unknown_types"] == [written], (mode, answer)
        assert not list((tmp_path / mode).rglob("*.n")), mode


def test_a_palette_component_below_the_top_level_states_no_type_to_judge(server, tmp_path):
    design = {"operators": [_base({"name": "glow", "palette": "bloom", "type": 5})]}
    assert _type_sentences(_validate(server, design)) == []
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path, design, mode)
        assert "unknown_types" not in answer and "must be a string" not in str(answer.get("message"))


NO_NAME_OF_A_COMPONENT = {
    "a list": {"palette": ["bloom"]}, "an object": {"palette": {"name": "bloom"}},
    "a number": {"palette": 5}, "true": {"palette": True},
    "a list of files": {"external_tox": ["parts/fx.tox"]},
    "an object for a file": {"externaltox": {"file": "parts/fx.tox"}},
}


@pytest.mark.parametrize("place", ["at the top", "among the containers", "in a component",
                                   "two levels down"])
@pytest.mark.parametrize("label", list(NO_NAME_OF_A_COMPONENT))
def test_a_component_named_by_something_that_is_no_text_is_refused(server, tmp_path, label,
                                                                   place):
    """Ticket 290: below the top level td_validate answered with a Python error, and the build
    did at every level. One sentence now, that of the top level."""
    named = NO_NAME_OF_A_COMPONENT[label]
    node, key = {"name": "fx", **named}, next(iter(named))
    design = {"at the top": {"operators": [node]},
              "among the containers": {"operators": [], "containers": [node]},
              "in a component": {"operators": [_base(node)]},
              "two levels down": {"operators": [_base(_base(node, name="d"))]}}[place]
    said, = [e["message"] for e in _validate(server, design)["errors"]]
    assert f"('fx'): \"{key}\" must be a string: a registered component name" in said, said
    for mode in ("toe", "tox"):
        answer = _build(server, tmp_path, design, mode)
        assert answer["status"] == "ERROR" and answer["message"] == said, (mode, answer)
        assert not list((tmp_path / mode).rglob("*.n")), mode


def test_every_refused_type_of_a_design_is_named(server, tmp_path):
    design = {"operators": [{"name": "a", "type": "TOP:sparkle"}, {"name": "b", "type": "noise"},
                            _base({"name": "x", "type": "CHOP:madeup"})]}
    sentences, built = _one_answer(server, tmp_path, design)
    assert len(sentences) == 1 and NO_FAMILY in sentences[0]     # td_validate stops at the form
    answer = built["toe"]
    # the tool goes on to the types it can read, so one call names them all
    assert answer["unknown_types"] == ["CHOP:madeup", "TOP:sparkle", "noise"]
    assert "Operator type 'TOP:sparkle' does not exist" in answer["message"]
    assert "Operator type 'CHOP:madeup' does not exist" in answer["message"]
    fixed = copy.deepcopy(design)
    fixed["operators"][1]["family"] = "TOP"
    assert sorted(_type_sentences(_validate(server, fixed))) == [
        "Operator type 'CHOP:madeup' does not exist", "Operator type 'TOP:sparkle' does not exist"]


def test_a_type_is_judged_though_td_validate_stops_at_another_fault(server, tmp_path):
    """td_validate names the faults of a design's form first (here children listed under
    a Null TOP, which no build writes) and its types once the form is right. The build
    tool names the made-up type the builder would write in the same call."""
    design = {"operators": [_top("a", children=[_top("never")]),
                            _base({"name": "x", "type": "TOP:madeup"})]}
    verdict = _validate(server, design)
    assert verdict["valid"] is False and _type_sentences(verdict) == []
    assert "not a component" in verdict["errors"][0]["message"]
    answer = _build(server, tmp_path, design)
    assert answer["status"] == "ERROR"
    assert "Operator type 'TOP:madeup' does not exist" in answer["message"]
    del design["operators"][0]["children"]
    assert _type_sentences(_validate(server, design)) == [
        "Operator type 'TOP:madeup' does not exist"]


def test_the_refusal_names_the_place_of_each_type(server, tmp_path):
    """td_validate's answer carries the sentence alone. The build tool adds where the
    semantic stage points, so an operator with no type at all is named too."""
    answer = _build(server, tmp_path, {"operators": [
        {"name": "g", "family": "TOP"}, _base({"name": "x", "type": "TOP:madeup"})]})
    assert answer["message"] == ("Operator missing 'type' field (operators[0].type). "
                                 "Operator type 'TOP:madeup' does not exist (/project1/c/x.type).")
    assert answer["unknown_types"] == ["TOP:madeup"]


# ---------------------------------------------------------------------------
# What is never judged
# ---------------------------------------------------------------------------
def test_a_palette_component_and_an_external_tox_have_no_type_to_judge(server, tmp_path):
    design = {"operators": [{"name": "glow", "palette": "bloom", "type": "nosuchthing"},
                            _base({"name": "e", "external_tox": "x.tox", "type": "TOP:madeup"})]}
    assert _type_sentences(_validate(server, design)) == []
    for mode in ("toe", "tox"):
        assert "unknown_types" not in _build(server, tmp_path, design, mode)


def test_the_simple_design_argument_is_judged_like_network_design(server, tmp_path):
    design = {"operators": [_base({"name": "t", "type": "stopwatch"}, name="logic")]}
    for mode in ("toe", "tox"):
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(tmp_path / mode), "mode": mode}))[0].text)
        assert answer["status"] == "ERROR", answer
        assert "Operator type 'TOP:stopwatch' does not exist" in answer["message"]
