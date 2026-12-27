"""Ticket 337: a build leaves out the DAT of a shader stage that the operator does not run and
the design does not mention, and writes the parameter that names it empty.

Read in TouchDesigner 2025.33550: a GLSL TOP in Vertex/Pixel mode without its compute DAT, one in
Compute mode without its pixel DAT, and a GLSL Copy POP without the DATs of the methods that are
on Default compile and show no message. A stage that runs and is empty shows an error, or on a
GLSL POP nothing at all."""
import copy
import json
import sys
import time
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as design_reader, design_parts, design_words, node_layout  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
KINDS = pytest.mark.parametrize("kind", ["toe", "tox"])
TOPS = pytest.mark.parametrize("type", ["glsl", "glslmulti"])

PIXEL = "out vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
COMPUTE = "layout(local_size_x = 8, local_size_y = 8) in;\nvoid main() {}\n"
ALL_TOP = {"g1_compute", "g1_pixel", "g1_info"}
ALL_COPY = {"g1_primCompute", "g1_vertCompute", "g1_ptCompute", "g1_info"}


def _top(type="glsl", params=None, **more):
    return {"name": "g1", "type": type, "family": "TOP",
            **({"parameters": params} if params is not None else {}), **more}


def _copy(params=None, **more):
    return {**_top("glslcopy", params, **more), "family": "POP"}


def _build(tmp_path, ops, kind="toe", **more):
    design = {"operators": copy.deepcopy(ops if isinstance(ops, list) else [ops]), **more}
    before = copy.deepcopy(design)
    if kind == "tox":
        b = ToxBuilder(str(tmp_path), verbose=False)
        b.build_tox(design, "p")
    else:
        b = ToeBuilderBridge(str(tmp_path), verbose=False)
        b.build_from_design(design, "p")
    assert design == before                                 # the caller's design stays as it is
    root = Path(tmp_path) / f"p.{kind}.dir"
    b.folder = root / "p" if kind == "tox" else root / "project1"
    if not (b.folder / "g1.n").is_file():
        b.folder = next(root.rglob("g1.n")).parent
    b.helpers = {p.stem for p in b.folder.glob("g1_*.n")}
    b.parm = dict(line.split(" ", 1) for line in
                  (b.folder / "g1.parm").read_text(encoding="utf-8").splitlines() if " " in line)
    return b


def _both_say(op, **more):
    """(refusals, warnings) of the reading both tools share."""
    parts = design_parts.settle({"operators": [op], **more})
    return parts.problems, parts.link_texts


# --------------------------------------------------------------------------------------
# What is left out
# --------------------------------------------------------------------------------------

def _docked(op, token, *more):
    """The helpers the rule both tools read has for ``op``; it needs no knowledge base."""
    tree = design_reader.read({"operators": [op, *more]})
    names = {node.name for node in tree.walk()}
    return {child for _slot, child in node_layout.docked_children(
        op, "g1", token, node_layout.load_docked_specs(), beside=names, anywhere=names, tree=tree)}


@pytest.mark.parametrize("op, token, docked", [
    (_top(pixel_shader=PIXEL), "TOP:glsl", ALL_TOP - {"g1_compute"}),
    (_top(params={"mode": "compute"}), "TOP:glsl", ALL_TOP - {"g1_pixel"}),
    (_top("glslmulti", compute_shader=COMPUTE), "TOP:glslmulti", ALL_TOP - {"g1_pixel"}),
    (_top(params={"mode": {"expr": "me.digits"}}), "TOP:glsl", ALL_TOP),
    (_top(keep_helpers=True), "TOP:glsl", ALL_TOP),
    (_copy(), "POP:glslcopy", {"g1_ptCompute", "g1_info"}),
    (_copy({"primcomputemethod": "custom"}), "POP:glslcopy", ALL_COPY - {"g1_vertCompute"}),
    ({**_top(), "family": "MAT"}, "MAT:glsl", {"g1_info", "g1_pixel", "g1_vertex"}),
])
def test_the_rule_both_tools_read(op, token, docked):
    assert _docked(op, token) == docked
    other = {"name": "t", "type": "text", "family": "DAT", "text": "op('g1_compute')\n"}
    assert _docked(op, token, other) == docked | ({"g1_compute"} if token.startswith("TOP") else set())


def _script(text):
    return {"name": "s", "type": "execute", "family": "DAT", "text": text}


