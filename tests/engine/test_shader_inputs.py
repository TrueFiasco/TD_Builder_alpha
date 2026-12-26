"""A shader gets the text and the numbers the design gives, or both tools say what does not
fit (tickets 268, 272 and 276).

Three rules, each in one place that td_validate and both builders ask:

  core/glsl_uniforms.settle    `uniforms`, the parameters `vec0name`, `vec0valuex` ... and
                               `expressions` describe one set of uniforms
  core/design_parts.settle     a text that does not reach the shader it is for: a compute
                               shader in `shader`, the name of a file in a shader's place
  core/design_parts.compute_alone   a GLSL TOP with nothing but a compute shader runs it
"""
import copy
import functools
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

from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.requires_kb


@pytest.fixture(autouse=True)
def _ends_with_its_folder(request):
    """Only a build that says it is linked needs its packed file (``no_packing``)."""
    request.getfixturevalue("can_pack" if "linked" in request.node.name else "no_packing")


PIXEL = ("uniform float uTime;\nuniform float uGain;\nout vec4 fragColor;\n"
         "void main() { fragColor = vec4(uTime * uGain); }\n")
COMPUTE = ("layout (local_size_x = 8, local_size_y = 8) in;\nvoid main() {\n"
           "    TDImageStoreOutput(0, gl_GlobalInvocationID, vec4(0.25, 0.5, 0.75, 1.0));\n}\n")
SECONDS = "absTime.seconds"
KINDS = [("TOP", "glsl"), ("TOP", "glslmulti"), ("POP", "glsl"), ("POP", "glsladv")]


def glsl(family="TOP", kind="glsl", **more):
    shader = {} if {"shader", "compute_shader", "compute"} & set(more) else \
        {"shader": PIXEL if family == "TOP" else COMPUTE}
    return {"name": "g1", "type": kind, "family": family, **shader, **more}


NOISE = {"name": "noise1", "type": "noise", "family": "TOP"}


@functools.lru_cache(maxsize=1)
def _stack():
    from api.validate import build_validation_stack
    return build_validation_stack()


class Answer:
    """What both tools make of a design: ``errors`` and ``warnings`` of td_validate; ``said``,
    the warnings of the builds; ``adjusted``; ``parm``, the lines of each operator's
    parameters by name; ``text``, the text of a DAT. The two kinds of file hold the same."""


def _files(root):
    parm, text = {}, {}
    for file in root.rglob("*.parm"):
        lines = {}
        for line in file.read_text(encoding="utf-8").split("\n"):
            if line not in ("?", ""):
                code, _, rest = line.partition(" ")
                assert code not in lines, f"{file.name}: {code} twice"
                lines[code] = rest
        parm[file.stem] = lines
    for file in root.rglob("*.text"):
        text[file.stem] = file.read_bytes().decode("utf-8", "replace")
    return parm, text


def ask(tmp_path, *operators, **design) -> Answer:
    design = {"operators": list(operators), **design}
    before = copy.deepcopy(design)
    got = Answer()
    _reg, conv, pipeline = _stack()
    report = pipeline.validate(conv.from_builder(copy.deepcopy(design)), "t")
    got.errors = [e.message for e in report.get_errors()]
    got.warnings = [w.message for w in report.get_warnings()]
    toe = ToeBuilderBridge(str(tmp_path / "toe"), verbose=False)
    tox = ToxBuilder(str(tmp_path / "tox"), verbose=False)
    toe.build_from_design(design, "p")
    tox.build_tox(design, "p")
    assert design == before, "a build wrote to the design"
    got.said, got.adjusted = toe.build_warnings, toe.adjusted()
    assert tox.adjusted() == got.adjusted
    assert [w.replace(".tox", ".toe") for w in tox.build_warnings] == got.said
    got.parm, got.text = _files(tmp_path / "toe" / "p.toe.dir" / "project1")
    parm, text = _files(tmp_path / "tox" / "p.tox.dir" / "p")
    for lines in parm.values():             # a .tox has its files in its component's folder
        if "file" in lines:
            lines["file"] = lines["file"].replace("/p/", "/")
    assert (parm, text) == (got.parm, got.text)
    return got


def quiet(got) -> bool:
    return not got.errors and not got.said and not [
        w for w in got.warnings if "will draw nothing" not in w and "metadata" not in w]


def refused(tmp_path, *operators, **design) -> str:
    """The one sentence both tools refuse the design with."""
    from core.format_converter import DesignError
    design = {"operators": list(operators), **design}
    _reg, conv, pipeline = _stack()
    try:
        report = pipeline.validate(conv.from_builder(copy.deepcopy(design)), "t")
        errors = [e.message for e in report.get_errors()]
    except DesignError as e:            # said before the stages; td_validate lists each
        errors = e.problems
    assert len(errors) == 1, errors
    for build in (lambda: ToeBuilderBridge(str(tmp_path), verbose=False).build_from_design(design, "p"),
                  lambda: ToxBuilder(str(tmp_path), verbose=False).build_tox(design, "p")):
        with pytest.raises(ValueError) as stopped:
            build()
        assert errors[0] in str(stopped.value)
    return errors[0]


