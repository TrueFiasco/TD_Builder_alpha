"""Tickets 256 and 266: a path puts an operator inside the component it goes through.

A design says where an operator stands in more forms than the nested one::

    {"operators": [{"name": "fx", "type": "COMP:base"},
                   {"name": "noise1", "type": "TOP:noise", "path": "/project1/fx/noise1"},
                   {"name": "fx/null1", "type": "TOP:null"}]}

``"path"``, which td_convert writes on every operator, was not read: ``noise1`` stood at the
top level and ``fx`` was empty, behind "valid" and SUCCESS. A name with a slash was refused
with an advice that put the operator beside the component. And a ``containers`` entry that
says by its ``"path"`` which component it is the inside of became a second component.

``parent_form.with_parents`` reads the three as the ``"parent"`` form (ticket 97), once. So
the tests put each design beside the one that lists the same operators inside.
"""
import asyncio
import copy
import json
import re

import pytest

from design_tools import (BOTH, build, built, files_in, inputs, joined, refusal, refused, run,
                          said_by, tree_of, validate)

from core import design as reader  # design_tools has set the paths up
from core.format_converter import DesignError, FormatConverter

from parsers.lossless_parser import parse_toe_lossless


def _op(name, kind, **more):
    family, _, type_ = kind.partition(":")
    return {"name": name, "type": type_, "family": family, **more}


def N(name="noise1", **more):
    return _op(name, "TOP:noise", **more)


def U(name="null1", **more):
    return _op(name, "TOP:null", **more)


def B(name, *inside, **more):
    return _op(name, "COMP:base", **({"operators": list(inside)} if inside else {}), **more)


def _wire(source, target):
    return {"from": source, "to": target}


GEO, SPHERE = _op("geo1", "COMP:geo"), _op("sphere1", "SOP:sphere")
FX = B("fx", N(), U(), connections=[_wire("noise1", "null1")])
IN_FX = {"operators": [FX]}
TWO = {"operators": [B("a", B("b", N(), U(), connections=[_wire("noise1", "null1")]))]}
TWICE = {"operators": [B("p", N(), U(), connections=[_wire("noise1", "null1")]),
                       B("q", N(), U(), connections=[_wire("noise1", "null1")])]}


def _placed(form, *ways):
    """The nodes noise1 and null1 in each component of ``ways``, said by ``form``."""
    return [{"path": lambda n, at: {**n, "path": at}, "name": lambda n, at: {**n, "name": at}}[
        form](node, f"{way}/{node['name']}") for way in ways for node in (N(), U())]


# label: (the design that says it by a path, the design that lists the nodes inside)
PAIRS = {}
for form in ("path", "name"):
    for root in ("/project1/", "project1/", "/", ""):
        PAIRS[f"{form}, one level, {root!r}"] = (
            {"operators": [B("fx"), *_placed(form, f"{root}fx")],
             "connections": [_wire(f"{root}fx/noise1", f"{root}fx/null1")]}, IN_FX)
        PAIRS[f"{form}, two levels, {root!r}"] = (
            {"operators": [B("a"), {**B("b"), form: f"{root}a/b"}, *_placed(form, f"{root}a/b")],
             "connections": [_wire(f"{root}a/b/noise1", f"{root}a/b/null1")]}, TWO)
    PAIRS[f"{form}, one name in two components"] = (
        {"operators": [B("p"), B("q"), *_placed(form, "p", "q")],
         "connections": [_wire("p/noise1", "p/null1"), _wire("/project1/q/noise1", "q/null1")]},
        TWICE)
    PAIRS[f"{form}, a wire by bare names"] = (
        {"operators": [B("fx"), *_placed(form, "fx")],
         "connections": [_wire("noise1", "null1")]}, IN_FX)
    PAIRS[f"{form}, beside a component listed as a container"] = (
        {"operators": _placed(form, "fx"), "containers": [B("fx")],
         "connections": [_wire("fx/noise1", "fx/null1")]},
        {"containers": [FX]})