@pytest.mark.parametrize("other", [_script(text) for text in (
    "op('g1').par.computedat.eval().text = 'x'\n",
    "op('g1').par['computedat'].eval().text = 'x'\n",
    "for name in ('pixeldat', 'computedat'):\n\tprint(op('g1').par[name])\n",
    "op('g1').par.mode = 'compute'\n",
    "op('g1').par['mode'] = kind\n",
    "setattr(op('g1').par, 'mode', kind)\n",
    "op('g1').pars('mode')[0].val = kind\n",
    "op(f'{n}_compute').text = ''\n",
    "op(f'{n}_{stage}').text = ''\n",
    "op(f\"{x['a']}_{stage}\").text = ''\n",
    "op('%s_compute' % n).text = ''\n",
    "op('{}_compute'.format(n)).text = ''\n",
    "op(n + '_compute').text = ''\n",
    "op('g1_' + stage).text = ''\n",
    "op('_'.join([n, stage])).text = ''\n",
    "op(me.name.replace('_info', '_compute')).text = ''\n",
    "ops('g1_*')\n", "parent().findChildren(name='*_compute')\n", "ops('../g1_c*')\n",
    "op('g1').docked[0].text = ''\n",
    # a name put together in steps, its parts from elsewhere
    "base = me.name + '_'\nop(base + stage).text = ''\n",
    "base = 'g1_'\nbase += stage\nop(base).text = ''\n",
    "base = f'{n}_'\nop(base + stage).text = ''\n",
    "end = '_' + stage\nop(n + end).text = ''\n",
    "op(''.join([n, '_', stage])).text = ''\n",
    "sep = '_'\nop(sep.join((n, stage))).text = ''\n",
    "x = ''; op('g1_' + stage).text = \"\"\n",
    "# don't: \"\"\"\nop(\"g1_\" + stage).text = ''  # isn't\n",
    # the parameters under another name
    "p = op('g1').par\np.mode = 1\n",
    "p = op('g1').par\nsetattr(p, 'mode', 1)\n",
    "p = op('g1').par  # its parameters\nfor k in ('mode',):\n\tp[k] = 1\n",
    "for p in op('g1').pars('*dat'):\n\tp.eval().text = ''\n",
    "for p in op('g1').pars():\n\tprint(p.eval())\n",
    "for p in op('g1').pars('*'):\n\tprint(p.eval())\n",
    "for p in op('g1').pars(wanted):\n\tprint(p.eval())\n",
    "getattr(op('g1').par, stage + 'dat').eval().text = ''\n",
    "op('g1').par[f'{stage}dat'].eval().text = ''\n",
    # the DATs without a name
    "[d for d in ops('*') if d.dock == op('g1')][0].text = ''\n",
    "for d in getattr(op('g1'), 'docked'):\n\td.text = ''\n",
    "for d in parent().children:\n\tif 'comp' in d.name:\n\t\td.text = ''\n",
    "parent().findChildren(type=textDAT)[1].text = ''\n",
    "for d in ops('*'):\n\tprint(d.text)\n",
    "for d in parent().ops('../*'):\n\tprint(d.text)\n",
    "for d in ops(wanted):\n\tprint(d.text)\n")] + [
    {"name": "m", "type": "merge", "family": "DAT", "parameters": {"dat": "g1_comp*"}},
    {"name": "m", "type": "merge", "family": "DAT", "parameters": {"dat": "a b g[1-5]_compute"}},
    {"name": "m", "type": "select", "family": "DAT", "parameters": {"dat": "*_compute"}},
    {"name": "m", "type": "merge", "family": "DAT", "parameters": {"dat": "g?_c*"}},
    {"name": "m", "type": "text", "family": "DAT", "expressions": {
        "file": "op('g1').par.computedat.eval().par.file"}},
    {"name": "m", "type": "table", "family": "DAT", "rows": [["g1:mode", "1"]]},
], ids=str)
def test_a_stage_the_design_may_reach_another_way_stays(other):
    """Our guidance says to find the DAT by the parameter, not by its name. In doubt it stays."""
    assert _docked(_top(pixel_shader=PIXEL), "TOP:glsl", other) == ALL_TOP