# --- ticket 268: the shader's DAT, its text and its numbers -------------------------------

@pytest.mark.parametrize("kind", ["glsl", "glslmulti"])
@pytest.mark.parametrize("uniforms", [{}, {"uGain": 1.0}])
@pytest.mark.parametrize("link, want", [
    ("op('frag')", "49 0 op('frag')"), ({"expr": "op('frag')"}, "49 0 op('frag')"),
    ("frag", "0 frag"), ({"raw": "op('frag')"}, "0 op('frag')")])
def test_a_shader_dat_given_as_an_expression_is_one(tmp_path, kind, uniforms, link, want):
    frag = {"name": "frag", "type": "text", "family": "DAT", "text": PIXEL}
    op = {"name": "g1", "type": kind, "family": "TOP", "parameters": {"pixeldat": link}}
    got = ask(tmp_path, frag, dict(op, uniforms=uniforms) if uniforms else op)
    assert got.parm["g1"]["pixeldat"] == want
    assert "g1_pixel" not in got.parm
    assert quiet(got) or "raw" in link      # which both tools name as written unchecked


@pytest.mark.parametrize("kind, field, mode, text", [
    ("glsl", "shader", "compute", COMPUTE), ("glsl", "content", "Compute Shader", COMPUTE),
    ("glslmulti", "text", {"value": "compute"}, COMPUTE), ("glsl", "text", 1, PIXEL),
    ("glslmulti", "shader", "vertexpixel", COMPUTE), ("glsl", "shader", "compute", PIXEL)])
def test_a_compute_shader_in_the_pixel_shaders_field_is_refused(tmp_path, kind, field, mode, text):
    op = {"name": "g1", "type": kind, "family": "TOP", field: text, "parameters": {"mode": mode}}
    said = refused(tmp_path, op)
    assert f'"{field}"' in said and '"compute_shader"' in said
    assert ("local_size" in said) == (text is COMPUTE)


@pytest.mark.parametrize("more", [
    {}, {"parameters": {"mode": "vertexpixel"}}, {"parameters": {"mode": "Compute Shader"}},
    {"parameters": {"mode": "compute"}}, {"parameters": {"vertexdat": "vert"}}])
def test_the_way_a_compute_shader_is_sent_runs_it(tmp_path, more):
    """A design with another ``mode`` that only moved the text ran the pixel shader's example."""
    vert = {"name": "vert", "type": "text", "family": "DAT", "text": "void main() {}\n"}
    said = refused(tmp_path, vert, glsl(shader=COMPUTE, **more))
    set_mode = re.search(r'"mode": "(\w+)"', said)
    assert bool(set_mode) == (more.get("parameters", {}).get("mode") != "compute")
    params = dict(more.get("parameters", {}), **({"mode": set_mode[1]} if set_mode else {}))
    got = ask(tmp_path / "after", vert, glsl(compute_shader=COMPUTE, parameters=params))
    assert got.parm["g1"]["mode"] == "0 compute" and quiet(got)


def test_a_shader_that_can_only_be_a_compute_shader_is_refused_without_a_mode(tmp_path):
    said = refused(tmp_path, glsl(shader="// layout\n" + COMPUTE))
    assert '"compute_shader"' in said
    # and the advice works
    got = ask(tmp_path / "after", glsl(compute_shader=COMPUTE))
    assert got.parm["g1"]["mode"] == "0 compute" and quiet(got)


@pytest.mark.parametrize("op", [
    glsl(shader=PIXEL),
    glsl(shader="// layout (local_size_x = 8) in;\n" + PIXEL),
    glsl(shader=PIXEL, parameters={"mode": "vertexpixel"}),
    glsl(shader=PIXEL, parameters={"mode": {"expr": "me.digits"}}),
    glsl(shader=PIXEL, compute_shader=COMPUTE, parameters={"mode": "compute"}),
    glsl("POP", shader=COMPUTE),
])
def test_a_shader_in_its_own_place_is_left_alone(tmp_path, op):
    assert quiet(ask(tmp_path, op))


