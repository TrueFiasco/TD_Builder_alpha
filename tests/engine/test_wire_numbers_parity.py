"""td_validate and td_build_project read a wire's input number the same way.

Both read every wire through engine/core/wires.py: the same spellings are accepted, the
same refusals given in the same words, and a number decides the input in both (the
validated network carries the input the builder writes). Also: td_convert and the
lossless round trip keep input numbers (a gap and reversed order), and the build answer's
"connections" counts the wires really written.

The builder runs offline with the final collapse step stubbed, so no TouchDesigner
program runs. KB-gated (shipped palette registry, KB/operators.json).
"""
import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core.format_converter import DesignError, FormatConverter  # noqa: E402
from core.lossless_json import from_lossless_json_dict, to_lossless_json_dict  # noqa: E402
from core.operator_registry import OperatorRegistry  # noqa: E402
from builders.toe_builder import TOEBuilder  # noqa: E402
from parsers.lossless_parser import parse_toe_lossless  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402

pytestmark = pytest.mark.requires_kb

_REG = []


def _stack():
    if not _REG:
        _REG.append(OperatorRegistry())
    return FormatConverter(_REG[0]), ValidationPipeline(_REG[0])


def _validate(design):
    """(valid, error messages) from the td_validate stack."""
    conv, pipe = _stack()
    try:
        rep = pipe.validate(conv.from_builder(json.loads(json.dumps(design))), "t")
    except DesignError as e:
        return False, e.problems
    return rep.valid, [e.message for e in rep.get_errors()]


def _stub_collapse(self, name):
    p = self.output_dir / f"{name}.toe"
    p.write_bytes(b"x" * 200)
    return p


@pytest.fixture()
def build(tmp_path, monkeypatch):
    """build(design) -> (expanded project1 dir or None, error text)."""
    monkeypatch.setattr(bridge.ToeBuilderBridge, "_collapse", _stub_collapse)
    count = [0]

    def run(design):
        count[0] += 1
        out = tmp_path / f"b{count[0]}"
        try:
            bridge.ToeBuilderBridge(out, verbose=False).build_from_design(
                json.loads(json.dumps(design)), "t")
        except ValueError as e:
            return None, str(e)
        return out / "t.toe.dir" / "project1", ""
    return run


def _rows(text):
    m = re.search(r"^(?:comp)?inputs\n\{\n(.*?)^\}", text, re.S | re.M)
    return m.group(1) if m else ""


def _op(name, typ="TOP:constant", **extra):
    return {"name": name, "type": typ, **extra}


def _three(conns):
    return {"operators": [_op("a"), _op("b"), _op("c", "TOP:composite")], "connections": conns}


def _bloom(conns):
    return {"operators": [_op("a"), _op("b"), {"name": "fx", "palette": "bloom"}],
            "connections": conns}


# ---------------------------------------------------------------------------
# the measured cases: validate and build agree
# ---------------------------------------------------------------------------

def test_reversed_numbers_validate_and_build_alike(build):
    design = _three([{"from": "a", "to": "c", "to_input": 1},
                     {"from": "b", "to": "c", "to_input": 0}])
    assert _validate(design) == (True, [])
    conv, _ = _stack()
    hub = conv.from_builder(design)
    assert sorted((c.source, c.target_input) for c in hub.connections) == [("/a", 1), ("/b", 0)]
    d, err = build(design)
    assert _rows((d / "c.n").read_text(encoding="utf-8")) == "0\tb\n1\ta\n", err


def test_unnumbered_wires_get_the_inputs_the_builder_gives(build):
    design = _three([{"from": "a", "to": "c"}, {"from": "b", "to": "c", "to_input": 0}])
    conv, _ = _stack()
    hub = conv.from_builder(design)
    assert sorted((c.source, c.target_input) for c in hub.connections) == [("/a", 1), ("/b", 0)]
    d, _ = build(design)
    assert _rows((d / "c.n").read_text(encoding="utf-8")) == "0\tb\n1\ta\n"


@pytest.mark.parametrize("label, design, phrase", [
    ("two wires", _three([{"from": "a", "to": "c", "to_input": 0},
                          {"from": "b", "to": "c", "to_input": "0"}]),
     "Input 0 of 'c' is wired 2 times"),
    ("negative", _three([{"from": "a", "to": "c", "to_input": -1}]),
     '"to_input" must be a whole number 0 or more'),
    ("not whole", _three([{"from": "a", "to": "c", "index": 0.5}]),
     '"index" must be a whole number 0 or more'),
    ("output number", _three([{"from": "a", "to": "c", "from_output": 2}]),
     "no output number"),
    ("unknown key", _three([{"from": "a", "to": "c", "input": 1}]),
     "'input' is not part of a connection"),
    ("no target", _three([{"source": "a"}]), "has no target"),
    ("not a wire", _three([{"from": "a", "to": "c", "type": "export",
                            "source_channel": "v1", "target_param": "amp"}]),
     "only wires are connections here"),
    ("in0", _three([{"from": "a", "to": "c/in0"}]), "counts from 1"),
    ("op inputs", {"operators": [_op("a"), _op("c", "TOP:composite", inputs="a")]},
     '"inputs" must be a list'),
    ("op inputs twice", {"operators": [_op("a"), _op("b"),
                                       _op("c", "TOP:composite", inputs=["a"])],
                         "connections": [{"from": "b", "to": "c", "to_input": 0}]},
     "Input 0 of 'c' is wired 2 times"),
    ("inside a container", {"containers": [{
        "name": "C", "type": "base", "family": "COMP",
        "operators": [_op("a"), _op("b"), _op("c", "TOP:composite")],
        "connections": [{"from": "a", "to": "c", "to_input": 1},
                        {"from": "b", "to": "c", "to_input": 1}]}]},
     "Input 1 of 'C/c' is wired 2 times"),
    ("bloom too high", _bloom([{"from": "a", "to": "fx", "to_input": 5}]),
     "asks for input 5 of component 'fx' (ImageFilters/bloom.tox), which has 2 input(s)"),
    ("bloom disagree", _bloom([{"from": "a", "to": "fx/in1", "to_input": 1}]),
     "names In op 'in1' but asks for input 1, which is 'in2'"),
    ("bloom two on one", _bloom([{"from": "a", "to": "fx/in1"},
                                 {"from": "b", "to": "fx", "to_input": 0}]),
     "In op 'in1' of 'fx' is wired 2 times"),
])
def test_the_same_refusal_in_both_tools(build, label, design, phrase):
    valid, errors = _validate(design)
    assert not valid and any(phrase in e for e in errors), (label, errors)
    d, err = build(design)
    assert d is None and phrase in err, (label, err)


