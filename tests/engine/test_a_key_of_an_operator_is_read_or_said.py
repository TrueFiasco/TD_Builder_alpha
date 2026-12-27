"""Ticket 250: a key of an operator that nothing reads is said, and the way named works.

The build compared the keys of every operator with one list and td_validate with none, so
``"nodes": [...]`` on a component was built without its operators, ``"shader"`` under
``parameters`` left the example shader running, and a hint led to a key that does nothing
either. Both tools now say the same sentence (core/node_keys.py), and operators or wires
that would be missing from the file are refused (core/design_parts.py).

``follow`` does what a sentence says, word by word, and the file built from that design has
what the first one meant.
"""
import copy
import functools
import json
import re

import pytest

from design_tools import BOTH, parm, refusal, run, shown, text_of, tree_of
from core.format_converter import DesignError, FormatConverter  # design_tools set the paths up
from validation.td_rules_validator import TDRulesValidator

pytestmark = pytest.mark.usefixtures("no_packing")

SHADER = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(0.25); }\n"
SCRIPT = "def onCook(scriptOp):\n\treturn\n"
CHILD = {"name": "n1", "type": "noise", "family": "TOP"}
WIRE = {"from": "n1", "to": "n2"}


def _op(kind, name="x", **more):
    family, _, type_ = kind.partition(":")
    return {"name": name, "type": type_, "family": family, **more}


@functools.cache
def _stack():
    """The converter and the validator, made once: each reads the KB."""
    return FormatConverter(), TDRulesValidator()


def _said_by_validate(design) -> list:
    converter, validator = _stack()
    report = validator.validate(converter.from_builder(copy.deepcopy(design)))
    assert not report.errors, report.errors
    return [w.message for w in report.warnings]


def said(folder, *operators, about="'x'", **design) -> str:
    """What both builders and td_validate say about ``about``: one and the same text."""
    design = {"operators": list(operators), **design}
    words = []
    for tox in (False, True):
        _top, b = run(folder / ("tox" if tox else "toe"), design, tox)
        words.append(" ".join(w for w in b.build_warnings if about in w))
    words.append(" ".join(w for w in _said_by_validate(design) if about in w))
    assert words[0] == words[1] == words[2], words
    return words[0]


def follow(op, sentence) -> dict:
    """The operator with the advice of ``sentence`` done as it is written."""
    op, gone = copy.deepcopy(op), re.search(r"does not read (.*?), so", sentence)
    for key in re.findall(r"'(\w+)'(?! ?\?)", re.sub(r"\(did you mean .*?\)", "", gone[1])) \
            if gone else []:
        if f"'{key}' (did you mean" not in sentence:
            del op[key]
    for wrong, right in re.findall(r"'(\w+)' \(did you mean '(\w+)'\?\)", sentence):
        op[right] = op.pop(wrong)
    for pairs, place in re.findall(r'Write (".+?) under "(\w+)"\.', sentence):
        op[place] = {**op.get(place, {}), **json.loads(f"{{{pairs}}}")}
    for pairs in re.findall(r'Write (".+?) beside "name"\.', sentence):
        op.update(json.loads(f"{{{pairs}}}"))
    for key, field in re.findall(r'"(\w+)" (?:is no|of a) .* Write it beside "name", as "(\w+)"',
                                 sentence):
        op[field] = op["parameters"].pop(key)
    return op


def built(folder, *operators, **design):
    return run(folder / "followed", {"operators": list(operators), **design}, False)


# ---------------------------------------------------------------------------
# A key that is a parameter of the operator
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.parametrize("op, line", [
    (_op("TOP:noise", period=2), ("period", "0 2")),
    (_op("TOP:noise", Period=2, parameters={"gain": 0.5}), ("period", "0 2")),
    (_op("CHOP:lfo", amp=0.5), ("amp", "0 0.5")),
    (_op("COMP:geo", t=[1, 2, 3]), ("tz", "0 3")),
    (_op("COMP:button", label="Play"), ("label", "0 Play")),
], ids=["a name", "in another case, beside others", "a chop", "a list", "a remark elsewhere"])
def test_a_parameter_beside_the_name_belongs_under_parameters(tmp_path, op, line):
    sentence = said(tmp_path, op)
    assert "does not read" in sentence and 'under "parameters".' in sentence, sentence
    top, b = built(tmp_path, follow(op, sentence))
    assert parm(top / "x.parm")[line[0]] == line[1]
    assert not [w for w in b.build_warnings if "does not read" in w], b.build_warnings