FILES = [
    (glsl(shader="shaders/plasma.frag"), "shader", "pixeldat"),
    (glsl(pixel_shader="./shaders/plasma.glsl"), "pixel_shader", "pixeldat"),
    (glsl(compute_shader="a.comp", parameters={"mode": "compute"}), "compute_shader", "computedat"),
    (glsl("POP", shader="shaders/move.glsl"), "shader", "computedat"),
    ({"name": "g1", "type": "glsl", "family": "MAT", "pixel_shader": PIXEL,
      "vertex_shader": "shaders/a.vert"}, "vertex_shader", "vdat"),
    ({"name": "g1", "type": "timer", "family": "CHOP", "callbacks": "scripts/timer.py"},
     "callbacks", "callbacks"),
    ({"name": "g1", "type": "script", "family": "DAT", "text": "scripts/x.py"}, "text", "callbacks"),
]


@pytest.mark.parametrize("op, field, link", FILES, ids=[f"{f}-{i}" for i, (_, f, _) in enumerate(FILES)])
def test_the_name_of_a_file_is_no_shader_and_no_script(tmp_path, op, field, link):
    if op is FILES[1][0]:
        op = {k: v for k, v in op.items() if k != "shader"}
    said = refused(tmp_path, op)
    assert f'"{field}"' in said and "file" in said and f'"{link}"' in said


def test_the_way_the_refusal_of_a_file_names_works(tmp_path):
    dat = {"name": "g1_text", "type": "text", "family": "DAT", "file": "shaders/plasma.frag"}
    said = refused(tmp_path, glsl(shader="shaders/plasma.frag"))
    assert '{"name": "g1_text", "type": "text", "family": "DAT", "file": "shaders/plasma.frag"}' in said
    assert '"parameters": {"pixeldat": "g1_text"}' in said
    for kind in ("toe", "tox"):
        (tmp_path / kind / "shaders").mkdir(parents=True)
        (tmp_path / kind / "shaders" / "plasma.frag").write_text(PIXEL, encoding="utf-8", newline="\n")
    got = ask(tmp_path, dat, {"name": "g1", "type": "glsl", "family": "TOP",
                              "parameters": {"pixeldat": "g1_text"}})
    assert got.parm["g1"]["pixeldat"] == "0 g1_text"
    assert "uTime * uGain" in got.text["g1_text"]
    assert got.said == ["'g1_text': the design gives it no text, so it has the text of the file "
                        "'shaders/plasma.frag', which was in the output folder."]
    assert got.parm["g1_text"]["file"] == "0 shaders/plasma.frag"


@pytest.mark.parametrize("op", [
    {"name": "t1", "type": "text", "family": "DAT", "text": "shaders/plasma.frag"},
    glsl(shader=PIXEL.replace("\n", " ")),                      # one line, and code
])
def test_a_text_that_may_be_a_path_or_is_code_stays(tmp_path, op):
    assert quiet(ask(tmp_path, op))


def _values(parm, block=0):
    return [parm.get(f"vec{block}value{c}") for c in "xyzw"]


@pytest.mark.parametrize("family, kind", KINDS)
@pytest.mark.parametrize("value", [1.0, [1.0]])
def test_one_number_fills_a_vector_as_glsl_does(tmp_path, family, kind, value):
    got = ask(tmp_path, glsl(family, kind, uniforms=[
        {"name": "uTint", "type": "vec3", "value": value}]))
    assert _values(got.parm["g1"])[:3] == ["0 1.0"] * 3
    assert _values(got.parm["g1"])[3] == ("0 0" if family == "TOP" else None) and quiet(got)


@pytest.mark.parametrize("entry, words", [
    ({"type": "vec3", "value": [1, 2]}, "holds 3"),
    ({"type": "vec4", "value": [1, 2, 3]}, "holds 4"),
    ({"type": "vec3", "expr": SECONDS}, "holds 3"),
    ({"type": "vec3", "value": 0, "expr": [SECONDS, SECONDS]}, "holds 3"),
    ({"type": "vec2", "value": [1, 2, 3]}, "holds 2"),
])
def test_too_few_numbers_for_the_type_are_refused_like_too_many(tmp_path, entry, words):
    assert words in refused(tmp_path, glsl(uniforms=[{"name": "uTint", **entry}]))


@pytest.mark.parametrize("family", ["TOP", "POP"])
@pytest.mark.parametrize("size, entry", [
    (3, {}), (2, {"value": 0}), (3, {"value": 0}), (4, {"value": 0.5, "expr": [SECONDS, SECONDS]})])
def test_the_way_too_few_expressions_are_refused_with_is_taken(tmp_path, family, size, entry):
    entry = {"name": "uTint", "type": f"vec{size}", "expr": SECONDS, **entry}
    said = refused(tmp_path, glsl(family, uniforms=[entry]))
    advised = json.loads(re.search(r'"expr": (\[.*?\])', said)[1])
    got = ask(tmp_path / "after", glsl(family, uniforms=[dict(entry, expr=advised)]))
    given = len([e for e in advised if e])
    values = _values(got.parm["g1"])[:size]
    assert all(v.startswith("49 ") and v.endswith(SECONDS) for v in values[:given])
    assert values[given:] == [f"0 {entry.get('value', 0)}"] * (size - given)
    assert quiet(got)


