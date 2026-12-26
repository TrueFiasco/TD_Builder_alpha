"""A link to the design's own helper DAT holds when it is set by its label (ticket 172).

`"callbacks": "mine"` tells the build that `cb` runs the design's DAT `mine`, so the build
docks no `cb_callbacks`. The label in one word (`"callbacksdat"`, `"pixelshader"`) was read as
that parameter only when the line was written: the build had docked its own helper by then and
wrote its own link below, and TouchDesigner keeps the last of two lines (measured on
2025.33550). On an operator whose KB name has several words (Ableton Link CHOP) the label was
not found at all, and the build said nothing.

The cases go over every link parameter of the docking table whose label is another word.
"""
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design_parts, kb_operators, menu_index, node_layout, param_names  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from paths import KB_DOCKED_DATS, KB_OPERATORS  # noqa: E402

pytestmark = pytest.mark.requires_kb

CODE = "# the design's own\n"


def _labelled():
    """[(token, the helper's table entry, the label of its link parameter in one word)]."""
    if not Path(KB_OPERATORS).exists():
        return []
    labels = {}
    for op in kb_operators.entries():
        key = menu_index.entry_key(op._asdict())
        for par in op.parameters:
            labels.setdefault((key, par.code), re.sub(r"[\s_-]", "", par.display_name.lower()))
    table = json.loads(Path(KB_DOCKED_DATS).read_text(encoding="utf-8"))
    got = [(token, spec, labels.get((token, spec["host_param"])))
           for token, specs in table.items() for spec in specs if spec.get("host_param")]
    return [(token, spec, label) for token, spec, label in got
            if label and label != spec["host_param"]]


LABELLED = [pytest.param(token, spec, label, id=f"{token.replace(':', '-')}-{label}")
            for token, spec, label in _labelled()]


def _build(out, kind, *operators):
    """(the folder the operators are written in, the builder, the design)."""
    design = {"operators": json.loads(json.dumps(operators)), "connections": []}
    if kind == "tox":
        builder = ToxBuilder(str(out), verbose=False)
        builder._collapse_tox = lambda name: None
        builder.build_tox(json.loads(json.dumps(design)), "t")
        return out / "t.tox.dir" / "t", builder, design
    builder = ToeBuilderBridge(out, verbose=False)
    builder._collapse = lambda name: None
    builder.build_from_design(json.loads(json.dumps(design)), "t")
    return out / "t.toe.dir" / "project1", builder, design


def _host(token, **extra):
    family, kind = token.split(":")
    # (keep_helpers: with the DATs of the stages that do not run, ticket 337)
    return {"name": "cb", "type": kind, "family": family, "keep_helpers": True, **extra}


def _mine(dat="text"):
    return {"name": "mine", "type": "text" if dat != "table" else "table", "family": "DAT",
            **({"table_data": [["a", "b"]]} if dat == "table" else {"text": CODE})}