PAIRS.update({
    "a path on every operator, as td_convert writes it": (
        {"operators": [B("fx", path="/project1/fx"), N(path="/project1/fx/noise1"),
                       U(path="/project1/fx/null1", inputs=[{"index": 0, "src": "noise1"}])]},
        IN_FX),
    "the name of the design's own root in front": (
        {"meta": {"root_comp": "show"}, "operators": [B("fx", path="/show/fx"), N(
            path="/show/fx/noise1"), U(path="/show/fx/null1", inputs=["noise1"])]},
        {"meta": {"root_comp": "show"}, **IN_FX}),
    "a path and a \"parent\" that say the same": (
        {"operators": [B("a"), B("b", parent="a"), N(path="/project1/a/b/noise1", parent="b"),
                       U("b/null1", parent="/project1/a/b", inputs=["noise1"])]}, TWO),
    "a name and a path that say the same": (
        {"operators": [B("fx"), N("fx/noise1", path="/project1/fx/noise1"),
                       U("fx/null1", inputs=["fx/noise1"])]}, IN_FX),
    "in and out through its In and Out ops": (
        {"operators": [N("src"), B("fx"), _op("fx/in1", "TOP:in"), _op(
            "out1", "TOP:out", path="/project1/fx/out1", inputs=["in1"]), U("end")],
         "connections": [_wire("src", "fx/in1"), _wire("fx/out1", "end")]},
        {"operators": [N("src"), B("fx", _op("in1", "TOP:in"), _op(
            "out1", "TOP:out", inputs=["in1"])), U("end")],
         "connections": [_wire("src", "fx/in1"), _wire("fx/out1", "end")]}),
    # what a path of one level says is where a design's own list is built
    "one level": (
        {"operators": [N(path="/project1/noise1"), U("/null1", path="null1")],
         "connections": [_wire("noise1", "/null1")]},
        {"operators": [N(), U()], "connections": [_wire("noise1", "null1")]}),
    "one level beside an operator called like the root": (
        {"operators": [N("project1", path="/project1/project1"), U(path="/project1/null1")]},
        {"operators": [N("project1"), U()]}),
    "one level beside a component called like the root": (
        {"operators": [B("project1"), U(path="/project1/null1")]},
        {"operators": [B("project1"), U()]}),
    "one level and a \"parent\", which counts": (
        {"operators": [B("fx"), N(path="/project1/noise1", parent="fx")]},
        {"operators": [B("fx", N())]}),
    # ticket 256
    "a containers entry with the path of a component": (
        {"operators": [GEO], "containers": [{"path": "/project1/geo1", "operators": [SPHERE]}]},
        {"operators": [{**GEO, "operators": [SPHERE]}]}),
    "... one level down": (
        {"operators": [B("a", GEO)], "containers": [
            {"path": "/project1/a/geo1", "operators": [SPHERE]}]},
        {"operators": [B("a", {**GEO, "operators": [SPHERE]})]}),
    "... that is placed by its path too": (
        {"operators": [B("a"), {**GEO, "path": "a/geo1"}], "containers": [
            {"path": "a/geo1", "operators": [SPHERE]}]},
        {"operators": [B("a", {**GEO, "operators": [SPHERE]})]}),
    "... with another of its name at the top level": (
        {"operators": [B("a"), GEO], "containers": [
            {"path": "/project1/a/geo1", "type": "geo", "operators": [SPHERE]}]},
        {"operators": [B("a", containers=[{"name": "geo1", "type": "geo", "operators": [
            SPHERE]}]), GEO]}),
    "a containers entry with a path nothing else describes": (
        {"containers": [{"path": "/project1/box", "operators": [N()]}]},
        {"containers": [{"name": "box", "operators": [N()]}]}),
    "a containers entry that says nothing of its place": (
        {"containers": [{"operators": [N()]}]},
        {"containers": [{"name": "container", "operators": [N()]}]}),
})
EACH_PAIR = pytest.mark.parametrize("pair", list(PAIRS))