def test_two_numbers_and_an_expression_are_told_to_give_every_number(tmp_path):
    entry = {"name": "uTint", "type": "vec3", "value": [1, 2], "expr": [SECONDS, None, None]}
    said = refused(tmp_path, glsl(uniforms=[entry]))
    assert "holds 3" in said and "gives 2" in said and "Give 3 numbers" in said
    assert '"expr": [' not in said          # which it has already
    got = ask(tmp_path / "after", glsl(uniforms=[dict(entry, value=[1, 2, 3])]))
    assert _values(got.parm["g1"])[1:3] == ["0 2", "0 3"] and quiet(got)


@pytest.mark.parametrize("family", ["TOP", "POP"])
@pytest.mark.parametrize("entry, want", [
    ({"type": "vec3", "expr": {"y": SECONDS}}, ["0 0", "49", "0 0"]),      # by its name
    ({"type": "vec3", "value": 0.5, "expr": {"y": SECONDS}}, ["0 0.5", "49", "0 0.5"]),
    ({"type": "vec2", "expr": [SECONDS, None, None, None]}, ["49", "0 0"]),
    ({"expr": [SECONDS, None, None]}, ["49", "0 0", "0 0"])])           # null is a component
def test_a_component_without_an_expression_stays_a_number(tmp_path, family, entry, want):
    got = ask(tmp_path, glsl(family, uniforms=[{"name": "uTint", **entry}]))
    values = _values(got.parm["g1"])[:len(want)]
    assert ["49" if v.startswith("49 ") else v for v in values] == want and quiet(got)
    if family == "POP":
        assert got.parm["g1"]["vec0type"] == f"0 vec{len(want)}"


@pytest.mark.parametrize("entry", [
    {"value": 1.0}, {"value": [1, 2]},                          # no type: nothing to fill
    {"type": "vec3", "value": [1, 2, 3], "expr": {"y": SECONDS}}])
def test_a_uniform_that_fits_is_left_alone(tmp_path, entry):
    assert quiet(ask(tmp_path, glsl(uniforms=[{"name": "uTint", **entry}])))


@pytest.mark.parametrize("key", ["parameters", "params"])
@pytest.mark.parametrize("uniforms", [{"uGain": 1.5}, [{"name": "uGain", "value": 1.5}]])
def test_uniforms_under_parameters_are_sent_beside_the_name(tmp_path, key, uniforms):
    said = refused(tmp_path, glsl(**{key: {"uniforms": uniforms}}))
    assert '"uniforms"' in said and 'beside "name"' in said and "tx" not in said


def _advice(tmp_path, family, value, **more):
    return refused(tmp_path, NOISE, glsl(family, uniforms=[{"name": "sTex", "value": value, **more}]))


@pytest.mark.parametrize("more", [{}, {"type": "sampler2D"}])
def test_a_texture_is_sent_to_the_place_the_operator_has_for_it(tmp_path, more):
    top, pop = (_advice(tmp_path, family, "noise1", **more) for family in ("TOP", "POP"))
    assert "wire" in top and "sTD2DInputs[0]" in top and "sampler0" not in top
    assert '"sampler0name": "sTex"' in pop and '"sampler0top": "noise1"' in pop
    assert '"expr": "noise1"' not in top + pop


def test_only_an_expression_is_sent_to_expr(tmp_path):
    for text in ("absTime.seconds", "op('lfo1')['chan1']", "1/60", "math.sin(2)"):
        assert f'"expr": "{text}"' in _advice(tmp_path, "TOP", text)
    for text in ("#ff0000", "vec3(1.0)", "1, 0, 0, 1"):
        said = _advice(tmp_path, "TOP", text)
        assert '"expr"' not in said and "[1, 0, 0, 1]" in said


OTHERS = [NOISE, {"name": "lfo1", "type": "lfo", "family": "CHOP"},
          {"name": "table1", "type": "table", "family": "DAT"},
          {"name": "fx", "type": "base", "family": "COMP", "operators": [
              {"name": "noise2", "type": "noise", "family": "TOP"}]}]


def _sent(tmp_path, family, value, **more):
    return refused(tmp_path, *OTHERS, glsl(family, uniforms=[{"name": "uL", "value": value, **more}]))


@pytest.mark.parametrize("family", ["TOP", "POP"])
@pytest.mark.parametrize("value", ["lfo1", "op('lfo1')", 'op("lfo1")', "/project1/lfo1"])
def test_a_chop_is_no_texture_but_a_number_of_it_goes_in_expr(tmp_path, family, value):
    said = _sent(tmp_path, family, value)
    assert "is a CHOP" in said and "texture" not in said and "sampler0" not in said
    entries = json.loads(re.search(r"'expr': (\[\{.*\}\])", said)[1])
    got = ask(tmp_path / "after", *OTHERS, glsl(family, uniforms=entries))
    assert got.parm["g1"]["vec0valuex"].startswith("49 0 op(") and "lfo1')[0]" in got.parm["g1"]["vec0valuex"]
    assert quiet(got)