@pytest.mark.parametrize("text", [
    "\n".join(json.dumps({"id": i, "name": f"n {i}", "on": True}) for i in range(26000)),
    json.dumps([{"id": i, "name": f"n {i}", "on": True} for i in range(26000)]),
    json.dumps(json.dumps([{"id": i, "name": f"n {i}"} for i in range(30000)]))[1:],
    "'" + "a" * 500000 + "?=" + " \"" * 250000,
], ids=["lines", "one line", "JSON in JSON, cut", "a long word"])
def test_a_large_text_is_read_in_a_moment(text):
    """A megabyte of JSON in a Text DAT: a second at the most here; the time grew with the
    square of the size, and was half a minute and more."""
    assert len(text) > 900000
    began = time.perf_counter()
    words = design_words.Words({"operators": [_script(text)]})
    assert not words.name("g1_compute", "_compute") and not words.parameter("mode")
    assert time.perf_counter() - began < 10


@pytest.mark.parametrize("other", [
    _script("op('noise1').par.period = 2\nprint('it is 50% done', mode)\n"),
    _script("op('g2_compute').text = ''\nmode = 'pixel art'\n"),
    _script("for i in range(3):\n\top(f'noise{i}').bypass = True\n"),
    _script("p = parent().par\np.Speed = 1\nprint('', p.Speed)\n"),
    _script("for p in op('noise1').pars('t?', 'r?'):\n\tp.val = 0\nfor o in ops('noise*'):\n\to.cook()\n"),
    _script("base = 'noise_'\nif __name__ == '__main__':\n\top(base + str(1)).cook()\n"),
    {"name": "m", "type": "merge", "family": "CHOP", "parameters": {"chop": "*"}},
    {"name": "m", "type": "select", "family": "CHOP", "parameters": {"channames": "noise* tx"}},
    {"name": "g2", "type": "glsl", "family": "TOP", "pixel_shader":
        "uniform float mode;\nout vec4 fragColor;\nvoid main() { float c=mode*2.; fragColor=vec4(c); }\n"},
    {"name": "g2", "type": "glsl", "family": "TOP", "parameters": {"computedat": "other"}},
    {"name": "s", "type": "switch", "family": "TOP", "parameters": {"mode": "compute"}},
], ids=str)
def test_a_design_that_says_nothing_of_the_stage_keeps_none(other):
    assert _docked(_top(pixel_shader=PIXEL), "TOP:glsl", other) == ALL_TOP - {"g1_compute"}


def test_a_method_or_a_dat_of_a_glsl_copy_pop_reached_by_a_parameter():
    for text, stays in (("op('g1').par.vertcomputemethod = 'custom'", {"g1_vertCompute"}),
                        ("op('g1').par.primcomputedat.eval()", {"g1_primCompute"}),
                        ("op(n + '_vertCompute')", {"g1_vertCompute"}),
                        ("op('g1').docked", {"g1_vertCompute", "g1_primCompute"})):
        assert _docked(_copy(), "POP:glslcopy", _script(text)) == \
            {"g1_ptCompute", "g1_info"} | stays, text


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@KINDS
@TOPS
@pytest.mark.parametrize("op, out, link", [
    (dict(pixel_shader=PIXEL), "g1_compute", "computedat"),
    (dict(shader=PIXEL, params={"computedat": ""}), "g1_compute", "computedat"),
    (dict(), "g1_compute", "computedat"),
    (dict(params={"mode": "vertexpixel"}), "g1_compute", "computedat"),
    (dict(params={"mode": {"value": 0}}), "g1_compute", "computedat"),
    (dict(params={"vertexdat": "v"}), "g1_compute", "computedat"),
    (dict(params={"mode": "compute"}, compute_shader=COMPUTE), "g1_pixel", "pixeldat"),
    (dict(params={"Mode": "Compute Shader"}, compute_shader=COMPUTE), "g1_pixel", "pixeldat"),
    (dict(params={"mode": "compute"}), "g1_pixel", "pixeldat"),
    # no mode: a compute shader alone is run (ticket 276)
    (dict(compute_shader=COMPUTE), "g1_pixel", "pixeldat"),
    (dict(params={"computedat": "own"}), "g1_pixel", "pixeldat"),
    (dict(compute_shader=COMPUTE, uniforms=[{"name": "uA", "type": "float", "value": 1.0}]),
     "g1_pixel", "pixeldat"),
])
def test_the_stage_a_glsl_top_does_not_run_is_left_out(tmp_path, kind, type, op, out, link):
    own = [{"name": "own", "type": "text", "family": "DAT", "text": COMPUTE}]
    b = _build(tmp_path, [_top(type, **op), *own], kind)
    named = {"g1_compute"} if (op.get("params") or {}).get("computedat") else set()
    assert b.helpers == ALL_TOP - {out} - named
    assert b.parm[link] == '0 ""'
    assert not list(b.folder.glob(f"{out}.*"))
    assert not [w for w in b.build_warnings if out in w]
    assert out in b.left_out() and "keep_helpers" in b.left_out()


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@KINDS
@pytest.mark.parametrize("params, out", [
    (None, {"g1_primCompute", "g1_vertCompute"}),
    ({"primcomputemethod": "default", "vertcomputemethod": "default"},
     {"g1_primCompute", "g1_vertCompute"}),
    ({"primcomputemethod": "custom"}, {"g1_vertCompute"}),
    ({"vertcomputemethod": "custom"}, {"g1_primCompute"}),
    ({"vertcomputemethod": "custom", "primcomputemethod": "custom"}, set()),
])
def test_a_glsl_copy_pop_has_the_methods_that_are_custom(tmp_path, kind, params, out):
    b = _build(tmp_path, _copy(params), kind)
    assert b.helpers == ALL_COPY - out
    for role in ("primCompute", "vertCompute", "ptCompute"):
        assert b.parm[f"{role.lower()}dat"] == ('0 ""' if f"g1_{role}" in out else f"0 g1_{role}")
    assert bool(b.left_out()) == bool(out)