@BOTH
@EACH_PAIR
def test_it_is_built_as_the_design_that_lists_it_inside(tmp_path, pair, tox):
    by_path, nested = PAIRS[pair]
    was = copy.deepcopy(by_path)
    top, b = run(tmp_path / "path", by_path, tox)
    assert by_path == was
    assert files_in(top) == files_in(run(tmp_path / "nested", nested, tox)[0])
    said = [w for w in b.build_warnings if "path" in w or '"parent"' in w]
    assert said == [], said


@EACH_PAIR
def test_td_validate_reads_the_operators_and_the_wires_that_are_built(pair):
    by_path, nested = (FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
                       for design in PAIRS[pair])
    assert by_path.parent_findings == []
    # (the design's own root may have another name; an entry's own path is kept, and an entry
    # that gives neither name nor path declares none: it has its writer's name)
    assert {p.rpartition("/")[2] for p in by_path.declared_paths} == \
        {p.rpartition("/")[2] for p in nested.declared_paths} - (
            {"container"} if "says nothing" in pair else set())
    tree, twin = (reader.read(copy.deepcopy(design)) for design in PAIRS[pair])
    assert {n.path: n.token for n in tree.walk()} == {n.path: n.token for n in twin.walk()}
    assert reader.read(tree.network).network is tree.network        # nothing is left to read


def test_a_missing_component_is_named_beside_two_in_a_circle():
    """(The sentence says where each component stands; two in a circle stand nowhere.)"""
    said = reader.read({"operators": [
        B("a", path="/project1/b/a"), B("b", path="/project1/a/b"),
        N(path="/project1/x/noise1")]}).misplaced
    assert len(said) == 2, said
    assert said[0].startswith("'a' and 'b' are inside each other by their paths")
    assert "has no component 'x'. Add " in said[1]


def test_a_path_counts_to_the_letter_beside_a_parent_that_says_the_same():
    """A "parent" may leave out what is above it, a path may not: ``a/fx`` is not ``fx``."""
    inside = {"operators": [B("a", B("fx")), N(path="/project1/fx/noise1", parent="fx")]}
    said = reader.read(inside).misplaced
    assert len(said) == 1 and "gives the path '/project1/fx/noise1'" in said[0] \
        and "(it has 'a/fx')" in said[0], said
    # (one the "parent" makes stands where the path says)
    made = reader.read({"operators": [N(path="/project1/fx/noise1", parent="fx")]})
    assert made.misplaced == [] and [
        n.path for n in made.walk()] == ["project1/fx", "project1/fx/noise1"]


def test_an_operator_called_like_the_root_further_down_is_not_the_root():
    tree = reader.read({"operators": [
        B("fx"), N("project1", path="/project1/fx/project1"), N("/project1/fx/noise1")]})
    assert tree.misplaced == []
    assert {n.path.rpartition("fx")[2] for n in tree.walk()} == {"", "/project1", "/noise1"}


def test_a_design_without_a_path_comes_back_as_it_is():
    for _by_path, nested in PAIRS.values():
        assert reader.read(nested).listed_as is nested or "containers" in nested
    flat = {"operators": [N(path="/project1/noise1"), U(path=5), B("fx", path=None)]}
    assert reader.read(flat).network is flat


