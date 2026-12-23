"""Tickets 143 and 145: every node a build writes has its type judged, and a node whose
type cannot be judged is refused by both tools, with its place, before a file is written.

Since ticket 84 ``td_build_project`` asks td_validate's own judgement of a type. That
judgement left some nodes out, and the builder wrote them all the same:

  - a nested operator with no ``"type"`` (a Null CHOP nobody asked for), or one with a
    family and no type;
  - a nested operator, or a ``containers`` entry, whose family is none of the seven
    (``TOPS:noise`` in the file) or whose type is empty (``TOP:`` in the file);
  - a top-level operator with no usable name (``op1``, of whatever type it states);
  - every node inside a component when ``meta.root_comp`` was not text;
  - an operator of another family that some operator names as its ``"parent"``: the
    ``.tox`` build wrote ``COMP:inSOP`` for an In SOP.

Ticket 143 adds ``"flags"`` that is no object (both tools ended in a Python error, the
build after it had written files) and the alias table's words for operators TouchDesigner
does not have.

The last test is the net under all of it: every node of every tracked design that a build
would write carries the token of an operator the KB knows.
"""
import asyncio
import contextlib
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

from core import design as reader  # noqa: E402
from core import design_parts, op_types  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

NOISE = {"name": "n1", "type": "TOP:noise"}


def _inside(node, **kw):
    """``node`` as the second operator of a component that is the design's first."""
    return {"operators": [{"name": "c", "type": "base", "family": "COMP",
                           "operators": [dict(NOISE), node], **kw}]}


def _deep(node):
    return {"operators": [dict(NOISE), {
        "name": "c", "type": "base", "family": "COMP", "operators": [
            {"name": "d", "type": "base", "family": "COMP", "operators": [node]}]}]}


def _in_entry(node):
    return {"containers": [{"name": "k", "operators": [node]}]}


def _as_entry(node):
    return {"containers": [{"operators": [dict(NOISE)], **node}]}


# (the design round a node, the place the sentence names)
NESTED = {
    "in a component": (_inside, "operators[0].operators[1]"),
    "two levels down": (_deep, "operators[1].operators[0].operators[0]"),
    "in a containers entry": (_in_entry, "containers[0].operators[0]"),
}
# A nested operator whose type nobody can judge, and what its sentence says
FAULTS = {
    "no type": ({"name": "x"}, "has no operator family"),
    "type is null": ({"name": "x", "type": None}, "has no operator family"),
    "type is empty": ({"name": "x", "type": ""}, "has no operator family"),
    "a family and no type": ({"name": "x", "family": "CHOP"}, "has no operator type"),
    "a family and an empty type": ({"name": "x", "type": " ", "family": "TOP"},
                                   "has no operator type"),
    "a colon and nothing after it": ({"name": "x", "type": "TOP:"}, "has no operator type"),
    "a family that is none": ({"name": "x", "type": "noise", "family": "TOPS"},
                              "'TOPS' is not an operator family"),
}
# The same for a containers entry; one that gives no type is a Container COMP
ENTRY_FAULTS = {k: v for k, v in FAULTS.items() if k not in ("no type", "a family and no type")}
FLAGS = {"a list": ["viewer"], "an empty list": [], "text": "viewer", "a number": 1,
         "true": True}


def _said(design) -> list:
    """The sentences the parts check gives, for both readings of the design."""
    toe = design_parts.settle(copy.deepcopy(design)).problems
    assert design_parts.settle(copy.deepcopy(design), as_tox=True).problems == toe
    return toe


def _refused(design) -> list:
    with pytest.raises(DesignError) as stop:
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    return list(stop.value.problems)


def _files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in Path(folder).rglob("*") if p.is_file())


def _class_build(tmp_path, design, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")


def _class_refusal(tmp_path, design, tox) -> str:
    with pytest.raises(ValueError) as stop:
        _class_build(tmp_path, design, tox)
    assert _files(tmp_path) == [], "refused before a file is written"
    return str(stop.value)


BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])


# ---------------------------------------------------------------------------
# The place of a node, as the design lists it
# ---------------------------------------------------------------------------

