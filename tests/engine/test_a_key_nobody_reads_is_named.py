"""Ticket 164: a key at the top of a design that nothing reads is named, never dropped.

``{"operator": [...]}`` in place of ``"operators"`` was a design without operators: the
build answered SUCCESS and wrote an empty project. Ticket 151 closed that for an object
with none of ``operators``, ``containers`` and ``connections``. An empty list beside the
misspelt key (``{"connections": [], "network": {...}}``) switched its refusal off, and
``{"operators": [...], "connection": [...]}`` lost its wires without a word.

Now ``core/design.py`` holds the keys that are read at the top of a design (``TOP_KEYS``)
and both tools ask it:

  - a design that lists no operator and no container beside such a key is refused, in the
    sentence of ticket 151 with the key and the one meant (``wrapper_problems``);
  - a design with operators is built as before, and ``warnings`` name the key
    (``unread_notes``), in td_validate, in a build and through the command line;
  - ``operators``, ``containers`` or ``connections`` given to td_build_project as arguments
    of their own beside a design are named in its answer.

``{"operators": []}`` stays valid, alone and beside ``meta`` or a remark.

Together with ticket 207: a list given as ``null`` is not given, so it does not hide the
misspelt one either; and a ``palette`` key at the top is refused in its own sentence, first
and alone, and is not named again as a key nothing reads.
"""
import asyncio
import contextlib
import copy
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

TOOLS = _REPO_ROOT / "Tools" / "offline Builder tools"


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


OPS = [_op("a"), _op("b", "level")]
WIRES = [{"from": "a", "to": "b"}]
BOX = [{"name": "box", "operators": [_op("n1")]}]
SOUND = {"operators": OPS, "connections": WIRES}

# label -> (a design that lists nothing to build, the key nothing reads, the key meant)
LOST = {
    "operator": ({"operator": OPS}, "operator", "operators"),
    "Operators": ({"Operators": OPS}, "Operators", "operators"),
    "operator beside its wires": ({"operator": OPS, "connections": WIRES},
                                  "operator", "operators"),
    "operator beside empty operators": ({"operators": [], "operator": OPS},
                                        "operator", "operators"),
    "operator beside null operators": ({"operators": None, "operator": OPS},
                                       "operator", "operators"),
    "container": ({"container": BOX}, "container", "containers"),
    "container beside empty lists": ({"operators": [], "connections": [], "container": BOX},
                                     "container", "containers"),
    "connection": ({"connection": WIRES}, "connection", "connections"),
    "connection beside empty operators": ({"operators": [], "connection": WIRES},
                                          "connection", "connections"),
    # no misspelling of a list, but what it holds says which one is meant
    "ops": ({"ops": OPS}, "ops", "operators"),
    "children beside empty containers": ({"containers": [], "children": OPS},
                                         "children", "operators"),
    "links beside empty operators": ({"operators": [], "links": WIRES}, "links", "connections"),
}
# An empty list beside a design in another key (review finding 72)
INSIDE = {
    "network beside empty connections": ({"connections": [], "network": SOUND}, "network"),
    "network beside three empty lists": (
        {"operators": [], "containers": [], "connections": [], "network": SOUND}, "network"),
    "network beside three null lists": (
        {"operators": None, "containers": None, "connections": None, "network": SOUND},
        "network"),
    "design beside empty operators": ({"operators": [], "design": SOUND}, "design"),
    "design beside meta": ({"operators": [], "meta": {}, "design": SOUND}, "design"),
}
REFUSED = {**{k: v[0] for k, v in LOST.items()}, **{k: v[0] for k, v in INSIDE.items()}}
WRAPPED = {"itself": lambda d: d, "in network_design": lambda d: {"network_design": d}}

# Meant to be empty: nothing in them is lost
EMPTY_AND_MEANT = {
    "operators": {"operators": []},
    "all three lists": {"operators": [], "containers": [], "connections": []},
    "beside meta": {"operators": [], "meta": {"project_name": "p"}},
    "beside a project name": {"operators": [], "project": "p"},
    "beside standalone": {"operators": [], "standalone": False},
    "beside a remark": {"operators": [], "description": "nothing yet"},
    "beside notes that are a list": {"operators": [], "notes": [{"name": "x"}]},
    "beside a private key": {"operators": [], "_source": {"operators": OPS}},
    "beside the name of its form": {"operators": [], "format_layer": "builder"},
}