# label: (the design, what the sentence says, the repairs the sentence offers, each the
#         design that follows it and where noise1 then stands)
REFUSED = {
    "a component nobody describes": (
        {"operators": [N(path="/project1/nix/noise1")]},
        ["operators[0] ('noise1') gives the path '/project1/nix/noise1'",
         "the design has no component 'nix'", "list 'noise1' in the \"operators\" of"],
        [({"operators": [N(path="/project1/nix/noise1"), "ADD"]}, "nix/noise1"),
         ({"operators": [B("nix", N())]}, "nix/noise1")]),
    "a name in one nobody describes": (
        {"operators": [N("mix/noise1")]},
        ["operators[0] ('noise1') gives the name 'mix/noise1'", "no component 'mix'",
         "name it 'mix_noise1' if no path is meant"],
        [({"operators": [N("mix/noise1"), "ADD"]}, "mix/noise1"),
         ({"operators": [N("mix_noise1")]}, "mix_noise1")]),
    "two levels nobody describes": (
        {"operators": [N(path="a/b/noise1")]}, ["no component 'a'."],
        [({"operators": [N(path="a/b/noise1"), "ADD"]}, "a/b/noise1")]),
    "the second level is missing": (
        {"operators": [B("a"), N(path="a/b/noise1")]}, ["no component 'a/b'."],
        [({"operators": [B("a"), N(path="a/b/noise1"), "ADD"]}, "a/b/noise1")]),
    "a component that stands somewhere else": (
        {"operators": [B("a"), B("fx", parent="a"), N(path="/project1/fx/noise1")]},
        ["no component 'fx' (it has 'a/fx')", "if that one is meant"],
        [({"operators": [B("a"), B("fx", parent="a"), N("WRITE")]}, "a/fx/noise1"),
         ({"operators": [B("a"), B("fx", parent="a"), N(path="/project1/fx/noise1"), "ADD"]},
          "fx/noise1")]),
    "a component that stands somewhere else, a name": (
        {"operators": [B("a"), B("fx", parent="a"), N("fx/noise1")]},
        ["no component 'fx' (it has 'a/fx')", "if that one is meant"],
        [({"operators": [B("a"), B("fx", parent="a"), N("WRITE")]}, "a/fx/noise1")]),
    "a component in two other places": (
        {"operators": [B("a", B("fx")), B("b", B("fx")), N(path="/project1/fx/noise1")]},
        ["(it has 'a/fx', 'b/fx')", "for the first of them"],
        [({"operators": [B("a", B("fx")), B("b", B("fx")), N("WRITE")]}, "a/fx/noise1")]),
    "the root of a file in front": (
        {"operators": [B("fx"), N(path="/show/fx/noise1")]},
        ["no component 'show'", "if 'show' is the root of a file"],
        [({"operators": [B("fx"), N("WRITE")]}, "fx/noise1")]),
    "the root of a file in front, one level": (
        {"operators": [N(path="/show/noise1")]}, ["if 'show' is the root of a file"],
        [({"operators": [N("WRITE")]}, "noise1")]),
    "a path of the computer": (
        {"operators": [N(path="C:/media/noise1")]}, ["no component 'C:'. List 'noise1'"], []),
    "an operator that holds nothing": (
        {"operators": [N("fx"), N(path="fx/noise1")]},
        ["'fx' is a TOP:noise, not a component", "'noise1'", "Make 'fx' a component",
         "give it another place"],
        [({"operators": [B("fx"), N(path="fx/noise1")]}, "fx/noise1")]),
    "a component a file fills": (
        {"operators": [B("fx", external_tox="fx.tox"), N("fx/noise1")]},
        ["loads its inside from 'fx.tox'", "'noise1'", "another place"], []),
    "two inside each other": (
        {"operators": [B("a", path="b/a"), B("b", path="a/b")]},
        ["'a' and 'b' are inside each other by their paths"], []),
    "itself": ({"operators": [B("fx", path="/project1/fx/fx")]}, ["no component 'fx'"], []),
    "a path and a \"parent\" that differ": (
        {"operators": [B("fx"), B("g"), N(path="/project1/fx/noise1", parent="g")]},
        ["operators[2] ('noise1') gives two places: \"path\" '/project1/fx/noise1' and "
         "\"parent\" 'g'", '"name": "noise1" with "parent": "fx" and no "path"'],
        [({"operators": [B("fx"), B("g"), N(parent="fx")]}, "fx/noise1")]),
    "a path and the root as \"parent\"": (
        {"operators": [B("fx"), N(path="fx/noise1", parent="/project1")]},
        ["gives two places"], []),
    "a name and a \"parent\" that differ": (
        {"operators": [B("fx"), B("g"), N("fx/noise1", parent="g")]},
        ["two places: \"name\" 'fx/noise1' and \"parent\" 'g'", '"parent": "fx".'],
        [({"operators": [B("fx"), B("g"), N("noise1", parent="fx")]}, "fx/noise1")]),
    "a name and a path that differ": (
        {"operators": [B("fx"), B("g"), N("fx/noise1", path="g/noise1")]},
        ["two places: \"name\" 'fx/noise1' and \"path\" 'g/noise1'"], []),
    "a containers entry with a path nobody describes": (
        {"containers": [{"path": "/project1/a/geo1", "operators": [SPHERE]}]},
        ["containers[0] ('geo1')", "no component 'a'"], []),
    "a containers entry that is the root": (
        {"containers": [{"path": "/project1", "operators": [N()]}]},
        ["containers[0] gives the path of the root, '/project1'",
         "list it there"], [({"operators": [N()]}, "noise1")]),
    # inside a component the form is not read
    "a name inside a component that is its own path": (
        {"operators": [B("fx", N("fx/noise1"))]},
        ["'fx/noise1' cannot contain '/'", "Name it 'noise1'"],
        [({"operators": [B("fx", N("noise1"))]}, "fx/noise1")]),
    "a name inside a component that goes one further down": (
        {"operators": [B("a", B("b"), N("b/noise1"))]},
        ["'b/noise1' cannot contain '/'", "list it as 'noise1' in the \"operators\" of 'b'"],
        [({"operators": [B("a", B("b", N()))]}, "a/b/noise1")]),
    "a name inside a component that is no path": (
        {"operators": [B("a", N("noise/1"))]}, ["Name it 'noise_1'"],
        [({"operators": [B("a", N("noise_1"))]}, "a/noise_1")]),
    # ticket 256: the lists of the design as objects
    "containers as an object": (
        {"operators": [GEO], "containers": {"geo1": {"operators": [SPHERE]}}},
        ['"containers" must be a list, e.g. "containers": [{"name": "geo1", ', '"operators": [{'],
        []),
    "operators as an object": (
        {"operators": {"noise1": {"type": "TOP:noise"}}},
        ['"operators" must be a list, e.g. "operators": [{"name": "noise1", '], []),
    "connections as an object": (
        {"operators": [N(), U()], "connections": _wire("noise1", "null1")},
        ['"connections" must be a list, e.g. "connections": [{"from": "noise1", '], []),
}