@pytest.mark.requires_kb
def test_a_label_is_a_remark_where_it_is_no_parameter(tmp_path):
    assert said(tmp_path, _op("TOP:noise", label="the clouds", notes="a", id=4, why="b")) == ""


@pytest.mark.requires_kb
def test_a_pulse_beside_the_name_is_pulsed_from_a_script(tmp_path):
    sentence = said(tmp_path, _op("CHOP:timer", start=True))
    assert "op('x').par.start.pulse()" in sentence and "Write" not in sentence, sentence


# ---------------------------------------------------------------------------
# A text under "parameters"
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.parametrize("kind, key, text, dat", [
    ("TOP:glsl", "shader", SHADER, "x_pixel"),
    ("TOP:glsl", "code", SHADER, "x_pixel"),
    ("POP:glsl", "shader", SHADER, "x_compute"),
    ("DAT:text", "content", "hello there", "x"),
    ("DAT:text", "code", "hello there", "x"),
    ("DAT:table", "data", [["a", "b"], ["1", "2"]], "x"),
    ("CHOP:script", "script", SCRIPT, "x_callbacks"),
    ("DAT:script", "content", SCRIPT, "x_callbacks"),
])
def test_a_text_under_parameters_belongs_beside_the_name(tmp_path, kind, key, text, dat):
    op = _op(kind, parameters={key: text})
    sentence = said(tmp_path, op)
    assert f'"{key}" is no parameter of a {kind}' in sentence, sentence
    top, b = built(tmp_path, follow(op, sentence))
    assert shown(top, dat, tmp_path / "followed") == text
    assert not [w for w in b.build_warnings if "no parameter" in w]


@pytest.mark.requires_kb
def test_rows_where_a_table_dat_has_a_number(tmp_path):
    """``rows`` of a Table DAT is a parameter too: how many rows it fills itself."""
    op = _op("DAT:table", parameters={"rows": [["a", "b"], ["1", "2"]]})
    sentence = said(tmp_path, op, about="so the rows")
    assert '"rows" of a DAT:table holds one value' in sentence, sentence
    top, b = built(tmp_path, follow(op, sentence))
    assert shown(top, "x", tmp_path / "followed") == [["a", "b"], ["1", "2"]] \
        and not b.build_warnings


@pytest.mark.requires_kb
def test_a_text_that_is_a_parameter_stays_one(tmp_path):
    assert said(tmp_path, _op("TOP:text", parameters={"text": "hello there"})) == ""
    assert said(tmp_path, _op("COMP:base", parameters={"Content": "hello"},
                              customPars=[{"name": "Content", "type": "str"}])) == ""
    # A word under "rows" is no text (a wire is missing here, which is said another way).
    assert said(tmp_path, _op("SOP:noise", parameters={"rows": "random", "data": "a"}),
                about="no parameter of a") == ""


@pytest.mark.requires_kb
def test_a_text_given_in_both_places_is_the_one_beside_the_name(tmp_path):
    sentence = said(tmp_path, _op("TOP:glsl", pixel_shader=SHADER, parameters={"shader": "void"}))
    assert 'Take it out: the one that is used stands beside "name", as "pixel_shader".' in sentence


@pytest.mark.requires_kb
def test_an_operator_without_a_dat_is_sent_to_a_text_dat(tmp_path):
    sentence = said(tmp_path, _op("TOP:noise", parameters={"script": SCRIPT}))
    assert "This operator holds no text: put it in a Text DAT" in sentence, sentence


