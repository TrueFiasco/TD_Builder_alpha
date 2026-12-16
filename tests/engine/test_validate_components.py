"""td_validate understands components: shipped palette components, components the user
registered, and external_tox references.

The rule these tests hold: a design validates exactly when td_build_project would write it
(validation may be stricter only for a family mismatch, a wire TouchDesigner drops), and a
design td_validate cannot read is a normal validation error, never a Python traceback.
Every builder comparison runs the real ToeBuilderBridge offline with the final collapse
step stubbed, so no TouchDesigner program runs. KB-gated (reads the shipped registry and
KB/operators.json).
"""
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core.format_converter import FormatConverter  # noqa: E402
from core.operator_registry import OperatorRegistry  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402

pytestmark = pytest.mark.requires_kb

_REG = None


def _stack():
    global _REG
    if _REG is None:
        _REG = OperatorRegistry()
    return FormatConverter(_REG), ValidationPipeline(_REG)


def _validate(design):
    conv, pipe = _stack()
    rep = pipe.validate(conv.from_builder(json.loads(json.dumps(design))), "t")
    return rep


def _errors(rep):
    return [e.message for e in rep.get_errors()]


def _warnings(rep):
    return [w.message for w in rep.get_warnings()]


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    """A private user registry; the builder's loader cache is reset around the test."""
    d = tmp_path / "td_user"
    d.mkdir()
    monkeypatch.setenv("TD_BUILDER_USER_DIR", str(d))
    saved = (bridge._PALETTE_COMPONENTS_CACHE, bridge._PALETTE_COMPONENTS_CACHE_KEY)
    bridge._PALETTE_COMPONENTS_CACHE = None
    bridge._PALETTE_COMPONENTS_CACHE_KEY = None
    yield d
    bridge._PALETTE_COMPONENTS_CACHE, bridge._PALETTE_COMPONENTS_CACHE_KEY = saved


@pytest.fixture()
def build(tmp_path, monkeypatch):
    """build(design) -> (ok, error text) from the real offline builder, collapse stubbed."""
    def _collapse(self, name):
        p = self.output_dir / f"{name}.toe"
        p.write_bytes(b"stub")
        return p
    monkeypatch.setattr(bridge.ToeBuilderBridge, "_collapse", _collapse)
    count = [0]

    def run(design):
        count[0] += 1
        b = bridge.ToeBuilderBridge(tmp_path / f"b{count[0]}", verbose=False)
        try:
            b.build_from_design(json.loads(json.dumps(design)), "t")
            return True, ""
        except ValueError as e:
            return False, str(e)
    return run


def _write_user(user_dir, components):
    (user_dir / "user_components.json").write_text(
        json.dumps({"components": components}), encoding="utf-8")


def _user_entry(ins=(), outs=(), family="CHOP"):
    return {"source": "project", "tox_path": "tox/x.tox", "wrapper": False,
            "inner_type": "COMP:base",
            "inputs": [{"index": i, "in_op": n, "family": family} for i, n in enumerate(ins)],
            "outputs": [{"index": i, "out_op": n, "family": family} for i, n in enumerate(outs)],
            "harvest": {"method": "offline_manifest"}}


def _null(name, family):
    return {"name": name, "type": "null", "family": family}


# ---------------------------------------------------------------------------
# 1. A palette / external_tox node with no type or family is a COMP
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("node", [
    {"name": "fx", "palette": "bloom"},
    {"name": "fx", "palette": "bloom", "type": "COMP:base"},
    {"name": "fx", "external_tox": "tox/fx.tox"},
])
def test_component_node_without_type_validates_and_builds(node, build):
    rep = _validate({"operators": [node]})
    assert rep.valid, _errors(rep)
    assert build({"operators": [node]})[0]


def test_palette_container_is_a_component_too(build):
    d = {"containers": [{"name": "fx", "palette": "convolve"}],
         "operators": [_null("dst", "TOP")],
         "connections": [{"from": "fx/out1", "to": "dst"}]}
    assert _validate(d).valid, _errors(_validate(d))
    assert build(d)[0]