def _sentences(design):
    with pytest.raises(DesignError) as stop:
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    return stop.value.problems


@pytest.mark.parametrize("case", list(REFUSED))
def test_what_has_no_place_is_refused_by_both_tools_in_one_sentence(tmp_path, case):
    design, words, _repairs = REFUSED[case]
    said = _sentences(design)
    assert len(said) == 1 and all(word in said[0] for word in words), said
    for tox in (False, True):
        assert refusal(tmp_path / str(tox), design, tox) == said[0]


def _objects(text):
    """The operators a sentence says to add."""
    listed = text.partition("add {")[2] or text.partition("Add {")[2]
    return json.loads("[{" + listed.partition(' to "operators"')[0] + "]")


def _followed(design, said):
    """``design`` with the words of the sentence in it: "ADD" for the operators it says to
    add, "WRITE" for the one key it says to write."""
    ops = []
    for op in design["operators"]:
        if op == "ADD":
            ops += _objects(said)
        elif op["name"] == "WRITE":
            key, value = re.search(r'[Ww]rite "(\w+)": "([^"]+)"', said).groups()
            ops.append({**op, "name": "noise1", key: value})
        else:
            ops.append(op)
    return {**design, "operators": ops}


@pytest.mark.parametrize("case", [c for c in REFUSED if REFUSED[c][2]])
def test_the_advice_followed_builds_it_there(tmp_path, case):
    design, _words, repairs = REFUSED[case]
    said = _sentences(design)[0]
    for i, (repaired, place) in enumerate(repairs):
        repaired = _followed(repaired, said)
        FormatConverter(registry=object()).from_builder(copy.deepcopy(repaired))
        for tox in (False, True):
            top, _b = run(tmp_path / f"{i}{tox}", repaired, tox)
            assert tree_of(top).get(place) == "TOP:noise", (said, repaired, tree_of(top))


