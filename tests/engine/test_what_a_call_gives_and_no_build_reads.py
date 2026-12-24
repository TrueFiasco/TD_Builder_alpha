"""Ticket 215, second half: rows and lists a call gives that no build can use.

**Rows that are text or null** (finding 79 of the push review). ``"table_data": {"t": "a\\tb"}``
was refused because 't' "is a DAT:table and not a DAT"; the fault is that the rows are text.
``"table_data": {"t": null}`` was built as an empty table without a word. Ticket 213 made a
``null`` cell an empty cell and a ``null`` row an empty row, so ``null`` for the whole table
is an empty table, and both tools name it in ``warnings``. It gives no rows, so rows the
design gives for that table in another place stand, as a value does beside a ``null``
expression. A text with nothing in it is read the same way.

**Lists beside an empty design.** ``td_build_project(design={"operators": []},
operators=[...])`` answered SUCCESS with 0 operators and a warning. Nothing the caller sent
was built, so it is refused, and the sentence says where the lists belong. Beside a design
that has operators they stay a warning (ticket 164).
"""
import asyncio
import contextlib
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

from core import design_parts  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])
ROWS = [["a", "b"], ["c", 1]]


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _table(inside=False, kind="table", **kw):
    """A design with one DAT ``t``, at the top level or in a component."""
    dat = _op("t", kind, "DAT", **kw)
    return {"operators": [_op("box", "base", "COMP", operators=[dat])] if inside else [dat],
            "connections": []}


TEXT_ROWS = {"tabs": "a\tb", "one word": "a", "two lines": "a,b\n1,2"}
NO_ROWS = {"null": None, "empty text": "", "a blank": "  \n"}
INSIDE = pytest.mark.parametrize("inside", [False, True], ids=["top", "in a component"])


def _said(name, given):
    return (f'"table_data" gives \'{name}\' {given} and no rows. Write them as a list of rows, '
            f'e.g. "{name}": [["name", "value"], ["a", 1]].')


# ---------------------------------------------------------------------------
# The parts check, without the KB
# ---------------------------------------------------------------------------
@INSIDE
@pytest.mark.parametrize("kind", ["table", "text"])
@pytest.mark.parametrize("label", list(TEXT_ROWS))
def test_rows_given_as_text_get_the_sentence_a_number_gets(label, kind, inside):
    design = {**_table(inside, kind), "table_data": {"t": TEXT_ROWS[label]}}
    assert design_parts.settle(design).problems == [_said("t", "text")]
    design["table_data"]["t"] = 5
    assert design_parts.settle(design).problems == [_said("t", "a number")]


@INSIDE
@pytest.mark.parametrize("label", list(NO_ROWS))
def test_a_table_given_as_null_is_an_empty_table_and_is_named(label, inside):
    parts = design_parts.settle({**_table(inside), "table_data": {"t": NO_ROWS[label]}})
    assert parts.problems == [] and parts.texts == []
    note, = parts.notes
    assert "'t'" in note and "empty" in note, note
    given = "null" if label == "null" else "an empty text"
    assert note.startswith(f'"table_data" gives \'t\' {given} and no rows'), note


@pytest.mark.parametrize("rows", ["a\tb\nc\t1", "another"], ids=["the same rows", "others"])
def test_text_beside_rows_of_its_own_gets_one_sentence(rows):
    design = {**_table(rows=ROWS), "table_data": {"t": rows}}
    assert design_parts.settle(design).problems == [_said("t", "text")]


def test_null_for_a_name_no_table_has_is_named_too():
    note, = design_parts.settle({**_table(), "table_data": {"tabel": None}}).notes
    assert "'tabel'" in note and "no operator of that name" in note, note
    note, = design_parts.settle({"operators": [_op("n")], "table_data": {"n": None}}).notes
    assert "'n'" in note and "not a DAT" in note, note


OWN = {"rows": {"rows": ROWS}, "content": {"content": ROWS}, "text": {"content": "a\tb\nc\t1"}}


@pytest.mark.parametrize("label", list(OWN))
def test_rows_of_its_own_stand_beside_null(label):
    parts = design_parts.settle({**_table(**OWN[label]), "table_data": {"t": None}})
    assert parts.problems == [] and parts.notes == [] and len(parts.texts) == 1