# label -> (a design that has operators, the key nothing reads, the key meant or None)
NAMED = {
    "connection": ({"operators": OPS, "connection": WIRES}, "connection", "connections"),
    "connection beside null containers": (
        {"operators": OPS, "containers": None, "connection": WIRES}, "connection", "connections"),
    "connection beside null connections": (
        {"operators": OPS, "connections": None, "connection": WIRES}, "connection", "connections"),
    "Connections": ({"operators": OPS, "Connections": WIRES}, "Connections", "connections"),
    "wires": ({"operators": OPS, "wires": WIRES}, "wires", "connections"),
    "container": ({**SOUND, "container": BOX}, "container", "containers"),
    "operator beside containers": ({"containers": BOX, "operator": OPS}, "operator", "operators"),
    "children": ({**SOUND, "children": [_op("c")]}, "children", "operators"),
    "tabledata": ({"operators": [_op("t", "table", "DAT")], "tabledata": {"t": [["x"]]}},
                  "tabledata", "table_data"),
    "a key of another tool": ({**SOUND, "mode": "toe"}, "mode", None),
    "a second design": ({**SOUND, "network": {"operators": [_op("c")]}}, "network", None),
}


# "palette" at the top, where only an operator can have one, beside a misspelt key: label ->
# (the design, the misspelt keys ``unread_notes`` still names)
PALETTE = {
    "beside connection": ({"operators": OPS, "palette": "bloom", "connection": WIRES},
                          ['"connection"']),
    "beside operator, nothing else": ({"palette": "bloom", "operator": OPS}, ['"operator"']),
    "beside operator and empty operators": (
        {"operators": [], "palette": "bloom", "operator": OPS}, ['"operator"']),
    "beside operator and null operators": (
        {"operators": None, "palette": "bloom", "operator": OPS}, ['"operator"']),
    "alone with operators": ({"operators": OPS, "palette": "bloom"}, []),
    "beside a type that does not exist": (
        {"operators": [_op("a", "nosuch")], "palette": "bloom"}, []),
}


def _names(sentence, key, meant):
    assert f'"{key}"' in sentence, sentence
    if meant is None:
        assert "did you mean" not in sentence, sentence
    else:
        assert f'"{key}" (did you mean "{meant}"?)' in sentence, sentence


def _without(design, key):
    return {k: v for k, v in design.items() if k != key}


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(LOST))
def test_a_misspelt_list_in_a_design_with_nothing_else_is_a_problem(label, wrap):
    design, key, meant = LOST[label]
    problems = reader.wrapper_problems(WRAPPED[wrap](design))
    assert len(problems) == 1, problems
    assert "nothing would be built" in problems[0]
    _names(problems[0], key, meant)


@pytest.mark.parametrize("label", ["operator", "container", "ops",
                                   "children beside empty containers"])
def test_an_empty_list_beside_the_key_changes_nothing_in_the_sentence(label):
    """One sentence, ticket 151's, whether an empty list stands beside the key or not."""
    design, key, _meant = LOST[label]
    bare = {key: design[key]}
    assert reader.wrapper_problems(bare) \
        == reader.wrapper_problems({"operators": [], "containers": [], "connections": [], **bare})
    assert 'lists no "operators", "containers" or "connections"' \
        in reader.wrapper_problems(bare)[0]


def test_the_sentence_does_not_deny_the_wires_a_design_lists():
    problem = reader.wrapper_problems({"operator": OPS, "connections": WIRES})[0]
    assert 'lists no "operators" or "containers" (it holds "operator", "connections")' in problem


@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(INSIDE))
def test_an_empty_list_does_not_hide_a_design_in_another_key(label, wrap):
    """Review finding 72: valid, and SUCCESS with 0 operators."""
    design, key = INSIDE[label]
    assert reader.wrapper_problems(WRAPPED[wrap](design)) \
        == reader.wrapper_problems({key: SOUND}) != []


@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(EMPTY_AND_MEANT))
def test_a_design_that_is_meant_to_be_empty_has_no_problem_and_no_note(label, wrap):
    design = WRAPPED[wrap](EMPTY_AND_MEANT[label])
    assert reader.wrapper_problems(design) == []
    assert reader.unread_notes(design) == []


@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(NAMED))
def test_a_design_with_operators_has_a_note_and_no_problem(label, wrap):
    design, key, meant = NAMED[label]
    assert reader.wrapper_problems(WRAPPED[wrap](design)) == []
    notes = reader.unread_notes(WRAPPED[wrap](design))
    assert len(notes) == 1, notes
    _names(notes[0], key, meant)