# --------------------------------------------------------------------------------------
# What stays
# --------------------------------------------------------------------------------------

@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@KINDS
@TOPS
@pytest.mark.parametrize("op, more", [
    (dict(pixel_shader=PIXEL, compute_shader=COMPUTE), []),
    (dict(pixel_shader=PIXEL, keep_helpers=True), []),
    (dict(pixel_shader=PIXEL, keep_helpers="yes"), []),
    (dict(compute_shader=COMPUTE, keep_helpers=True), []),
    (dict(pixel_shader=PIXEL, params={"computedat": "g1_compute"}), []),
    # which stage runs is decided while the project runs
    (dict(pixel_shader=PIXEL, params={"mode": {"expr": "int(me.time.frame) % 2"}}), []),
    (dict(pixel_shader=PIXEL, expressions={"mode": "op('c')['m']"}), []),
    (dict(pixel_shader=PIXEL, params={"mode": "no such word"}), []),
    # the design names the DAT elsewhere
    (dict(pixel_shader=PIXEL), [{"name": "t", "type": "text", "family": "DAT",
                                 "text": "op('g1_compute').text = ''\n"}]),
    (dict(pixel_shader=PIXEL), [{"name": "g2", "type": "glsl", "family": "TOP",
                                 "parameters": {"mode": "compute", "computedat": "g1_compute"}}]),
    (dict(pixel_shader=PIXEL), [{"name": "s", "type": "null", "family": "DAT",
                                 "parameters": {"x": {"expr": "op('./g1_compute').numRows"}}}]),
], ids=str)
def test_a_stage_the_design_has_to_do_with_stays(tmp_path, kind, type, op, more):
    try:
        b = _build(tmp_path, [_top(type, **op), *more], kind)
    except ValueError as e:         # a word the menu does not have, where the KB is there
        assert "no such word" in str(e)
        return
    assert b.helpers == ALL_TOP
    assert (b.parm["computedat"], b.parm["pixeldat"]) == ("0 g1_compute", "0 g1_pixel")
    assert not [w for w in b.build_warnings if "keep_helpers" in w]     # "does not read" it
    if not (more and more[0]["name"] == "g2"):          # (g2 has no pixel DAT itself)
        assert b.left_out() == ""


@KINDS
def test_the_designs_own_dat_of_that_name_stays_and_is_linked(tmp_path, kind):
    own = {"name": "g1_compute", "type": "text", "family": "DAT", "text": "// mine\n"}
    for ops in ([_top(pixel_shader=PIXEL), own], [own, _top(pixel_shader=PIXEL)]):
        b = _build(tmp_path, ops, kind)
        assert b.helpers == ALL_TOP and b.parm["computedat"] == "0 g1_compute"


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@KINDS
@pytest.mark.parametrize("type, family, helpers", [
    ("glsl", "MAT", {"g1_info", "g1_pixel", "g1_vertex"}),
    ("glsl", "COMP", {"g1_pixel", "g1_info"}),
    ("glsl", "POP", {"g1_compute", "g1_info"}),
    ("glsladv", "POP", {"g1_compute", "g1_info"}),
    ("ramp", "TOP", {"g1_keys"}), ("timer", "CHOP", {"g1_callbacks"})])
