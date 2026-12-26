"""A text given to an OSC Out or UDP Out DAT is refused, with what works (ticket 296).

These DATs keep a list of their own, the messages they get. A design that gave one a text (a script, a note, rows) was valid and built with SUCCESS, and
the text lay in the operator's own ``.text`` or ``.table`` file. TouchDesigner 2025.33550
throws the ``.text`` away when it loads the component (read on an OSC Out and a UDP Out DAT,
with a script and with rows as text): the DAT is empty, its ``callbacks`` names nothing, and
only the log has a line, "Unable to load file with unrecognised extension". Not read: a
``.table`` file.

The Art-Net DAT lists the devices it finds. It asks the network for them as soon as it exists,
so it was not read: its text is written as before, and both tools warn that it may be lost.

A script for the answers goes in a Text DAT that the parameter ``callbacks`` names.
The rule is in ``core/design_parts.py`` (``keeps_no_text``); both tools read it there.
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

from core import design_parts as parts  # noqa: E402
from core.format_converter import DesignError  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

SCRIPT = "def onReceive(dat, rowIndex, message, byteData, peer):\n    return\n"
NOTE = "a\tb\n1\t2\n"
ROWS = [["a", "b"], ["1", "2"]]
SHADER = "out vec4 fragColor;\nvoid main() { fragColor = vec4(1.0); }\n"
KINDS = ("oscout", "udpout")          # read in TouchDesigner: they lose a text
UNREAD = "artnet"

BOTH = pytest.mark.parametrize("tox", [False, True], ids=["toe", "tox"])
PLACES = pytest.mark.parametrize("nested", [False, True], ids=["top level", "nested"])
EACH = pytest.mark.parametrize("kind", KINDS)
ALL = pytest.mark.parametrize("kind", (*KINDS, UNREAD))


def _op(kind, name="d1", family="DAT", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _design(*ops, nested=False, **more):
    return dict({"operators": [_op("base", "box", "COMP", operators=list(ops))]}
                if nested else {"operators": list(ops)}, **more)


def _build(tmp_path, design, tox=False):
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    b = (ToxBuilder if tox else ToeBuilderBridge)(str(tmp_path), verbose=False)
    design = copy.deepcopy(design)
    b.build_tox(design, "p") if tox else b.build_from_design(design, "p")
    return b, b.project_dir / ("p" if tox else "project1")


def _one_refusal(tmp_path, design, tox=False) -> str:
    """The one sentence of the shared reader, which the build stops with before it writes."""
    problems = parts.settle(copy.deepcopy(design), as_tox=tox).problems
    assert len(problems) == 1, problems
    with pytest.raises(ValueError) as stop:
        _build(tmp_path, design, tox)
    assert problems[0] in str(stop.value)
    assert not list(tmp_path.rglob("*.n"))
    return problems[0]


@functools.lru_cache(maxsize=None)
def _stack():
    """The checks of td_validate, read from the KB once for this file."""
    from api.validate import build_validation_stack
    return build_validation_stack()


def _td_validate(design):
    _registry, converter, pipeline = _stack()
    try:
        network = converter.from_builder(copy.deepcopy(design))
    except DesignError as refused:
        return False, list(refused.problems), []
    report = pipeline.validate(network, "t")
    return (report.valid, [e.message for s in report.stages for e in s.errors],
            [w.message for s in report.stages for w in s.warnings])


# -- refused, in one sentence -----------------------------------------------------------
@BOTH
@PLACES
@pytest.mark.parametrize("field", ["content", "text", "textContent", "script"])
@EACH
def test_a_script_is_refused_with_the_way_that_works(tmp_path, kind, field, nested, tox):
    said = _one_refusal(tmp_path, _design(_op(kind, **{field: SCRIPT}), nested=nested), tox)
    for word in ("'d1'", f'"{field}"', f"DAT:{kind}", "keeps no text of its own",
                 "Text DAT", '"parameters": {"callbacks": "<its name>"}'):
        assert word in said, (word, said)
    assert 'goes in "content" as one string' not in said


@BOTH
@pytest.mark.parametrize("given", [{"content": NOTE}, {"rows": ROWS}, {"content": ROWS}],
                         ids=["rows as text", "rows", "rows in content"])
@EACH
def test_what_is_no_script_is_refused_too(tmp_path, kind, given, tox):
    """It is lost in the same way, so the sentence names a place for it as well."""
    said = _one_refusal(tmp_path, _design(_op(kind, **given)), tox)
    assert "keeps no text of its own" in said and "a Table DAT" in said


@EACH
def test_a_field_for_another_kind_of_text_gets_the_same_sentence(kind):
    """It was told that the text of a DAT goes in "content"."""
    said, = parts.settle(_design(_op(kind, shader=SHADER))).problems
    assert '"shader"' in said and "keeps no text of its own" in said


@pytest.mark.requires_kb
@ALL
def test_the_field_callbacks_keeps_the_sentence_it_had(kind):
    """Ticket 270's."""
    said, = parts.settle(_design(_op(kind, callbacks=SCRIPT))).problems
    assert said == (
        f"'d1' gives \"callbacks\" as text, and no build writes it there: a DAT:{kind} has the "
        f"parameter \"callbacks\" and no callbacks DAT of the build's. Put it in a Text DAT "
        f"(\"content\") and name that DAT in the parameter: "
        f"\"parameters\": {{\"callbacks\": \"<its name>\"}}.")


