"""Ticket 215: two designs that got a wrong answer from the type and wire checks.

**A node without a name that lists ``inputs``.** Its wire was read with no target, and both
tools' wire check ended in "AttributeError: 'NoneType' object has no attribute 'split'". The
node gets the sentence it gets without ``inputs``: the list makes no difference. An empty
name, ``null`` and a number are no name anywhere. A ``containers`` entry that leaves the key
out is called ``container`` (tickets 78 and 153): with ``inputs`` too, and its wire is built,
also into a palette component, which td_validate refused at the top level.

**A word of the alias table with its family.** ``{"type": "audioosc"}`` in a component is
the Audio Oscillator CHOP, and with ``"family": "CHOP"`` beside it both tools refused it:
the type check judged the word as written. 110 of the table's 189 words were like that.
Written as ``"CHOP:audioosc"`` or ``"audiooscCHOP"`` the builder had no token for it either.
Another family than the table's stays refused, and so does a word the table does not hold.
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

from core import design_parts, node_layout, op_types, wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


# ---------------------------------------------------------------------------
# A node without a name, with inputs
# ---------------------------------------------------------------------------
SOURCE = _op("s")
NO_NAME = {"no key": {}, "empty": {"name": ""}, "slash": {"name": "/"}, "null": {"name": None},
           "a number": {"name": 5}, "true": {"name": True}, "a list": {"name": ["x"]}}
INPUTS = {"a name": ["s"], "an object": [{"src": "s", "index": 0}], "a free place": [None, "s"],
          "two": ["s", "s"], "no such source": ["nowhere"]}
OPERATOR = {"type": "level", "family": "TOP"}
PALETTE = {"palette": "bloom"}
BOX = {"operators": [_op("in1", "in"), _op("out1", "out", inputs=["in1"])]}
ENTRIES = {"with operators": BOX, "palette": PALETTE}


def _top(node):
    return {"operators": [dict(SOURCE), node], "connections": []}, "operators[1]"


def _in_component(node):
    return ({"operators": [_op("c", "base", "COMP", operators=[dict(SOURCE), node])]},
            "operators[0].operators[1]")


def _entry(node):
    return {"operators": [dict(SOURCE)], "containers": [node]}, "containers[0]"


def _entry_in_an_entry(node):
    return ({"operators": [], "containers": [
        {"name": "c", "operators": [dict(SOURCE)], "containers": [node]}]},
        "containers[0].containers[0]")


OPERATOR_PLACES = {"top": _top, "in a component": _in_component}
ENTRY_PLACES = {"entry": _entry, "entry in an entry": _entry_in_an_entry}


def _nameless():
    """label -> (the design, the sentence it gets)."""
    out = {}
    for what, node in (("operator", OPERATOR), ("palette", PALETTE), ("base", {
            "type": "base", "family": "COMP", **BOX})):
        for name, given in NO_NAME.items():
            for where, put in OPERATOR_PLACES.items():
                design, place = put({**given, **node, "inputs": ["s"]})
                out[f"{what}, {name}, {where}"] = design, design_parts.no_name(place)
    for name, given in NO_NAME.items():
        if given:       # an entry without the key is called "container"
            for where, put in ENTRY_PLACES.items():
                design, place = put({**given, **BOX, "inputs": ["s"]})
                out[f"container, {name}, {where}"] = design, design_parts.no_name(place)
    for form, items in INPUTS.items():
        design, place = _top({"type": "composite", "family": "TOP", "inputs": items})
        out[f"operator, inputs with {form}"] = design, design_parts.no_name(place)
    return out


NAMELESS = _nameless()


def _without_inputs(design):
    if isinstance(design, dict):
        return {k: _without_inputs(v) for k, v in design.items() if k != "inputs"}
    return [_without_inputs(v) for v in design] if isinstance(design, list) else design


@pytest.mark.parametrize("label", list(NAMELESS))
def test_the_wire_check_reads_a_node_without_a_name(label):
    wires.design_wire_problems(copy.deepcopy(NAMELESS[label][0]))


@pytest.mark.parametrize("label", list(NAMELESS))
def test_the_converter_gives_the_sentence_for_a_node_without_a_name(label):
    design, sentence = NAMELESS[label]
    with pytest.raises(DesignError) as refused:
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    assert sentence in str(refused.value)
    assert "NoneType" not in str(refused.value) and "'None'" not in str(refused.value)


def test_the_sentence_for_inputs_that_are_no_list_names_the_place():
    """It said: wired into 'None'."""
    design, _ = _top({**OPERATOR, "inputs": "s"})
    said, = wires.design_wire_problems(design)
    assert "wired into 'operators[1]'" in said, said


@pytest.mark.parametrize("where", list(ENTRY_PLACES))
def test_an_entry_without_a_name_is_wired_as_container(where):
    bare, _ = ENTRY_PLACES[where]({**BOX, "inputs": ["s"]})
    named, _ = ENTRY_PLACES[where]({"name": "container", **BOX, "inputs": ["s"]})
    assert wires.design_wire_problems(bare) == wires.design_wire_problems(named) == []
    wrong, _ = ENTRY_PLACES[where]({**BOX, "inputs": ["s", "s"]})
    named, _ = ENTRY_PLACES[where]({"name": "container", **BOX, "inputs": ["s", "s"]})
    said = wires.design_wire_problems(wrong)
    assert said and said == wires.design_wire_problems(named)


# ---------------------------------------------------------------------------
# A word of the alias table, with its family: the token
# ---------------------------------------------------------------------------
WORDS = list(op_types.OP_TYPE_MAP)


def _family(word):
    return op_types.OP_TYPE_MAP[word].partition(":")[0]


def _spelled(word):
    """The ways a design gives a word its family: (type, family)."""
    family = _family(word)
    ways = {"field": (word, family), "field, small": (word, family.lower()),
            "prefix": (f"{family}:{word}", None), "prefix and field": (f"{family}:{word}", family)}
    if not word.lower().endswith(family.lower()):
        ways.update({"ending": (word + family, None), "ending and field": (word + family, family),
                     "prefix and ending": (f"{family}:{word}{family}", None)})
    return ways


WRONG_FAMILY = [("audioosc", "TOP"), ("glsl_top", "MAT"), ("null_chop", "TOP"),
                ("choptotop", "CHOP"), ("midiIn", "DAT"), ("createtable", "TOP")]
NOT_IN_THE_TABLE = [("glslMulti", "TOP"), ("Noise", "TOP"), ("nosuch", "TOP")]


@pytest.fixture()
def no_kb(monkeypatch):
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {})


def _one_token(word):
    want = op_types.resolve(word)
    assert want.partition(":")[0] == _family(word)
    got = {way: op_types.resolve(kind, "", family) for way, (kind, family) in _spelled(word).items()}
    assert set(got.values()) == {want}, got


@pytest.mark.parametrize("word", WORDS)
def test_a_word_gets_one_token_with_and_without_its_family_and_no_kb(no_kb, word):
    _one_token(word)


@pytest.mark.requires_kb
@pytest.mark.parametrize("word", WORDS)
def test_a_word_gets_one_token_with_and_without_its_family(word):
    _one_token(word)


@pytest.mark.requires_kb
def test_a_word_that_is_a_name_of_the_kb_stays_as_the_design_wrote_it():
    """``audiodevicein`` is a word of the table and a name td_validate knows: what it
    reports and td_convert hands on is the design's own word, as before."""
    from core.operator_registry import OperatorFamily, OperatorRegistry
    from paths import KB_OPERATORS
    known = OperatorRegistry(KB_OPERATORS).validate_operator_type
    kept = []
    for word in WORDS:
        family, kind = node_layout.split_family({"type": word, "family": _family(word)})
        assert known(OperatorFamily(family), kind), (word, kind)
        if known(OperatorFamily(_family(word)), word):
            assert (family, kind) == (_family(word), word)
            kept.append(word)
    assert {"audiodevicein", "composite", "geometry", "noise"} <= set(kept) < set(WORDS)
    assert node_layout.split_family({"type": "audioosc", "family": "chop"}) == ("CHOP", "audioosci")


