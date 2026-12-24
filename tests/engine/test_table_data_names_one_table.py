"""Ticket 255: an entry of ``table_data`` fills one table, and its key says which.

A key was looked up as a bare name for every DAT of the design. Two components with a Table
DAT ``cfg`` each both got the rows of ``"cfg"``, without a word; the path that would tell
them apart, ``"a/cfg"``, was refused with the advice to give an operator a path as its name;
and with rows on ``b/cfg`` the entry meant for ``a/cfg`` was refused as given twice.

``core/table_data.py`` reads a key as a path from the top of the design first and then as a
name, for td_validate, for both builders and for the ``table_data`` argument of the tools.
The first part runs the builders without the KB; the last part goes through the two tools.
Each piece of advice in a refusal is followed as it is written, and the built file is read.
"""
import json
import re

import pytest

from design_tools import BOTH, build, built, cells, refusal, refused, run, shown, validate

from core import design_parts as parts  # design_tools has set the paths up

ROWS = [["k", "v"], ["x", "1"]]
OTHER = [["k", "v"], ["y", "2"]]
THIRD = [["k", "v"], ["z", "3"]]


def _op(name, kind, family="DAT", **more):
    return {"name": name, "type": kind, "family": family, **more}


def _cfg(**more):
    return _op("cfg", "table", **more)


def _ramp(**more):
    """The build makes a table ``ramp1_keys`` beside it."""
    return _op("ramp1", "ramp", "TOP", **more)


def _comp(name, *inside, **more):
    return _op(name, "base", "COMP", operators=list(inside), **more)


def _design(*operators, table_data=None, **more):
    return {"operators": list(operators), "table_data": table_data or {}, **more}


def _two(table_data, a=None, b=None):
    """Two components, each with a Table DAT ``cfg``."""
    return _design(_comp("a", _cfg(**(a or {}))), _comp("b", _cfg(**(b or {}))),
                   table_data=table_data)


def _rows(top, dat):
    """The rows of a table in the built folder, None for one that is empty."""
    assert (top / f"{dat}.n").is_file(), dat
    return cells(top / f"{dat}.table") if (top / f"{dat}.table").is_file() else None


def _notes(design, tox=False):
    settled = parts.settle(design, as_tox=tox)
    assert settled.problems == []
    return settled.notes


# ---------------------------------------------------------------------------
# A path names one table
# ---------------------------------------------------------------------------
KEYS = ["a/cfg", "/project1/a/cfg", "project1/a/cfg", "/a/cfg", "a//cfg/"]


@BOTH
@pytest.mark.parametrize("key", KEYS)
def test_a_path_fills_the_table_it_names_and_no_other(tmp_path, key, tox):
    design = _two({key: ROWS})
    top, _b = run(tmp_path, design, tox)
    assert _rows(top, "a/cfg") == ROWS and _rows(top, "b/cfg") is None
    assert _notes(design, tox) == []


@BOTH
def test_a_path_may_begin_with_the_name_of_the_file(tmp_path, tox):
    """td_validate is not told that name, so a first name the design does not know is taken
    for it, as in a ``"parent"``. It may be a component written wrong as well: when another
    table of that name gets no rows, both tools say where these went."""
    design = _two({"/any_file/a/cfg": ROWS})
    top, builder = run(tmp_path, design, tox)
    assert _rows(top, "a/cfg") == ROWS and _rows(top, "b/cfg") is None
    (note,) = _notes(design, tox)
    assert "'a/cfg'" in note and "'b/cfg'" in note and note in builder.build_warnings, note
    assert _notes(_design(_comp("a", _cfg()), table_data={"/any_file/a/cfg": ROWS})) == []


@BOTH
def test_two_paths_give_two_tables_their_rows(tmp_path, tox):
    top, _b = run(tmp_path, _two({"a/cfg": ROWS, "/project1/b/cfg": OTHER}), tox)
    assert (_rows(top, "a/cfg"), _rows(top, "b/cfg")) == (ROWS, OTHER)