def test_a_null_list_is_said_to_be_null_and_an_empty_one_is_not_held():
    """The sentence of ticket 207 (``"operators": null``) with the key meant of this one."""
    said = reader.wrapper_problems({"operators": None, "containers": [], "operator": OPS})[0]
    assert '(it holds "operators": null, "operator")' in said, said
    assert '"operator" (did you mean "operators"?)' in said, said


@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(PALETTE))
def test_palette_at_the_top_is_refused_first_and_named_once(label, wrap):
    design, misspelt = PALETTE[label]
    assert reader.wrapper_problems(WRAPPED[wrap](design)) == [reader.PALETTE_AT_THE_TOP]
    notes = reader.unread_notes(WRAPPED[wrap](design))
    assert "palette" not in " ".join(notes), notes
    assert len(notes) == bool(misspelt) and all(key in notes[0] for key in misspelt), notes


def test_palette_is_never_the_key_meant():
    """It would be refused: the operator takes it, not the design."""
    note, = reader.unread_notes({**SOUND, "pallete": "bloom"})
    assert '"pallete"' in note and "did you mean" not in note, note


def test_every_unread_key_is_in_the_one_note():
    note, = reader.unread_notes({**SOUND, "connection": WIRES, "layers": 3, "container": BOX})
    for key in ('"connection"', '"layers"', '"container"'):
        assert key in note, note


def test_no_note_for_what_is_read_or_only_remarks():
    everything = {key: "x" for key in reader.TOP_KEYS + reader.REMARK_KEYS}
    assert reader.unread_notes({**everything, "_mine": 1, **SOUND}) == []


def test_keys_beside_network_design_are_named_too():
    """Only what is inside is read. A design part there is refused (ticket 151)."""
    note, = reader.unread_notes({"network_design": SOUND, "connection": WIRES,
                                 "standalone": False, "notes": "why", "operators": []})
    assert '"connection"' in note and '"standalone"' in note and '"network_design"' in note
    assert "notes" not in note and '"operators"' not in note


def test_what_is_no_design_has_no_note():
    for design in (None, [], "noise", 5, {}):
        assert reader.unread_notes(design) == []


def test_the_known_keys_are_the_ones_the_code_reads():
    """One list, in the reader: a key that a reader or a builder starts to take has to be in
    it, and a key nothing takes any more has to leave it."""
    files = ["MCP/engine/core/design.py", "MCP/engine/core/design_parts.py",
             "MCP/engine/core/format_converter.py", "MCP/engine/core/node_layout.py",
             "MCP/engine/core/wires.py", "MCP/engine/core/unused_stages.py",
             "MCP/server_core/design_build.py",
             "MCP/server_core/meta_agentic/execution/toe_builder_bridge.py",
             "MCP/server_core/meta_agentic/execution/tox_builder.py"]
    read = re.compile(r"\b(?:network|design|builder_json|network_design)\.get\(\s*\"(\w+)\"")
    found = {key for name in files
             for key in read.findall((_REPO_ROOT / name).read_text(encoding="utf-8"))}
    # "format_layer" tells a parsed file from a design (``is_parsed_file``, ticket 185)
    assert reader.is_parsed_file({"format_layer": "lossless"})
    assert found - {"network_design"} | {"format_layer"} == set(reader.TOP_KEYS)


# ---------------------------------------------------------------------------
# The converter td_validate reads a design with, without the KB
# ---------------------------------------------------------------------------

def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


@pytest.mark.parametrize("label", list(REFUSED))
def test_the_converter_refuses_a_design_whose_only_content_is_not_read(label):
    with pytest.raises(DesignError) as stop:
        _converted(REFUSED[label])
    assert list(stop.value.problems) == reader.wrapper_problems(REFUSED[label])


@pytest.mark.parametrize("label", list(NAMED))
def test_the_converter_hands_the_note_on(label):
    design = NAMED[label][0]
    assert _converted(design).unread_key_findings == reader.unread_notes(design) != []


@pytest.mark.parametrize("label", list(EMPTY_AND_MEANT))
def test_the_converter_takes_a_design_that_is_meant_to_be_empty(label):
    network = _converted(EMPTY_AND_MEANT[label])
    assert network.operators == [] and network.unread_key_findings == []


# ---------------------------------------------------------------------------
# The builder classes, without the KB
# ---------------------------------------------------------------------------
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
BOTH_ROUTES = pytest.mark.parametrize("route", ["network_design", "design"])