@EACH
def test_rows_in_table_data_are_refused(tmp_path, kind):
    said = _one_refusal(tmp_path, _design(_op(kind), table_data={"d1": ROWS}))
    assert "'d1'" in said and "keeps no text of its own" in said and "not a DAT" not in said


@EACH
def test_a_shader_cannot_be_kept_in_one(tmp_path, kind):
    """The text of another operator, given to such a DAT by a link, was lost with it."""
    said = _one_refusal(tmp_path, _design(
        _op("glsl", "g1", "TOP", pixel_shader=SHADER, parameters={"pixeldat": "d1"}), _op(kind)))
    assert "'g1'" in said and "'d1'" in said and "Name a Text DAT" in said


@pytest.mark.requires_kb
@pytest.mark.parametrize("given", [{"content": SCRIPT}, {"rows": ROWS}], ids=["script", "rows"])
@EACH
def test_td_validate_refuses_in_the_same_words(kind, given):
    design = _design(_op(kind, **given))
    valid, errors, _warnings = _td_validate(design)
    assert not valid and errors == parts.settle(design).problems


@EACH
def test_without_a_knowledge_base_the_answer_is_the_same(monkeypatch, kind):
    from core import param_names

    def no_kb(token):
        raise FileNotFoundError("KB/operators.json")
    design = _design(_op(kind, content=SCRIPT))
    with_kb = parts.settle(design).problems
    monkeypatch.setattr(param_names, "codes_of", no_kb)
    assert parts.settle(design).problems == with_kb and len(with_kb) == 1


# -- the advice, followed word by word --------------------------------------------------
def _said_of(kind) -> str:
    """The refusal, or the warning, about a script in "content"."""
    got = parts.settle(_design(_op(kind, content=SCRIPT)))
    said, = got.problems + got.unread_texts
    return said


@pytest.mark.requires_kb
@BOTH
@ALL
def test_followed_the_script_is_in_the_dat_the_parameter_names(tmp_path, kind, tox):
    """The keys and the value come out of the sentence itself."""
    said = _said_of(kind)
    dat, field = re.search(r'put it in a (\w+) DAT \("(\w+)"\)', said).groups()
    given = json.loads("{" + re.search(r'"parameters": \{[^}]*\}', said)[0] + "}")
    assert list(given["parameters"].values()) == ["<its name>"]
    given = json.loads(json.dumps(given).replace("<its name>", "answers"))
    design = _design(_op(dat.lower(), "answers", **{field: SCRIPT}), _op(kind, **given))
    valid, errors, warned = _td_validate(design)
    assert valid and errors == [] and not [w for w in warned if "'d1'" in w and "text" in w]
    _b, where = _build(tmp_path, design, tox)
    assert "callbacks 0 answers" in (where / "d1.parm").read_text(encoding="utf-8").split("\n")
    assert parts.read_text_file(where / "answers.text") == SCRIPT
    assert not (where / "d1.text").exists()


