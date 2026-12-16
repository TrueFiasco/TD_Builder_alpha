"""Offline unit tests: the number in a wire decides which input it goes to.

The builder used to ignore it. `{"from": "a", "to": "c", "to_input": 1}` and
`{"from": "b", "to": "c", "to_input": 0}` into a Composite TOP were written as 0=a, 1=b
(swapped, SUCCESS, no warning) while td_validate read the numbers; a lone wire to input 1
landed on input 0; wires spelled `{source, target}` (which td_validate accepts) were not
written at all while the answer still counted them.

TouchDesigner stores the number itself: a `.n` file's `inputs` block holds rows
`<input number>\\t<source>` and gaps are real (saved files hold only `1\\t<source>`). Wires
without numbers keep their order of appearance, byte for byte. The rules live in
engine/core/wires.py, which td_validate shares (parity: tests/engine/test_wire_numbers_parity.py).

No knowledge base needed: designs carry no parameter values.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402


def _op(name, typ="TOP:constant", **extra):
    return {"name": name, "type": typ, **extra}


def _three(conns, **c_extra):
    return {"operators": [_op("a"), _op("b"), _op("c", "TOP:composite", **c_extra)],
            "connections": conns}


_LAST = []  # the bridge of the last _build (its wires_written)


def _build(tmp_path: Path, design: dict, name="wn") -> Path:
    b = ToeBuilderBridge(tmp_path, verbose=False)
    b.build_from_design(design, name)
    d = tmp_path / f"{name}.toe.dir" / "project1"
    assert d.exists()
    _LAST[:] = [b]
    return d


def _rows(n_file: Path) -> str:
    """The body of a .n file's inputs block ('' when it has none)."""
    m = re.search(r"^inputs\n\{\n(.*?)^\}", n_file.read_text(encoding="utf-8"), re.S | re.M)
    return m.group(1) if m else ""


def _refused(tmp_path, design, *phrases):
    with pytest.raises(ValueError) as ei:
        ToeBuilderBridge(tmp_path, verbose=False).build_from_design(design, "wn")
    for p in phrases:
        assert p in str(ei.value), str(ei.value)
    return str(ei.value)


# ---------------------------------------------------------------------------
# the measured cases
# ---------------------------------------------------------------------------

def test_reversed_numbers_are_written_reversed(tmp_path):
    d = _build(tmp_path, _three([{"from": "a", "to": "c", "to_input": 1},
                                 {"from": "b", "to": "c", "to_input": 0}]))
    assert _rows(d / "c.n") == "0\tb\n1\ta\n"


def test_lone_wire_to_input_one_leaves_a_gap(tmp_path):
    d = _build(tmp_path, _three([{"from": "a", "to": "c", "to_input": 1}]))
    assert _rows(d / "c.n") == "1\ta\n"  # TD's own saves carry such gaps


def test_source_target_spelling_is_built_and_counted(tmp_path):
    d = _build(tmp_path, _three([{"source": "a", "target": "c"},
                                 {"source": "b", "target": "c", "target_input": 0}]))
    assert _rows(d / "c.n") == "0\tb\n1\ta\n"
    assert _LAST[0].wires_written == 2


@pytest.mark.parametrize("key", ["to_input", "target_input", "index", "input_index"])
def test_every_accepted_number_spelling(tmp_path, key):
    d = _build(tmp_path, _three([{"from": "a", "to": "c", key: "2"}]))
    assert _rows(d / "c.n") == "2\ta\n"  # digit strings count (agent traces send "0")


def test_in_suffix_on_an_ordinary_operator_is_the_number(tmp_path):
    d = _build(tmp_path, _three([{"from": "b", "to": "c/in2"}, {"from": "a", "to": "c/in1"}]))
    assert _rows(d / "c.n") == "0\ta\n1\tb\n"


# ---------------------------------------------------------------------------
# without numbers: exactly as before
# ---------------------------------------------------------------------------

def test_no_numbers_keeps_order_of_appearance(tmp_path):
    d = _build(tmp_path, _three([{"from": "b", "to": "c"}, {"from": "a", "to": "c"},
                                 {"from": "a", "to": "c"}]))
    assert _rows(d / "c.n") == "0\tb\n1\ta\n2\ta\n"


def test_unnumbered_wires_fill_the_free_inputs_in_order(tmp_path):
    d = _build(tmp_path, {
        "operators": [_op("a"), _op("b"), _op("c2"), _op("c", "TOP:composite")],
        "connections": [{"from": "a", "to": "c"}, {"from": "b", "to": "c", "to_input": 0},
                        {"from": "c2", "to": "c"}]})
    assert _rows(d / "c.n") == "0\tb\n1\ta\n2\tc2\n"