def test_nothing_is_left_out_elsewhere(tmp_path, kind, type, family, helpers):
    b = _build(tmp_path, {"name": "g1", "type": type, "family": family}, kind)
    assert b.helpers == helpers and b.left_out() == ""


def test_every_operator_of_the_rule_and_its_words_are_the_knowledge_bases():
    from core import unused_stages
    specs = node_layout.load_docked_specs()
    for table in (unused_stages._RUNS, unused_stages._ERRORS, unused_stages._QUIET):
        for token, roles in table.items():
            assert set(roles) <= {spec["role"] for spec in specs[token]}, token


@pytest.mark.requires_kb
def test_the_words_of_the_menus_are_touchdesigners():
    from core import menu_index, starting_values, unused_stages
    index = menu_index.installed()
    for token, roles in unused_stages._RUNS.items():
        for menu, words, runs in roles.values():
            found = index.find(token, menu)
            assert found is not None, (token, menu)
            assert list(words) == list(found.menu["menuNames"]), (token, menu)
            assert runs in words
            for place, (name, label) in enumerate(zip(found.menu["menuNames"], found.menu["menuLabels"])):
                ways = {name, "".join(label.lower().split()), str(place)}
                assert ways <= set(words[name]), (token, menu, name)


# --------------------------------------------------------------------------------------
# The answer, and the way back
# --------------------------------------------------------------------------------------

def test_the_answer_names_them_once_and_its_two_ways_work(tmp_path):
    two = [_top(pixel_shader=PIXEL), {**_top(pixel_shader=PIXEL), "name": "g2"}]
    said = _build(tmp_path / "1", two).left_out()
    assert said.startswith("g1_compute, g2_compute: ") and said.count("g1_compute") == 1
    assert _build(tmp_path / "2", _top(pixel_shader=PIXEL, keep_helpers=True)).helpers == ALL_TOP
    assert said.index("keep_helpers") < said.index('"mode"')        # the one that changes nothing


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@KINDS
@pytest.mark.parametrize("op, more, runs", [
    (_top(compute_shader=COMPUTE), {"keep_helpers": True}, "compute"),
    (_top(compute_shader=COMPUTE), {"pixel_shader": PIXEL, "parameters": {"mode": "vertexpixel"}},
     "vertexpixel"),
    (_top(pixel_shader=PIXEL), {"keep_helpers": True}, None),
    (_top(pixel_shader=PIXEL), {"compute_shader": COMPUTE, "parameters": {"mode": "compute"}},
     "compute"),
])
def test_the_ways_the_answer_names_do_what_it_says(tmp_path, kind, op, more, runs):
    said = _build(tmp_path / "1", op, kind).left_out()
    assert '"keep_helpers": true' in said and '"mode"' in said
    b = _build(tmp_path / "2", {**op, **more}, kind)
    assert b.helpers == ALL_TOP and b.left_out() == "" and b.build_warnings == []
    assert b.parm.get("mode") == (f"0 {runs}" if runs else None)


# --------------------------------------------------------------------------------------
# A shader the design gives that does not run
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("op, set_it", [
    (_top(pixel_shader=PIXEL, compute_shader=COMPUTE),
     [{"mode": "compute"}, {"mode": "vertexpixel"}]),
    (_top("glslmulti", shader=PIXEL, compute_shader=COMPUTE),
     [{"mode": "compute"}, {"mode": "vertexpixel"}]),
    (_copy(primCompute=COMPUTE),
     [{"primcomputemethod": "custom"}, {"primcomputemethod": "default"}]),
    (_copy(vertCompute=COMPUTE),
     [{"vertcomputemethod": "custom"}, {"vertcomputemethod": "default"}]),
])
def test_a_shader_that_does_not_run_is_said_by_both_tools(op, set_it):
    refused, said = _both_say(op)
    assert refused == [] and len(said) == 1 and "does not run" in said[0], said
    for params in set_it:                               # each way the sentence names ends it
        assert all(f'"{key}": "{value}"' in said[0] for key, value in params.items()), said
        assert _both_say({**op, "parameters": params}) == ([], [])
    menu = next(iter(set_it[0]))
    for text in (f"op('g1').par.{menu} = 'custom'", f"p = op('g1').par\np.{menu} = 'custom'"):
        parts = design_parts.settle({"operators": [op, _script(text)]})
        assert parts.link_texts == []                   # the design switches it itself


