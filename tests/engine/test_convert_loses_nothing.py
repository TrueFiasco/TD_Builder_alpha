"""Ticket 186: td_convert converts a design whole, or refuses it and names the parts.

The canonical form is a table of top-level operators (type, path, flags, position, the
values under ``params``) and the wires between them. Builder to canonical dropped every
other part of a design without a word, and the command line ended with 0: containers with
all inside them, ``parameters``, expressions, shader text, table rows.

Now ``FormatConverter.convert``, which the tool and the command line both ask, refuses such
a design in one answer that names each part with the nodes that have it and, where the
form has a place for it, how to write it there. What it refuses is everything it does not
carry, so a key the build learns later is refused too, and never dropped. td_validate reads
a design with the same class and is not touched.
"""
import asyncio
import contextlib
import copy
import io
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


FRAG = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"
INSIDE = {"operators": [_op("n1"), _op("out1", "out")],
          "connections": [{"from": "n1", "to": "out1"}]}

# A part of a design the conversion dropped -> (the design, what the refusal says of it).
# The first five are the rows of the ticket's table.
LOST = {
    "a value under parameters": (
        {"operators": [_op("t1", "text", parameters={"text": "hello"})]},
        ['"parameters" (t1)', '"params"']),
    "expressions of an operator": (
        {"operators": [_op("n1", expressions={"tx": "absTime.seconds"})]},
        ['"expressions" (n1)', '{"expr": "absTime.seconds"}']),
    "shader text": (
        {"operators": [_op("g1", "glsl", pixel_shader=FRAG)]}, ['"pixel_shader" (g1)']),
    "a container and what is inside it": (
        {"operators": [_op("n1")], "containers": [{"name": "c", **INSIDE}]},
        ['"containers" (c)']),
    "a wire out of a container": (
        {"operators": [_op("l1", "level")], "containers": [{"name": "c", **INSIDE}],
         "connections": [{"from": "c/out1", "to": "l1"}]}, ['"containers" (c)']),
    "operators inside a component": (
        {"operators": [_op("b1", "base", "COMP", **INSIDE)]},
        ['"operators" (b1)', '"connections" (b1)']),
    "operators under children": (
        {"operators": [_op("b1", "base", "COMP", children=[_op("n1")])]}, ['"children" (b1)']),
    "expressions listed apart": (
        {"operators": [_op("n1")], "expressions": [
            {"operator": "n1", "parameter": "tx", "expression": "absTime.seconds"}]},
        ['"expressions" of the design']),
    "rows listed apart": (
        {"operators": [_op("t", "table", "DAT")], "table_data": {"t": [["a"]]}},
        ['"table_data" of the design']),
    "text of a DAT": ({"operators": [_op("t", "text", "DAT", text="hi")]}, ['"text" (t)']),
    "a palette component": (
        {"operators": [{"name": "fx", "palette": "bloom"}]}, ['"palette" (fx)']),
    "a component file": (
        {"operators": [_op("fx", "base", "COMP", external_tox="fx.tox")]},
        ['"external_tox" (fx)']),
    "custom parameters": (
        {"operators": [_op("b1", "base", "COMP", customPars=[{"name": "Speed"}])]},
        ['"customPars" (b1)']),
    "the parent it is in": (
        {"operators": [_op("b1", "base", "COMP"), _op("n1", parent="b1")]}, ['"parent" (n1)']),
    "what is inside a component, in an entry that only names it": (
        {"operators": [_op("b2", "base", "COMP"), _op("n2")],
         "containers": [{"parent": "b2", "operators": [_op("n3")]}]}, ['"containers" (b2)']),
    "a position given as a list": (
        {"operators": [_op("n1", position=[200, 100])]},
        ['"position" (n1)', '{"tile": [200, 100]}']),
    "a flag the form is not given": (
        {"operators": [_op("n1", flags={"display": True, "viewer": True})]},
        ['"flags" viewer (n1)']),
    "linked files": ({"operators": [_op("n1")], "standalone": False},
                     ['"standalone" of the design']),
    "the project's name": ({"operators": [_op("n1")], "project": "show"},
                           ['"project" of the design', '"meta": {"project_name": "show"}']),
    "an operator with no type, which the build makes a null": (
        {"operators": [{"name": "g", "family": "TOP"}]}, ['the type (g)', '"type": "TOP:null"']),
    "a key nobody knows": ({"operators": [_op("n1", paramters={"seed": 2})]},
                           ['"paramters" (n1)']),
}
# Everything the form carries, and what only remarks on a design
WHOLE = {
    "meta": {"project_name": "show", "mode": "tox", "root_comp": "show"},
    "operators": [
        _op("n1", flags={"display": True, "bypass": True}, position={"tile": [200, 100, 130, 90]},
            params={"seed": 2, "tx": {"expr": "absTime.seconds"}, "type": {"raw": "Word"}}),
        _op("c1", "composite", params={"operand": "over"},
            inputs=[{"index": 1, "src": "n1"}], comment="a remark", role="mix"),
        {"name": "n2", "type": "TOP:noise", "text": "", "uniforms": [], "_seen": 1},
    ],
    "connections": [{"from": "n2", "to": "c1", "to_input": 0, "reason": "a remark"}],
    "containers": [], "notes": "why it is so",
}