def test_a_place_names_the_lists_the_design_wrote():
    design = {
        "operators": [
            {"name": "a", "type": "TOP:noise"},
            {"name": "b", "type": "base", "family": "COMP", "operators": [{"name": "b0"}]},
            {"name": "c", "type": "base", "family": "COMP", "children": [{"name": "c0"}]},
            {"name": "d", "type": "base", "family": "COMP",
             "network": {"operators": [{"name": "d0"}], "containers": [{"name": "d1"}]}}],
        "containers": [{"name": "k", "containers": [{"name": "k0"}]}]}
    tree = reader.read(design)
    assert {node.name: tree.place_of(node) for node in tree.walk()} == {
        "a": "operators[0]", "b": "operators[1]", "b0": "operators[1].operators[0]",
        "c": "operators[2]", "c0": "operators[2].children[0]", "d": "operators[3]",
        "d0": "operators[3].network.operators[0]", "d1": "operators[3].network.containers[0]",
        "k": "containers[0]", "k0": "containers[0].containers[0]"}


def test_the_place_is_the_designs_own_when_a_component_is_described_twice():
    """``joined`` takes the entry ``b`` out of its list; ``k`` is still containers[1]."""
    design = {"operators": [{"name": "b", "type": "base", "family": "COMP"}],
              "containers": [{"name": "b", "operators": [{"name": "x"}]}, {"name": "k"}]}
    tree = reader.read(design)
    places = {node.name: tree.place_of(node) for node in tree.walk()}
    assert places == {"b": "operators[0]", "x": "containers[0].operators[0]",
                      "k": "containers[1]"}


# ---------------------------------------------------------------------------
# Without the KB: the parts check, the converter, the builder classes
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("where", list(NESTED))
@pytest.mark.parametrize("fault", list(FAULTS))
def test_a_nested_operator_whose_type_cannot_be_judged_is_named_with_its_place(fault, where):
    (node, says), (round_it, place) = FAULTS[fault], NESTED[where]
    said = _said(round_it(dict(node)))
    assert len(said) == 1, said
    assert said[0].startswith(f"{place} ('x')") and says in said[0], said
    assert "TOP:noise" in said[0], "the form to write"
    assert said[0] in _refused(round_it(dict(node)))


def test_the_sentence_for_no_type_is_the_top_levels():
    at_the_top = _refused({"operators": [{"name": "x"}]})
    nested = _said(_inside({"name": "x"}))
    assert [s.replace("operators[0].operators[1]", "operators[0]") for s in nested] == at_the_top
    at_the_top = _refused({"operators": [{"name": "x", "type": "noise", "family": "TOPS"}]})
    nested = _said(_inside({"name": "x", "type": "noise", "family": "TOPS"}))
    assert [s.replace("operators[0].operators[1]", "operators[0]") for s in nested] == at_the_top


@pytest.mark.parametrize("fault", list(ENTRY_FAULTS))
def test_a_containers_entry_whose_type_cannot_be_judged_is_named(fault):
    node, says = ENTRY_FAULTS[fault]
    says = "has no operator type" if "no operator family" in says else says
    said = _said(_as_entry(dict(node)))
    assert len(said) == 1 and said[0].startswith("containers[0] ('x')"), said
    assert says in said[0]
    assert said[0] in _refused(_as_entry(dict(node)))


@BOTH
@pytest.mark.parametrize("where", list(NESTED))
@pytest.mark.parametrize("fault", list(FAULTS))
def test_the_builder_stops_before_a_file_is_written(tmp_path, fault, where, tox):
    design = NESTED[where][0](dict(FAULTS[fault][0]))
    assert _class_refusal(tmp_path, design, tox) == " ".join(_said(design))


@pytest.mark.parametrize("node", [
    {"name": "x", "type": "noise"}, {"name": "x", "type": "noise", "family": ""},
    {"name": "x", "type": "TOP:noise"}, {"name": "x", "type": "noiseTOP"},
    {"name": "x", "type": "noise", "family": "TOP"}, {"name": "x", "palette": "bloom"},
    {"name": "x", "external_tox": "a.tox"}, {"name": "x", "externaltox": "a.tox"},
], ids=lambda n: json.dumps({k: v for k, v in n.items() if k != "name"}))
@pytest.mark.parametrize("where", list(NESTED))
def test_a_nested_operator_that_says_what_it_is_has_no_problem(node, where):
    assert _said(NESTED[where][0](dict(node))) == []


@pytest.mark.parametrize("entry", [{"name": "k"}, {"name": "k", "type": "geo"},
                                   {"name": "k", "type": "base", "family": "COMP"}],
                         ids=["no type", "geo", "base COMP"])
def test_a_containers_entry_with_no_type_is_a_container_comp(entry):
    assert _said(_as_entry(entry)) == []


# --- flags -----------------------------------------------------------------

