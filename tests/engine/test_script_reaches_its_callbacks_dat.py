"""A script reaches the callbacks DAT whichever text field it is written in (ticket 270).

TouchDesigner runs the script of a Script DAT, a Web Server DAT, an OSC In DAT and 25 other
kinds of DAT from the callbacks DAT beside it. A design that gave the script in ``content``,
``text`` or ``textContent`` (the form the guidance printed under "SUPPORTED USAGE") was
valid and built with SUCCESS: the script lay in the operator's own text, which nothing
runs, and the callbacks DAT held the default script. Four more ways led to the same loss,
each opened by a sentence of the tools themselves:

  ``content`` on a Script CHOP        refused with "has no DAT for it", which is untrue for
                                      every operator that has a helper DAT, and with the
                                      advice to use a Text DAT or a parameter
  a Text DAT beside the Script CHOP   valid; the operator ran the default script
  the script as the value of the      valid; the script was the parameter's value and the
  parameter ``callbacks``             operator had no callbacks DAT at all
  ``callbacks`` on a UDP Out DAT      refused with "the text of a DAT goes in content";
                                      followed, the script lay where nothing points

The rule is in ``core/design_parts.py`` and td_validate and both builds read it there.
"""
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

from core import design_parts as parts  # noqa: E402
from core import param_names  # noqa: E402
from core.format_converter import DesignError  # noqa: E402
from paths import KB_DOCKED_DATS  # noqa: E402


@pytest.fixture(autouse=True)
def _only_a_linked_build_is_packed(request):
    """The tests read the unpacked folder. Those with a linked build ask for ``can_pack``:
    the files it links are written with the packed one (tests/README.md)."""
    if "can_pack" not in request.fixturenames:
        request.getfixturevalue("no_packing")


SCRIPT = "def onCook(dat):\n    pass  # mine\n"
OTHER = "def onCook(dat):\n    dat.clear()\n"
SHADER = "out vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
ROWS = [["a", "b"], ["1", "2"]]
OWN_FIELDS = ("content", "text", "textContent")

DOCKED = json.loads(Path(KB_DOCKED_DATS).read_text(encoding="utf-8"))
# The kinds of DAT TouchDesigner gives a callbacks DAT: Script, Web Server, OSC In ...
CALLBACK_DATS = sorted(token.split(":")[1] for token, specs in DOCKED.items()
                       if token.startswith("DAT:")
                       and any(s.get("role") == "callbacks" for s in specs))
# The DATs that keep their text themselves.
OWN_TEXT_DATS = ("text", "chopexec", "datexec", "execute", "opexec", "panelexec", "parexec",
                 "pargroupexec", "clip")
# Every operator that is no DAT and has a helper DAT a design can fill, with its helpers.
FILLED = {token: [s for s in specs if s.get("dat") in ("text", "table")]
          for token, specs in sorted(DOCKED.items()) if not token.startswith("DAT:")}
FILLED = {token: specs for token, specs in FILLED.items() if specs}
# The parameter `callbacks` and no helper DAT of the build's (tests/engine/test_callbacks_helpers.py).
NO_HELPER = [("DAT", "udpout"), ("DAT", "oscout"), ("DAT", "artnet"), ("CHOP", "clip"),
             ("TOP", "moviefilein"), ("TOP", "pointfilein")]

# Without a knowledge base the type reader takes "midiin" for the CHOP of that name, whatever
# the family says, so that one kind is tested where the KB is.
KINDS = [pytest.param(kind, marks=pytest.mark.requires_kb) if kind == "midiin" else kind
         for kind in CALLBACK_DATS]

BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
PLACES = pytest.mark.parametrize("nested", [False, True], ids=["top level", "nested"])
LINKED = pytest.mark.parametrize("linked", [False, True], ids=["embedded", "linked build"])