@pytest.mark.parametrize("family", ["TOP", "POP"])
@pytest.mark.parametrize("value", ["table1", "op('table1')", "fx"])
def test_another_operator_is_neither_a_texture_nor_a_number(tmp_path, family, value):
    said = _sent(tmp_path, family, value)
    assert ("is a COMP" if value == "fx" else "is a DAT") in said
    assert '"from": "' not in said and '"sampler0top"' not in said and "op('lfo1')[0]" in said


@pytest.mark.parametrize("value", ["noise1", "op('noise1')"])
def test_the_operator_itself_is_no_expression_for_a_number(tmp_path, value):
    top, pop = (_sent(tmp_path, family, value) for family in ("TOP", "POP"))
    assert '{"from": "noise1", "to": "g1"}' in top and '"sampler0top": "noise1"' in pop
    assert "'expr'" not in top + pop


def test_a_texture_in_another_network_comes_by_a_select_top(tmp_path):
    said = _sent(tmp_path, "TOP", "fx/noise2")
    select = json.loads(re.search(r'(\{"name": "select1".*?\}\})', said)[1])
    assert select["parameters"] == {"top": "fx/noise2"}
    wire = json.loads(re.search(r'(\{"from".*?\})', said)[1])
    got = ask(tmp_path / "after", *OTHERS, select, glsl(), connections=[wire])
    assert got.parm["select1"]["top"] == "0 fx/noise2" and quiet(got)
    assert '"sampler0top": "fx/noise2"' in _sent(tmp_path, "POP", "fx/noise2")


def test_a_name_the_design_does_not_have_is_told_both_ways(tmp_path):
    for value in ("other", "op('other')"):
        top, pop = (_sent(tmp_path, family, value) for family in ("TOP", "POP"))
        assert '{"from": "other", "to": "g1"}' in top and '"sampler0top": "other"' in pop
        for said in (top, pop):
            assert "op('other')[0]" in said and "a CHOP" in said


def test_a_sampler_that_names_no_top_is_told_what_it_is(tmp_path):
    for family in ("TOP", "POP"):
        said = _sent(tmp_path, family, "lfo1", type="sampler2D")
        assert "'lfo1' is a CHOP" in said and "a texture comes from a TOP" in said
        assert '"from": "lfo1"' not in said and '"sampler0top": "lfo1"' not in said


def test_a_value_under_the_uniforms_name_gets_the_same_advice(tmp_path):
    said = refused(tmp_path, *OTHERS, glsl(uniforms={"uL": 0}, parameters={"uL": "lfo1"}))
    assert "is a CHOP" in said and "op('lfo1')[0]" in said


def test_the_ways_a_texture_goes_in_are_taken(tmp_path):
    shader = "out vec4 c;\nvoid main() { c = texture(sTD2DInputs[0], vUV.st); }\n"
    assert quiet(ask(tmp_path / "a", NOISE, glsl(shader=shader),
                     connections=[{"from": "noise1", "to": "g1"}]))
    got = ask(tmp_path / "b", NOISE, glsl("POP", params={
        "sampler0name": "sTex", "sampler0top": "noise1"}))
    assert got.parm["g1"]["sampler0top"] == "0 noise1" and quiet(got)


@pytest.mark.parametrize("family, kind, names", [
    ("MAT", "glsl", ["vec0name", "vec0valuex"]), ("COMP", "glsl", ["vec0name", "vec0valuex"]),
    ("POP", "mathmix", ["vec0name", "vec0value0"]), ("TOP", "noise", []), ("CHOP", "lfo", []),
    ("POP", "glslselect", [])])
def test_uniforms_elsewhere_are_told_what_that_operator_has(tmp_path, family, kind, names):
    got = ask(tmp_path, {"name": "g1", "type": kind, "family": family, "uniforms": {"uA": 1}})
    said, = [w for w in got.said if "`uniforms`" in w]
    assert said in got.warnings
    for name in names:
        assert f'"{name}"' in said
    if not names:
        assert "vec0" not in said and "has no uniforms" in said


def test_a_layers_other_fields_are_not_called_unknown(tmp_path):
    got = ask(tmp_path, NOISE, {"name": "mix1", "type": "layermix", "family": "TOP", "parameters": {
        "size": "outputres", "enableopac": True, "lay0top": "noise1", "lay0opacity": 0.5}})
    said, = got.said
    assert said in got.warnings and "lay0opacity" in said
    assert "has no such field" not in said and "switch" in said
    assert "lay0opacity" not in got.parm["mix1"]