@pytest.mark.parametrize("op", [
    _top(pixel_shader=PIXEL), _top(compute_shader=COMPUTE), _top(), _copy(),
    _top(pixel_shader=PIXEL, compute_shader=COMPUTE, params={"mode": {"expr": "me.digits"}}),
    _copy(ptCompute=COMPUTE), {**_top(pixel_shader=PIXEL), "family": "MAT"},
])
def test_no_word_where_every_shader_given_runs(op):
    assert _both_say(op) == ([], [])


# --------------------------------------------------------------------------------------
# keep_helpers for a component, and for the design
# --------------------------------------------------------------------------------------

def _box(*inside, name="box", **more):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(inside), **more}


@KINDS
@pytest.mark.parametrize("ops, more, helpers", [
    ([_box(_top(pixel_shader=PIXEL), keep_helpers=True)], {}, ALL_TOP),
    ([_box(_box(_top(pixel_shader=PIXEL), name="in"), keep_helpers="yes")], {}, ALL_TOP),
    ([_top(pixel_shader=PIXEL)], {"keep_helpers": True}, ALL_TOP),
    ([_box(_top(pixel_shader=PIXEL))], {"keep_helpers": True}, ALL_TOP),
    # the nearest one counts
    ([_box(_top(pixel_shader=PIXEL, keep_helpers=False), keep_helpers=True)], {},
     ALL_TOP - {"g1_compute"}),
    ([_box(_top(pixel_shader=PIXEL), keep_helpers=False)], {"keep_helpers": True},
     ALL_TOP - {"g1_compute"}),
    ([_box(name="a", keep_helpers=True), _box(_top(pixel_shader=PIXEL))], {},
     ALL_TOP - {"g1_compute"}),
    ([_box(_top(pixel_shader=PIXEL, keep_helpers=None), keep_helpers=True)], {}, ALL_TOP),
])
def test_keep_helpers_holds_for_everything_inside(tmp_path, kind, ops, more, helpers):
    b = _build(tmp_path, ops, kind, **more)
    assert b.helpers == helpers and (b.left_out() == "") == (helpers == ALL_TOP)
    assert not [w for w in b.build_warnings if "keep_helpers" in w]
    assert node_layout.design_layout({"operators": ops, **more}, as_tox=kind == "tox") == b._placed


@pytest.mark.parametrize("design, where", [
    ({"operators": [_top()], "keep_helpers": "all"}, "the design"),
    ({"operators": [_box(_top(), keep_helpers=2)]}, "'box'"),
    ({"containers": [_box(_top(), keep_helpers=[])]}, "'box'"),
])
def test_a_keep_helpers_around_it_is_a_yes_or_a_no_too(design, where):
    said = [p for p in design_parts.settle(design).problems if "keep_helpers" in p]
    assert len(said) == 1 and said[0].startswith(where) and "true or false" in said[0]


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
def test_the_answer_quotes_what_touchdesigner_says_after_a_switch(tmp_path):
    """Read in 2025.33550 on built files: who meets the message finds the sentence by it."""
    says = {"computedat": "No compute shader specified.",
            "pixeldat": "A pixel shader must be specified.",
            "primcomputedat": "Primitive Shader DAT not found, reverting to default shader",
            "vertcomputedat": "Vertex Shader DAT not found, reverting to default shader"}
    for n, (op, links) in enumerate((
            (_top(pixel_shader=PIXEL), ["computedat"]), (_top(compute_shader=COMPUTE), ["pixeldat"]),
            (_copy(), ["primcomputedat", "vertcomputedat"]),
            (_copy({"vertcomputemethod": "custom"}), ["primcomputedat"]),
            ([_top(pixel_shader=PIXEL), {**_top(pixel_shader=PIXEL), "name": "g2"},
              {**_copy({"vertcomputemethod": "custom"}), "name": "g3"}],
             ["computedat", "primcomputedat"]))):
        said = _build(tmp_path / str(n), op).left_out()
        assert {link: said.count(f'"{word}"') for link, word in says.items()} == \
            {link: int(link in links) for link in says}, said
        assert all(f'"{link}"' in said for link in links), said


def test_the_name_in_the_answer_is_a_path(tmp_path):
    box = {"name": "box", "type": "base", "family": "COMP", "operators": [_top()]}
    assert _build(tmp_path, [box]).left_out().startswith("box/g1_compute: ")