@pytest.mark.parametrize("word", ["composite", "audiodevicein", "audioosc", "glsl_top"])
def test_without_the_kb_the_type_check_reads_the_word_as_written(no_kb, word):
    """Nothing says then which words the operator list at hand holds: ``composite`` is one
    of a list without build tokens, ``comp`` is not."""
    assert node_layout.split_family({"type": word, "family": _family(word)}) \
        == (_family(word), word)


@pytest.mark.parametrize("word, family", WRONG_FAMILY + NOT_IN_THE_TABLE)
def test_no_other_word_and_no_other_family_is_read_as_an_alias(word, family):
    assert node_layout.split_family({"type": word, "family": family}) == (family, word)
    assert node_layout.split_family({"type": f"{family}:{word}"}) == (family, word)


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def server():
    sys.path.insert(0, str(_REPO_ROOT / "MCP" / "server_core"))
    import mcp_server
    return mcp_server


def _validate(server, design):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design)}))[0].text)


@contextlib.contextmanager
def _no_collapse():
    """A placeholder stands in for the file TouchDesigner's own tool packs."""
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
    """(the answer, {path below the project: the file's text})."""
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "design": copy.deepcopy(design), "project_name": "p", "output_dir": str(folder),
            "mode": mode}))[0].text)
    files = {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8", errors="replace")
             for p in Path(folder).rglob("*") if p.is_file()}
    return answer, files


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(NAMELESS))
def test_both_tools_say_that_the_node_has_no_name(server, tmp_path, label, mode):
    design, sentence = NAMELESS[label]
    verdict = _validate(server, design)
    assert verdict["valid"] is False and "error" not in verdict, verdict
    said = [e["message"] for e in verdict["errors"]]
    assert said[0] == sentence and "Error" not in " ".join(said), said
    if "no such source" not in label:
        assert said == [e["message"] for e in _validate(server, _without_inputs(design))["errors"]]
    answer, files = _build(server, tmp_path, design, mode)
    assert answer["status"] == "ERROR" and answer["message"] == sentence, answer
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("what", list(ENTRIES))
@pytest.mark.parametrize("where", list(ENTRY_PLACES))
def test_an_entry_without_a_name_builds_with_its_wire(server, tmp_path, where, what, mode):
    built, verdicts = {}, []
    for label, name in (("bare", {}), ("named", {"name": "container"})):
        design, _ = ENTRY_PLACES[where]({**name, **ENTRIES[what], "inputs": ["s"]})
        verdict = _validate(server, design)
        assert verdict["valid"] is True, verdict
        verdicts.append([verdict["errors"], verdict["warnings"]])
        answer, built[label] = _build(server, tmp_path / label, design, mode)
        assert answer["status"] == "SUCCESS", answer
    assert verdicts[0] == verdicts[1]
    assert built["bare"].keys() == built["named"].keys()
    network = [t for p, t in built["bare"].items() if p.endswith("/container.network")]
    assert len(network) == 1 and "compinputs" in network[0], sorted(built["bare"])
    changed = [p for p in built["bare"] if built["bare"][p] != built["named"][p]]
    assert [p for p in changed if p.endswith((".n", ".network", ".parm", ".toc"))] == []


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("name", [["x"], {"a": 1}], ids=["a list", "an object"])
def test_a_name_that_is_a_list_or_an_object_is_no_name_without_inputs_too(
        server, tmp_path, name, mode):
    """The .tox build of a top-level operator ended in "unhashable type"."""
    design, place = _top({**OPERATOR, "name": name})
    assert [e["message"] for e in _validate(server, design)["errors"]] == [design_parts.no_name(place)]
    answer, files = _build(server, tmp_path, design, mode)
    assert answer["message"] == design_parts.no_name(place) and files == {}, answer