FLAG_PLACES = {
    "at the top": (lambda node: {"operators": [node]}, "operators[0] ('x')"),
    "in a component": (_inside, "operators[0].operators[1] ('x')"),
    "a containers entry": (_as_entry, "containers[0] ('x')"),
    "a component with children": (lambda node: {"operators": [
        {**node, "type": "base", "family": "COMP", "operators": [dict(NOISE)]}]},
        "operators[0] ('x')"),
}


@pytest.mark.parametrize("where", list(FLAG_PLACES))
@pytest.mark.parametrize("kind", list(FLAGS))
def test_flags_that_are_no_object_are_named_with_their_place(kind, where):
    round_it, place = FLAG_PLACES[where]
    node = {"name": "x", "type": "geo", "flags": FLAGS[kind]} if where == "a containers entry" \
        else {"name": "x", "type": "noise", "family": "TOP", "flags": FLAGS[kind]}
    design = round_it(node)
    said = _said(design)
    assert len(said) == 1 and said[0].startswith(f'{place}: "flags" is '), said
    assert '"flags": {"viewer": true}' in said[0]
    assert said[0] in _refused(design)


@BOTH
@pytest.mark.parametrize("where", list(FLAG_PLACES))
def test_the_builder_stops_on_a_list_of_flags_before_a_file_is_written(tmp_path, where, tox):
    node = {"name": "x", "type": "geo" if where == "a containers entry" else "TOP:noise",
            "flags": ["viewer"]}
    design = FLAG_PLACES[where][0](node)
    assert '"flags" is a list' in _class_refusal(tmp_path, design, tox)


@BOTH
def test_flags_that_are_null_are_no_flags(tmp_path, tox):
    """The build has always taken ``"flags": null`` as none; td_validate ended in a
    Python error on it."""
    design = {"operators": [{**NOISE, "flags": None}]}
    assert _said(design) == []
    assert [o.flags.viewer for o in FormatConverter(registry=object()).from_builder(design).operators] == [False]
    _class_build(tmp_path, design, tox)


# --- the "parent" form -----------------------------------------------------

PARENT_IS_A_SOP = {"operators": [{"name": "in1", "type": "inSOP"},
                                 {"name": "n", "type": "TOP:noise", "parent": "in1"}]}


def test_a_parent_that_is_no_component_is_not_written_as_one(tmp_path):
    """The ``.tox`` build wrote ``COMP:inSOP`` for it. A ``.toe`` build reads no
    ``"parent"`` and writes an In SOP."""
    said = design_parts.settle(copy.deepcopy(PARENT_IS_A_SOP), as_tox=True).problems
    assert len(said) == 1 and said[0].startswith("operators[0] ('in1')"), said
    assert "SOP:in" in said[0] and "not a component" in said[0]
    assert design_parts.settle(copy.deepcopy(PARENT_IS_A_SOP)).problems == []
    assert said[0] in _refused(PARENT_IS_A_SOP)
    assert _class_refusal(tmp_path, PARENT_IS_A_SOP, True) == said[0]


@pytest.mark.parametrize("parent", [
    {"name": "g", "type": "base", "family": "COMP"}, {"name": "g", "type": "geometryCOMP"},
    {"name": "g", "type": "COMP:geo"}, None], ids=["base COMP", "geometryCOMP", "COMP:geo", "nobody"])
def test_a_parent_that_is_a_component_has_no_problem(parent):
    design = {"operators": ([parent] if parent else []) + [{**NOISE, "parent": "g"}]}
    assert design_parts.settle(copy.deepcopy(design), as_tox=True).problems == []


# --- meta.root_comp --------------------------------------------------------

@pytest.mark.parametrize("root", [None, 5, [], {}, True, "", " "], ids=repr)
def test_a_root_name_that_is_not_text_is_project1(root):
    design = {**_inside({"name": "x", "type": "TOP:noise"}), "meta": {"root_comp": root}}
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    assert network.metadata.root_comp == "project1"
    judged = FormatConverter(registry=object()).operator_types(copy.deepcopy(design))[1]
    assert "/project1/c/x" in [o["path"] for o in judged]


def test_a_top_level_operator_with_no_name_is_judged():
    design = {"operators": [dict(NOISE), {"type": "TOP:zzmade"}, {"type": "noise"}]}
    unreadable, judged = FormatConverter(registry=object()).operator_types(design)
    assert [(o["family"], o["type"], o["location"]) for o in judged] \
        == [("TOP", "noise", "operators[0]"), ("TOP", "zzmade", "operators[1]")]
    assert len(unreadable) == 1
    assert unreadable[0]["message"].startswith("operators[2] has no operator family")