def test_a_file_of_an_earlier_build_is_left_and_named(tmp_path):
    (tmp_path / "shaders").mkdir()
    (tmp_path / "shaders" / "g1_compute.glsl").write_text("// by hand\n", encoding="utf-8")
    b = _build(tmp_path, _top(pixel_shader=PIXEL))
    assert (tmp_path / "shaders/g1_compute.glsl").read_text(encoding="utf-8") == "// by hand\n"
    said = [w for w in b.build_warnings if "shaders/g1_compute.glsl" in w]
    assert len(said) == 1 and "so the build makes no 'g1_compute'" in said[0], said
    assert '"compute_shader" of \'g1\'' in said[0]


def test_the_layout_knows_which_are_built(tmp_path):
    design = {"operators": [_top(pixel_shader=PIXEL)]}
    docked = {child for node in design_reader.read(design).walk() for _slot, child in
              node_layout.docked_children(node.raw, "g1", "TOP:glsl",
                                          node_layout.load_docked_specs(),
                                          tree=design_reader.read(design))}
    assert docked == {"g1_pixel", "g1_info"}


# --------------------------------------------------------------------------------------
# A stage the design leaves empty itself
# --------------------------------------------------------------------------------------

EMPTY = pytest.mark.parametrize("empty", [{"value": ""}, {"value": "", "mode": "constant"},
                                          {"raw": ""}], ids=str)
NEEDED = [
    ("glsl", "TOP", {}, "pixeldat", "A pixel shader must be specified."),
    ("glslmulti", "TOP", {"mode": "vertexpixel"}, "pixeldat", "A pixel shader must be specified."),
    ("glsl", "TOP", {"mode": "compute"}, "computedat", "No compute shader specified."),
    ("glsl", "MAT", {}, "pdat", "Both a vertex and a pixel shader must be specified."),
    ("glsl", "MAT", {}, "vdat", "Both a vertex and a pixel shader must be specified."),
    ("glsl", "COMP", {}, "pixeldat", "Pixel Shader cannot be empty."),
    ("glslcopy", "POP", {}, "ptcomputedat", "Point Shader DAT not found"),
]
SILENT = [
    ("glsl", "POP", {}, "computedat", "passes its input through unchanged"),
    ("glsladv", "POP", {}, "computedat", "passes its input through unchanged"),
    ("glslcopy", "POP", {"primcomputemethod": "custom"}, "primcomputedat",
     "Primitive Shader DAT not found, reverting to default shader"),
    ("glslcopy", "POP", {"vertcomputemethod": "custom"}, "vertcomputedat",
     "Vertex Shader DAT not found, reverting to default shader"),
]
FINE = [("glsl", "TOP", {}, "computedat"), ("glslmulti", "TOP", {"mode": "compute"}, "pixeldat"),
        ("glslcopy", "POP", {}, "primcomputedat"), ("glslcopy", "POP", {}, "vertcomputedat"),
        ("glsl", "TOP", {"mode": {"expr": "me.digits"}}, "computedat")]


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@EMPTY
@KINDS
@pytest.mark.parametrize("type, family, params, link, error", NEEDED)
def test_an_empty_stage_that_is_an_error_is_refused(tmp_path, type, family, params, link, error,
                                                    empty, kind):
    op = {"name": "g1", "type": type, "family": family, "parameters": {**params, link: empty}}
    problems, _ = _both_say(op)
    assert len(problems) == 1 and error in problems[0] and "'g1'" in problems[0], problems
    with pytest.raises(ValueError) as e:
        _build(tmp_path, op, kind)
    assert str(e.value) == problems[0]
    # what the sentence advises
    field = problems[0].split('Give the shader in "')[1].split('"')[0]
    b = _build(tmp_path, {**op, field: "// mine\n", "parameters": params}, kind)
    assert (b.folder / f"{b.parm[link].split()[1]}.text").read_bytes().endswith(b"// mine\n")


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@EMPTY
@KINDS
@pytest.mark.parametrize("type, family, params, link, said", SILENT)
def test_an_empty_stage_that_is_no_error_is_built_and_said(tmp_path, type, family, params, link,
                                                           said, empty, kind):
    op = {"name": "g1", "type": type, "family": family, "parameters": {**params, link: empty}}
    problems, warned = _both_say(op)
    assert problems == [] and len(warned) == 1 and said in warned[0]
    b = _build(tmp_path, op, kind)
    assert b.parm[link] == '0 ""' and [w for w in b.build_warnings if w in warned] == warned


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@EMPTY
@pytest.mark.parametrize("type, family, params, link", FINE)
def test_an_empty_stage_that_does_not_run_is_fine(tmp_path, type, family, params, link, empty):
    op = {"name": "g1", "type": type, "family": family, "parameters": {**params, link: empty}}
    assert _both_say(op) == ([], [])
    b = _build(tmp_path, op)
    assert b.parm[link] == '0 ""' and not [
        w for w in b.build_warnings if "unchecked" not in w]