# ---------------------------------------------------------------------------
# 2. Wires into and out of components, families from the real In/Out ops
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("conns", [
    [{"from": "src", "to": "fx"}, {"from": "fx", "to": "dst"}],                 # bare
    [{"from": "src", "to": "fx/in1"}, {"from": "fx/out1", "to": "dst"}],        # explicit
    [{"from": "/project1/src", "to": "/project1/fx/in1"},
     {"from": "/project1/fx/out1", "to": "/project1/dst"}],                     # absolute
])
def test_shipped_component_wired_validates_like_the_build(conns, build):
    d = {"operators": [_null("src", "TOP"), {"name": "fx", "palette": "convolve"},
                       _null("dst", "TOP")], "connections": conns}
    rep = _validate(d)
    assert rep.valid, _errors(rep)
    assert build(d)[0]


def test_top_component_into_chop_is_a_family_error():
    d = {"operators": [{"name": "fx", "palette": "convolve"}, _null("dst", "CHOP")],
         "connections": [{"from": "fx", "to": "dst"}]}
    errs = _errors(_validate(d))
    assert any("Cannot connect TOP to CHOP" in m and "out1" in m for m in errs), errs


def test_chop_into_top_component_is_a_family_error():
    d = {"operators": [_null("src", "CHOP"), {"name": "fx", "palette": "convolve"}],
         "connections": [{"from": "src", "to": "fx"}]}
    errs = _errors(_validate(d))
    assert any("Cannot connect CHOP to TOP" in m and "in1" in m for m in errs), errs


def test_component_into_component_uses_both_connectors(build):
    d = {"operators": [{"name": "a", "palette": "convolve"}, {"name": "b", "palette": "convolve"}],
         "connections": [{"from": "a", "to": "b"}]}
    assert _validate(d).valid, _errors(_validate(d))
    assert build(d)[0]


@pytest.mark.parametrize("conn, phrase", [
    ({"from": "src", "to": "fx/nope"}, "has no in op named 'nope'"),
    ({"from": "fx/nope", "to": "dst"}, "has no out op named 'nope'"),
    ({"from": "/project1/fx/nope", "to": "/project1/dst"}, "has no out op named 'nope'"),
])
def test_wrong_inner_name_is_an_error_naming_the_real_ones(conn, phrase, build):
    d = {"operators": [_null("src", "TOP"), {"name": "fx", "palette": "convolve"},
                       _null("dst", "TOP")], "connections": [conn]}
    errs = _errors(_validate(d))
    assert any(phrase in m and ("in1" in m or "out1" in m) for m in errs), errs
    assert not any("does not exist" in m for m in errs), "one error per fault, not two"
    ok, msg = build(d)  # the builder refuses it too: TouchDesigner would drop the wire
    assert not ok and phrase in msg


def test_wrong_output_name_is_refused_inside_a_container(build):
    def d(source):
        return {"containers": [{"name": "box", "family": "COMP", "type": "base", "operators": [
            {"name": "fx", "palette": "convolve"}, _null("dst", "TOP")],
            "connections": [{"from": source, "to": "dst"}]}]}
    assert build(d("fx/out1")) == (True, "")
    ok, msg = build(d("fx/nope"))
    assert not ok and "has no out op named 'nope'" in msg


def test_a_plain_path_is_not_judged_as_a_component(build):
    """A container's own op named like a palette component elsewhere stays untouched."""
    d = {"containers": [{"name": "box", "family": "COMP", "type": "base", "operators": [
            {"name": "fx", "type": "base", "family": "COMP", "operators": [
                {"name": "mine", "type": "out", "family": "TOP"}]},
            _null("dst", "TOP")], "connections": [{"from": "fx/mine", "to": "dst"}]}],
         "operators": [{"name": "fx", "palette": "convolve"}]}
    ok, msg = build(d)
    assert ok, msg


def test_too_many_bare_inputs_errors_with_the_builder_words(build):
    # bloom has two In ops: three bare wires cannot all bind
    d = {"operators": [_null("a", "TOP"), _null("b", "TOP"), _null("c", "TOP"),
                       {"name": "fx", "palette": "bloom"}],
         "connections": [{"from": s, "to": "fx"} for s in "abc"]}
    errs = _errors(_validate(d))
    ok, msg = build(d)
    assert not ok and "Cannot wire 3 bare input(s)" in msg
    assert any("Cannot wire 3 bare input(s)" in m for m in errs), errs