def test_an_empty_list_of_rows_is_meant():
    parts = design_parts.settle({**_table(), "table_data": {"t": []}})
    assert parts.problems == [] and parts.notes == []


def test_the_converter_gives_the_sentence_and_the_note():
    convert = FormatConverter(registry=object()).from_builder
    with pytest.raises(DesignError) as refused:
        convert({**_table(), "table_data": {"t": "a\tb"}})
    assert str(refused.value) == _said("t", "text")
    design = {**_table(), "table_data": {"t": None}}
    assert convert(design).table_findings == design_parts.settle(design).notes != []


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def server():
    sys.path.insert(0, str(_REPO_ROOT / "MCP" / "server_core"))
    import mcp_server
    return mcp_server


def _call(server, tool, arguments):
    return json.loads(asyncio.run(server.call_tool(tool, copy.deepcopy(arguments)))[0].text)


@contextlib.contextmanager
def _no_collapse():
    """A placeholder stands in for the file TouchDesigner's own tool packs."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse

    keep = ToxBuilder._collapse_tox, ToeBuilderBridge._collapse
    ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = placeholder("tox"), placeholder("toe")
    try:
        yield
    finally:
        ToxBuilder._collapse_tox, ToeBuilderBridge._collapse = keep


def _build(server, folder, mode, **arguments):
    """(the answer, {path below the project: the file's bytes})."""
    with _no_collapse():
        answer = _call(server, "td_build_project", {
            "project_name": "p", "output_dir": str(folder), "mode": mode, **arguments})
    return answer, {p.relative_to(folder).as_posix(): p.read_bytes()
                    for p in Path(folder).rglob("*") if p.is_file()}


def _tables(files):
    return {p: data for p, data in files.items() if p.endswith(".table")}


def _given(where, design, rows):
    """(td_validate's arguments, the build's), with the rows in the design or beside it."""
    if where == "in the design":
        design = {**design, "table_data": {"t": rows}}
        return {"network": design}, {"design": design}
    return ({"network": design, "table_data": {"t": rows}},
            {"design": design, "table_data": {"t": rows}})


WHERE = pytest.mark.parametrize("where", ["in the design", "as an argument"])


@pytest.mark.requires_kb
@BOTH_MODES
@WHERE
@INSIDE
@pytest.mark.parametrize("label", list(TEXT_ROWS))
def test_both_tools_say_that_the_rows_are_text(server, tmp_path, label, inside, where, mode):
    asked, built = _given(where, _table(inside), TEXT_ROWS[label])
    verdict = _call(server, "td_validate", asked)
    assert verdict["valid"] is False
    assert [e["message"] for e in verdict["errors"]] == [_said("t", "text")]
    answer, files = _build(server, tmp_path, mode, **built)
    assert answer["status"] == "ERROR" and answer["message"] == _said("t", "text"), answer
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
@WHERE
@INSIDE
@pytest.mark.parametrize("label", list(NO_ROWS))
def test_both_tools_name_a_table_given_as_null(server, tmp_path, label, inside, where, mode):
    asked, built = _given(where, _table(inside), NO_ROWS[label])
    note, = design_parts.settle(_given("in the design", _table(inside), NO_ROWS[label])[0]["network"]).notes
    verdict = _call(server, "td_validate", asked)
    assert verdict["valid"] is True, verdict
    assert [w["message"] for w in verdict["warnings"]].count(note) == 1, verdict
    answer, files = _build(server, tmp_path / "null", mode, **built)
    assert answer["status"] == "SUCCESS" and answer["warnings"].count(note) == 1, answer
    empty = _build(server, tmp_path / "empty", mode, **_given(where, _table(inside), [])[1])
    assert empty[0]["status"] == "SUCCESS" and not empty[0].get("warnings"), empty[0]
    assert _tables(files) == _tables(empty[1]) and files.keys() == empty[1].keys()


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("arguments", [
    {"design": {**_table(rows=ROWS), "table_data": {"t": None}}},
    {"design": _table(rows=ROWS), "table_data": {"t": None}},
    {"design": {**_table(), "table_data": {"t": ROWS}}, "table_data": {"t": None}},
    {"design": {**_table(), "table_data": {"t": None}}, "table_data": {"t": ROWS}},
    {"network_design": {"network_design": {**_table(), "table_data": {"t": ROWS}}},
     "table_data": {"t": ""}},
], ids=["its own rows, null in the design", "its own rows, null as an argument",
        "rows in the design, null as an argument", "null in the design, rows as an argument",
        "a wrapped design with rows, an empty text as an argument"])
def test_rows_given_in_another_place_stand(server, tmp_path, arguments, mode):
    asked = {"network": arguments.get("design") or arguments["network_design"],
             **{k: v for k, v in arguments.items() if k == "table_data"}}
    verdict = _call(server, "td_validate", asked)
    assert verdict["valid"] is True and verdict["warnings"] == [], verdict
    answer, files = _build(server, tmp_path / "a", mode, **arguments)
    assert answer["status"] == "SUCCESS" and not answer.get("warnings"), answer
    plain = _build(server, tmp_path / "b", mode, design=_table(rows=ROWS))[1]
    assert _tables(files) == _tables(plain) != {}


# ---------------------------------------------------------------------------
# Lists as arguments of their own beside an empty design
# ---------------------------------------------------------------------------
OPS = [_op("a"), _op("b", "level")]
WIRES = [{"from": "a", "to": "b"}]
LOOSE = {
    "operators": {"operators": OPS},
    "operators and connections": {"operators": OPS, "connections": WIRES},
    "containers": {"containers": [{"name": "box", "operators": OPS}]},
    "connections": {"connections": WIRES},
}
EMPTY = {
    "operators": {"operators": []},
    "every list": {"operators": [], "containers": [], "connections": []},
    "with meta": {"operators": [], "meta": {"project_name": "p"}},
    "null beside it": {"operators": [], "containers": None},
    "in network_design": {"network_design": {"operators": []}},
}
BOTH_ROUTES = pytest.mark.parametrize("route", ["design", "network_design"])


@pytest.mark.requires_kb
@BOTH_MODES
@BOTH_ROUTES
@pytest.mark.parametrize("empty", list(EMPTY))
@pytest.mark.parametrize("label", list(LOOSE))
def test_lists_beside_an_empty_design_are_refused(server, tmp_path, label, empty, route, mode):
    answer, files = _build(server, tmp_path, mode, **{route: EMPTY[empty]}, **LOOSE[label])
    assert answer["status"] == "ERROR" and files == {}, answer
    said = answer["message"]
    assert f'"{route}" lists no operators' in said and "beside it" in said, said
    assert f'into "{route}"' in said and "nothing would be built" in said, said
    given = said.partition(" beside it")[0]
    for key in ("operators", "containers", "connections"):
        assert (f'"{key}"' in given) is (key in LOOSE[label]), said


@pytest.mark.requires_kb
def test_a_background_build_does_not_start_on_them(server, tmp_path):
    answer, files = _build(server, tmp_path, "tox", design={"operators": []}, operators=OPS,
                           async_build=True)
    assert answer["status"] == "ERROR" and "job_id" not in answer and files == {}, answer


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("beside", [{}, {"operators": [], "connections": []},
                                    {"operators": None}], ids=["nothing", "empty lists", "null"])
def test_an_empty_design_alone_is_built_as_before(server, tmp_path, beside, mode):
    answer, _ = _build(server, tmp_path, mode, design={"operators": []}, **beside)
    assert answer["status"] == "SUCCESS" and answer["operators"] == 0, answer
    assert not answer.get("warnings"), answer


@pytest.mark.requires_kb
@pytest.mark.parametrize("design", [
    {"operators": [_op("x")]}, {"containers": [{"name": "c", "operators": []}]},
    {"network_design": {"operators": [_op("x")]}}], ids=["operators", "a container", "wrapped"])
def test_beside_a_design_with_something_in_it_they_stay_a_warning(server, tmp_path, design):
    answer, _ = _build(server, tmp_path, "tox", design=design, operators=OPS)
    assert answer["status"] == "SUCCESS", answer
    assert any("argument of its own" in w for w in answer["warnings"]), answer