# ---------------------------------------------------------------------------
# Operators and wires under a key nobody reads
# ---------------------------------------------------------------------------
def _refused(tmp_path, design) -> str:
    with pytest.raises(DesignError) as stop:
        _stack()[0].from_builder(copy.deepcopy(design))
    words = {refusal(tmp_path / str(tox), design, tox) for tox in (False, True)}
    assert words == {str(stop.value)}, (words, str(stop.value))
    return words.pop()


@pytest.mark.requires_kb
@pytest.mark.parametrize("key", ["nodes", "ops", "components", "operator", "child", "network.children",
                                 "network.nodes"])
def test_operators_under_a_key_nobody_reads_are_refused(tmp_path, key):
    via, _, last = key.rpartition(".")
    inside = {via: {last: [CHILD]}} if via else {key: [CHILD]}
    sentence = _refused(tmp_path, {"operators": [_op("COMP:base", **inside)]})
    assert f'"{key}"' in sentence and "'n1' would not be built" in sentence, sentence
    assert 'List them under its "operators"' in sentence and "notes" not in sentence, sentence
    top, _b = built(tmp_path, _op("COMP:base", operators=[CHILD]))
    assert tree_of(top) == {"x": "COMP:base", "x/n1": "TOP:noise"}


@pytest.mark.requires_kb
@pytest.mark.parametrize("key", ["connection", "wires", "network.links"])
def test_wires_under_a_key_nobody_reads_are_refused(tmp_path, key):
    via, _, last = key.rpartition(".")
    inside = {via: {last: [WIRE]}} if via else {key: [WIRE]}
    sentence = _refused(tmp_path, {"operators": [_op(
        "COMP:base", operators=[CHILD, _op("TOP:null", "n2")], **inside)]})
    assert f'wires under "{key}"' in sentence and '"connections"' in sentence, sentence


@pytest.mark.requires_kb
def test_operators_in_an_operator_that_is_no_component(tmp_path):
    sentence = _refused(tmp_path, {"operators": [_op("TOP:level", nodes=[CHILD])]})
    assert "not a component" in sentence and "'n1'" in sentence, sentence


@pytest.mark.requires_kb
def test_a_list_that_is_read_too_is_no_loss(tmp_path):
    op = _op("COMP:base", operators=[CHILD], nodes=[copy.deepcopy(CHILD)])
    assert "does not read 'nodes'" in said(tmp_path, op)
    assert "does not read 'custom_parameters'" in said(
        tmp_path, _op("COMP:base", "y", custom_parameters=[{"name": "Speed", "type": "float"}]),
        about="'y'")


# ---------------------------------------------------------------------------
# A file, a DAT, a flag, a place
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
@pytest.mark.parametrize("kind, key, link, dat", [
    ("TOP:glsl", "shader_dat", "pixeldat", "x_pixel"),
    ("TOP:glsl", "pixel_dat", "pixeldat", "x_pixel"),
    ("POP:glsl", "shader_dat", "computedat", "x_compute"),
    ("CHOP:script", "callbacks_dat", "callbacks", "x_callbacks"),
])
def test_the_name_of_a_dat_is_the_link_to_it(tmp_path, kind, key, link, dat):
    op, frag = _op(kind, **{key: "frag"}), _op("DAT:text", "frag", content=SHADER)
    sentence = said(tmp_path, op, frag)
    assert f'Write "{link}": "frag" under "parameters".' in sentence, sentence
    top, _b = built(tmp_path, follow(op, sentence), frag)
    assert parm(top / "x.parm")[link] == "0 frag"
    assert not (top / f"{dat}.n").exists()


@pytest.mark.requires_kb
def test_a_shader_dat_beside_uniforms_is_not_read_either(tmp_path):
    op = _op("TOP:glsl", shader_dat="frag", uniforms={"uA": 0.5})
    sentence = said(tmp_path, op, _op("DAT:text", "frag", content=SHADER))
    assert 'Write "pixeldat": "frag" under "parameters".' in sentence, sentence