def _lines(folder, *names):
    text = (folder / "cb.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln.split(" ", 1)[0].lower() in names]


def _engine_params(design):
    """What the engine says the writer gets for `cb` (`design_parts.writer_params`)."""
    parts = design_parts.settle(design)
    return design_parts.writer_params(next(n for n in parts.design.walk() if n.name == "cb"),
                                      parts)


def test_the_table_has_labels_to_try():
    assert len(LABELLED) > 60


@pytest.mark.parametrize("token, spec, label", LABELLED)
def test_the_label_of_a_helper_link_means_one_parameter(token, spec, label):
    """No other parameter of the operator has the label, and none is called so: nothing is
    guessed for a link. A KB that changes this has to be looked at."""
    assert param_names.labels_of(token)[label] == (spec["host_param"],)
    assert label not in param_names.codes_of(token)


@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("token, spec, label", LABELLED)
def test_the_designs_link_is_the_only_one(tmp_path, token, spec, label, kind):
    param, own = spec["host_param"], f"cb{spec['suffix']}"
    host = _host(token, parameters={label: "mine"})
    for order, operators in (("before", [_mine(spec["dat"]), host]),
                             ("after", [host, _mine(spec["dat"])])):
        folder, builder, design = _build(tmp_path / order, kind, *operators)
        assert _lines(folder, param, label) == [f"{param} 0 mine"], order
        assert not list(folder.glob(f"{own}.*")), order
        assert f"cb: {label} written as {param}" in builder.adjusted(), order
        assert not [w for w in builder.build_warnings if "'cb'" in w and "given" in w], order
        assert _engine_params(design).get(label) == "mine", order


@pytest.mark.parametrize("token, spec, label", LABELLED)
def test_an_empty_link_by_its_label_counts_as_not_set(tmp_path, token, spec, label):
    param, own = spec["host_param"], f"cb{spec['suffix']}"
    folder, _, design = _build(tmp_path, "tox", _host(token, parameters={label: ""}))
    assert _lines(folder, param, label) == [f"{param} 0 {own}"]
    assert label not in _engine_params(design)


@pytest.mark.parametrize("token, spec, label", LABELLED)
def test_the_layout_leaves_no_room_for_a_helper_the_build_does_not_dock(token, spec, label):
    """The planner and td_validate's advice on placement ask the same function."""
    specs = node_layout.load_docked_specs()
    slot = [s.get("host_param") for s in specs[token]].index(spec["host_param"])
    assert slot in node_layout.docked_slots(_host(token), token, specs)
    assert slot not in node_layout.docked_slots(
        _host(token, parameters={label: "mine"}), token, specs)


# ---------------------------------------------------------------------------------------
# The two values the build adds, and the ways a link is given
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("token, param, label, value", [
    ("CHOP:sopto", "attribscope", "attributescope", "N"),
    ("POP:glsl", "outputattrs", "outputattributes", "P N")])
def test_a_value_the_build_adds_never_replaces_the_designs(tmp_path, token, param, label, value,
                                                           kind):
    if label not in param_names.labels_of(token):
        pytest.skip("the KB in use has another label for it")
    folder, _, design = _build(tmp_path, kind, _host(token, parameters={label: value}))
    shown = f'"{value}"' if " " in value else value
    assert _lines(folder, param, label) == [f"{param} 0 {shown}"]
    assert param not in _engine_params(design)


@pytest.mark.parametrize("kind", ["tox", "toe"])
@pytest.mark.parametrize("param, label", [("pixeldat", "pixelshader"),
                                          ("computedat", "computeshader")])
def test_a_glsl_top_with_uniforms_keeps_the_link(tmp_path, param, label, kind):
    """A GLSL TOP with uniforms has a parameter writer of its own."""
    folder, builder, _ = _build(tmp_path, kind, _mine(), _host(
        "TOP:glsl", parameters={label: "mine"},
        uniforms=[{"name": "uTime", "type": "float", "value": 1.0}]))
    assert _lines(folder, param, label) == [f"{param} 0 mine"]
    assert f"cb: {label} written as {param}" in builder.adjusted()
    assert not list(folder.glob("cb_pixel.*" if param == "pixeldat" else "cb_compute.*"))


@pytest.mark.parametrize("label", ["pixelshader", "PixelShader"])
def test_a_text_beside_the_label_goes_in_the_dat_it_names(tmp_path, label):
    """`pixel_shader` beside a link: the text belongs in the DAT the link names (ticket 78)."""
    shader = "out vec4 c; void main() { c = vec4(1.0); }\n"
    folder, _, _ = _build(tmp_path, "tox", _host(
        "TOP:glsl", parameters={label: "mine"}, pixel_shader=shader),
        {"name": "mine", "type": "text", "family": "DAT"})
    assert _lines(folder, "pixeldat", "pixelshader") == ["pixeldat 0 mine"]
    assert shader.encode() in (folder / "mine.text").read_bytes()
    assert not list(folder.glob("cb_pixel.*"))


def test_an_expression_by_the_label_is_the_designs_link(tmp_path):
    folder, _, _ = _build(tmp_path, "tox", _mine(), _host(
        "CHOP:script", parameters={"callbacksdat": {"expr": "op('mine')"}}))
    line, = _lines(folder, "callbacks", "callbacksdat")
    assert line.startswith("callbacks 49 ") and "op('mine')" in line
    assert not list(folder.glob("cb_callbacks.*"))


# ---------------------------------------------------------------------------------------
# The lookup: the operator is found by its token
# ---------------------------------------------------------------------------------------

_PARAMETERS = [
    {"code": "one", "display_name": "First Thing"},
    {"code": "sx", "display_name": "Size"}, {"code": "sy", "display_name": "Size"},
    {"code": "two", "display_name": "Three"}, {"code": "three", "display_name": "Four"}]
_KB = {"operators": [
    {"name": "Two Words CHOP", "build_token": "CHOP:twowords", "parameters": _PARAMETERS},
    {"name": "Single CHOP", "build_token": "CHOP:single", "parameters": _PARAMETERS}]}


@pytest.fixture
def two_words(monkeypatch):
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _KB})
    monkeypatch.setattr(param_names, "_param_cache", {})


@pytest.mark.parametrize("given, written", [
    ("firstthing", "one"), ("FirstThing", "one"),
    ("size", "size"),                   # the label of two parameters is not guessed
    ("three", "three"),                 # a parameter's own name before another's label
    ("four", "three"), ("nothing", "nothing"),
    ("First Thing", "one")])            # with its space, as the dialog shows it (ticket 273)
def test_a_label_is_found_by_the_operators_token(two_words, given, written):
    assert param_names.written_name("twowords", "CHOP:twowords", given,
                                    {given.lower()}) == written


@pytest.mark.parametrize("given, written", [
    ("firstthing", "one"), ("three", "three"), ("four", "three"),
    ("size", "size")])      # the label of two is not guessed here either (ticket 273)
def test_an_operator_of_one_word_is_read_as_before(two_words, given, written):
    """Its labels were found before ticket 172, by the name made from its type word."""
    assert param_names.written_name("single", "CHOP:single", given, {given.lower()}) == written


def test_without_a_kb_only_the_letter_case_is_read(monkeypatch):
    def gone(path=None):
        raise FileNotFoundError("no KB")
    monkeypatch.setattr(param_names, "load_kb", gone)
    monkeypatch.setattr(param_names, "_param_cache", {})
    assert param_names.codes_given({"Callbacks": "a", "callbacksdat": "b"}, "CHOP:script") == \
        {"Callbacks": "callbacks", "callbacksdat": "callbacksdat"}