# how a design can say that `cfg` is in `a` and that `a` is in `rig`: {form: its operators}
FORMS = {
    "operators": {"operators": [_comp("rig", _comp("a", _cfg()), _comp("b", _cfg()))]},
    "containers": {"containers": [{"name": "rig", "containers": [
        {"name": "a", "operators": [_cfg()]}, {"name": "b", "operators": [_cfg()]}]}]},
    "parent": {"operators": [
        _op("rig", "base", "COMP"), _op("a", "base", "COMP", parent="rig"),
        _op("b", "base", "COMP", parent="rig"),
        _cfg(parent="rig/a"), _cfg(parent="/project1/rig/b")]},
    "a parent nobody describes": {"operators": [_cfg(parent="rig/a"), _cfg(parent="rig/b")]},
}


@BOTH
@pytest.mark.parametrize("form", list(FORMS))
def test_a_path_is_read_at_every_level_and_in_every_form(tmp_path, form, tox):
    top, _b = run(tmp_path, {**FORMS[form], "table_data": {
        "rig/a/cfg": ROWS, "/project1/rig/b/cfg": OTHER}}, tox)
    assert (_rows(top, "rig/a/cfg"), _rows(top, "rig/b/cfg")) == (ROWS, OTHER)


@BOTH
def test_a_component_with_the_root_s_name_is_that_component(tmp_path, tox):
    top, _b = run(tmp_path, _design(_comp("project1", _cfg()), _cfg(),
                                    table_data={"project1/cfg": ROWS, "cfg": OTHER}), tox)
    assert (_rows(top, "project1/cfg"), _rows(top, "cfg")) == (ROWS, OTHER)


@BOTH
def test_a_helper_table_has_a_path_too(tmp_path, tox):
    """The table the build makes for the keys of a Ramp TOP, in two components."""
    top, _b = run(tmp_path, _design(_comp("a", _ramp()), _comp("b", _ramp()), table_data={
        "a/ramp1_keys": ROWS, "b/ramp1_keys": OTHER}), tox)
    assert (_rows(top, "a/ramp1_keys"), _rows(top, "b/ramp1_keys")) == (ROWS, OTHER)


@BOTH
def test_one_helper_named_by_its_path_leaves_the_other_its_default(tmp_path, tox):
    top, _b = run(tmp_path, _design(_comp("a", _ramp()), _comp("b", _ramp()),
                                    table_data={"a/ramp1_keys": ROWS}), tox)
    assert _rows(top, "a/ramp1_keys") == ROWS
    assert _rows(top, "b/ramp1_keys") not in (ROWS, None)


def test_a_linked_table_named_by_its_path_has_its_rows_in_its_file(tmp_path):
    """The rule of ticket 237 stays: the rows of a linked table go into its file, and the
    table is not one whose rows are left to a file."""
    from core import dat_files
    design = _two({"a/cfg": ROWS, "b/cfg": OTHER}, {"file": "a.tsv"}, {"file": "b.tsv"})
    design["standalone"] = False
    assert dat_files.left_to_a_file(parts.settle(design)) == []


@pytest.mark.requires_kb
@BOTH
def test_and_the_file_holds_them(tmp_path, tox):
    design = _two({"a/cfg": ROWS, "b/cfg": OTHER}, {"file": "a.tsv"}, {"file": "b.tsv"})
    top, _b = run(tmp_path, {**design, "standalone": False}, tox)
    assert shown(top, "a/cfg", tmp_path) == ROWS and shown(top, "b/cfg", tmp_path) == OTHER


def test_the_table_no_entry_reaches_is_left_to_its_file():
    from core import dat_files
    design = _two({"a/cfg": ROWS}, {"file": "a.tsv"}, {"file": "b.tsv"})
    left = dat_files.left_to_a_file(parts.settle({**design, "standalone": False}))
    assert [(node.rel_path, file) for node, file in left] == [("b/cfg", "b.tsv")]


# ---------------------------------------------------------------------------
# A name, where one table has it and where several do
# ---------------------------------------------------------------------------
@BOTH
def test_a_name_finds_the_one_table_that_has_it_at_any_depth(tmp_path, tox):
    design = _design(_comp("rig", _comp("a", _cfg())), table_data={"cfg": ROWS})
    top, _b = run(tmp_path, design, tox)
    assert _rows(top, "rig/a/cfg") == ROWS and _notes(design, tox) == []


def _follow_the_paths(said, design, rows):
    """``design`` with each path the sentence quotes as a key of its own."""
    paths = list(dict.fromkeys(re.findall(r"'([^' ]*/[^' ]*)'", said)))
    assert paths, said
    return paths, {**design, "table_data": dict(zip(paths, rows))}