# ---------------------------------------------------------------------------
# refusals
# ---------------------------------------------------------------------------

def test_two_wires_on_one_input_are_refused(tmp_path):
    _refused(tmp_path, _three([{"from": "a", "to": "c", "to_input": 0},
                               {"from": "b", "to": "c", "index": 0}]),
             "Input 0 of 'c' is wired 2 times", "an input takes one wire")


@pytest.mark.parametrize("value", [-1, 1.5, "one", True, [1]])
def test_a_number_that_is_not_whole_or_is_negative_is_refused(tmp_path, value):
    _refused(tmp_path, _three([{"from": "a", "to": "c", "to_input": value}]),
             '"to_input" must be a whole number 0 or more')


def test_disagreeing_spellings_are_refused(tmp_path):
    _refused(tmp_path, _three([{"from": "a", "to": "c", "to_input": 0, "index": 1}]),
             "gives the input number twice")
    _refused(tmp_path, _three([{"from": "b", "to": "c/in2", "to_input": 0}]),
             "'in2' is input 1 but the wire also asks for input 0")
    _refused(tmp_path, _three([{"from": "a", "to": "c/in0"}]), "counts from 1")


def test_an_output_number_other_than_zero_is_refused(tmp_path):
    _refused(tmp_path, _three([{"from": "a", "to": "c", "from_output": 1}]),
             "no output number", '"from": "comp1/out2"')
    d = _build(tmp_path, _three([{"from": "a", "to": "c", "source_output": 0}]))
    assert _rows(d / "c.n") == "0\ta\n"


@pytest.mark.parametrize("conn, phrase", [
    ({"src": "a", "dst": "c"}, "'dst', 'src' are not part of a connection"),
    ({"from": "a", "to": "c", "input": 1}, "'input' is not part of a connection"),
    ({"from": "a"}, "has no target"),
    ("a->c", "is not an object"),
])
def test_anything_else_that_looks_like_a_wire_is_refused_not_dropped(tmp_path, conn, phrase):
    _refused(tmp_path, _three([conn]), phrase)


def test_the_designer_experts_wire_form(tmp_path):
    d = _build(tmp_path, _three([{"from": "a", "to": "c", "type": "wire", "input_index": 1}]))
    assert _rows(d / "c.n") == "1\ta\n"
    _refused(tmp_path, _three([{"from": "a", "to": "c", "type": "reference",
                                "param": "top"}]), "only wires are connections here")


def test_free_text_beside_a_wire_is_ignored(tmp_path):
    d = _build(tmp_path, _three([{"from": "a", "to": "c", "to_input": 1, "reason": "glow"}]))
    assert _rows(d / "c.n") == "1\ta\n"


# ---------------------------------------------------------------------------
# an operator's own `inputs`
# ---------------------------------------------------------------------------

def test_operator_inputs_list_is_built_by_position(tmp_path):
    d = _build(tmp_path, {"operators": [_op("a"), _op("b"),
                                        _op("c", "TOP:composite", inputs=["b", None, "a"])]})
    assert _rows(d / "c.n") == "0\tb\n2\ta\n"
    assert _LAST[0].wires_written == 2


def test_operator_inputs_objects_with_and_without_index(tmp_path):
    d = _build(tmp_path, {"operators": [_op("a"), _op("b"), _op(
        "c", "TOP:composite", inputs=[{"src": "b", "index": 1}, {"src": "a"}])]})
    assert _rows(d / "c.n") == "0\ta\n1\tb\n"


def test_operator_inputs_and_connections_share_the_inputs(tmp_path):
    _refused(tmp_path, {"operators": [_op("a"), _op("b"), _op("c", "TOP:composite",
                                                               inputs=["a"])],
                        "connections": [{"from": "b", "to": "c", "to_input": 0}]},
             "Input 0 of 'c' is wired 2 times")


@pytest.mark.parametrize("bad, phrase", [
    ("a", '"inputs" must be a list'),
    ([3], "must be a source operator name or an object"),
    ([{"op": "a"}], "'op' is not part of an input"),
])
def test_unreadable_operator_inputs_are_refused(tmp_path, bad, phrase):
    _refused(tmp_path, {"operators": [_op("a"), _op("c", "TOP:composite", inputs=bad)]}, phrase)


# ---------------------------------------------------------------------------
# everywhere a design holds wires
# ---------------------------------------------------------------------------

def _box(name, ops, conns=None, **extra):
    return {"name": name, "type": "base", "family": "COMP", "operators": ops,
            "connections": conns or [], **extra}