# --- the alias table -------------------------------------------------------

GONE = ("blend_top", "level_chop", "math_sop", "cache_chop", "copy_dat", "convert_chop",
        "line_chop", "clip_top", "cross_sop", "grid_top", "pattern_top", "slope_sop",
        "blend_mat", "particlesgpu", "forcegpu", "pointrender")


def test_the_alias_table_names_no_operator_touchdesigner_lacks():
    assert [w for w in GONE if w in op_types.OP_TYPE_MAP] == []
    assert op_types.OP_TYPE_MAP["audioosc"] == "CHOP:audioosci"
    assert op_types.OP_TYPE_MAP["audiooscillator"] == "CHOP:audioosci"


@pytest.mark.parametrize("word", ["audioosc", "audiooscillator", "audiooscillatorCHOP",
                                  "CHOP:audiooscillator"])
def test_every_word_for_the_audio_oscillator_gets_its_token(word, monkeypatch):
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {
        ("CHOP", "audiooscillator"): "CHOP:audioosci", ("CHOP", "audioosci"): "CHOP:audioosci"})
    assert op_types.resolve(word) == "CHOP:audioosci"


@pytest.mark.requires_kb
def test_every_entry_of_the_alias_table_names_an_operator_of_the_kb():
    """Its token is a KB build token, or the type name of a KB operator that has none, so
    a new wrong word cannot be added unseen."""
    from paths import KB_OPERATORS
    ops = json.loads(Path(KB_OPERATORS).read_text(encoding="utf-8"))["operators"]
    tokens = {o["build_token"] for o in ops if o.get("build_token")}
    names = set()
    for o in ops:
        if not o.get("build_token"):
            family = str(o.get("family") or "").upper()
            word = op_types.alnum(o.get("name") or "")
            names.add(f"{family}:{word[:-len(family)] if word.endswith(family.lower()) else word}")
    wrong = {word: token for word, token in op_types.OP_TYPE_MAP.items()
             if token not in tokens and op_types.resolve(token) not in tokens
             and token.partition(":")[0] + ":" + op_types.alnum(token.partition(":")[2]) not in names}
    assert wrong == {}


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------

def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


@contextlib.contextmanager
def _no_collapse():
    """The collapse step needs TouchDesigner's file tool: a placeholder file stands in."""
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
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _build(server, folder, design, mode):
    folder.mkdir(parents=True, exist_ok=True)
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "network_design": copy.deepcopy(design), "project_name": "p",
            "output_dir": str(folder), "mode": mode}))[0].text)
    return answer, _files(folder)