@EMPTY
def test_both_kinds_of_empty_stage_without_the_knowledge_base(empty):
    for kind, family, params, link, *said in NEEDED + SILENT + FINE:
        got = _both_say({"name": "g1", "type": kind, "family": family,
                         "parameters": {**params, link: empty}})
        assert [len(part) for part in got] == [[1, 0], [0, 1], [0, 0]][
            0 if said and (kind, family, params, link, *said) in NEEDED else 1 if said else 2]


@pytest.mark.requires_kb        # a build that writes a parameter asks for its name
@KINDS
@pytest.mark.parametrize("op, row, hidden", [
    (_top(pixel_shader=PIXEL), ["pixel", "info"], set()),
    (_top(pixel_shader=PIXEL, keep_helpers=True), ["pixel", "info", "compute"], {"compute"}),
    (_top(params={"mode": "compute"}), ["compute", "info"], set()),
    (_top("glslmulti", compute_shader=COMPUTE), ["compute", "info"], set()),
    (_top(params={"mode": "compute"}, keep_helpers=True), ["compute", "pixel", "info"], set()),
    (_top(params={"mode": {"expr": "me.digits"}}), ["pixel", "info", "compute"], {"compute"}),
    (_copy(), ["ptCompute", "info"], set()),
    (_copy({"primcomputemethod": "custom"}), ["ptCompute", "primCompute", "info"], set()),
    ({**_copy({"vertcomputemethod": "custom"}), "keep_helpers": True},
     ["ptCompute", "vertCompute", "info", "primCompute"], {"primCompute"}),
], ids=lambda v: None if not isinstance(v, list) else "-".join(v))
def test_the_dat_of_a_stage_that_runs_is_shown(tmp_path, kind, op, row, hidden):
    """TouchDesigner makes the compute DAT hidden, in Compute mode too: with the pixel DAT left
    out, the one shader there is would be out of sight."""
    b = _build(tmp_path, [op], kind)
    here = {n.stem: n.read_text(encoding="utf-8") for n in tmp_path.rglob("g1_*.n")}
    assert {n for n, text in here.items() if "showDocked off" in text} == {f"g1_{h}" for h in hidden}
    assert all("viewer 1" in text for text in here.values())
    tiles = {n: text.split("\ntile ")[1].split()[:2] for n, text in here.items()}
    assert sorted(here, key=lambda n: int(tiles[n][0])) == [f"g1_{r}" for r in row]
    assert node_layout.design_layout({"operators": [op]}, as_tox=kind == "tox") == b._placed


@KINDS
def test_keep_helpers_is_a_yes_or_a_no(tmp_path, kind):
    op = _top(keep_helpers="some")
    said = ["'g1': \"keep_helpers\" must be true or false. true keeps every helper DAT "
            "TouchDesigner makes with the operator."]
    assert _both_say(op)[0] == said
    with pytest.raises(ValueError) as e:
        _build(tmp_path, op, kind)
    assert [str(e.value)] == said
    assert _build(tmp_path, _top(keep_helpers=False), kind).helpers == ALL_TOP - {"g1_compute"}



@pytest.mark.requires_kb
@pytest.mark.parametrize("op, code, said", [
    ({"name": "g1", "type": "glsl", "family": "TOP",
      "parameters": {"mode": "compute", "computedat": {"value": ""}}}, "errors",
     "No compute shader specified."),
    ({"name": "g1", "type": "glsl", "family": "POP",
      "parameters": {"computedat": {"value": ""}}}, "warnings", "TouchDesigner says nothing"),
])
def test_td_validate_says_it_in_the_same_words(op, code, said):
    from core.format_converter import DesignError, FormatConverter
    from validation.td_rules_validator import TDRulesValidator
    problems, warned = _both_say(op)
    assert said in (problems + warned)[0]
    try:
        result = TDRulesValidator().validate(
            FormatConverter().from_builder({"operators": [copy.deepcopy(op)]}))
    except DesignError as e:
        assert code == "errors" and problems[0] in str(e)
        return
    assert (problems + warned)[0] in [w.message for w in getattr(result, code)]
