"""Ticket 151: a design inside a wrapper is read whole by both tools, or refused by both.

``td_build_project`` takes a design as ``network_design`` and the builders take the
design out of a ``{"network_design": {...}}`` wrapper, so a design given twice wrapped
that way has always been built. ``td_validate`` (``FormatConverter.from_builder``) read
``operators``, ``containers`` and ``connections`` from the object it was handed: on the
wrapper it found none, and only the type check looked inside. A wire the build refuses,
rows given twice or two operators of one name were valid there.

A design wrapped in any other key (``"network"``, the name of td_validate's own
argument, or ``"design"``) was valid for td_validate and built with SUCCESS: an empty
project, and no word about the design that was lost.

Now ``core/design.py`` says what the design is (``network_of``) and what of a wrapper
no build would read (``wrapper_problems``); both builders and ``from_builder`` ask it:

  - a design in ``network_design`` is the design, for both tools;
  - a design part beside ``network_design`` (``operators``, ``table_data``, ...) is
    refused: only what is inside would be built;
  - ``network_design`` that is no object is refused with a sentence;
  - an object that holds none of ``operators``, ``containers``, ``connections`` is
    refused, and the sentence names the key the design is inside when there is one.
    ``{"operators": []}`` is an empty design and stays valid.

The tests through the tools need the KB (both tools ask the operator registry); the
reader, the converter's sentence and the builder classes are tried without it.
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
from core.format_converter import DesignError, FormatConverter  # noqa: E402


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _table(name="t", **kw):
    return _op(name, "table", "DAT", **kw)


def _two_in():
    return {"name": "b", "type": "base", "family": "COMP",
            "operators": [_op("in1", "in"), _op("in2", "in")]}


SOUND = {"operators": [_op("a"), _op("b", "level")], "connections": [{"from": "a", "to": "b"}]}

# The rows of the ticket's first table, and what else a design can get wrong at its top
TABLE_1 = {
    "a sound design": SOUND,
    "a wire to an operator that does not exist":
        {"operators": [_op("a")], "connections": [{"from": "a", "to": "nosuch"}]},
    "rows given twice, different":
        {"operators": [_table(rows=[["a"]])], "table_data": {"t": [["b"]]}},
    "two operators of one name": {"operators": [_op("a"), _op("a")]},
    "a wire into a component with two In ops":
        {"operators": [_op("a"), _two_in()], "connections": [{"from": "a", "to": "b"}]},
    "an operator with no name": {"operators": [{"type": "noise", "family": "TOP"}]},
    "a made-up type": {"operators": [_op("a", "nosuch")]},
    "a made-up parameter": {"operators": [_op("a", params={"nosuchpar": 1})]},
    "a table with its rows in table_data":
        {"operators": [_table()], "table_data": {"t": [["a", "b"], ["1", "2"]]}},
    "a component with children":
        {"operators": [{"name": "c", "type": "base", "family": "COMP",
                        "operators": [_op("n1"), _op("n2", "level")],
                        "connections": [{"from": "n1", "to": "n2"}]}]},
}
ROWS = list(TABLE_1)
WRAPS = {
    "in network_design": lambda d: {"network_design": d},
    "in network_design twice": lambda d: {"network_design": {"network_design": d}},
    "in network_design beside notes": lambda d: {"network_design": d, "notes": "why it is so"},
}
# Keys neither tool reads; "network" is the name of td_validate's own argument
NOT_READ = ["network", "design", "td_network"]
# A design part beside the wrapper: only what is inside "network_design" would be built
BESIDE = {
    "operators": [_op("z", "null")],
    "containers": [{"name": "box", "operators": [_op("z", "null")]}],
    "connections": [{"from": "a", "to": "b"}],
    "table_data": {"t": [["a", "b"]]},
    "expressions": [{"operator": "a", "parameter": "seed", "expression": "absTime.frame"}],
}
NO_OBJECT = {"a list": [_op("a")], "text": "noise", "a number": 5, "nothing": None}
# An object that lists nothing to build and is no wrapper
LISTS_NOTHING = {
    "only a project name": {"project": "p"},
    "only meta": {"meta": {"project_name": "p"}},
    "only table_data": {"table_data": {"t": [["a"]]}},
}
EMPTY_AND_MEANT = [{"operators": []}, {"containers": []}, {"connections": []},
                   {"operators": [], "connections": []}]


# ---------------------------------------------------------------------------
# The reader: what the design is, and what of a wrapper no build would read
# ---------------------------------------------------------------------------

def test_the_design_is_what_network_design_holds_however_often_it_is_wrapped():
    assert reader.network_of(SOUND) is SOUND
    assert reader.network_of({"network_design": SOUND}) is SOUND
    assert reader.network_of({"network_design": {"network_design": SOUND}}) is SOUND
    assert reader.network_of({"network_design": SOUND, "notes": "x"}) is SOUND


@pytest.mark.parametrize("value", list(NO_OBJECT.values()), ids=list(NO_OBJECT))
def test_network_design_that_is_no_object_is_not_taken_for_the_design(value):
    design = {"network_design": value}
    assert reader.network_of(design) is design


@pytest.mark.parametrize("wrap", list(WRAPS))
def test_a_design_in_network_design_has_no_wrapper_problem(wrap):
    assert reader.wrapper_problems(WRAPS[wrap](SOUND)) == []
    assert reader.wrapper_problems(SOUND) == []


@pytest.mark.parametrize("design", EMPTY_AND_MEANT, ids=lambda d: "+".join(d))
def test_an_empty_design_that_is_meant_has_no_wrapper_problem(design):
    assert reader.wrapper_problems(design) == []
    assert reader.wrapper_problems({"network_design": design}) == []


@pytest.mark.parametrize("key", NOT_READ)
def test_a_design_inside_a_key_no_tool_reads_is_named_by_that_key(key):
    problems = reader.wrapper_problems({key: SOUND})
    assert len(problems) == 1 and f'"{key}"' in problems[0], problems
    assert "nothing of it would be built" in problems[0]
    # ... and one level down, inside network_design
    problems = reader.wrapper_problems({"network_design": {key: SOUND}})
    assert len(problems) == 1 and f'"{key}"' in problems[0], problems


@pytest.mark.parametrize("label", list(LISTS_NOTHING))
def test_an_object_that_lists_nothing_to_build_is_a_problem(label):
    design = LISTS_NOTHING[label]
    problems = reader.wrapper_problems(design)
    assert len(problems) == 1, problems
    assert 'lists no "operators", "containers" or "connections"' in problems[0]
    assert all(f'"{key}"' in problems[0] for key in design)


def test_an_empty_object_is_a_problem():
    problems = reader.wrapper_problems({})
    assert len(problems) == 1 and "it is empty" in problems[0], problems


@pytest.mark.parametrize("key", list(BESIDE))
def test_a_design_part_beside_network_design_is_a_problem(key):
    problems = reader.wrapper_problems({"network_design": SOUND, key: BESIDE[key]})
    assert len(problems) == 1, problems
    assert f'"{key}" beside "network_design"' in problems[0]
    assert "would not be built" in problems[0]


@pytest.mark.parametrize("key", list(BESIDE))
def test_an_empty_part_beside_network_design_is_no_problem(key):
    empty = type(BESIDE[key])()
    assert reader.wrapper_problems({"network_design": SOUND, key: empty}) == []


@pytest.mark.parametrize("label", list(NO_OBJECT))
def test_network_design_that_is_no_object_is_a_problem(label):
    problems = reader.wrapper_problems({"network_design": NO_OBJECT[label]})
    assert len(problems) == 1, problems
    assert problems[0].startswith('"network_design" must be an object')


def test_what_is_no_object_at_all_is_left_to_the_caller():
    for design in (None, [], "noise", 5):
        assert reader.wrapper_problems(design) == []


# ---------------------------------------------------------------------------
# The converter td_validate reads a design with, without the KB
# ---------------------------------------------------------------------------

def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _refused(design):
    with pytest.raises(DesignError) as stop:
        _converted(design)
    return list(stop.value.problems)


@pytest.mark.parametrize("wrap", list(WRAPS))
def test_the_converter_reads_the_operators_and_wires_of_a_wrapped_design(wrap):
    plain, wrapped = _converted(SOUND), _converted(WRAPS[wrap](SOUND))
    assert [o.path for o in wrapped.operators] == [o.path for o in plain.operators] != []
    assert [(c.source, c.target) for c in wrapped.connections] \
        == [(c.source, c.target) for c in plain.connections] != []


@pytest.mark.parametrize("wrap", list(WRAPS))
@pytest.mark.parametrize("row", ["rows given twice, different", "two operators of one name",
                                 "a wire into a component with two In ops",
                                 "an operator with no name"])
def test_the_converter_refuses_a_wrapped_design_in_the_sentences_of_the_design_itself(row, wrap):
    assert _refused(WRAPS[wrap](TABLE_1[row])) == _refused(TABLE_1[row]) != []


@pytest.mark.parametrize("key", NOT_READ)
def test_the_converter_refuses_a_design_inside_a_key_no_tool_reads(key):
    assert _refused({key: SOUND}) == reader.wrapper_problems({key: SOUND})


@pytest.mark.parametrize("key", list(BESIDE))
def test_the_converter_refuses_a_design_part_beside_network_design(key):
    design = {"network_design": SOUND, key: BESIDE[key]}
    assert _refused(design) == reader.wrapper_problems(design)


@pytest.mark.parametrize("design", EMPTY_AND_MEANT, ids=lambda d: "+".join(d))
def test_the_converter_takes_an_empty_design_that_is_meant(design):
    assert _converted(design).operators == []


# ---------------------------------------------------------------------------
# The builder classes, without the KB
# ---------------------------------------------------------------------------

def _builder(tmp_path, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    if tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda name: None
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b._collapse = lambda name: None
    return b


def _class_build(tmp_path, design, tox):
    b = _builder(tmp_path, tox)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return _files(tmp_path)


def _files(folder):
    """Every file below ``folder`` by its path, with its bytes."""
    folder = Path(folder)
    return {str(p.relative_to(folder)).replace("\\", "/"): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _class_refusal(tmp_path, design, tox) -> str:
    with pytest.raises(ValueError) as stop:
        _class_build(tmp_path, design, tox)
    assert _files(tmp_path) == {}, "refused before a file is written"
    return str(stop.value)


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("wrap", list(WRAPS))
@pytest.mark.parametrize("row", ["a sound design", "a table with its rows in table_data",
                                 "a component with children"])
def test_the_builder_writes_a_wrapped_design_as_the_design_itself(tmp_path, row, wrap, tox):
    plain = _class_build(tmp_path / "plain", TABLE_1[row], tox)
    wrapped = _class_build(tmp_path / "wrapped", WRAPS[wrap](TABLE_1[row]), tox)
    assert wrapped == plain
    assert any(name.endswith(".n") for name in plain)


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("key", NOT_READ)
def test_the_builder_refuses_a_design_inside_a_key_no_tool_reads(tmp_path, key, tox):
    assert _class_refusal(tmp_path, {key: SOUND}, tox) \
        == " ".join(reader.wrapper_problems({key: SOUND}))


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("key", list(BESIDE))
def test_the_builder_refuses_a_design_part_beside_network_design(tmp_path, key, tox):
    design = {"network_design": SOUND, key: BESIDE[key]}
    assert _class_refusal(tmp_path, design, tox) == " ".join(reader.wrapper_problems(design))


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("label", list(NO_OBJECT))
def test_the_builder_refuses_network_design_that_is_no_object(tmp_path, label, tox):
    design = {"network_design": NO_OBJECT[label]}
    assert _class_refusal(tmp_path, design, tox) == " ".join(reader.wrapper_problems(design))


@pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
@pytest.mark.parametrize("design", EMPTY_AND_MEANT, ids=lambda d: "+".join(d))
def test_the_builder_builds_an_empty_design_that_is_meant(tmp_path, design, tox):
    files = _class_build(tmp_path, design, tox)
    assert any(name.endswith(".n") for name in files)


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------

def _validate(server, design, **more):
    return json.loads(asyncio.run(server.call_tool(
        "td_validate", {"network": copy.deepcopy(design), **more}))[0].text)


@contextlib.contextmanager
def _no_collapse():
    """The collapse step needs TouchDesigner's file tool: a placeholder file stands in,
    so these tests run where TouchDesigner is not installed."""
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


def _build(server, folder, design, mode, route="network_design", **more):
    """(td_build_project's answer without the paths it names, the files it left)."""
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            route: copy.deepcopy(design), "project_name": "p",
            "output_dir": str(folder), "mode": mode, **more}))[0].text)
    said = {k: v for k, v in answer.items()
            if k in ("status", "message", "operators", "connections", "warnings")}
    return said, _files(folder)


BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
BOTH_ROUTES = pytest.mark.parametrize("route", ["network_design", "design"])


@pytest.mark.requires_kb
@pytest.mark.parametrize("wrap", list(WRAPS))
@pytest.mark.parametrize("row", ROWS)
def test_td_validate_answers_for_a_wrapped_design_as_for_the_design_itself(server, row, wrap):
    """The ticket's first table, and the rows beside it: the same verdict, the same
    sentences, the same places."""
    assert _validate(server, WRAPS[wrap](TABLE_1[row])) == _validate(server, TABLE_1[row])


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("wrap", list(WRAPS))
@pytest.mark.parametrize("row", ROWS)
def test_the_build_tool_answers_for_a_wrapped_design_as_for_the_design_itself(
        server, tmp_path, row, wrap, route, mode):
    plain = _build(server, tmp_path / "plain", TABLE_1[row], mode, route)
    wrapped = _build(server, tmp_path / "wrapped", WRAPS[wrap](TABLE_1[row]), mode, route)
    assert wrapped == plain


@pytest.mark.requires_kb
@pytest.mark.parametrize("wrap", list(WRAPS))
@pytest.mark.parametrize("row", ["a wire to an operator that does not exist",
                                 "rows given twice, different", "two operators of one name",
                                 "a wire into a component with two In ops", "a made-up type"])