REMARKS = {
    # (the design, the words of the one remark, where noise1 is built)
    "the path of the component it is in": (
        {"operators": [B("fx"), N(path="/project1/fx")]},
        ["operators[1] ('noise1') gives the path '/project1/fx'", "it is built in 'fx'"],
        "fx/noise1"),
    "another name at its end": (
        {"operators": [N(path="/project1/old")]},
        ["ends in another name", "built as 'noise1', at the top level"], "noise1"),
    "another name at its end, one level down": (
        {"operators": [B("fx"), N(path="/project1/fx/old")]},
        ["ends in another name", "built as 'fx/noise1'"], "fx/noise1"),
    "listed in another component": (
        {"operators": [B("fx", N(path="/project1/viz/noise1")), B("viz")]},
        ["'noise1' is listed inside 'fx' and gives the path '/project1/viz/noise1'",
         "built where it is listed"], "fx/noise1"),
    "in a component made up for a \"parent\"": (
        {"operators": [U(parent="fx"), N("fx/noise1")]},
        ["'null1', 'noise1': the design describes no component 'fx'"], "fx/noise1"),
}


@pytest.mark.parametrize("case", list(REMARKS))
def test_what_is_read_in_another_way_than_written_is_said_by_both_tools(tmp_path, case):
    design, words, place = REMARKS[case]
    said = FormatConverter(registry=object()).from_builder(copy.deepcopy(design)).parent_findings
    assert len(said) == 1 and all(word in said[0] for word in words), said
    for tox in (False, True):
        top, b = run(tmp_path / str(tox), design, tox)
        assert tree_of(top).get(place) == "TOP:noise", tree_of(top)
        assert said[0] in b.build_warnings


def test_rows_go_by_the_name_of_the_table_and_the_sentence_says_so(tmp_path):
    table = {"operators": [B("fx"), _op("fx/t", "DAT:table")], "table_data": {"fx/t": [["a"]]}}
    said = _sentences(table)
    assert len(said) == 1 and 'Write "table_data": {"t": ...}' in said[0], said
    top, _b = run(tmp_path, {**table, "table_data": {"t": [["a"]]}}, False)
    assert (top / "fx" / "t.table").is_file()


# ---------------------------------------------------------------------------
# td_convert, and the design the project's own programs write from a file
# ---------------------------------------------------------------------------
CONVERTED = {
    "by path": PAIRS["path, two levels, '/project1/'"][0],
    "by name": PAIRS["name, two levels, ''"][0],
    "one name in two components": PAIRS["path, one name in two components"][0],
    "through an Out op": {
        "operators": [B("fx"), N("fx/n"), _op("fx/out1", "TOP:out"), U("end")],
        "connections": [_wire("fx/n", "fx/out1"), _wire("fx/out1", "end")]},
    "another root": PAIRS["the name of the design's own root in front"][0],
    "in a component called like the root": {
        "operators": [B("project1"), N("project1/n"), U(path="/project1/null1")]},
}


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", list(CONVERTED))
def test_there_and_back_through_td_convert_builds_the_same_files(tmp_path, case):
    design, converter = CONVERTED[case], FormatConverter()

    def convert(what, source, target):
        return json.loads(json.dumps(converter.convert(copy.deepcopy(what), source, target)))
    file = convert(design, "builder", "canonical")
    back = convert(file, "canonical", "builder")
    assert convert(back, "builder", "canonical") == file
    for tox in (False, True):
        was, now = (files_in(run(tmp_path / f"{i}{tox}", d, tox)[0])
                    for i, d in enumerate((design, back)))
        assert was == now and any("/" in name for name in now), sorted(now)


@pytest.mark.requires_kb
def test_the_parent_form_is_refused_with_the_path_to_write():
    design = {"operators": [B("fx"), N(parent="fx")]}
    with pytest.raises(DesignError) as stop:
        FormatConverter().convert(design, "builder", "canonical")
    key, value = re.search(r'"parent" \(noise1\), write "(path)": "([^"]+)"', str(
        stop.value)).groups()
    FormatConverter().convert({"operators": [B("fx"), N(**{key: value})]}, "builder", "canonical")