# --- ticket 272: one set of uniforms ------------------------------------------------------

def _beside(form, name, expression):
    """The three places a design gives an expression in, apart from ``uniforms``."""
    if form == "own expressions":
        return {"expressions": {name: expression}}, {}
    if form == "listed":
        return {}, {"expressions": [{"operator": "g1", "param": name, "expression": expression}]}
    return {form: {name: {"expr": expression}}}, {}


FORMS = ["own expressions", "listed", "parameters", "params"]


@pytest.mark.parametrize("family, kind, name, form", [
    (*KINDS[i % 4], name, form) for i, (form, name) in enumerate(
        [(form, name) for form in FORMS for name in ("uTime", "vec1valuex")] * 2)
    if i < 8 or i % 4 in (0, 2)])
def test_an_expression_given_elsewhere_reaches_its_uniform(tmp_path, family, kind, name, form):
    op, design = _beside(form, name, SECONDS)
    got = ask(tmp_path, glsl(family, kind, uniforms={"uGain": 0.5, "uTime": 0}, **op), **design)
    parm = got.parm["g1"]
    assert (parm["vec0name"], parm["vec1name"]) == ("0 uGain", "0 uTime")
    assert (parm["vec0valuex"], parm["vec1valuex"]) == ("0 0.5", f"49 0 {SECONDS}")
    assert "uTime" not in parm and quiet(got)


@pytest.mark.parametrize("family, kind", KINDS)
@pytest.mark.parametrize("name", ["uTime", "vec0valuex"])
def test_it_does_so_as_the_first_uniform_too(tmp_path, family, kind, name):
    got = ask(tmp_path, glsl(family, kind, uniforms={"uTime": 0}, expressions={name: SECONDS}))
    assert got.parm["g1"]["vec0name"] == "0 uTime" and quiet(got)
    assert got.parm["g1"]["vec0valuex"] == f"49 0 {SECONDS}"


def test_the_name_an_expression_was_given_under_is_in_adjusted(tmp_path):
    got = ask(tmp_path, glsl(uniforms={"uTime": 0}, expressions={"uTime": SECONDS}))
    assert got.adjusted == ["g1: uTime written as vec0valuex"]


@pytest.mark.parametrize("family, kind", KINDS)
def test_a_uniform_takes_the_first_block_no_parameter_uses(tmp_path, family, kind):
    got = ask(tmp_path, glsl(family, kind, parameters={
        "vec0name": "uSize", "vec0valuex": 1280, "vec2name": "uOther", "vec2valuex": 3},
        uniforms=[{"name": "uTime", "expr": SECONDS}, {"name": "uGain", "value": 0.5}]))
    parm = got.parm["g1"]
    assert [parm[f"vec{n}name"] for n in range(4)] == ["0 uSize", "0 uTime", "0 uOther", "0 uGain"]
    assert parm["vec0valuex"] == "0 1280" and parm["vec1valuex"] == f"49 0 {SECONDS}"
    assert parm["vec3valuex"] == "0 0.5" and quiet(got)


def test_a_uniform_named_in_both_places_keeps_its_block(tmp_path):
    got = ask(tmp_path, glsl(uniforms={"uTime": 0, "uGain": 0.5}, parameters={
        "vec1name": "uTime", "vec1valuex": {"expr": SECONDS}}))
    parm = got.parm["g1"]
    assert (parm["vec0name"], parm["vec0valuex"]) == ("0 uGain", "0 0.5")
    assert (parm["vec1name"], parm["vec1valuex"]) == ("0 uTime", f"49 0 {SECONDS}") and quiet(got)


@pytest.mark.parametrize("uniforms, more, old, new, line", [
    ({"uGain": 0.5}, {"vec0valuex": 2}, "0.5", "2", "0 2"),
    ({"uGain": 0.5}, {"uGain": 2}, "0.5", "2", "0 2"),
    ([{"name": "uGain", "expr": "me.digits"}], {"vec0valuex": 2}, "me.digits", "2", "0 2"),
    ([{"name": "uGain", "expr": "me.digits"}], {"uGain": {"expr": SECONDS}}, "me.digits", SECONDS,
     f"49 0 {SECONDS}"),
])
@pytest.mark.parametrize("family", ["TOP", "POP"])
def test_a_value_that_is_lost_is_named_with_both_places(tmp_path, family, uniforms, more, old, new, line):
    got = ask(tmp_path, glsl(family, uniforms=uniforms, parameters=more))
    assert got.parm["g1"]["vec0valuex"] == line
    said, = got.said
    assert said in got.warnings
    for word in ("uGain", '"uniforms"', f'"{next(iter(more))}"', old, new):
        assert word in said, said