def _tool(server, design, source="builder", target="canonical"):
    return json.loads(asyncio.run(server.call_tool("td_convert", {
        "network": copy.deepcopy(design), "source_layer": source,
        "target_layer": target}))[0].text)


def _command(tmp_path, monkeypatch, design, *more):
    """(exit code, stdout, stderr, whether it wrote its --output) of the command line."""
    from cli import td_convert
    given, out = tmp_path / "design.json", tmp_path / "out.json"
    given.write_text(json.dumps(design), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["td_convert", str(given), "--from", "builder",
                                      "--to", "canonical", *more])
    said, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(err):
        code = td_convert.main()
    return code, said.getvalue(), err.getvalue(), out.exists()


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(LOST))
def test_a_design_the_form_cannot_hold_is_refused_and_its_parts_named(server, case):
    design, words = LOST[case]
    given = copy.deepcopy(design)
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(design, "builder", "canonical")
    for word in words:
        assert word in str(refused.value)
    assert design == given
    answer = _tool(server, design)
    assert list(answer) == ["error"]
    assert answer["error"] == f"Conversion error: {refused.value}"


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(LOST)[:5])
def test_the_command_line_refuses_it_with_its_exit_code(case, tmp_path, monkeypatch):
    design, words = LOST[case]
    for more in ((), ("--output", str(tmp_path / "out.json"))):
        code, said, err, wrote = _command(tmp_path, monkeypatch, design, *more)
        assert (code, said, wrote) == (2, "", False)
        assert all(word in err for word in words)
        assert "Traceback" not in err       # a refusal, not a fault


@pytest.mark.requires_kb
def test_one_answer_names_every_part_with_the_nodes_that_have_it():
    many = [_op(f"n{i}", parameters={"seed": i}) for i in range(9)]
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(
            {"operators": many + [_op("g1", "glsl", pixel_shader=FRAG)],
             "containers": [{"name": "c", **INSIDE}]}, "builder", "canonical")
    said = str(refused.value)
    assert '"parameters" (n0, n1, n2, n3, n4 and 4 more)' in said
    assert '"pixel_shader" (g1)' in said and '"containers" (c)' in said
    # and nothing that is not lost: the type of a component is its file's business
    with pytest.raises(DesignError) as refused:
        FormatConverter().convert(LOST["a palette component"][0], "builder", "canonical")
    assert "the type" not in str(refused.value)


@pytest.mark.requires_kb
def test_a_design_the_form_holds_comes_back_whole(server):
    converter = FormatConverter()
    canonical = json.loads(json.dumps(converter.convert(WHOLE, "builder", "canonical")))
    back = json.loads(json.dumps(converter.convert(canonical, "canonical", "builder")))
    assert _tool(server, WHOLE) == canonical
    assert _tool(server, canonical, "canonical", "builder") == back
    assert back["meta"] == WHOLE["meta"]
    was, now = reader.read(WHOLE), reader.read(back)
    assert [(n.name, n.token, n.params) for n in now.walk()] == \
        [(n.name, n.token, n.params) for n in was.walk()]
    n1 = back["operators"][0]
    assert {k for k, v in n1["flags"].items() if v} == {"display", "bypass"}
    assert n1["position"]["tile"] == [200, 100, 130, 90]
    wires = [(c.source, c.target, c.target_input) for d in (WHOLE, back)
             for c in converter.from_builder(d).connections]
    assert sorted(wires[:2]) == sorted(wires[2:]) and len(wires) == 4
    # and what it gives back it takes again
    assert converter.convert(back, "builder", "canonical") == canonical


@pytest.mark.requires_kb
def test_a_design_converted_to_its_own_form_is_given_back_as_it_is(server):
    design = LOST["a container and what is inside it"][0]
    assert _tool(server, design, "builder", "builder") == design


@pytest.mark.requires_kb
def test_a_design_in_its_wrapper_is_judged_by_what_is_inside():
    converter = FormatConverter()
    assert converter.convert({"network_design": WHOLE}, "builder", "canonical") == \
        converter.convert(WHOLE, "builder", "canonical")
    with pytest.raises(DesignError, match='"parameters" \\(t1\\)'):
        converter.convert({"network_design": LOST["a value under parameters"][0]},
                          "builder", "canonical")