def test_what_the_build_refuses_in_a_wrapped_design_td_validate_refuses_too(
        server, tmp_path, row, wrap):
    design = WRAPS[wrap](TABLE_1[row])
    said, files = _build(server, tmp_path, design, "toe")
    assert said["status"] == "ERROR", said
    assert _validate(server, design)["valid"] is False


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("key", NOT_READ)
def test_a_design_inside_a_key_no_tool_reads_is_refused_by_both_tools(
        server, tmp_path, key, route, mode):
    design = {key: SOUND}
    sentence = reader.wrapper_problems(design)[0]
    verdict = _validate(server, design)
    assert verdict["valid"] is False
    assert [e["message"] for e in verdict["errors"]] == [sentence]
    said, files = _build(server, tmp_path, design, mode, route)
    assert said["status"] == "ERROR" and said["message"] == sentence, said
    assert files == {}, "refused before a file is written"


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("key", NOT_READ)
def test_the_wrapper_is_refused_before_the_rows_of_the_argument_are_looked_at(
        server, tmp_path, key, mode):
    """One sentence from both tools, whatever else is wrong: the rows of the argument
    name a table that the tools cannot see either."""
    design, rows = {key: {"operators": [_table()]}}, {"t": [["a"]]}
    sentence = reader.wrapper_problems(design)[0]
    assert [e["message"] for e in _validate(server, design, table_data=rows)["errors"]] \
        == [sentence]
    said, files = _build(server, tmp_path, design, mode, table_data=rows)
    assert said["status"] == "ERROR" and said["message"] == sentence, said
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("label", list(LISTS_NOTHING))
def test_an_object_that_lists_nothing_to_build_is_refused_by_both_tools(
        server, tmp_path, label, route, mode):
    design = LISTS_NOTHING[label]
    sentence = reader.wrapper_problems(design)[0]
    assert [e["message"] for e in _validate(server, design)["errors"]] == [sentence]
    said, files = _build(server, tmp_path, design, mode, route)
    assert said["status"] == "ERROR" and said["message"] == sentence, said
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("key", list(BESIDE))
def test_a_design_part_beside_network_design_is_refused_by_both_tools(
        server, tmp_path, key, route, mode):
    inner = {"operators": [_op("a"), _op("b", "level"), _table()]}
    design = {"network_design": inner, key: BESIDE[key]}
    sentence = reader.wrapper_problems(design)[0]
    assert [e["message"] for e in _validate(server, design)["errors"]] == [sentence]
    said, files = _build(server, tmp_path, design, mode, route)
    assert said["status"] == "ERROR" and said["message"] == sentence, said
    assert files == {}