@pytest.mark.parametrize("more", [{"vec0valuex": 0.5}, {"vec0name": "uGain"}, {"vec0name": ""},
                                  {"uGain": 0.5}])
def test_the_same_value_twice_is_no_loss(tmp_path, more):
    got = ask(tmp_path, glsl(uniforms={"uGain": 0.5}, parameters=more))
    assert got.parm["g1"]["vec0name"] == "0 uGain" and got.parm["g1"]["vec0valuex"] == "0 0.5"
    assert quiet(got)


def test_a_vector_takes_a_list_given_under_its_name(tmp_path):
    got = ask(tmp_path, glsl(uniforms={"uC": [1, 0, 0, 1]}, expressions={
        "uC": ["me.digits", SECONDS]}))
    assert _values(got.parm["g1"]) == ["49 1 me.digits", f"49 0 {SECONDS}", "0 0", "0 1"]
    assert quiet(got)


@pytest.mark.parametrize("family", ["TOP", "POP"])
@pytest.mark.parametrize("more, y", [({"value": [1, 2, 3]}, "0 2"), ({"value": 0}, "0 0"),
                                     ({"value": 2, "type": None}, "0 0")])
def test_one_expression_for_a_vector_that_has_its_numbers_moves_the_first(tmp_path, family, more, y):
    """The rest is what `uniforms` gives, with a ``type`` as without one."""
    entry = {k: v for k, v in {"name": "uTint", "type": "vec3", **more}.items() if v is not None}
    got = ask(tmp_path, glsl(family, uniforms=[entry], expressions={"uTint": SECONDS}))
    parm = got.parm["g1"]
    assert parm["vec0valuex"].endswith(SECONDS) and parm.get("vec0valuey", "0 0") == y
    assert got.adjusted == ["g1: uTint written as vec0valuex"] and quiet(got)


def test_a_real_parameter_keeps_its_meaning(tmp_path):
    got = ask(tmp_path, glsl(uniforms={"npasses": 3, "uTime": 0}, expressions={
        "npasses": "me.digits"}))
    parm = got.parm["g1"]
    assert parm["npasses"] == "49 0 me.digits"
    assert (parm["vec0name"], parm["vec0valuex"]) == ("0 npasses", "0 3") and quiet(got)


def test_a_uniform_inside_a_component_is_read_the_same(tmp_path):
    got = ask(tmp_path, {"name": "fx", "type": "base", "family": "COMP",
                         "operators": [glsl(uniforms={"uTime": 0})]},
              expressions=[{"operator": "fx/g1", "param": "uTime", "expression": SECONDS}])
    assert got.parm["g1"]["vec0valuex"] == f"49 0 {SECONDS}" and quiet(got)


@pytest.mark.parametrize("name, value, fields, kind", [
    ("t", [1, 2, 3], "tx, ty, tz", {"type": "geometry", "family": "COMP"}),
    ("fromrange", [0, 1], "fromrange1, fromrange2", {"type": "math", "family": "CHOP"}),
    ("resolution", [640, 360], "resolutionw, resolutionh", {"type": "noise", "family": "TOP"})])
def test_one_expression_for_a_list_of_numbers_is_named(tmp_path, name, value, fields, kind):
    """Refused by both tools since tickets 254 and 245 (the build wrote the numbers and lost the
    expression); the form the sentence names is quiet."""
    op = {"name": "a1", **kind, "parameters": {name: value}}
    said = refused(tmp_path / "with", dict(op, expressions={name: SECONDS}))
    assert f"'{name}' is a list" in said and "with one expression for all of it" in said
    assert f'[{{"expr": "{SECONDS}"}}, ' in said
    alone = ask(tmp_path / "without", op)
    assert not [w for w in alone.said if "expression" in w]
    first = fields.split(",")[0]
    after = ask(tmp_path / "after", dict(op, expressions={first: SECONDS}))
    assert after.parm["a1"][first].endswith(SECONDS)
    assert not [w for w in after.said if "expression" in w]


def test_a_list_of_expressions_beside_a_list_of_numbers_is_refused(tmp_path):
    op = {"name": "a1", "type": "geometry", "family": "COMP", "parameters": {"t": [1, 2, 3]}}
    said = refused(tmp_path, dict(op, expressions={"t": [SECONDS, "0", "0"]}))
    assert "'t'" in said and "has an expression that is no text" in said      # ticket 253
    after = ask(tmp_path, dict(op, parameters={"t": [{"expr": SECONDS}, 2, 3]}))
    assert after.parm["a1"]["tx"].endswith(SECONDS) and after.parm["a1"]["ty"] == "0 2"
    assert not [w for w in after.said if "expression" in w]