@BOTH
def test_a_name_two_tables_have_is_refused_with_their_paths(tmp_path, tox):
    design = _two({"cfg": ROWS})
    said = refusal(tmp_path, design, tox)
    assert parts.settle(design, as_tox=tox).problems == [said]
    paths, followed = _follow_the_paths(said, design, [ROWS, OTHER])
    assert paths == ["a/cfg", "b/cfg"], said
    top, _b = run(tmp_path, followed, tox)
    assert (_rows(top, "a/cfg"), _rows(top, "b/cfg")) == (ROWS, OTHER)


@BOTH
def test_so_is_the_name_of_two_helper_tables(tmp_path, tox):
    design = _design(_comp("a", _ramp()), _comp("b", _ramp()), table_data={"ramp1_keys": ROWS})
    said = refusal(tmp_path, design, tox)
    paths, followed = _follow_the_paths(said, design, [ROWS, OTHER])
    top, _b = run(tmp_path, followed, tox)
    assert (_rows(top, "a/ramp1_keys"), _rows(top, "b/ramp1_keys")) == (ROWS, OTHER)


@BOTH
def test_a_name_at_the_top_level_is_the_path_of_that_table(tmp_path, tox):
    """Both tools say which table the rows reach, and how to reach the other one."""
    design = _design(_cfg(), _comp("a", _cfg()), table_data={"cfg": ROWS})
    top, builder = run(tmp_path / "one", design, tox)
    assert _rows(top, "cfg") == ROWS and _rows(top, "a/cfg") is None
    (note,) = _notes(design, tox)
    assert "'a/cfg'" in note and note in builder.build_warnings, (note, builder.build_warnings)
    (path,), _d = _follow_the_paths(note, design, [OTHER])
    both = {**design, "table_data": {"cfg": ROWS, path: OTHER}}
    top, _b = run(tmp_path / "two", both, tox)
    assert (_rows(top, "cfg"), _rows(top, "a/cfg")) == (ROWS, OTHER)
    assert _notes(both, tox) == []


@BOTH
@pytest.mark.parametrize("field", ["rows", "content"])
def test_a_table_with_rows_of_its_own_keeps_them(tmp_path, field, tox):
    """The entry goes to the one table of that name without rows, and both tools say so."""
    design = _two({"cfg": ROWS}, b={field: OTHER})
    top, builder = run(tmp_path, design, tox)
    assert (_rows(top, "a/cfg"), _rows(top, "b/cfg")) == (ROWS, OTHER)
    (note,) = _notes(design, tox)
    assert "'a/cfg'" in note and note in builder.build_warnings, note


@BOTH
def test_so_does_one_that_another_entry_fills(tmp_path, tox):
    top, _b = run(tmp_path, _two({"cfg": ROWS, "b/cfg": OTHER}), tox)
    assert (_rows(top, "a/cfg"), _rows(top, "b/cfg")) == (ROWS, OTHER)


@BOTH
def test_and_one_an_operator_fills(tmp_path, tox):
    """``ramp1_keys`` of ``b`` is a Table DAT of the design and holds the keys ``ramp1``
    gives; the entry is for the other one."""
    top, _b = run(tmp_path, _design(
        _comp("a", _op("ramp1_keys", "table")),
        _comp("b", _op("ramp1_keys", "table"), _ramp(keys=OTHER)),
        table_data={"ramp1_keys": ROWS}), tox)
    assert (_rows(top, "a/ramp1_keys"), _rows(top, "b/ramp1_keys")) == (ROWS, OTHER)


@BOTH
def test_rows_every_table_of_the_name_has_already_are_no_second_set(tmp_path, tox):
    top, _b = run(tmp_path, _two({"cfg": ROWS}, {"rows": ROWS}, {"rows": OTHER}), tox)
    assert (_rows(top, "a/cfg"), _rows(top, "b/cfg")) == (ROWS, OTHER)


@BOTH
def test_other_rows_for_tables_that_all_have_some_are_refused(tmp_path, tox):
    said = refusal(tmp_path, _two({"cfg": THIRD}, {"rows": ROWS}, {"rows": OTHER}), tox)
    assert "'a/cfg'" in said and "'b/cfg'" in said and "rows of its own" in said, said