def test_two_bare_inputs_fill_both_in_ops(build):
    d = {"operators": [_null("a", "TOP"), _null("b", "TOP"),
                       {"name": "fx", "palette": "bloom"}],
         "connections": [{"from": "a", "to": "fx"}, {"from": "b", "to": "fx"}]}
    assert _validate(d).valid, _errors(_validate(d))
    assert build(d)[0]


# ---------------------------------------------------------------------------
# 3. User-registered components: the builder's merged registry, seen live
# ---------------------------------------------------------------------------
def test_user_component_multi_output_matches_the_builder(user_dir, build):
    _write_user(user_dir, {"twoOut": _user_entry(outs=("out_a", "out_b"))})
    bare = {"operators": [{"name": "gen", "palette": "twoOut"}, _null("n", "CHOP")],
            "connections": [{"from": "gen", "to": "n"}]}
    errs = _errors(_validate(bare))
    ok, msg = build(bare)
    assert not ok and "out_a" in msg
    assert any("out_a" in m and "out_b" in m for m in errs), errs

    explicit = json.loads(json.dumps(bare))
    explicit["connections"][0]["from"] = "gen/out_b"
    assert _validate(explicit).valid, _errors(_validate(explicit))
    assert build(explicit)[0]


def test_user_registry_wins_over_shipped(user_dir):
    # a user entry named like a shipped component replaces it, as in the build
    _write_user(user_dir, {"convolve": _user_entry(ins=("in1",), outs=("out1",), family="CHOP")})
    d = {"operators": [{"name": "fx", "palette": "convolve"}, _null("dst", "CHOP")],
         "connections": [{"from": "fx", "to": "dst"}]}
    assert _validate(d).valid, _errors(_validate(d))


def test_component_registered_after_start_is_seen(user_dir, probe):
    d = {"operators": [{"name": "pg", "palette": "lateComp"}, _null("n", "CHOP")],
         "connections": [{"from": "pg/out1", "to": "n"}]}
    first = probe.call("td_validate", {"network": d}).data
    assert first["valid"] is False
    assert any("Unknown palette component 'lateComp'" in e["message"] for e in first["errors"])
    _write_user(user_dir, {"lateComp": _user_entry(outs=("out1",))})
    second = probe.call("td_validate", {"network": d}).data
    assert second["valid"] is True, second


# ---------------------------------------------------------------------------
# 4. Unknown names, unknown interfaces
# ---------------------------------------------------------------------------
def test_unknown_name_offers_nearest_names(build):
    d = {"operators": [{"name": "fx", "palette": "Bloom"}]}
    errs = _errors(_validate(d))
    assert any("Unknown palette component 'Bloom'" in m and "bloom" in m for m in errs), errs
    ok, msg = build(d)
    assert not ok and "Nearest names" in msg and "bloom" in msg


def test_external_tox_wires_accepted_with_a_warning_saying_what_was_not_checked():
    d = {"operators": [_null("src", "TOP"), {"name": "x", "external_tox": "tox/x.tox"},
                       _null("dst", "TOP")],
         "connections": [{"from": "src", "to": "x"}, {"from": "x/out1", "to": "dst"}]}
    rep = _validate(d)
    assert rep.valid, _errors(rep)
    warn = [w for w in _warnings(rep) if "not checked" in w]
    assert warn and "tox/x.tox" in warn[0] and "'src' -> 'x'" in warn[0], _warnings(rep)