def _op(kind, family="DAT", name="d1", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _design(*ops, nested=False, linked=False):
    """The operators at the top level, or inside a Base COMP called box."""
    design = ({"operators": [{"name": "box", "type": "base", "family": "COMP",
                              "operators": list(ops)}]}
              if nested else {"operators": list(ops)})
    if linked:
        design["standalone"] = False
    return design


def _builder(tmp_path, tox):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    return (ToxBuilder if tox else ToeBuilderBridge)(str(tmp_path), verbose=False)


def _build(tmp_path, design, tox=False, nested=False):
    """Build ``design`` up to the packing: (the builder, the folder the operators are in)."""
    b = _builder(tmp_path, tox)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return b, b.project_dir / ("p" if tox else "project1") / ("box" if nested else "")


def _refusal(tmp_path, design, tox=False) -> str:
    with pytest.raises(ValueError) as stop:
        _build(tmp_path, design, tox)
    return str(stop.value)


def _text(path) -> str:
    return parts.read_text_file(path)


def _parm(path) -> list:
    return path.read_text(encoding="utf-8").split("\n")


def _held(b, where, name, linked) -> str:
    """The text the DAT ``name`` holds: its own ``.text``, or in a linked build the file
    the build links it to, as it lies beside the built file."""
    if not linked:
        return _text(where / f"{name}.text")
    line, = [line for line in _parm(where / f"{name}.parm") if line.startswith("file 0 ")]
    rel = line[len("file 0 "):]
    assert Path(rel).stem == name, line
    return (Path(b.output_dir) / rel).read_bytes().decode("utf-8")


def _settle(design, tox=False):
    return parts.settle(copy.deepcopy(design), as_tox=tox)


def _td_validate(design):
    """(valid, the sentences td_validate refuses with, the sentences it warns with)."""
    from api.validate import build_validation_stack
    _registry, converter, pipeline = build_validation_stack()
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as refused:
        return False, list(refused.problems), []
    report = pipeline.validate(network, "t")
    return (report.valid, [e.message for stage in report.stages for e in stage.errors],
            [w.message for stage in report.stages for w in stage.warnings])


# ---------------------------------------------------------------------------
# Rows 1 and 2: the script of a DAT with a callbacks DAT, in a field that names no place
# ---------------------------------------------------------------------------
def test_the_table_lists_the_28_kinds():
    assert len(CALLBACK_DATS) == 28 and {"script", "webserver", "webclient", "websocket",
                                         "mqttclient", "oscin", "midiin", "serial", "tcpip",
                                         "udpin", "folder"} <= set(CALLBACK_DATS)


@pytest.mark.parametrize("field", OWN_FIELDS)
@pytest.mark.parametrize("kind", KINDS)
def test_the_plan_puts_the_script_in_the_callbacks_dat(kind, field):
    """What td_validate and both builds read: one text, and it belongs in the callbacks DAT."""
    for nested in (False, True):
        settled = _settle(_design(_op(kind, **{field: SCRIPT}), nested=nested))
        assert settled.problems == []
        at = "project1/box" if nested else "project1"
        assert [(t.dat, t.field, t.value, t.kind) for t in settled.texts] == [
            (f"{at}/d1_callbacks", field, SCRIPT, "text")]


@BOTH
@PLACES
@LINKED
@pytest.mark.parametrize("kind", KINDS)
def test_the_build_writes_the_script_into_the_callbacks_dat(tmp_path, can_pack, kind, linked,
                                                             nested, tox):
    """It lay in ``d1.text``, which nothing runs, beside the default script."""
    design = _design(_op(kind, content=SCRIPT), nested=nested, linked=linked)
    b, where = _build(tmp_path, design, tox, nested)
    assert "callbacks 0 d1_callbacks" in _parm(where / "d1.parm")
    assert _held(b, where, "d1_callbacks", linked) == SCRIPT
    assert not (where / "d1.text").exists() and not (where / "d1.table").exists()
    if not linked:      # (a linked build made this check before its files went to disk)
        assert parts.missing(b._parts, b.project_dir) == []


@BOTH
@PLACES
@LINKED
@pytest.mark.parametrize("field", ["text", "textContent"])
@pytest.mark.parametrize("kind", ["script", "webserver", "oscin", "folder"])
def test_the_other_two_fields_are_written_there_too(tmp_path, can_pack, kind, field, linked,
                                                     nested, tox):
    design = _design(_op(kind, **{field: SCRIPT}), nested=nested, linked=linked)
    b, where = _build(tmp_path, design, tox, nested)
    assert _held(b, where, "d1_callbacks", linked) == SCRIPT
    assert not (where / "d1.text").exists()


@pytest.mark.requires_kb
@pytest.mark.parametrize("field", OWN_FIELDS)
@pytest.mark.parametrize("kind", ["script", "webserver"])
def test_td_validate_passes_it_without_a_word(kind, field):
    valid, errors, warnings = _td_validate(_design(_op(kind, **{field: SCRIPT})))
    assert valid and errors == [] and warnings == []


@BOTH
@pytest.mark.parametrize("spelling", [
    {"type": "scriptDAT"}, {"type": "DAT:script"},
    pytest.param({"type": "Script", "family": "dat"}, marks=pytest.mark.requires_kb)],
    ids=["scriptDAT", "DAT:script", "Script + dat"])
def test_every_spelling_of_the_type_is_read_so(tmp_path, tox, spelling):
    b, where = _build(tmp_path, {"operators": [dict({"name": "d1", "content": SCRIPT},
                                                     **spelling)]}, tox)
    assert _text(where / "d1_callbacks.text") == SCRIPT and not (where / "d1.text").exists()


@BOTH
def test_a_containers_entry_holds_such_a_dat_the_same_way(tmp_path, tox):
    design = {"containers": [{"name": "box", "operators": [_op("script", content=SCRIPT)]}]}
    b, where = _build(tmp_path, design, tox, nested=True)
    assert _text(where / "d1_callbacks.text") == SCRIPT and not (where / "d1.text").exists()


# -- what does not change ---------------------------------------------------
def _only_rows_are_refused(tmp_path, design, tox, problems, field):
    """The one sentence of ticket 97 for rows on a DAT that is no Table DAT, from both
    tools."""
    assert len(problems) == 1, problems
    for word in ("'d1'", f'"{field}" as a list', "only a Table DAT holds rows"):
        assert word in problems[0], (word, problems[0])
    assert "twice" not in problems[0]
    assert problems[0] in _refusal(tmp_path, design, tox)


@BOTH
@pytest.mark.parametrize("field", ["callbacks", "callback"])
def test_the_field_callbacks_is_written_as_before(tmp_path, tox, field):
    b, where = _build(tmp_path, _design(_op("script", **{field: SCRIPT})), tox)
    assert _text(where / "d1_callbacks.text") == SCRIPT and not (where / "d1.text").exists()


@BOTH
def test_the_field_script_is_written_as_before(tmp_path, tox):
    """Into the callbacks DAT, and into the operator's own text as well."""
    b, where = _build(tmp_path, _design(_op("script", script=SCRIPT)), tox)
    assert _text(where / "d1_callbacks.text") == SCRIPT
    assert _text(where / "d1.text") == SCRIPT


@BOTH
@PLACES
@LINKED
@pytest.mark.parametrize("field", OWN_FIELDS)
@pytest.mark.parametrize("kind", OWN_TEXT_DATS)
def test_a_dat_that_keeps_its_text_keeps_it(tmp_path, can_pack, kind, field, linked, nested,
                                             tox):
    """The seven Execute DATs, a Text DAT and a Clip DAT: the text is their own."""
    design = _design(_op(kind, **{field: SCRIPT}), nested=nested, linked=linked)
    settled = _settle(design, tox)
    assert settled.problems == [] and [t.dat.rpartition("/")[2] for t in settled.texts] == ["d1"]
    b, where = _build(tmp_path, design, tox, nested)
    assert _text(where / "d1.text") == SCRIPT
    assert not (where / "d1_callbacks.n").exists()


@BOTH
@pytest.mark.parametrize("field", ["content", "rows"])
@pytest.mark.parametrize("kind", ["script", "webserver"])
def test_a_list_is_never_the_script(tmp_path, kind, field, tox):
    """Rows are the operator's own table, and the callbacks DAT gets the default script.
    Ticket 97 (pull request 258) refuses rows on a DAT that is no Table DAT; with it this
    design is refused in its words. In neither is the list the text of the callbacks DAT."""
    design = _design(_op(kind, **{field: ROWS}))
    settled = _settle(design, tox)
    assert not [t for t in settled.texts if t.dat.endswith("_callbacks")]
    if settled.problems:
        _only_rows_are_refused(tmp_path, design, tox, settled.problems, field)
        return
    assert [(t.dat.rpartition("/")[2], t.kind) for t in settled.texts] == [("d1", "table")]
    b, where = _build(tmp_path, design, tox)
    assert parts.read_table_file(where / "d1.table") == ROWS
    assert _text(where / "d1_callbacks.text") == DOCKED[f"DAT:{kind}"][0]["stub"]


@BOTH
def test_rows_beside_the_script_are_not_a_second_script(tmp_path, tox):
    """Both are written, or with ticket 97 (pull request 258) the rows are refused as rows
    on a DAT that is no Table DAT: never as the script given twice."""
    design = _design(_op("script", callbacks=SCRIPT, content=ROWS))
    settled = _settle(design, tox)
    if settled.problems:
        _only_rows_are_refused(tmp_path, design, tox, settled.problems, "content")
        return
    b, where = _build(tmp_path, design, tox)
    assert parts.read_table_file(where / "d1.table") == ROWS
    assert _text(where / "d1_callbacks.text") == SCRIPT


# -- given twice ------------------------------------------------------------
TWICE = [(named, own) for named in ("callbacks", "script") for own in OWN_FIELDS]


@pytest.mark.parametrize("named, own", TWICE)
def test_a_second_text_beside_the_script_is_refused_as_given_twice(tmp_path, named, own):
    """``content`` beside ``callbacks`` wrote both without a word: one ran, one did not."""
    design = _design(_op("script", **{named: SCRIPT, own: OTHER}))
    problems = _settle(design).problems
    assert len(problems) == 1, problems
    for word in ("'d1'", f'"{named}"', f'"{own}"', "twice"):
        assert word in problems[0], (word, problems[0])
    for tox in (False, True):
        assert problems[0] in _refusal(tmp_path / ("tox" if tox else "toe"), design, tox)


def test_two_of_the_fields_with_two_texts_are_refused_too(tmp_path):
    design = _design(_op("script", content=SCRIPT, text=OTHER))
    problems = _settle(design).problems
    assert len(problems) == 1 and '"content"' in problems[0] and '"text"' in problems[0]
    assert problems[0] in _refusal(tmp_path, design)


@pytest.mark.requires_kb
@pytest.mark.parametrize("named, own", TWICE[:2] + TWICE[3:4])
def test_td_validate_refuses_it_in_the_same_sentence(named, own):
    design = _design(_op("script", **{named: SCRIPT, own: OTHER}))
    valid, errors, _warnings = _td_validate(design)
    assert not valid and _settle(design).problems[0] in errors


@BOTH
@pytest.mark.parametrize("own", OWN_FIELDS)
def test_the_same_text_in_two_fields_is_one_text(tmp_path, tox, own):
    """In the callbacks DAT once, and no longer in the operator's own text as well."""
    design = _design(_op("script", callbacks=SCRIPT, **{own: SCRIPT}))
    assert _settle(design, tox).problems == []
    b, where = _build(tmp_path, design, tox)
    assert _text(where / "d1_callbacks.text") == SCRIPT and not (where / "d1.text").exists()


# -- two scripts: "script" beside "callbacks" ----------------------------------
@pytest.mark.parametrize("kind", KINDS)
def test_script_beside_callbacks_with_another_text_is_refused_as_given_twice(tmp_path, kind):
    """``"script": A`` beside ``"callbacks": B`` wrote both without a word: B into the
    callbacks DAT, which runs, and A into the operator's own text, which nothing runs."""
    design = _design(_op(kind, script=SCRIPT, callbacks=OTHER))
    problems = _settle(design).problems
    assert len(problems) == 1, problems
    for word in ("'d1'", 'in "callbacks" and in "script"', "twice", 'only "callbacks"'):
        assert word in problems[0], (word, problems[0])
    for tox in (False, True):
        assert problems[0] in _refusal(tmp_path / ("tox" if tox else "toe"), design, tox)


@PLACES
def test_two_scripts_are_refused_inside_a_component_too(tmp_path, nested):
    design = _design(_op("script", script=SCRIPT, callbacks=OTHER), nested=nested)
    for tox in (False, True):
        problems = _settle(design, tox).problems
        assert len(problems) == 1 and "twice" in problems[0], problems
        assert problems[0] in _refusal(tmp_path / ("tox" if tox else "toe"), design, tox)


@pytest.mark.parametrize("first, second", [("callbacks", "callback"), ("script", "callback")])
def test_the_third_field_of_the_script_is_refused_alike(tmp_path, first, second):
    design = _design(_op("script", **{first: SCRIPT, second: OTHER}))
    problems = _settle(design).problems
    assert len(problems) == 1, problems
    assert f'in "{first}" and in "{second}"' in problems[0] and "twice" in problems[0]
    assert problems[0] in _refusal(tmp_path, design)


@pytest.mark.requires_kb
def test_td_validate_refuses_two_scripts_in_the_same_sentence():
    design = _design(_op("script", script=SCRIPT, callbacks=OTHER))
    valid, errors, _warnings = _td_validate(design)
    assert not valid and _settle(design).problems[0] in errors


@BOTH
def test_one_script_in_both_fields_is_built_as_before(tmp_path, tox):
    """The same text in ``script`` and ``callbacks`` is one script: in the callbacks DAT,
    and (``script``) in the operator's own text as well."""
    design = _design(_op("script", script=SCRIPT, callbacks=SCRIPT))
    assert _settle(design, tox).problems == []
    b, where = _build(tmp_path, design, tox)
    assert _text(where / "d1_callbacks.text") == SCRIPT and _text(where / "d1.text") == SCRIPT


@pytest.mark.parametrize("other", [["a", "b"], 5, {"a": 1}],
                         ids=["a list", "a number", "an object"])
def test_what_is_no_script_in_callbacks_is_refused_once(tmp_path, other):
    """A list, a number or an object in ``callbacks`` has a sentence of its own. The script
    beside it is no second script, so nothing says "only "callbacks" would be built"."""
    design = _design(_op("script", script=SCRIPT, callbacks=other))
    problems = _settle(design).problems
    assert len(problems) == 1, problems
    assert "'d1'" in problems[0] and '"callbacks"' in problems[0]
    assert 'only "callbacks" would be built' not in problems[0]
    assert problems[0] in _refusal(tmp_path, design)


def test_a_script_chop_was_refused_so_already(tmp_path):
    """The DAT now answers as the Script CHOP always did."""
    design = _design(_op("script", "CHOP", "s1", script=SCRIPT, callbacks=OTHER))
    problems = _settle(design).problems
    assert len(problems) == 1 and 'in "callbacks" and in "script"' in problems[0], problems


# -- with a callbacks DAT of the design's own --------------------------------
@BOTH
@LINKED
def test_the_design_s_own_callbacks_dat_takes_the_text(tmp_path, can_pack, linked, tox):
    design = _design(_op("script", content=SCRIPT), _op("text", name="d1_callbacks"),
                     linked=linked)
    settled = _settle(design, tox)
    assert settled.problems == [] and len(settled.texts) == 1
    b, where = _build(tmp_path, design, tox)
    assert _text(where / "d1_callbacks.text") == SCRIPT and not (where / "d1.text").exists()
    assert "callbacks 0 d1_callbacks" in _parm(where / "d1.parm")


def test_a_callbacks_dat_of_the_design_with_another_text_is_a_refusal(tmp_path):
    design = _design(_op("script", content=SCRIPT),
                     _op("text", name="d1_callbacks", content=OTHER))
    problems = _settle(design).problems
    assert len(problems) == 1 and "'d1_callbacks'" in problems[0] and '"content"' in problems[0]
    assert problems[0] in _refusal(tmp_path, design)


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("there", [False, True], ids=["the build makes it", "a DAT of the design"])
def test_the_text_goes_into_the_dat_the_link_names(tmp_path, tox, there):
    """``content`` beside ``"parameters": {"callbacks": "cb"}``, as for any other text."""
    ops = [_op("script", content=SCRIPT, parameters={"callbacks": "cb"})]
    design = _design(*ops, *([_op("text", name="cb")] if there else []))
    assert _settle(design, tox).problems == []
    b, where = _build(tmp_path, design, tox)
    assert _text(where / "cb.text") == SCRIPT and not (where / "d1.text").exists()
    assert _parm(where / "d1.parm").count("callbacks 0 cb") == 1
    assert not (where / "d1_callbacks.n").exists()


def test_the_layout_leaves_room_for_the_same_helpers_as_before():
    """The planner asks the same reader: a helper under the name the link gives."""
    from core import node_layout
    op = _op("script", content=SCRIPT, parameters={"callbacks": "cb"})
    assert node_layout.docked_children(op, "d1", "DAT:script", DOCKED) == [(0, "cb")]
    assert node_layout.docked_children(op, "d1", "DAT:script", DOCKED, beside={"cb", "d1"}) == []
    plain = _op("script", content=SCRIPT)
    assert node_layout.docked_children(plain, "d1", "DAT:script", DOCKED) == [(0, "d1_callbacks")]


# ---------------------------------------------------------------------------
# Rows 3 and 4: the refusal for an operator that is no DAT names the field that works
# ---------------------------------------------------------------------------
def _field_of(spec) -> str:
    """The field a design gives the text of one helper in, as the sentence names it."""
    return {"pixel": "pixel_shader", "compute": "compute_shader",
            "vertex": "vertex_shader"}.get(spec["role"], spec["role"])


def _unread_field(specs) -> str:
    """A text field none of the operator's helpers reads."""
    has_pixel = any(s["role"] == "pixel" for s in specs)
    read = {f for s in specs for f in parts.role_fields(s["role"], allow_generic=not has_pixel)}
    return next(f for f in ("content", "rows", "callbacks") if f not in read)


@pytest.mark.parametrize("token", list(FILLED))
def test_the_refusal_names_the_field_of_each_helper(tmp_path, token):
    """It said "has no DAT for it" of 45 operators that have one, and sent the text into a
    Text DAT nothing reads or into the parameter."""
    family, kind = token.split(":")
    specs = FILLED[token]
    field = _unread_field(specs)
    design = _design(_op(kind, family, "s1", **{field: ROWS if field == "rows" else SCRIPT}))
    problems = _settle(design).problems
    assert len(problems) == 1, problems
    for word in ["'s1'", f'"{field}"', token, 'beside "name"'] + [
            f'"{_field_of(s)}"' for s in specs]:
        assert word in problems[0], (word, problems[0])
    for untrue in ("has no DAT for it", "Put it in a Text DAT"):
        assert untrue not in problems[0], problems[0]
    for tox in (False, True):
        assert problems[0] in _refusal(tmp_path / ("tox" if tox else "toe"), design, tox)


@pytest.mark.parametrize("family", ["CHOP", "SOP", "TOP", "POP"])
@pytest.mark.parametrize("field", OWN_FIELDS)
def test_a_script_operator_is_told_to_use_callbacks(family, field):
    for nested in (False, True):
        problems = _settle(_design(_op("script", family, "s1", **{field: SCRIPT}),
                                   nested=nested)).problems
        assert len(problems) == 1 and 'keeps its script in "callbacks"' in problems[0], problems


@pytest.mark.parametrize("field", ["shader", "compute_shader", "compute"])
def test_a_glsl_copy_pop_is_told_its_three_fields(field):
    problems = _settle(_design(_op("glslcopy", "POP", "s1", **{field: SHADER}))).problems
    assert len(problems) == 1
    for word in ('"primCompute"', '"vertCompute"', '"ptCompute"'):
        assert word in problems[0], problems[0]


@pytest.mark.parametrize("field", ["text", "content"])
def test_a_text_that_is_no_script_is_not_sent_into_the_callbacks_dat(field):
    """A Text COMP has a callbacks DAT, and ``"text": "Hello"`` is the text it shows: the
    sentence names the field of the script and does not say that this text belongs there."""
    problems = _settle(_design(_op("text", "COMP", "x1", **{field: "Hello"}))).problems
    assert len(problems) == 1, problems
    for word in ('keeps its script in "callbacks"', "if it is that text",
                 'the value of a parameter goes under "parameters"'):
        assert word in problems[0], (word, problems[0])


@pytest.mark.parametrize("family, kind, first, field", [
    ("TOP", "glsl", "shader", "pixel_shader"), ("MAT", "glsl", "shader", "pixel_shader"),
    ("CHOP", "script", "callbacks", "script"), ("DAT", "script", "callbacks", "content")])
def test_a_text_behind_an_empty_field_is_told_so(tmp_path, family, kind, first, field):
    """``"shader": "  "`` is read first and holds nothing, so the real text beside it is not
    read: the sentence said "has no DAT for it", and would now name the very field the text
    is in. Ticket 97 (pull request 258) reads past an empty field; with it the text is
    built, and there is nothing to tell."""
    design = _design(_op(kind, family, "s1", **{first: "  ", field: SHADER}))
    settled = _settle(design)
    problems = settled.problems
    if not problems:
        assert [(t.field, t.value, t.kind) for t in settled.texts] == [(field, SHADER, "text")]
        return
    assert len(problems) == 1, problems
    for word in ("'s1'", f'"{field}"', f'"{first}" is read before it', "holds no text"):
        assert word in problems[0], (word, problems[0])
    assert "has no DAT for it" not in problems[0] and "keeps" not in problems[0]
    assert problems[0] in _refusal(tmp_path, design)
    del design["operators"][0][first]
    assert _settle(design).problems == []


def test_the_sentence_is_true_for_the_field_it_names(tmp_path):
    """Following it builds, and the text is in the helper DAT."""
    for tox in (False, True):
        b, where = _build(tmp_path / str(tox), _design(_op("script", "CHOP", "s1",
                                                           callbacks=SCRIPT)), tox)
        assert _text(where / "s1_callbacks.text") == SCRIPT
        b, where = _build(tmp_path / f"ramp{tox}", _design(_op("ramp", "TOP", "s1", keys=ROWS)), tox)
        assert parts.read_table_file(where / "s1_keys.table") == ROWS


@pytest.mark.requires_kb
@pytest.mark.parametrize("token", ["CHOP:script", "TOP:ramp", "POP:glslcopy", "COMP:list"])
def test_td_validate_says_the_same_sentence(token):
    family, kind = token.split(":")
    field = _unread_field(FILLED[token])
    design = _design(_op(kind, family, "s1", **{field: ROWS if field == "rows" else SCRIPT}))
    valid, errors, _warnings = _td_validate(design)
    assert not valid and _settle(design).problems[0] in errors


WITHOUT_ANY = {
    "a Noise TOP": _op("noise", "TOP", "s1", content=SCRIPT),
    "a Noise CHOP with a script": _op("noise", "CHOP", "s1", script=SCRIPT),
    "an operator whose only helper is an Info DAT": _op("syncout", "CHOP", "s1", content=SCRIPT),
    "a component written with operators inside it": _op(
        "replicator", "COMP", "s1", content=SCRIPT, operators=[_op("null", "TOP", "n")]),
}


@pytest.mark.parametrize("case", list(WITHOUT_ANY))
def test_an_operator_with_no_helper_keeps_the_old_words(case):
    problems = _settle(_design(WITHOUT_ANY[case])).problems
    assert len(problems) == 1 and "has no DAT for it: no build writes it. Put it in a Text " \
        "DAT (\"content\"); if it is the value of a parameter, give it under \"parameters\"." \
        in problems[0], problems


# ---------------------------------------------------------------------------
# Rows 5 and 6: a text as the value of the parameter that names a helper DAT
# ---------------------------------------------------------------------------
LINKS = [  # (family, type, the link parameter, the field its text belongs in, a text)
    ("CHOP", "script", "callbacks", "callbacks", SCRIPT),
    ("TOP", "script", "callbacks", "callbacks", SCRIPT),
    ("SOP", "script", "callbacks", "callbacks", SCRIPT),
    ("POP", "script", "callbacks", "callbacks", SCRIPT),
    ("DAT", "script", "callbacks", "callbacks", SCRIPT),
    ("DAT", "webserver", "callbacks", "callbacks", SCRIPT),
    ("CHOP", "timer", "callbacks", "callbacks", SCRIPT),
    ("COMP", "list", "callbacks", "callbacks", SCRIPT),
    ("TOP", "glsl", "pixeldat", "pixel_shader", SHADER),
    ("TOP", "glsl", "computedat", "compute_shader", SHADER),
    ("POP", "glsl", "computedat", "compute_shader", SHADER),
    ("MAT", "glsl", "pdat", "pixel_shader", SHADER),
    ("MAT", "glsl", "vdat", "vertex_shader", SHADER),
    ("TOP", "ramp", "dat", "keys", "pos\tr\tg\tb\ta\n0\t0\t0\t0\t1\n"),
    ("SOP", "lsystem", "rules", "rules", "F=FF\nX=F[+X]\n"),
]
LINK_IDS = [f"{fam}:{kind} {par}" for fam, kind, par, _field, _text in LINKS]


@pytest.mark.parametrize("key", ["parameters", "params"])
@pytest.mark.parametrize("family, kind, par, field, text", LINKS, ids=LINK_IDS)
def test_a_text_of_several_lines_in_a_link_parameter_is_refused(tmp_path, family, kind, par,
                                                                field, text, key):
    """It was written as the parameter's value and the operator got no helper DAT at all."""
    for nested in (False, True):
        design = _design(_op(kind, family, "s1", **{key: {par: text}}), nested=nested)
        problems = _settle(design).problems
        assert len(problems) == 1, problems
        for word in ("'s1'", f'"{par}"', "line break", "name of a DAT", f'"{field}"'):
            assert word in problems[0], (word, problems[0])
        assert text.strip()[:20] not in problems[0]      # the text itself is not repeated
        for tox in (False, True):
            assert problems[0] in _refusal(tmp_path / f"{nested}{tox}", design, tox)


@LINKED
def test_it_is_refused_in_a_linked_build_too(tmp_path, linked):
    design = _design(_op("script", "CHOP", "s1", parameters={"callbacks": SCRIPT}), linked=linked)
    assert _settle(design).problems[0] in _refusal(tmp_path, design)


@pytest.mark.requires_kb
@pytest.mark.parametrize("family, kind, par, field, text", LINKS[:1] + LINKS[8:9] + LINKS[13:14],
                         ids=LINK_IDS[:1] + LINK_IDS[8:9] + LINK_IDS[13:14])
def test_td_validate_refuses_the_text_in_the_same_sentence(family, kind, par, field, text):
    design = _design(_op(kind, family, "s1", parameters={par: text}))
    valid, errors, _warnings = _td_validate(design)
    assert not valid and _settle(design).problems[0] in errors


@pytest.mark.requires_kb
@pytest.mark.parametrize("given", ["callbacksdat", "CALLBACKS", "Callbacks"])
def test_the_parameter_given_by_its_label_or_in_capitals_is_the_same(given):
    problems = _settle(_design(_op("script", "CHOP", "s1", parameters={given: SCRIPT}))).problems
    assert len(problems) == 1 and f'"{given}"' in problems[0] and '"callbacks"' in problems[0]


def test_a_name_with_a_line_break_at_its_end_is_refused_too():
    """The line of the ``.parm`` file would be broken in two."""
    problems = _settle(_design(_op("script", "CHOP", "s1", parameters={"callbacks": "cb\n"}))).problems
    assert len(problems) == 1 and "line break" in problems[0]


@pytest.mark.parametrize("value", [{"value": SCRIPT, "mode": "constant"}, {"value": SCRIPT}],
                         ids=["value and mode", "value alone"])
def test_the_text_as_a_value_with_its_mode_is_refused_the_same(tmp_path, value):
    """``{"value": ...}`` is the same value written the long way: it was built as given."""
    design = _design(_op("script", "CHOP", "s1", parameters={"callbacks": value}))
    plain = _design(_op("script", "CHOP", "s1", parameters={"callbacks": SCRIPT}))
    problems = _settle(design).problems
    assert problems == _settle(plain).problems and len(problems) == 1
    assert problems[0] in _refusal(tmp_path, design)


@pytest.mark.parametrize("value", [{"value": SCRIPT, "mode": "expression"}, {"expr": SCRIPT},
                                   {"raw": SCRIPT}, [SCRIPT]],
                         ids=["an expression by its mode", "expr", "raw", "a list"])
def test_what_is_no_plain_text_is_left_to_its_own_check(value):
    """An expression is the design's own Python, ``raw`` asks for no judgement, and a list
    is refused by the check of values: none of them gets this sentence."""
    design = _design(_op("script", "CHOP", "s1", parameters={"callbacks": value}))
    settled = _settle(design)
    assert not [p for p in settled.problems if "line break" in p] and settled.link_texts == []


WARNED = ["void main(){}", "print('x')", "my shader", "cb1 cb2", "cb[1-3]", "{x}", "a\tb"]
QUIET = ["cb", "../cb", "./cb", "/project1/cb", "cb*", "cb_1", "", "op('cb')", "parent().op('cb')",
         "me.parent().op('cb')", {"expr": "op('cb')"}, {"expr": "'a\\nb'"},
         {"expression": "op('cb')"}, {"value": "op('cb')", "mode": "expression"},
         {"raw": "a b"}, {"raw": "a\nb"}, 3, True]


WARNED_ON = pytest.mark.parametrize("family, kind, par, field", [
    ("CHOP", "script", "callbacks", "callbacks"), ("TOP", "glsl", "pixeldat", "pixel_shader")])


@pytest.mark.parametrize("value", WARNED)
@WARNED_ON
def test_a_space_or_a_bracket_in_a_link_parameter_is_a_warning(family, kind, par, field, value):
    """A pattern and several names hold them too, so the design is not refused; the warning
    says where the text belongs if it is one."""
    design = _design(_op(kind, family, "s1", parameters={par: value}))
    settled = _settle(design)
    assert settled.problems == [] and len(settled.link_texts) == 1, settled.link_texts
    for word in ("'s1'", f'"{par}"', f'"{field}"', "name of a DAT"):
        assert word in settled.link_texts[0], (word, settled.link_texts[0])


@pytest.mark.requires_kb            # (the build writes the parameter, and asks the KB its name)
@pytest.mark.parametrize("value", WARNED)
@WARNED_ON
def test_both_builds_say_that_warning_and_write_the_value_as_given(tmp_path, family, kind, par,
                                                                   field, value):
    design = _design(_op(kind, family, "s1", parameters={par: value}))
    said = _settle(design).link_texts[0]
    for tox in (False, True):
        b, where = _build(tmp_path / str(tox), design, tox)
        assert b.build_warnings.count(said) == 1, b.build_warnings
        assert not [w for w in b.build_warnings if "finds no operator" in w]
        assert [line for line in _parm(where / "s1.parm") if line.startswith(f"{par} 0 ")]


@pytest.mark.parametrize("value", QUIET, ids=[str(v) for v in QUIET])
def test_a_name_a_path_a_pattern_and_an_expression_stay_quiet(value):
    settled = _settle(_design(_op("script", "CHOP", "s1", parameters={"callbacks": value})))
    assert settled.problems == [] and settled.link_texts == []


@pytest.mark.requires_kb
@pytest.mark.parametrize("value", WARNED)
def test_td_validate_gives_the_warning_and_the_check_of_names_says_nothing(value):
    """One sentence for one value: ``core/op_paths.py`` stays silent where this one speaks."""
    design = _design(_op("glsl", "TOP", "s1", parameters={"pixeldat": value}))
    settled = _settle(design)
    assert settled.warnings == [] and len(settled.link_texts) == 1
    valid, errors, warnings = _td_validate(design)
    assert valid and errors == [] and warnings == settled.link_texts


@pytest.mark.requires_kb
def test_a_name_that_finds_no_operator_still_gets_its_own_warning():
    """Ticket 219's sentence, for a name and for a file path given as one."""
    for value in ("cb", "shaders/mine.glsl"):
        settled = _settle(_design(_op("glsl", "TOP", "s1", parameters={"pixeldat": value})))
        assert settled.link_texts == [] and len(settled.warnings) == 1
        assert "finds no operator" in settled.warnings[0]


@pytest.mark.requires_kb
@BOTH
def test_a_link_to_a_dat_one_network_up_is_written_as_given(tmp_path, tox):
    """``../cb``: a path, left to the design."""
    design = {"operators": [_op("text", name="cb", content=SCRIPT),
                            {"name": "box", "type": "base", "family": "COMP", "operators": [
                                _op("script", "CHOP", "s1", parameters={"callbacks": "../cb"})]}]}
    settled = _settle(design, tox)
    assert settled.problems == [] and settled.link_texts == []
    b, where = _build(tmp_path, design, tox, nested=True)
    assert "callbacks 0 ../cb" in _parm(where / "s1.parm")
    assert not (where / "s1_callbacks.n").exists()


def test_a_parameter_that_names_no_helper_is_not_judged():
    """A Text TOP's ``text`` holds text of several lines, and a Select DAT's ``dat`` is no
    link to a helper of the build."""
    for op in (_op("text", "TOP", "s1", parameters={"text": "two\nlines"}),
               _op("select", "DAT", "s1", parameters={"dat": "a b"}),
               _op("noise", "CHOP", "s1", parameters={"callbacks": SCRIPT})):
        settled = _settle(_design(op))
        assert settled.problems == [] and settled.link_texts == []


def test_a_text_in_the_field_and_in_the_parameter_keeps_its_own_refusal():
    design = _design(_op("script", "CHOP", "s1", callbacks=SCRIPT, parameters={"callbacks": SCRIPT}))
    problems = _settle(design).problems
    assert len(problems) == 1 and "no build can tell which DAT the text belongs in" in problems[0]


# ---------------------------------------------------------------------------
# Row 7: the parameter `callbacks`, and no helper DAT
# ---------------------------------------------------------------------------
def _with_parameters(monkeypatch, *tokens):
    """Stand in for the KB: these operators have a parameter `callbacks`."""
    monkeypatch.setattr(param_names, "codes_of", lambda token: (
        {"callbacks": ("callbacks",)} if token in tokens else {}))


@pytest.mark.parametrize("field", ["callbacks", "callback"])
@pytest.mark.parametrize("family, kind", NO_HELPER)
def test_such_an_operator_is_told_to_name_a_text_dat(tmp_path, monkeypatch, family, kind, field):
    """A DAT was told "the text of a DAT goes in content": followed, the script lay in the
    operator's own text and the parameter stayed empty."""
    _with_parameters(monkeypatch, f"{family}:{kind}")
    for nested in (False, True):
        design = _design(_op(kind, family, "u1", **{field: SCRIPT}), nested=nested)
        problems = _settle(design).problems
        assert len(problems) == 1, problems
        for word in ("'u1'", f'"{field}"', "Text DAT", '"parameters": {"callbacks": "'):
            assert word in problems[0], (word, problems[0])
        assert 'goes in "content"' not in problems[0] and "if it is the value" not in problems[0]
        for tox in (False, True):
            assert problems[0] in _refusal(tmp_path / f"{nested}{tox}", design, tox)


@pytest.mark.requires_kb
@pytest.mark.parametrize("family, kind", NO_HELPER)
def test_the_kb_in_use_says_which_operators_these_are(family, kind):
    design = _design(_op(kind, family, "u1", callbacks=SCRIPT))
    problems = _settle(design).problems
    assert len(problems) == 1 and '"parameters": {"callbacks": "' in problems[0], problems
    valid, errors, _warnings = _td_validate(design)
    assert not valid and problems[0] in errors


@pytest.mark.requires_kb
@BOTH
@pytest.mark.parametrize("family, kind", NO_HELPER)
def test_following_the_sentence_builds_and_links_the_dat(tmp_path, tox, family, kind):
    design = _design(_op(kind, family, "u1", parameters={"callbacks": "mine"}),
                     _op("text", name="mine", content=SCRIPT))
    assert _settle(design, tox).problems == []
    b, where = _build(tmp_path, design, tox)
    assert "callbacks 0 mine" in _parm(where / "u1.parm")
    assert _text(where / "mine.text") == SCRIPT


@pytest.mark.parametrize("family, kind", NO_HELPER)
def test_without_a_kb_the_old_words_stand(monkeypatch, family, kind):
    """The engine answers without a knowledge base, and then cannot know the parameter."""
    def no_kb(token):
        raise FileNotFoundError("KB/operators.json")
    monkeypatch.setattr(param_names, "codes_of", no_kb)
    problems = _settle(_design(_op(kind, family, "u1", callbacks=SCRIPT))).problems
    assert len(problems) == 1 and '"parameters": {"callbacks"' not in problems[0]


def test_a_dat_with_neither_keeps_the_old_words(monkeypatch):
    _with_parameters(monkeypatch)
    problems = _settle(_design(_op("text", name="t", callbacks=SCRIPT))).problems
    assert len(problems) == 1 and 'the text of a DAT goes in "content" as one string' in problems[0]


def test_a_dat_with_a_callbacks_dat_is_told_where_its_script_goes():
    """``shader`` on a Script DAT: "the text of a DAT goes in content" is no longer the
    whole truth for it."""
    problems = _settle(_design(_op("script", shader=SCRIPT))).problems
    assert len(problems) == 1 and "'d1'" in problems[0] and '"shader"' in problems[0]
    assert '"callbacks"' in problems[0]


# ---------------------------------------------------------------------------
# The two pages the ticket names
# ---------------------------------------------------------------------------
def _supported_usage():
    """The rows of the table under "SUPPORTED USAGE" in the designer's page: (DAT, field,
    example)."""
    page = (_REPO_ROOT / "Agents" / "experts" / "td_designer" / "build.md").read_text(
        encoding="utf-8")
    table = page.split("**SUPPORTED USAGE:**", 1)[1].split("\n\n", 1)[0]
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")]
            for line in table.strip().split("\n")[2:]]
    return {row[0]: (row[1].strip("`"), row[2].strip("`")) for row in rows}


def test_the_page_names_callbacks_for_a_script_dat():
    usage = _supported_usage()
    assert usage["Script DAT"][0] == "callbacks"
    assert usage["Text DAT"][0] == "content"


@BOTH
def test_the_example_of_the_page_builds_into_the_dat_that_runs(tmp_path, tox):
    """Each row with an example, built as printed: the text is where TouchDesigner reads it."""
    usage = _supported_usage()
    for label, kind, holder in (("Text DAT", "text", "d1"), ("Script DAT", "script", "d1_callbacks")):
        field, example = usage[label]
        op = dict(_op(kind), **json.loads("{" + example + "}"))
        assert list(op)[-1] == field
        b, where = _build(tmp_path / kind, _design(op), tox)
        assert _text(where / f"{holder}.text") == op[field]
        assert (holder == "d1") == (where / "d1.text").exists()


def test_the_known_issues_row_says_where_a_script_is_checked():
    row = next(line for line in (_REPO_ROOT / "docs" / "KNOWN_ISSUES.md").read_text(
        encoding="utf-8").split("\n") if line.startswith("| **What the build's own check reads**"))
    assert "every text the design carries (shader, script, callbacks, table rows) is in its DAT" in row
    assert "ticket 270" in row and "callbacks DAT" in row