@pytest.mark.requires_kb
def test_the_path_of_a_shader_is_sent_where_it_works(tmp_path):
    sentence = said(tmp_path, _op("TOP:glsl", shader_path="shaders/a.glsl"))
    assert "shader_dat" not in sentence and "Text DAT named 'x_pixel'" in sentence, sentence
    (tmp_path / "followed" / "shaders").mkdir(parents=True)
    (tmp_path / "followed" / "shaders" / "a.glsl").write_bytes(SHADER.encode())
    top, _b = built(tmp_path, _op("TOP:glsl"), _op("DAT:text", "x_pixel", file="shaders/a.glsl"))
    assert text_of(top / "x_pixel.text") == SHADER


@pytest.mark.requires_kb
def test_the_path_of_a_movie_is_its_parameter(tmp_path):
    op = _op("TOP:moviefilein", file_path="media/a.mov")
    top, _b = built(tmp_path, follow(op, said(tmp_path, op)))
    assert parm(top / "x.parm")["file"] == "0 media/a.mov"


@pytest.mark.requires_kb
def test_the_name_of_a_flag_belongs_under_flags(tmp_path):
    op = _op("TOP:noise", viewer=True, display=True, flags={"bypass": True})
    sentence = said(tmp_path, op)
    assert 'Write "viewer": true, "display": true under "flags".' in sentence, sentence
    assert "viewport" not in sentence
    top, _b = built(tmp_path, follow(op, sentence))
    assert "flags =  viewer 1 display on bypass on" in (top / "x.n").read_text()


@pytest.mark.requires_kb
def test_a_flag_that_is_a_parameter_too_is_said_both_ways(tmp_path):
    sentence = said(tmp_path, _op("COMP:geo", render=True))
    assert 'Write "render": true under "flags".' in sentence
    assert '"render" is a parameter of this operator too, which goes under "parameters".' in sentence


@pytest.mark.requires_kb
def test_flags_nobody_writes_are_one_sentence(tmp_path):
    ops = [_op("TOP:noise", name, flags={"export": True, "locked": True, "template": False,
                                         "cooking": False, "viewer": True}) for name in "xy"]
    sentence = said(tmp_path, *ops, about='"flags"')
    assert sentence.count('"flags"') == 1 and "template" not in sentence, sentence
    assert "\"export\" on 'x', 'y'" in sentence and "\"cooking\" on 'x', 'y'" in sentence
    assert '"locked" (did you mean "lock"?)' in sentence
    assert said(tmp_path, _op("TOP:noise", flags={"viewer": True, "Lock": True, "export": None}),
                about='"flags"') == ""


@pytest.mark.requires_kb
@BOTH
def test_nodex_and_nodey_are_the_position(tmp_path, tox):
    ops = [_op("TOP:noise", "a", nodeX=200, nodeY=-50), _op("COMP:base", "b", nodeX=0, nodeY=300.5),
           _op("COMP:base", "c", nodeX=500, nodeY=0, operators=[CHILD])]
    top, b = run(tmp_path, {"operators": ops}, tox)
    for name, tile in (("a", "200 -50 130 90"), ("b", "0 300.5 "), ("c", "500 0 200 150")):
        assert f"\ntile {tile}" in (top / f"{name}.n").read_text()
    assert not b.build_warnings and not [
        w for w in _said_by_validate({"operators": ops}) if "nodeX" in w]


@pytest.mark.requires_kb
@pytest.mark.parametrize("given, named", [
    ({"nodeX": 200}, "'nodeX'"), ({"nodeY": "a", "nodeX": 2}, "'nodeY' and 'nodeX'")])
def test_one_of_the_two_is_no_place(tmp_path, given, named):
    sentence = said(tmp_path, _op("TOP:noise", **given))
    assert named in sentence and 'Write "position": [x, y] beside "name"' in sentence, sentence


@pytest.mark.requires_kb
def test_a_tile_beside_the_name_is_the_position(tmp_path):
    op = _op("TOP:noise", tile=[200, -300, 130, 90])
    top, _b = built(tmp_path, follow(op, said(tmp_path, op)))
    assert "\ntile 200 -300 130 90\n" in (top / "x.n").read_text()