@BOTH
@pytest.mark.parametrize("top", ["rows on the table", "keys of an operator", "another entry"])
def test_a_table_at_the_top_that_has_rows_keeps_them_too(tmp_path, top, tox):
    """The name is its path as well, but it needs no rows: the table below takes them."""
    ops, more = {"rows on the table": ([_op("ramp1_keys", "table", rows=OTHER)], {}),
                 "keys of an operator": ([_ramp(keys=OTHER)], {}),
                 "another entry": ([_op("ramp1_keys", "table")],
                                   {"/project1/ramp1_keys": OTHER})}[top]
    design = _design(*ops, _comp("a", _op("ramp1_keys", "table")),
                     table_data={"ramp1_keys": ROWS, **more})
    built_in, builder = run(tmp_path, design, tox)
    assert (_rows(built_in, "ramp1_keys"), _rows(built_in, "a/ramp1_keys")) == (OTHER, ROWS)
    (note,) = _notes(design, tox)
    assert "'a/ramp1_keys'" in note and note in builder.build_warnings, note


def test_the_same_rows_for_the_table_at_the_top_say_that_the_other_gets_none():
    """It got them before."""
    (note,) = _notes(_design(_cfg(rows=ROWS), _comp("a", _cfg()), table_data={"cfg": ROWS}))
    assert "'a/cfg'" in note, note


@BOTH
@pytest.mark.parametrize("keys", [("cfg", "/project1/cfg"), ("a/cfg", "/project1/a/cfg")])
def test_two_keys_for_one_table(tmp_path, keys, tox):
    """The same rows are one set; two sets are refused with both keys."""
    one, two = keys
    design = _design(*([_cfg()] if one == "cfg" else [_comp("a", _cfg())]))
    said = refusal(tmp_path / "r", {**design, "table_data": {one: ROWS, two: OTHER}}, tox)
    assert f'"{one}"' in said and f'"{two}"' in said and "Give the rows once" in said, said
    top, _b = run(tmp_path / "b", {**design, "table_data": {one: ROWS, two: ROWS}}, tox)
    assert _rows(top, one) == ROWS


# ---------------------------------------------------------------------------
# A key that finds no table
# ---------------------------------------------------------------------------
def _operator_in(said):
    """The operator a sentence shows, as JSON."""
    return json.loads(re.search(r'\{"name": .*?\}', said).group(0))


@BOTH
def test_a_path_with_no_table_shows_the_operator_that_goes_there(tmp_path, tox):
    """Followed as it is written: that operator in the list of that component."""
    design = _design(_comp("a", _op("n", "null")), table_data={"a/cfg": ROWS})
    said = refusal(tmp_path, design, tox)
    assert "'a/cfg'" in said and "in the \"operators\" of 'a'" in said, said
    table = _operator_in(said)
    assert table["name"] == "cfg"
    design["operators"][0]["operators"].append(table)
    top, _b = run(tmp_path, design, tox)
    assert _rows(top, "a/cfg") == ROWS


@BOTH
@pytest.mark.parametrize("key", ["/project1/cfg", "project1/cfg"])
def test_a_path_at_the_top_level_too(tmp_path, key, tox):
    design = _design(_comp("a"), table_data={key: ROWS})
    said = refusal(tmp_path, design, tox)
    assert "at the top level" in said, said
    design["operators"].append(_operator_in(said))
    top, _b = run(tmp_path, design, tox)
    assert _rows(top, "cfg") == ROWS


@BOTH
@pytest.mark.parametrize("key", ["a/cfg", "deck/a/cfg", "/project1/a/cfg", "x/cfg"])
def test_a_path_that_is_not_whole_or_wrong_is_answered_with_the_right_one(tmp_path, key, tox):
    design = _design(_comp("decks", _comp("a", _cfg())), table_data={key: ROWS})
    said = refusal(tmp_path, design, tox)
    (path,) = set(re.findall(r"'([^' ]*/[^' ]*)'", said)) - {key}
    assert path == "decks/a/cfg", said
    top, _b = run(tmp_path, {**design, "table_data": {path: ROWS}}, tox)
    assert _rows(top, path) == ROWS