def _all_words(way, nested):
    """One design with every word of the table that can be spelled this way."""
    nodes = []
    for at, word in enumerate(WORDS):
        if way in _spelled(word):
            kind, family = _spelled(word)[way]
            nodes.append({"name": f"n{at}", "type": kind, **({"family": family} if family else {})})
    return {"operators": [_op("box", "base", "COMP", operators=nodes)] if nested else nodes}


@pytest.mark.requires_kb
@pytest.mark.parametrize("nested", [False, True], ids=["top", "in a component"])
@pytest.mark.parametrize("way", ["field", "field, small", "prefix", "prefix and field", "ending",
                                 "ending and field", "prefix and ending"])
def test_both_tools_take_every_word_with_its_family(server, way, nested):
    design = _all_words(way, nested)
    assert server._type_refusal(copy.deepcopy(design)) is None
    verdict = _validate(server, design)
    assert verdict["valid"] is True, verdict.get("errors") or verdict


@pytest.mark.requires_kb
def test_a_word_without_its_family_is_taken_in_a_component_as_before(server):
    nodes = [{"name": f"n{at}", "type": word} for at, word in enumerate(WORDS)]
    design = {"operators": [_op("box", "base", "COMP", operators=nodes)]}
    assert server._type_refusal(copy.deepcopy(design)) is None
    assert _validate(server, design)["valid"] is True


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("nested", [False, True], ids=["top", "in a component"])
def test_the_file_says_audio_oscillator_however_it_is_spelled(server, tmp_path, nested, mode):
    nodes = [{"name": f"n{at}", "type": kind, **({"family": family} if family else {})}
             for at, (kind, family) in enumerate(_spelled("audioosc").values())]
    design = {"operators": [_op("box", "base", "COMP", operators=nodes)] if nested else nodes}
    answer, files = _build(server, tmp_path, design, mode)
    assert answer["status"] == "SUCCESS", answer
    first = {p.rpartition("/")[2]: t.splitlines()[0] for p, t in files.items() if p.endswith(".n")}
    assert {n: t for n, t in first.items() if n.startswith("n") and n[1].isdigit()} \
        == {f"n{at}.n": "CHOP:audioosci" for at in range(len(nodes))}


@pytest.mark.requires_kb
@pytest.mark.parametrize("nested", [False, True], ids=["top", "in a component"])
@pytest.mark.parametrize("word, family", WRONG_FAMILY + NOT_IN_THE_TABLE)
def test_both_tools_refuse_the_wrong_family_by_the_design_s_own_word(
        server, tmp_path, word, family, nested):
    node = _op("x", word, family)
    design = {"operators": [_op("box", "base", "COMP", operators=[node])] if nested else [node]}
    assert _validate(server, design)["valid"] is False
    answer, files = _build(server, tmp_path, design, "tox")
    assert answer["status"] == "ERROR" and files == {}
    assert f"Operator type '{family}:{word}' does not exist" in answer["message"], answer


@pytest.mark.requires_kb
def test_the_parameters_of_such_a_word_are_looked_up(server):
    """The type is known, so its parameters are too: a made-up one is named."""
    right = {"operators": [_op("a", "audioosc", "CHOP", params={"frequency": 220})]}
    assert _validate(server, right)["valid"] is True
    wrong = _validate(server, {"operators": [
        _op("a", "audioosc", "CHOP", params={"nosuchparameter": 1})]})
    assert "nosuchparameter" in json.dumps(wrong), wrong