@pytest.mark.requires_kb
# ---------------------------------------------------------------------------
# The sentence
# ---------------------------------------------------------------------------
def test_every_unread_key_is_named_once_with_the_path(tmp_path):
    many = {f"zz{i}q": i for i in range(9)}
    inner = [_op("COMP:base", name, operators=[_op("TOP:noise", **many)]) for name in ("a", "b")]
    sentence = said(tmp_path, *inner, about="does not read")
    assert "'a/x': the builder" in sentence and "'b/x': the builder" in sentence, sentence
    assert all(sentence.count(f"'{key}'") == 2 for key in many), sentence


@pytest.mark.requires_kb
@pytest.mark.parametrize("key, value, meant", [
    ("paramaters", {"period": 2}, "parameters"), ("params_", {"period": 2}, "params"),
    ("expresions", {"period": "me.digits"}, "expressions"), ("flag", {"viewer": True}, "flags"),
    ("position_", [1, 2], "position"), ("viewport", [1, 2, 3], None), ("nodes", [], None),
    ("nots", "a", None), ("lable", "a", None), ("shader_x", "a", None), ("extension", "a", None),
    ("contents_", "a", None)])
def test_a_hint_names_only_what_this_operator_reads(tmp_path, key, value, meant):
    sentence = said(tmp_path, _op("TOP:noise", **{key: value}))
    assert f"does not read '{key}'" in sentence, sentence
    assert ("did you mean" in sentence) == bool(meant), sentence
    assert not meant or f"'{key}' (did you mean '{meant}'?)" in sentence, sentence


@pytest.mark.requires_kb
@pytest.mark.parametrize("op", [
    _op("TOP:noise", path="/project1/x", td={"a": 1}, extra_files={}, python_class="noiseTOP",
        position={"tile": [0, 0, 130, 90], "viewport": None}),
    _op("TOP:noise", _mine=1, nodes=None, sync=False, purpose="a", description="b"),
    _op("DAT:text", content="a", sync=False),
], ids=["of td_convert", "remarks and nothing", "a dat"])
def test_what_is_read_or_only_remarks_is_quiet(tmp_path, op):
    assert said(tmp_path, op, about="does not read") == ""


@pytest.mark.requires_kb
def test_a_helper_field_is_read_on_its_operator_alone(tmp_path):
    keys = [["pos", "r", "g", "b", "a"], [0, 0, 0, 0, 1], [1, 1, 1, 1, 1]]
    assert said(tmp_path, _op("TOP:ramp", keys=keys)) == ""
    assert "does not read 'keys'" in said(tmp_path, _op("TOP:noise", keys=keys))


@pytest.mark.requires_kb
def test_sync_is_a_dats(tmp_path):
    assert "does not read 'sync'" in said(tmp_path, _op("TOP:noise", sync=True))


@pytest.mark.requires_kb
@pytest.mark.parametrize("key, value", [("header", ["a", "b"]), ("columns", ["a", "b"])])
def test_the_headings_of_a_table_are_its_first_row(tmp_path, key, value):
    sentence = said(tmp_path, _op("DAT:table", rows=[["1", "2"]], **{key: value}))
    assert 'The headings of a table are the first row of its "rows".' in sentence, sentence
    top, _b = built(tmp_path, _op("DAT:table", rows=[value, ["1", "2"]]))
    assert shown(top, "x", tmp_path / "followed") == [["a", "b"], ["1", "2"]]


def test_a_build_without_the_kb_names_the_keys_too(tmp_path):
    """No KB, no hint about a parameter: the key is named, and the build goes on."""
    _top, b = run(tmp_path, {"operators": [_op("TOP:noise", wibble=1, nodeX=200, nodeY=50)]},
                  False)
    said_ = [w for w in b.build_warnings if "does not read" in w]
    assert len(said_) == 1 and "'wibble'" in said_[0] and "nodeX" not in said_[0], said_