@BOTH
@pytest.mark.parametrize("inside", ["fx/cfg", "nowhere/cfg", "n1/cfg"])
def test_a_path_into_nothing_a_design_lists(tmp_path, inside, tox):
    """A component from a file, one that is not there, an operator that holds nothing: the
    table goes elsewhere, and the sentence gives it with the key for it."""
    design = _design(_op("n1", "null", "TOP"),
                     _op("fx", "base", "COMP", external_tox="fx.tox"), table_data={inside: ROWS})
    (said,) = parts.settle(design, as_tox=tox).problems
    table = _operator_in(said)
    assert table["name"] == "cfg" and "\"cfg\"" in said, said
    top, _b = run(tmp_path, _design(_op("n1", "null", "TOP"), table,
                                    table_data={"cfg": ROWS}), tox)
    assert _rows(top, "cfg") == ROWS


@BOTH
def test_a_path_to_a_dat_that_holds_a_text(tmp_path, tox):
    design = _design(_comp("a", _op("cfg", "text")), table_data={"a/cfg": ROWS})
    said = refusal(tmp_path, design, tox)
    assert "DAT:text" in said and "holds a text, not rows" in said, said
    design["operators"][0]["operators"] = [_operator_in(said)]
    top, _b = run(tmp_path, design, tox)
    assert _rows(top, "a/cfg") == ROWS


@pytest.mark.parametrize("key, said", [
    ("a/cfg", "is built empty"), ("a/nope", "no operator at that path"),
    ("nope", "no operator of that name")])
def test_no_rows_under_a_path_is_a_warning_as_under_a_name(key, said):
    (note,) = _notes(_two({key: None}))
    assert f"'{key}'" in note and said in note, note


def test_no_rows_for_a_table_that_has_some_are_no_finding():
    assert _notes(_two({"cfg": None, "a/cfg": ROWS, "b/cfg": OTHER})) == []


# ---------------------------------------------------------------------------
# The two tools
# ---------------------------------------------------------------------------
@pytest.mark.requires_kb
def test_both_tools_take_the_paths(server, tmp_path):
    for i, form in enumerate(FORMS):
        tops = built(server, tmp_path / str(i), {**FORMS[form], "table_data": {
            "rig/a/cfg": ROWS, "/project1/rig/b/cfg": OTHER}})
        for top in tops.values():
            assert (_rows(top, "rig/a/cfg"), _rows(top, "rig/b/cfg")) == (ROWS, OTHER)


@pytest.mark.requires_kb
def test_both_tools_refuse_in_one_sentence(server, tmp_path):
    for i, design in enumerate((
            _two({"cfg": ROWS}),
            _design(_comp("a"), table_data={"a/cfg": ROWS}),
            _design(_comp("decks", _comp("a", _cfg())), table_data={"a/cfg": ROWS}),
            _design(_cfg(), table_data={"cfg": ROWS, "/project1/cfg": OTHER}))):
        said = refused(server, tmp_path / str(i), design)
        assert parts.settle(design).problems[0] in said, said


@pytest.mark.requires_kb
@pytest.mark.parametrize("route", ["design", "network_design"])
def test_the_argument_of_the_tools_takes_a_path(server, tmp_path, route):
    """Rows beside the design, with the rows the design gives the other table."""
    design = _two({"b/cfg": OTHER})
    verdict = validate(server, design, table_data={"a/cfg": ROWS})
    assert verdict["valid"] is True, verdict
    for mode in ("toe", "tox"):
        answer = build(server, tmp_path / mode, design, mode, route, table_data={"a/cfg": ROWS})
        assert answer["status"] == "SUCCESS", answer
        top = tmp_path / mode / f"p.{mode}.dir" / ("p" if mode == "tox" else "project1")
        assert (_rows(top, "a/cfg"), _rows(top, "b/cfg")) == (ROWS, OTHER)


@pytest.mark.requires_kb
def test_both_tools_say_which_table_is_reached(server, tmp_path):
    design = _design(_cfg(), _comp("a", _cfg()), table_data={"cfg": ROWS})
    (note,) = _notes(design)
    verdict = validate(server, design)
    assert verdict["valid"] is True
    assert note in [w["message"] for w in verdict["warnings"]], verdict
    for mode in ("toe", "tox"):
        assert note in build(server, tmp_path / mode, design, mode)["warnings"]


@pytest.mark.requires_kb
def test_the_tools_say_what_a_key_may_be(server):
    import asyncio
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    for name in ("td_build_project", "td_validate"):
        said = tools[name].inputSchema["properties"]["table_data"]["description"]
        assert "path" in said, said