def _call(server, folder, mode, **arguments):
    """The build tool called with exactly these arguments, a design among them or not."""
    with _no_collapse():
        answer = json.loads(asyncio.run(server.call_tool("td_build_project", {
            "project_name": "p", "output_dir": str(folder), "mode": mode, **arguments}))[0].text)
    return answer, _files(folder)


# A call that gives the build tool no design, and what its answer has to name
NO_DESIGN = {
    "nothing at all": ({}, []),
    "design is empty": ({"design": {}}, []),
    "network_design is empty": ({"network_design": {}}, []),
    "design is null": ({"design": None}, []),
    "under network, the name of td_validate's argument": ({"network": SOUND}, ['"network"']),
    "its lists as arguments of their own": (dict(SOUND), ['"operators"', '"connections"']),
    "only the rows of a table": ({"table_data": {"t": [["a"]]}}, []),
}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(NO_DESIGN))
def test_a_call_that_gives_no_design_is_refused(server, tmp_path, label, mode):
    """SUCCESS with ``"operators": 0`` and a file of 190 bytes, whatever the call held."""
    arguments, named = NO_DESIGN[label]
    answer, files = _call(server, tmp_path, mode, **copy.deepcopy(arguments))
    assert answer["status"] == "ERROR", answer
    assert "no design" in answer["message"] and '"network_design"' in answer["message"]
    for name in named:
        assert name in answer["message"], answer["message"]
    assert files == {}