def _files(folder):
    folder = Path(folder)
    return {str(p.relative_to(folder)).replace("\\", "/"): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _class_build(folder, design, mode):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    design = copy.deepcopy(design)
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(design, "p")
    else:
        b = ToeBuilderBridge(str(folder), verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(design, "p")
    return b


@BOTH_MODES
@pytest.mark.parametrize("label", list(REFUSED))
def test_the_builder_refuses_before_a_file_is_written(tmp_path, label, mode):
    with pytest.raises(ValueError) as stop:
        _class_build(tmp_path, REFUSED[label], mode)
    assert str(stop.value) == reader.wrapper_problems(REFUSED[label])[0]
    assert _files(tmp_path) == {}


@BOTH_MODES
@pytest.mark.parametrize("label", list(NAMED))
def test_the_builder_writes_the_same_files_and_names_the_key(tmp_path, label, mode):
    design, key, _meant = NAMED[label]
    plain = _class_build(tmp_path / "plain", _without(design, key), mode)
    named = _class_build(tmp_path / "named", design, mode)
    assert _files(tmp_path / "named") == _files(tmp_path / "plain") != {}
    assert named.build_warnings == reader.unread_notes(design) + plain.build_warnings


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------

def _validate(server, design, **more):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design), **more}))[0].text)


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


def _build(server, folder, mode, **arguments):
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "p", "output_dir": str(folder), "mode": mode,
            **copy.deepcopy(arguments)}))[0].text)
    return answer, _files(folder)


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(REFUSED))
def test_both_tools_refuse_in_one_sentence(server, tmp_path, label, wrap, route, mode):
    design = WRAPPED[wrap](REFUSED[label])
    sentence, = reader.wrapper_problems(design)
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    assert [e["message"] for e in verdict["errors"]] == [sentence]
    answer, files = _build(server, tmp_path, mode, **{route: design})
    assert answer["status"] == "ERROR" and answer["message"] == sentence, answer
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(NAMED))
def test_both_tools_say_what_was_not_read(server, tmp_path, label, wrap, route, mode):
    design = WRAPPED[wrap](NAMED[label][0])
    note, = reader.unread_notes(design)
    verdict = _validate(server, design)
    assert verdict["valid"] is True, verdict
    assert [w["message"] for w in verdict["warnings"]].count(note) == 1, verdict
    answer, _ = _build(server, tmp_path, mode, **{route: design})
    assert answer["status"] == "SUCCESS", answer
    assert answer["warnings"].count(note) == 1, answer


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
def test_both_tools_name_a_key_beside_the_wrapper(server, tmp_path, route, mode):
    design = {"network_design": {"operators": OPS}, "connection": WIRES}
    note, = reader.unread_notes(design)
    assert note in [w["message"] for w in _validate(server, design)["warnings"]]
    answer, _ = _build(server, tmp_path, mode, **{route: design})
    assert answer["status"] == "SUCCESS" and answer["warnings"].count(note) == 1, answer


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
def test_a_build_that_fails_for_what_was_not_read_says_so(server, tmp_path, route, mode):
    """The wire's end is in ``container``: the refusal alone sends the reader to the wire."""
    design = {"operators": OPS, "container": BOX,
              "connections": [{"from": "a", "to": "box"}]}
    answer, _ = _build(server, tmp_path, mode, **{route: design})
    assert answer["status"] == "ERROR" and "box" in answer["message"], answer
    assert answer["warnings"] == reader.unread_notes(design), answer


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("label", list(EMPTY_AND_MEANT))
def test_a_design_that_is_meant_to_be_empty_stays_valid_and_is_built(
        server, tmp_path, label, route, mode):
    design = EMPTY_AND_MEANT[label]
    verdict = _validate(server, design)
    assert verdict["valid"] is True and verdict["warnings"] == [], verdict
    answer, _ = _build(server, tmp_path, mode, **{route: design})
    assert answer["status"] == "SUCCESS" and answer["operators"] == 0, answer
    assert "warnings" not in answer, answer


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("wrap", list(WRAPPED))
@pytest.mark.parametrize("label", list(PALETTE))
def test_both_tools_give_the_palette_sentence_first_and_alone(
        server, tmp_path, label, wrap, route, mode):
    design = WRAPPED[wrap](PALETTE[label][0])
    verdict = _validate(server, design)
    assert verdict["valid"] is False and verdict["warnings"] == [], verdict
    assert [e["message"] for e in verdict["errors"]] == [reader.PALETTE_AT_THE_TOP]
    answer, files = _build(server, tmp_path, mode, **{route: design})
    assert answer["status"] == "ERROR" and answer["message"] == reader.PALETTE_AT_THE_TOP, answer
    assert "warnings" not in answer and files == {}, answer