@BOTH
@ALL
def test_followed_the_rows_are_in_the_table_beside_it(tmp_path, kind, tox):
    assert _said_of(kind).endswith(
        "Give any other text to a Text DAT beside it, and rows to a Table DAT.")
    _b, where = _build(tmp_path, _design(_op("table", "t1", rows=ROWS), _op(kind)), tox)
    assert parts.read_table_file(where / "t1.table") == ROWS


# -- the one that was not read: built as before, with a warning -----------------------------
MAY_BE_LOST = "it may be lost when the file loads"


@pytest.mark.requires_kb
@BOTH
@PLACES
@pytest.mark.parametrize("given", [{"content": SCRIPT}, {"text": NOTE}, {"script": SCRIPT},
                                   {"rows": ROWS}, {"textContent": SCRIPT}],
                         ids=["content", "text", "script", "rows", "textContent"])
def test_an_art_net_dat_keeps_its_file_and_both_tools_warn(tmp_path, given, nested, tox):
    design = _design(_op(UNREAD, **given), nested=nested)
    valid, errors, warned = _td_validate(design)
    assert valid, errors
    b, where = _build(tmp_path, design, tox)
    said, = [w for w in warned if MAY_BE_LOST in w]
    assert [w for w in b.build_warnings if MAY_BE_LOST in w] == [said]
    for word in ("d1'", f'"{next(iter(given))}"', "DAT:artnet", "not checked in TouchDesigner",
                 '"parameters": {"callbacks": "<its name>"}'):
        assert word in said, (word, said)
    where = where / "box" if nested else where
    if "rows" in given:
        assert parts.read_table_file(where / "d1.table") == ROWS
    else:
        assert parts.read_text_file(where / "d1.text") == next(iter(given.values()))


@pytest.mark.requires_kb        # (a build that writes a parameter)
@BOTH
def test_an_art_net_dat_given_a_text_from_elsewhere_too(tmp_path, tox):
    """Rows in "table_data", the shader of an operator that names it: one sentence each."""
    design = _design(_op(UNREAD), _op("artnet", "d2"), _op(
        "glsl", "g1", "TOP", pixel_shader=SHADER, parameters={"pixeldat": "d2"}),
        table_data={"d1": ROWS})
    b, where = _build(tmp_path, design, tox)
    first, second = sorted(w for w in b.build_warnings if MAY_BE_LOST in w)
    assert first.startswith("'d1'") and '"table_data"' in first
    assert second.startswith("'d2'") and "\"pixel_shader\" of 'g1'" in second
    assert parts.read_table_file(where / "d1.table") == ROWS
    assert parts.read_text_file(where / "d2.text") == SHADER


@ALL
def test_only_a_text_gives_the_warning(kind):
    got = parts.settle(_design(_op(kind), _op("text", "t1", content=NOTE)))
    assert got.unread_texts == [] and got.problems == []


# -- what does not change ---------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("given", [{}, {"content": ""}, {"rows": []}],
                         ids=["nothing", "empty", "no rows"])
@ALL
def test_one_without_a_text_is_built(tmp_path, kind, given, tox):
    _b, where = _build(tmp_path, _design(_op(kind, **given)), tox)
    assert (where / "d1.n").read_text(encoding="utf-8").startswith(f"DAT:{kind}\n")
    assert not (where / "d1.text").exists() and not (where / "d1.table").exists()


@BOTH
@pytest.mark.parametrize("kind", ["text", "execute", "clip"])
def test_a_dat_that_keeps_its_text_keeps_it(tmp_path, kind, tox):
    _b, where = _build(tmp_path, _design(_op(kind, content=SCRIPT)), tox)
    assert parts.read_text_file(where / "d1.text") == SCRIPT


@BOTH
@pytest.mark.parametrize("kind", ["oscin", "udpin"])
def test_their_relatives_with_a_callbacks_dat_keep_the_script_there(tmp_path, kind, tox):
    _b, where = _build(tmp_path, _design(_op(kind, content=SCRIPT)), tox)
    assert parts.read_text_file(where / "d1_callbacks.text") == SCRIPT