def test_spellings_td_validate_accepted_now_build(build):
    design = _three([{"source": "a", "target": "c", "target_input": 1},
                     {"source": "b", "target": "c", "index": 0}])
    assert _validate(design) == (True, [])
    d, err = build(design)
    assert _rows((d / "c.n").read_text(encoding="utf-8")) == "0\tb\n1\ta\n", err


def test_operator_inputs_validate_and_build_alike(build):
    design = {"operators": [_op("a"), _op("b"), _op("c", "TOP:composite",
                                                     inputs=["b", None, {"src": "a"}])]}
    assert _validate(design) == (True, [])
    conv, _ = _stack()
    c = next(o for o in conv.from_builder(design).operators if o.name == "c")
    assert [(i.index, i.src) for i in c.inputs] == [(0, "b"), (1, "a")]
    d, _ = build(design)
    assert _rows((d / "c.n").read_text(encoding="utf-8")) == "0\tb\n1\ta\n"


@pytest.mark.parametrize("wires, rows", [
    ([("a", 0), ("b", 1)], "0 \ta\n\tin1\n\tTOP\n1 \tb\n\tin2\n\tTOP\n"),
    ([("a", 1), ("b", 0)], "0 \tb\n\tin1\n\tTOP\n1 \ta\n\tin2\n\tTOP\n"),
    ([("a", 1)], "0 \ta\n\tin2\n\tTOP\n"),
])
def test_numbers_into_a_palette_component(build, wires, rows):
    design = _bloom([{"from": s, "to": "fx", "to_input": n} for s, n in wires])
    assert _validate(design) == (True, [])
    d, err = build(design)
    assert _rows((d / "fx.network").read_text(encoding="utf-8")) == rows, err


# ---------------------------------------------------------------------------
# td_convert and the lossless round trip keep the numbers
# ---------------------------------------------------------------------------

_GAP_REVERSED = _three([{"from": "a", "to": "c", "to_input": 2},
                        {"from": "b", "to": "c", "to_input": 0}])


def _wires(builder_json):
    conv, _ = _stack()
    return sorted((c.source, c.target, c.target_input)
                  for c in conv.from_builder(builder_json).connections)


def test_td_convert_keeps_input_numbers():
    conv, _ = _stack()
    want = [("/a", "/c", 2), ("/b", "/c", 0)]
    assert _wires(_GAP_REVERSED) == want
    again = conv.to_builder(conv.from_builder(_GAP_REVERSED))
    assert _wires(again) == want
    canon = conv.to_canonical(conv.from_builder(_GAP_REVERSED))
    assert sorted(c["to_input"] for c in canon["connections"]) == [0, 2]
    back = conv.to_builder(conv.from_canonical(canon))
    assert _wires(back) == want


def test_lossless_round_trip_keeps_input_numbers(build, tmp_path):
    d, err = build(_GAP_REVERSED)
    assert d is not None, err
    toe_dir = d.parent
    net = parse_toe_lossless(toe_dir, verbose=False)
    c = next(o for o in net.operators if o.name == "c")
    assert sorted((i.index, i.src) for i in c.inputs) == [(0, "b"), (2, "a")]
    rebuilt = from_lossless_json_dict(json.loads(json.dumps(to_lossless_json_dict(net))))
    TOEBuilder(rebuilt, verbose=False).build(tmp_path / "rt" / "t.toe")
    assert (tmp_path / "rt" / "t.toe.dir" / "project1" / "c.n").read_bytes() == \
        (d / "c.n").read_bytes()


# ---------------------------------------------------------------------------
# the answer counts the wires really written
# ---------------------------------------------------------------------------

def test_build_answer_counts_wires_written(server, tmp_path, monkeypatch):
    if not getattr(server, "EXPERT_WORKFLOW_ENABLED", False):
        pytest.skip("EXPERT_WORKFLOW_ENABLED is False")
    monkeypatch.setattr(bridge.ToeBuilderBridge, "_collapse", _stub_collapse)
    nested = {"name": "C", "type": "base", "family": "COMP", "operators": [], "containers": [{
        "name": "D", "type": "base", "family": "COMP",
        "operators": [_op("a"), _op("c", "TOP:composite", inputs=["a"])]}]}
    for design, want in ((_three([{"source": "a", "target": "c"},
                                  {"source": "b", "target": "c"}]), 2),
                         ({"containers": [nested]}, 1)):
        r = asyncio.run(server._run_build(design, None, {}, "cnt", str(tmp_path), "toe"))
        assert r["status"] == "SUCCESS" and r["connections"] == want, r