# ---------------------------------------------------------------------------
# The lists as arguments of their own
# ---------------------------------------------------------------------------
LOOSE = {
    "operators and connections": {"operators": [_op("x")], "connections": WIRES},
    "containers": {"containers": BOX},
    "connections": {"connections": WIRES},
}


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("label", list(LOOSE))
def test_lists_given_as_arguments_beside_a_design_are_named(server, tmp_path, label, route, mode):
    """SUCCESS with one operator, and no word about the others (review finding 72)."""
    answer, _ = _build(server, tmp_path, mode, **{route: {"operators": [_op("a")]}},
                       **LOOSE[label])
    assert answer["status"] == "SUCCESS" and answer["operators"] == 1, answer
    said, = [w for w in answer["warnings"] if "argument" in w]
    assert f'"{route}"' in said, said
    for key in ("operators", "containers", "connections"):
        assert (f'"{key}"' in said) is (key in LOOSE[label]), said


@pytest.mark.requires_kb
def test_empty_lists_given_as_arguments_lose_nothing(server, tmp_path):
    answer, _ = _build(server, tmp_path, "tox", design={"operators": [_op("a")]},
                       operators=[], connections=[])
    assert answer["status"] == "SUCCESS" and "warnings" not in answer, answer


@pytest.mark.requires_kb
def test_a_background_build_names_them_in_its_result(server, tmp_path):
    design = {"operators": OPS, "connection": WIRES}
    with _no_collapse():
        started = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "design": copy.deepcopy(design), "operators": [_op("x")], "project_name": "p",
            "output_dir": str(tmp_path), "mode": "tox", "async_build": True}))[0].text)
        for _ in range(600):
            job = json.loads(asyncio.run(server.call_tool(
                "td_build_status", {"job_id": started["job_id"]}))[0].text)
            if job["status"] != "running":
                break
            time.sleep(0.1)
    assert job["status"] == "done" and job["result"]["status"] == "SUCCESS", job
    warnings = job["result"]["warnings"]
    assert reader.unread_notes(design)[0] in warnings, warnings
    assert any("argument" in w and '"operators"' in w for w in warnings), warnings


# ---------------------------------------------------------------------------
# Through the command line, started as a user starts it
# ---------------------------------------------------------------------------

def _launch(tmp_path, env, program, design, *options):
    source = tmp_path / "design.json"
    source.write_text(json.dumps(design), encoding="utf-8")
    env = {k: v for k, v in env.items() if k != "TD_BUILDER_ROOT"}
    done = subprocess.run([sys.executable, str(TOOLS / program), str(source), *options],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env, timeout=600)
    return done.returncode, json.loads(done.stdout)


@pytest.mark.requires_kb
@pytest.mark.parametrize("design", [
    {"network": SOUND},                                  # ticket 151's wrapper
    {"network_design": SOUND, "operators": [_op("z")]},  # ... and a part beside it
    LOST["operator"][0], LOST["container"][0], LOST["connection"][0],
    INSIDE["network beside empty connections"][0],
], ids=["network", "beside network_design", "operator", "container", "connection",
        "network beside empty connections"])
@pytest.mark.ahead(job=lambda folder, env, design: _launch(
    folder, env, "td_build.py", design, "-o", str(folder / "out" / "p.toe")))
def test_the_command_line_refuses_in_the_sentence_of_the_tools(tmp_path, ahead, design):
    code, answer = ahead
    assert code == 1 and answer["status"] == "ERROR"
    assert answer["message"] == reader.wrapper_problems(design)[0]
    assert _files(tmp_path / "out") == {}


@pytest.mark.requires_kb
@pytest.mark.ahead(job=lambda folder, env: (
    _launch(folder, env, "td_validate.py", NAMED["connection"][0], "--json"),
    _launch(folder, env, "td_build.py", NAMED["connection"][0], "-o",
            str(folder / "out" / "p.toe"))))
def test_the_command_lines_say_what_was_not_read(ahead):
    note, = reader.unread_notes(NAMED["connection"][0])
    (code, verdict), (_code, answer) = ahead
    assert code == 0 and note in [w["message"] for w in verdict["warnings"]], verdict
    # packing needs TouchDesigner's own tool: with or without it the answer has the note
    assert note in answer["warnings"], answer