def test_numbers_inside_containers_at_any_depth(tmp_path):
    inner = _box("D", [_op("a"), _op("b"), _op("c", "TOP:composite")],
                 [{"from": "a", "to": "c", "to_input": 1}, {"from": "b", "to": "c", "to_input": 0}])
    d = _build(tmp_path, {"containers": [_box("C", [], containers=[inner])]})
    assert _rows(d / "C" / "D" / "c.n") == "0\tb\n1\ta\n"


def test_numbers_in_a_container_operators_inputs(tmp_path):
    box = _box("C", [_op("a"), _op("b"), _op("c", "TOP:composite", inputs=[None, "a"])])
    d = _build(tmp_path, {"containers": [box]})
    assert _rows(d / "C" / "c.n") == "1\ta\n"


def test_numbers_in_a_tox_build_with_parent_form(tmp_path):
    design = {"operators": [
        {"name": "grp", "type": "base", "family": "COMP"},
        dict(_op("a"), parent="grp"), dict(_op("b"), parent="grp"),
        dict(_op("c", "TOP:composite"), parent="grp")],
        "connections": [{"from": "a", "to": "c", "to_input": 1},
                        {"from": "b", "to": "c", "to_input": 0}]}
    ToxBuilder(tmp_path, verbose=False).build_tox(design, "wt")
    assert _rows(tmp_path / "wt.tox.dir" / "wt" / "grp" / "c.n") == "0\tb\n1\ta\n"


# ---------------------------------------------------------------------------
# components the design defines
# ---------------------------------------------------------------------------

def _two_in_comp(**extra):
    return _box("fx", [{"name": "in1", "type": "TOP:in"}, {"name": "in2", "type": "TOP:in"}],
                **extra)


def _into_comp(tmp_path, wires):
    design = {"operators": [_op("a"), _op("b")], "containers": [_two_in_comp()],
              "connections": [{"from": s, "to": "fx", "to_input": n} for s, n in wires]}
    d = _build(tmp_path, design)
    return (d / "fx.network").read_text(encoding="utf-8")


def test_numbers_into_a_design_component_pick_its_in_ops(tmp_path):
    assert "0 \tb\n\tin1\n\tTOP\n1 \ta\n\tin2\n" in _into_comp(tmp_path, [("a", 1), ("b", 0)])
    assert _into_comp(tmp_path, [("a", 1)]).count("\tin2\n") == 1


def test_a_number_past_a_design_components_in_ops_is_refused(tmp_path):
    _refused(tmp_path, {"operators": [_op("a")], "containers": [_two_in_comp()],
                        "connections": [{"from": "a", "to": "fx", "to_input": 2}]},
             "asks for input 2 of component 'fx', which has 2 input(s): ['in1', 'in2']")


def test_a_number_that_disagrees_with_the_named_in_op_is_refused(tmp_path):
    _refused(tmp_path, {"operators": [_op("a")], "containers": [_two_in_comp()],
                        "connections": [{"from": "a", "to": "fx/in1", "to_input": 1}]},
             "names In op 'in1' but asks for input 1, which is 'in2'")


@pytest.mark.requires_kb
def test_connectorder_decides_a_design_components_input_order(tmp_path):
    comp = _box("fx", [{"name": "in1", "type": "TOP:in", "parameters": {"connectorder": 2}},
                       {"name": "in2", "type": "TOP:in"}])
    d = _build(tmp_path, {"operators": [_op("a")], "containers": [comp],
                          "connections": [{"from": "a", "to": "fx", "to_input": 0}]})
    assert "\tin2\n" in (d / "fx.network").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# external_tox: In-op order is not known before TD loads it
# ---------------------------------------------------------------------------

def _inject(monkeypatch, ins):
    result = {"manifest": {"inputs": [{"name": n, "op_type": "TOP:in"} for n in ins],
                           "outputs": [], "families": {}, "operator_count": 1,
                           "connection_count": 0, "interface_path": "/fx", "wrapper": False,
                           "summary": ""},
              "inner_type": "COMP:base", "subcompname": None}
    monkeypatch.setattr(bridge, "_load_external_manifest", lambda p: result)


def test_external_tox_number_needs_a_single_in_op(tmp_path, monkeypatch):
    tox = tmp_path / "fx.tox"
    tox.write_text("stub", encoding="utf-8")
    _inject(monkeypatch, ["in1", "in2"])
    design = {"operators": [_op("a"), {"name": "fx", "external_tox": str(tox).replace("\\", "/")}],
              "connections": [{"from": "a", "to": "fx", "to_input": 1}]}
    _refused(tmp_path, design, "is not known before TouchDesigner loads it", '"to": "fx/in1"')
    _inject(monkeypatch, ["in1"])
    design["connections"][0]["to_input"] = 0
    d = _build(tmp_path, design)
    assert "0 \ta\n\tin1\n" in (d / "fx.network").read_text(encoding="utf-8")