@BOTH
def test_a_design_written_from_a_built_file_keeps_its_components(tmp_path, tox):
    """``td_fixture_pipeline.py`` writes ``<name>.builder.json`` this way."""
    top, _b = run(tmp_path / "was", TWO, tox)
    design = FormatConverter(registry=object()).to_builder(
        parse_toe_lossless(top.parent, registry=None, verbose=False))
    # (what the build writes itself, the root and the .toe's window, is listed there as well)
    design["operators"] = [
        {k: v for k, v in op.items() if k not in ("params", "position", "td")}
        for op in design["operators"] if op["name"] not in ("perform", "project1", "p")]
    now, _b = run(tmp_path / "now", design, tox)
    assert tree_of(now) == tree_of(top)
    assert inputs(now / "a" / "b" / "null1.n") == {0: "noise1"}


# ---------------------------------------------------------------------------
# The two tools
# ---------------------------------------------------------------------------
TOOL_CASES = [pair for pair in PAIRS if "meta" not in PAIRS[pair][0] and "root" not in pair
              and "says nothing" not in pair]


@pytest.mark.requires_kb
def test_the_tools_call_it_valid_and_build_it_whole_in_both_modes(server, tmp_path):
    by_path, nested = (built(server, tmp_path / str(side), joined(
        {f"k{i}_": PAIRS[pair][side] for i, pair in enumerate(TOOL_CASES)})) for side in (0, 1))
    for mode, top in by_path.items():
        assert files_in(top) == files_in(nested[mode]), mode
        assert len(tree_of(top)) > 2 * len(TOOL_CASES)


@pytest.mark.requires_kb
def test_the_tools_refuse_it_in_the_same_sentences(server, tmp_path):
    cases = [case for case in REFUSED if "as an object" not in case and "root" not in case]
    said = refused(server, tmp_path, joined(
        {f"k{i}_": REFUSED[case][0] for i, case in enumerate(cases)}))
    said = re.sub(r"k\d+_", "", said)
    for case in cases:
        for word in REFUSED[case][1]:
            assert re.sub(r"^\w+\[\d+\] ", "", word) in said, (case, word)     # (moved)


@pytest.mark.requires_kb
@pytest.mark.parametrize("route", ["design", "network_design"])
def test_both_arguments_of_the_build_read_it(server, tmp_path, route):
    design = {"operators": [B("fx"), GEO, *_placed("path", "/project1/fx")],
              "containers": [{"path": "/project1/geo1", "operators": [SPHERE]}],
              "connections": [_wire("/project1/fx/noise1", "/project1/fx/null1")]}
    for mode, top in (("toe", "project1"), ("tox", "p")):
        answer = build(server, tmp_path / mode, design, mode, route)
        assert answer["status"] == "SUCCESS", answer
        assert set(tree_of(tmp_path / mode / f"p.{mode}.dir" / top)) == {
            "fx", "fx/noise1", "fx/null1", "geo1", "geo1/sphere1"}


@pytest.mark.requires_kb
def test_the_descriptions_show_a_component_with_something_in_it(server, tmp_path):
    """(``test_guidance_examples`` builds every design they show.)"""
    tools = {tool.name: tool.inputSchema["properties"] for tool in asyncio.run(server.list_tools())}
    shown = {}
    for tool, argument in (("td_build_project", "design"), ("td_build_project", "network_design"),
                           ("td_validate", "network")):
        text = tools[tool][argument]["description"]
        at, found = text.find('{"operators"'), []
        while at >= 0:
            found.append(json.JSONDecoder().raw_decode(text, at))
            at = text.find('{"operators"', found[-1][1])
        shown[argument] = [design for design, _end in found]
    for argument in ("design", "network"):
        entry = shown[argument][-1]["containers"][0]
        assert entry["name"] and entry["operators"], argument
    assert shown["network_design"][0]["operators"][0]["operators"]
    for i, design in enumerate((shown["design"][-1], shown["network_design"][0])):
        verdict = validate(server, design)
        assert verdict["valid"] and not verdict.get("warnings"), (said_by(verdict), verdict)
        top, _b = run(tmp_path / str(i), {"operators": [
            {k: v for k, v in op.items()} for op in design["operators"]],
            **{k: v for k, v in design.items() if k != "operators"}}, False)
        assert any("/" in path for path in tree_of(top))