# The designs of both tickets, and what both tools' answers have to name
TOOL_CASES = {
    **{f"{fault}, {where}": (NESTED[where][0](dict(FAULTS[fault][0])),
                             [NESTED[where][1], FAULTS[fault][1]])
       for fault in FAULTS for where in NESTED},
    **{f"a containers entry, {fault}": (_as_entry(dict(ENTRY_FAULTS[fault][0])),
                                        ["containers[0] ('x')"]) for fault in ENTRY_FAULTS},
    **{f"flags are a list, {where}": (
        FLAG_PLACES[where][0]({"name": "x", "flags": ["viewer"],
                               "type": "geo" if where == "a containers entry" else "TOP:noise"}),
        [FLAG_PLACES[where][1], '"flags" is a list']) for where in FLAG_PLACES},
    "root_comp is null and a made-up type inside": (
        {**_inside({"name": "x", "type": "TOP:zzmade"}), "meta": {"root_comp": None}},
        ["Operator type 'TOP:zzmade' does not exist"]),
    "root_comp is a list and a made-up type inside": (
        {**_inside({"name": "x", "type": "TOP:zzmade"}), "meta": {"root_comp": ["a"]}},
        ["Operator type 'TOP:zzmade' does not exist"]),
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", list(TOOL_CASES))
def test_both_tools_refuse_with_the_place_and_no_file(server, tmp_path, label):
    design, names = TOOL_CASES[label]
    verdict = _validate(server, design)
    assert verdict.get("valid") is False, verdict
    sentences = [e["message"] for e in verdict["errors"]]
    assert any(all(n in s for n in names) for s in sentences), sentences
    for mode in ("toe", "tox"):
        answer, files = _build(server, tmp_path / mode, design, mode)
        assert answer["status"] == "ERROR", answer
        assert all(n in answer["message"] for n in names), answer["message"]
        assert "internal error" not in answer["message"]
        assert files == []


@pytest.mark.requires_kb
def test_a_made_up_type_with_no_name_is_refused_by_the_build(server, tmp_path):
    """``project1/op1.n`` was written as ``TOP:zzmade``; td_validate named the missing name."""
    design = {"operators": [dict(NOISE), {"type": "TOP:zzmade"}]}
    assert _validate(server, design)["valid"] is False
    for mode in ("toe", "tox"):
        answer, files = _build(server, tmp_path / mode, design, mode)
        assert answer["status"] == "ERROR" and files == [], answer
        assert "Operator type 'TOP:zzmade' does not exist (operators[1].type)" \
            in answer["message"]
        assert answer["unknown_types"] == ["TOP:zzmade"]


@pytest.mark.requires_kb
def test_a_right_design_with_a_root_name_that_is_not_text_is_valid_and_built(server, tmp_path):
    design = {**_inside({"name": "x", "type": "TOP:noise"}), "meta": {"root_comp": None}}
    assert _validate(server, design)["valid"] is True
    for mode in ("toe", "tox"):
        answer, files = _build(server, tmp_path / mode, design, mode)
        assert answer["status"] == "SUCCESS", answer


@pytest.mark.requires_kb
def test_audioosc_builds_an_audio_oscillator(server, tmp_path):
    design = _inside({"name": "x", "type": "audioosc"})
    assert _validate(server, design)["valid"] is True
    answer, files = _build(server, tmp_path, design, "tox")
    assert answer["status"] == "SUCCESS", answer
    node = next(tmp_path.rglob("x.n"))
    assert node.read_text(encoding="utf-8").split("\n")[0].strip() == "CHOP:audioosci"


@pytest.mark.requires_kb
@pytest.mark.parametrize("word", GONE)
def test_a_word_the_table_lost_is_still_refused_by_name(server, tmp_path, word):
    design = _inside({"name": "x", "type": word})
    assert _validate(server, design)["valid"] is False
    answer, files = _build(server, tmp_path, design, "tox")
    assert answer["status"] == "ERROR" and files == [], answer
    assert word.split("_")[0] in answer["message"].lower()


# ---------------------------------------------------------------------------
# The net: no node reaches a file with a type nobody judged
# ---------------------------------------------------------------------------

def _tracked_designs():
    """(source, design) of every design the repository holds: the hand-written corpus,
    the replay traces, the stored builds, and the ones of this file."""
    scripts = str(_REPO_ROOT / "scripts/design_corpus")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import collect
    import handwritten
    for name, design in handwritten.designs().items():
        yield f"hand-written:{name}", design
    for source, _name, design in collect.rows_from_traces(_REPO_ROOT):
        yield source, design
    for source, _name, design in collect.rows_from_stored_builds(_REPO_ROOT):
        yield source, design
    for label, (design, _names) in TOOL_CASES.items():
        yield f"this file:{label}", design
    yield "this file:a parent that is a SOP", PARENT_IS_A_SOP


@pytest.mark.requires_kb
def test_no_node_of_a_design_that_builds_has_a_type_nobody_judged(server):
    """Every node the builder writes for a design neither tool refuses carries the token
    of an operator the KB knows. The nodes are read as each builder reads them, and
    ``written_token`` is the first line of the file it writes (the build checks that line
    itself, ticket 78), so no file is written here."""
    semantic = server._validator.semantic_validator
    known = {}

    def is_known(token):
        if token not in known:
            family, _, kind = token.partition(":")
            known[token] = bool(family and kind) and not semantic.type_errors([{
                "path": "/x", "name": "x", "family": family, "type": kind,
                "parameters": {}, "location": "/x"}])
        return known[token]

    built, unjudged = 0, []
    for source, design in _tracked_designs():
        if reader.wrapper_problems(design) or server._type_refusal(copy.deepcopy(design)):
            continue
        for as_tox in (False, True):
            parts = design_parts.settle(copy.deepcopy(design), as_tox=as_tox)
            if parts.problems:
                continue
            built += 1
            for node in parts.design.walk():
                if node.is_palette:       # its registry entry decides its type
                    continue
                token = design_parts.written_token(node)
                if not is_known(token):
                    unjudged.append((source, "tox" if as_tox else "toe", node.path, token))
    assert unjudged == []
    assert built > 500, "the net has to hold designs"