# ---------------------------------------------------------------------------
# 5. AM2: a damaged registry entry is skipped, said why, and the rest works
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("bad_index", [None, "two", 1.5, True, "missing"])
def test_damaged_connector_index_is_skipped_not_crashing(user_dir, build, bad_index):
    broken = _user_entry(outs=("out_a", "out_b"))
    if bad_index == "missing":
        del broken["outputs"][1]["index"]
    else:
        broken["outputs"][1]["index"] = bad_index
    stringy = _user_entry(outs=("out_a", "out_b"))
    stringy["outputs"][0]["index"] = "1"   # read as 1 ...
    stringy["outputs"][1]["index"] = "0"   # ... and 0: out_b is connector 0
    _write_user(user_dir, {"broken": broken, "stringy": stringy})

    d = {"operators": [{"name": "g", "palette": "broken"}]}
    errs = _errors(_validate(d))
    assert any("Unknown palette component 'broken'" in m and "index" in m for m in errs), errs
    ok, msg = build(d)
    assert not ok and "Unknown palette component 'broken'" in msg and "index" in msg

    good = {"operators": [{"name": "g", "palette": "stringy"}, _null("n", "CHOP")],
            "connections": [{"from": "g/out_b", "to": "n"}]}
    assert _validate(good).valid, _errors(_validate(good))
    assert build(good)[0]
    from core import component_registry as creg
    io = creg.connectors(bridge._load_palette_components()["components"]["stringy"])
    assert [o["name"] for o in io["outputs"]] == ["out_b", "out_a"]


# ---------------------------------------------------------------------------
# 6. Parameters on a palette node: the validator warns as the builder does
# ---------------------------------------------------------------------------
def test_palette_parameters_warned_up_front():
    d = {"operators": [{"name": "fx", "palette": "convolve",
                        "parameters": {"Strength": 2}}]}
    rep = _validate(d)
    assert rep.valid, _errors(rep)
    assert any("['Strength'] are NOT applied by the builder" in w for w in _warnings(rep))


# ---------------------------------------------------------------------------
# 1b. A design td_validate cannot read is a validation error, never a traceback
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("design, phrase", [
    ({"operators": ["noise1"]}, "operators[0] is not an object"),
    ({"operators": [{"type": "TOP:noise"}]}, "operators[0] has no \"name\""),
    ({"operators": [{"name": "n", "type": "noise"}]}, "has no operator family"),
    ({"operators": [{"name": "n", "type": "noise", "family": "TOPP"}]}, "'TOPP' is not an operator family"),
    ({"operators": [{"name": "n", "type": "XYZ:noise"}]}, "'XYZ' is not an operator family"),
    ({"operators": [{"name": "n", "type": "CHOP:noise", "family": "TOP"}]}, "disagree"),
    ({"operators": [{"name": "n", "type": 5, "family": "TOP"}]}, "\"type\" must be a string"),
    ({"operators": [{"name": "fx", "palette": 3}]}, "\"palette\" must be a string"),
    ({"operators": [{"name": "a", "type": "TOP:null"}],
      "connections": [{"from": "a", "to": "a", "to_input": "x"}]}, "must be a whole number"),
    ({"operators": [{"name": "a", "type": "TOP:null"}], "connections": ["a->b"]},
     "connections[0] is not an object"),
    ({"operators": {"name": "a"}}, "\"operators\" must be a list"),
])
def test_unreadable_design_is_a_plain_error(design, phrase):
    from core.format_converter import DesignError
    with pytest.raises(DesignError) as ei:
        FormatConverter(registry=object()).from_builder(design)
    assert any(phrase in p for p in ei.value.problems), ei.value.problems


def test_lowercase_family_reads_like_the_builder():
    rep = _validate({"operators": [{"name": "n", "type": "noise", "family": "top"}]})
    assert rep.valid, _errors(rep)


def test_server_answers_unreadable_design_without_traceback(probe):
    r = probe.call("td_validate", {"network": {"operators": [
        {"name": "n", "type": "noise"}, 7]}})
    data = r.data
    assert data["valid"] is False and "traceback" not in r.text
    assert data["total_errors"] == 2
    msgs = " ".join(e["message"] for e in data["errors"])
    assert "operators[0] ('n') has no operator family" in msgs
    assert "operators[1] is not an object" in msgs
    assert ":\\\\" not in r.text and str(Path.home()) not in r.text


def test_server_palette_design_is_a_verdict(probe):
    for node in ({"name": "fx", "palette": "convolve"},
                 {"name": "fx", "external_tox": "tox/fx.tox"}):
        r = probe.call("td_validate", {"network": {"operators": [node]}})
        assert r.data and r.data.get("valid") is True, r.text
        assert "traceback" not in r.text