@pytest.mark.parametrize("given, lost, line", [
    ({"value": 2, "note": "x"}, "'note'", "0 2"),
    ([{"value": 2, "note": "x"}, 3], "'note'", "0 2"),
    ({"expr": SECONDS, "expression": "me.id"}, "two expressions", f"49 1.0 {SECONDS}")])
def test_what_no_build_reads_under_a_uniforms_name_is_said(tmp_path, given, lost, line):
    """As under the name of a parameter (ticket 253)."""
    got = ask(tmp_path, glsl(uniforms={"uGain": 1.0}, parameters={"uGain": given}))
    said, = [w for w in got.said if lost in w]
    assert "'uGain'" in said and said in got.warnings
    assert got.parm["g1"]["vec0valuex"] == line


# --- ticket 276: a compute shader alone ---------------------------------------------------

@pytest.mark.parametrize("kind", ["glsl", "glslmulti"])
@pytest.mark.parametrize("field", ["compute_shader", "compute"])
@pytest.mark.parametrize("uniforms", [{}, {"uGain": 1.0}])
def test_a_compute_shader_alone_is_run(tmp_path, kind, field, uniforms):
    op = {"name": "g1", "type": kind, "family": "TOP", field: COMPUTE}
    got = ask(tmp_path, dict(op, uniforms=uniforms) if uniforms else op)
    assert got.parm["g1"]["mode"] == "0 compute" and quiet(got)
    assert len(got.adjusted) == 1 and "mode" in got.adjusted[0] and "g1" in got.adjusted[0]


def test_so_is_one_in_a_linked_build(tmp_path):
    got = ask(tmp_path, {"name": "g1", "type": "glsl", "family": "TOP", "compute_shader": COMPUTE},
              standalone=False)
    assert got.parm["g1"]["mode"] == "0 compute"


@pytest.mark.parametrize("name, link", [("cs", {"parameters": {"computedat": "cs"}}), ("g1_compute", {})])
def test_so_is_one_in_a_dat_of_the_designs_own(tmp_path, name, link):
    got = ask(tmp_path, {"name": name, "type": "text", "family": "DAT", "text": COMPUTE},
              {"name": "g1", "type": "glsl", "family": "TOP", **link})
    assert got.parm["g1"]["mode"] == "0 compute" and quiet(got)


FRAG = {"name": "g1_pixel", "type": "text", "family": "DAT", "text": PIXEL}


@pytest.mark.parametrize("kind", ["glsl", "glslmulti"])
@pytest.mark.parametrize("link", ["g1_pixel", {"value": "g1_pixel"}])
def test_a_link_to_a_helper_nobody_lists_is_no_shader(tmp_path, kind, link):
    """The helper's own name, and no DAT of that name in the design: that is the example."""
    got = ask(tmp_path, glsl(kind=kind, compute_shader=COMPUTE, parameters={"pixeldat": link}))
    assert got.parm["g1"]["mode"] == "0 compute"
    assert any("mode left out" in line for line in got.adjusted)
    # and a compute helper nobody lists is no compute shader to run
    op = {"name": "g1", "type": kind, "family": "TOP", "parameters": {"computedat": "g1_compute"}}
    assert "mode" not in ask(tmp_path / "other", op).parm["g1"]


def test_so_is_one_in_the_parent_form(tmp_path):
    got = ask(tmp_path, {"name": "fx", "type": "base", "family": "COMP"},
              dict(glsl(compute_shader=COMPUTE), parent="fx"))
    assert got.parm["g1"]["mode"] == "0 compute"


@pytest.mark.parametrize("beside, more, mode", [
    ([], {"parameters": {"mode": "compute"}}, "0 compute"),
    ([], {"parameters": {"mode": "vertexpixel"}}, "0 vertexpixel"),
    ([], {"parameters": {"Mode": "vertexpixel"}}, "0 vertexpixel"),
    ([], {"expressions": {"mode": "me.digits"}}, "49 0 me.digits"),
    ([], {"shader": PIXEL}, None), ([], {"pixel_shader": PIXEL}, None), ([FRAG], {}, None),
    ([dict(FRAG, name="frag")], {"parameters": {"pixeldat": "frag"}}, None)])
def test_a_design_that_says_more_stays_as_it_is(tmp_path, beside, more, mode):
    got = ask(tmp_path, *beside, {"name": "g1", "type": "glsl", "family": "TOP",
                                  "compute_shader": COMPUTE, **more})
    assert got.parm["g1"].get("mode") == mode
    assert not [line for line in got.adjusted if "compute shader" in line]


@pytest.mark.parametrize("op", [
    glsl("POP", compute_shader=COMPUTE), {"name": "g1", "type": "glsl", "family": "TOP"}, glsl()])
def test_no_other_operator_gets_a_mode(tmp_path, op):
    assert "mode" not in ask(tmp_path, op).parm["g1"]