@pytest.mark.requires_kb
@pytest.mark.parametrize("arguments", [{}, {"network": SOUND}, {"network_design": {"network": SOUND}}],
                         ids=["no design", "under network", "wrapped in network"])
def test_an_async_build_of_no_design_is_refused_at_once(server, tmp_path, arguments):
    answer, files = _call(server, tmp_path, "tox", async_build=True, **copy.deepcopy(arguments))
    assert answer["status"] == "ERROR" and "job_id" not in answer, answer
    assert files == {}


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_the_wrapper_is_judged_before_the_types_inside_it(server, tmp_path, mode):
    """The first sentence is one for both tools."""
    design = {"network_design": TABLE_1["a made-up type"], "operators": [_op("z")]}
    sentence = reader.wrapper_problems(design)[0]
    assert [e["message"] for e in _validate(server, design)["errors"]] == [sentence]
    said, files = _build(server, tmp_path, design, mode)
    assert said["status"] == "ERROR" and said["message"] == sentence, said
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("label", list(NO_OBJECT))
def test_network_design_that_is_no_object_is_refused_by_both_tools(
        server, tmp_path, label, route, mode):
    design = {"network_design": NO_OBJECT[label]}
    sentence = reader.wrapper_problems(design)[0]
    assert [e["message"] for e in _validate(server, design)["errors"]] == [sentence]
    said, files = _build(server, tmp_path, design, mode, route)
    assert said["status"] == "ERROR" and said["message"] == sentence, said
    assert "internal error" not in said["message"]
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("design", EMPTY_AND_MEANT, ids=lambda d: "+".join(d))
def test_an_empty_design_that_is_meant_is_valid_and_built(server, tmp_path, design, route, mode):
    assert _validate(server, design)["valid"] is True
    said, files = _build(server, tmp_path, design, mode, route)
    assert said["status"] == "SUCCESS" and said["operators"] == 0, said


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("wrap", list(WRAPS))
def test_the_rows_of_the_table_data_argument_reach_a_wrapped_design(
        server, tmp_path, wrap, route, mode):
    """They were put on the wrapper, where no builder looks: SUCCESS, an empty table."""
    design, rows = {"operators": [_table()]}, {"t": [["a", "b"], ["1", "2"]]}
    plain = _build(server, tmp_path / "plain", design, mode, route, table_data=rows)
    wrapped = _build(server, tmp_path / "wrapped", WRAPS[wrap](design), mode, route,
                     table_data=rows)
    assert wrapped == plain
    assert plain[0]["status"] == "SUCCESS"
    assert [name for name in plain[1] if name.endswith(".table")], "the rows are written"
    assert _validate(server, WRAPS[wrap](design), table_data=rows) \
        == _validate(server, design, table_data=rows)


@pytest.mark.requires_kb
@pytest.mark.parametrize("wrap", list(WRAPS))
def test_rows_given_twice_by_the_argument_and_a_wrapped_design_are_refused(
        server, tmp_path, wrap):
    design = WRAPS[wrap]({"operators": [_table()], "table_data": {"t": [["a"]]}})
    verdict = _validate(server, design, table_data={"t": [["b"]]})
    assert verdict["valid"] is False and "twice" in verdict["errors"][0]["message"]
    said, files = _build(server, tmp_path, design, "toe", table_data={"t": [["b"]]})
    assert said["status"] == "ERROR" and said["message"] == verdict["errors"][0]["message"]
    assert files == {}


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", ["an empty object", "a wrapper with nothing in it",
                                   "a key no tool reads", "a made-up type in such a key"])
def test_the_command_line_refuses_in_the_words_of_the_tool(server, tmp_path, label):
    """The offline command line asks ``type_refusal`` and then ``run_build`` (ticket 111)."""
    import design_build
    design = {"an empty object": {}, "a wrapper with nothing in it": {"network_design": {}},
              "a key no tool reads": {"network": {"operators": [_table()]}},
              "a made-up type in such a key": {"network": {"operators": [
                  {"name": "x", "type": "TOP:zzmade"}]}}}[label]
    tool = json.loads(asyncio.run(server.call_tool("td_build_project", {
        "design": copy.deepcopy(design), "project_name": "p", "output_dir": str(tmp_path)}))[0].text)
    line = design_build.type_refusal(design, server._converter, server._validator) or asyncio.run(
        design_build.run_build(None, copy.deepcopy(design), None, "p", str(tmp_path), "tox"))
    assert tool["status"] == "ERROR" and line == {k: tool[k] for k in line}, (tool, line)
    assert list(tmp_path.iterdir()) == []
