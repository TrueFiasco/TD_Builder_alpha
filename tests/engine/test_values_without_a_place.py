"""Ticket 242: a value the build has no place for is not lost without a word.

  ``"t": [1, 2, 3, 4]``     wrote three values and said nothing of the fourth. More values
                            than the parameter has fields on any operator: refused, beside
                            too few (ticket 213).
  ``"fromrange": [0, 1, 2]`` on a Math CHOP, ``"t": [1, 2, 3]`` on a Transform TOP: more
                            than this operator has, which only the knowledge base knows.
                            Built, with a warning in both tools that names the rest.
  ``"size": [1, 2, 3]``     on a Blur TOP was written as ``sizex``, ``sizey``, ``sizez``, which
                            the knowledge base does not list for that operator. Built as
                            before, with a warning in both tools that names the right place.
  ``"color": [1, 0, 0, 0.5]`` on a Constant TOP: the fourth value was written as ``colora``,
                            which that operator does not have. It is its ``alpha``.
  ``"text": 5``             left the DAT empty, and ``"pixel_shader": 5`` ended the build
                            in a Python error. A number, true or an object is refused in
                            every field a text is read from, as a list is. ``false`` says
                            that there is none, and nothing is lost with it.
"""
import asyncio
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

from core import design_parts, menu_values, node_layout  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")
BOTH_MODES = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name="n1", kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _one(**kw):
    return {"operators": [_op(**kw)]}


def _in_a_box(design):
    return {"operators": [_op("c", "base", "COMP", **design)]}


# label -> (the operator's type and family, its parameters, the one named, its fields, how
# many values the list gives, what is left over)
TOO_MANY = {
    "four for t": (("noise", "TOP"), {"t": [1, 2, 3, 4]}, "t", "tx, ty, tz", 4, "4"),
    "three for resolution": (("noise", "TOP"), {"resolution": [100, 200, 3]}, "resolution",
                             "resolutionw, resolutionh", 3, "3"),
    "four for s": (("geometry", "COMP"), {"s": [1, 2, 3, 4]}, "s", "sx, sy, sz", 4, "4"),
    "five for bgcolor": (("camera", "COMP"), {"bgcolor": [1, 0, 0, 1, 5]}, "bgcolor",
                         "bgcolorr, bgcolorg, bgcolorb, bgcolora", 5, "5"),
    "a capital": (("noise", "TOP"), {"T": [1, 2, 3, 4]}, "T", "tx, ty, tz", 4, "4"),
    "two left over": (("noise", "TOP"), {"r": [1, 2, 3, 4, 5]}, "r", "rx, ry, rz", 5, "4, 5"),
    "a long rest": (("noise", "TOP"), {"t": list(range(100))}, "t", "tx, ty, tz", 100,
                    "3, 4, 5, 6, 7 and 92 more"),
    "null left over": (("noise", "TOP"), {"t": [1, 2, 3, None]}, "t", "tx, ty, tz", 4, "null"),
    "an expression left over": (("noise", "TOP"), {"t": [1, 2, 3, {"expr": "me.digits"}]}, "t",
                                "tx, ty, tz", 4, '{"expr": "me.digits"}'),
    "in an object": (("noise", "TOP"), {"t": {"value": [1, 2, 3, 4]}}, "t", "tx, ty, tz", 4, "4"),
}
# The same, for more values than this one operator has fields, the lines written, and what
# the warning says to write instead (ticket 254).
MORE_THAN_THIS_ONE_HAS = {
    "fromrange of a Math CHOP": (("math", "CHOP"), {"fromrange": [0, 1, 7]}, "fromrange",
                                 "fromrange1, fromrange2", 3, "7",
                                 ("fromrange1 0 0", "fromrange2 0 1"),
                                 '{"fromrange": [0, 1]}'),
    "t of a Transform TOP": (("transform", "TOP"), {"t": [0.5, 2, 3]}, "t", "tx, ty", 3, "3",
                             ("tx 0 0.5", "ty 0 2"), '{"t": [0.5, 2]}'),
    "an alpha nobody has": (("cregion", "SOP"), {"color": [1, 0, 0, 0.5]}, "color",
                            "colorr, colorg, colorb", 4, "0.5",
                            ("colorr 0 1", "colorg 0 0", "colorb 0 0"), '{"color": [1, 0, 0]}'),
}
# More values than any operator has fields, on operators whose fields are not those of the
# table: the parameter named, its fields there, how many values, what is left over.
OF_THIS_OPERATOR = {
    "one field": (("blur", "TOP"), {"size": [1, 2, 3, 4]}, "size", "size", 4, "2, 3, 4"),
    "two of the three": (("transform", "TOP"), {"t": [1, 2, 3, 4]}, "t", "tx, ty", 4, "3, 4"),
    "fields of other names": (("plane", "POP"), {"size": [1, 2, 3, 4]}, "size", "sizeu, sizev", 4,
                              "3, 4"),
    "a colour with its alpha": (("constant", "TOP"), {"color": [1, 0, 0, 0.5, 7]}, "color",
                                "colorr, colorg, colorb, alpha", 5, "7"),
}
# Lists with a field for every value, or whose operator the knowledge base has no fields of.
FITS = {
    "two of fromrange": (("math", "CHOP"), {"fromrange": [0, 1]}),
    "one of fromrange": (("math", "CHOP"), {"fromrange": [0]}),
    "two of t on a Transform TOP": (("transform", "TOP"), {"t": [1, 2]}),
    "three of t": (("noise", "TOP"), {"t": [1, 2, 3]}),
    "two of t": (("noise", "TOP"), {"t": [1, 2]}),
    "a colour of three": (("constant", "TOP"), {"color": [1, 0, 0]}),
    "a colour of four where alpha is a field": (("camera", "COMP"), {"bgcolor": [1, 0, 0, 1]}),
    "a colour of four where alpha has its own name": (
        ("constant", "TOP"), {"color": [1, 0, 0, 1]}),
    "resolution": (("noise", "TOP"), {"resolution": [100, 200]}),
    "a part whose name the operator has": (("rectangle", "SOP"), {"size": [1, 2]}),
    # TouchDesigner takes these and the knowledge base does not list them
    "a page the record lacks": (("constraint", "COMP"), {"t": [1, 2, 3]}),
    "an old name": (("rectangle", "POP"), {"size": [1, 2]}),
    # an operator whose record says nothing of its fields
    "a record without fields": (("svg", "TOP"), {"t": [1, 2]}),
}
# A list the build splits into names the knowledge base does not list for the operator: the
# operator, the parameter, the list, the names written, and what the warning says to do. Only
# the table splits so since ticket 254: for a name the KB has no record of on the operator,
# and for the Transform TOP's rotate (ticket 291).
OWN_NAME = "Give each value under its own name: "
NOT_LISTED = {
    "one field, two of three": ("TOP:transform", "rotate", [0, 45], "rx, ry",
                                "Its one field is rotate: give it one value, not a list."),
    "a name it knows nothing of": ("TOP:null", "t", [1, 2, 3], "tx, ty, tz",
                                   "get_operator_info names the parameters it has."),
}
# Rows of ticket 242 whose name the KB has a record of: since ticket 254 the list goes to
# the operator's own fields (the operator, the parameter, the list, the lines written, and the
# end of the warning about the list, or None for no warning).
BLOCKS_ADVICE = ("Give a list of blocks, one object for each, as in [{\"name\": ..., \"value\": "
                 "...}], or give the field meant its own value: block 0 has const0name and "
                 "const0value; block 1 is const1name and so on.")
OWN_FIELDS_NOW = {
    "one field": ("TOP:blur", "size", [1, 2, 3], ["size 0 1"],
                  "parameter 'size' has 1 field, size, and the list gives 3 values. Left over: "
                  "2, 3. Give it one value: {\"size\": 1}."),
    "fields of other names": ("POP:plane", "size", [1, 2], ["sizeu 0 1", "sizev 0 2"], None),
    "one value too many as well": ("POP:plane", "size", [1, 2, 3], ["sizeu 0 1", "sizev 0 2"],
                                   "parameter 'size' has 2 fields, sizeu, sizev, and the list "
                                   "gives 3 values. Left over: 3. Give one value for each "
                                   "field: {\"size\": [1, 2]}."),
    "a number behind the name": ("TOP:edge", "offset", [1, 2], ["offset1 0 1", "offset2 0 2"],
                                 None),
    "a label": ("SOP:sphere", "center", [0, 1, 0], ["tx 0 0", "ty 0 1", "tz 0 0"], None),
    "a label of two": ("COMP:geo", "pivot", [0, 1, 0], ["px 0 0", "py 0 1", "pz 0 0"], None),
    "the number of blocks": ("CHOP:constant", "const", [0.5, 2], [],
                             "\"const\" is the number of blocks of a sequence (Constant), and "
                             "[0.5, 2] is no whole number, so it was left out. " + BLOCKS_ADVICE),
    "a long numbered list": ("CHOP:constant", "const", list(range(9)), [],
                             "\"const\" is the number of blocks of a sequence (Constant), and "
                             "[0, 1, 2, 3, 4, 5, 6, 7, 8] is no whole number, so it was left "
                             "out. " + BLOCKS_ADVICE),
    "an expression in it": ("POP:plane", "size", [1, {"expr": "me.digits"}],
                            ["sizeu 0 1", "sizev 49 0 me.digits"], None),
}
# ``"const": [1, 2, 3, 4, 5]`` on a Constant CHOP was here, as a list whose names the KB does
# not have: it wrote const1 to const5. The KB lists ``const`` as a sequence: ticket 254's
# tests (test_lists_split_by_the_operators_fields.py).
PLACES = {
    "parameters": lambda kind, params: _one(kind=kind[0], family=kind[1], parameters=params),
    "params": lambda kind, params: _one(kind=kind[0], family=kind[1], params=params),
    "inside a component": lambda kind, params: _in_a_box(
        _one(kind=kind[0], family=kind[1], parameters=params)),
}


def _said(named, fields, values, left):
    count = len(fields.split(", "))
    return (f"parameter '{named}' has {count} field{'s' * (count > 1)}, {fields}, and the list "
            f"gives {values} values. Left over: {left}.")


def _as_split(sentence):
    """The same where the knowledge base does not say which fields the operator has."""
    return sentence.replace(" has ", " is split into ", 1)


def _converted(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _refused(design):
    with pytest.raises(DesignError) as stop:
        _converted(design)
    return list(stop.value.problems)


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def _refused_by_the_builder(folder, design, mode):
    """The sentence the builder class stops with, without the tool in front of it."""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder
    with pytest.raises(ValueError) as stop:
        if mode == "tox":
            ToxBuilder(str(folder), verbose=False).build_tox(copy.deepcopy(design), "p")
        else:
            ToeBuilderBridge(str(folder), verbose=False).build_from_design(
                copy.deepcopy(design), "p")
    assert _files(folder) == {}, "refused before a file is written"
    return str(stop.value)


# ---------------------------------------------------------------------------
# A list with more values than the parameter has fields
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(TOO_MANY))
def test_a_list_with_too_many_values_is_refused(label, place):
    kind, params, *says = TOO_MANY[label]
    problem, = _refused(PLACES[place](kind, params))
    assert problem in (f"'n1': {_said(*says)}", _as_split(f"'n1': {_said(*says)}"))


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", list(TOO_MANY) + list(OF_THIS_OPERATOR))
def test_the_sentence_names_the_fields_this_operator_has(label):
    """A Blur TOP was said to have the fields sizex, sizey and sizez."""
    kind, params, *says = {**TOO_MANY, **OF_THIS_OPERATOR}[label]
    assert _refused(PLACES["parameters"](kind, params)) == [f"'n1': {_said(*says)}"]


@pytest.mark.requires_kb
def test_a_field_named_in_the_sentence_is_in_the_knowledge_base():
    """Every operator with a parameter of one of these names, with one value more than the
    table and the operator have fields (the Blur TOP's ``offset`` has three, the table two).
    A sequence of that name (the Phong MAT's ``color``) has no fields to count (ticket 254)."""
    from core import param_groups, param_names
    tokens, seen = param_names._by_token()[0], 0
    for token, codes in tokens.items():
        for name, table in menu_values.VECTOR_PARAMS.items():
            if name not in codes:
                continue
            fields = menu_values.component_names(name, [1] * 9, token) or ()
            found = menu_values.left_over(name, [1] * (max(len(table), len(fields)) + 1), token)
            if found is None:
                assert param_groups.fields(token, name).kind == param_groups.COUNTER, token
                continue
            said, refuses = found
            assert refuses is True
            if said.startswith("has "):
                seen += 1
                count, named = int(said.split()[1]), said.split(", and ")[0].split(", ")[1:]
                assert len(named) == count, said
                known = set(codes) | set(param_names.fields_of(token).get(name, ()))
                assert set(named) <= known, (token, said)
    assert seen > 300


@pytest.mark.requires_kb
def test_a_list_with_a_field_for_each_value_is_split_into_them(tmp_path):
    """Three values for the three fields of a Texture Map POP. It was refused, since the
    table splits ``offset`` into two fields of other names; the KB's fields split it now
    (ticket 254)."""
    from meta_agentic.execution.tox_builder import ToxBuilder
    design = _one(kind="texturemap", family="POP", parameters={"offset": [0.1, 0.2, 0.3]})
    assert len(_converted(design).operators) == 1
    ToxBuilder(str(tmp_path), verbose=False).build_tox(copy.deepcopy(design), "p")
    parm = (tmp_path / "p.tox.dir" / "p" / "n1.parm").read_text().splitlines()
    assert {"offsetu 0 0.1", "offsetv 0 0.2", "offsetw 0 0.3"} <= set(parm)


def test_without_a_knowledge_base_no_field_is_claimed(monkeypatch):
    from core import param_names

    def gone(*_a, **_k):
        raise FileNotFoundError("operators.json")
    monkeypatch.setattr(param_names, "load_kb", gone)
    said, refuses = menu_values.left_over("size", [1, 2, 3, 4], "TOP:blur")
    assert refuses and said == ("is split into 3 fields, sizex, sizey, sizez, and the list gives "
                                "4 values. Left over: 4.")
    assert menu_values.component_names("color", [1, 0, 0, 1], "TOP:constant")[3] == "colora"


@BOTH_MODES
@pytest.mark.parametrize("label", list(TOO_MANY))
def test_no_builder_leaves_the_rest_out(tmp_path, label, mode):
    kind, params, *_ = TOO_MANY[label]
    design = PLACES["parameters"](kind, params)
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


@pytest.mark.parametrize("name,values", [("color", 5), ("rgba", 5), ("rgb", 4)])
def test_a_colour_with_too_many_values_is_refused(name, values):
    problem, = _refused(_one(kind="constant", parameters={name: [1] * values}))
    assert problem.startswith(f"'n1': parameter '{name}' ")
    assert problem.endswith(f"and the list gives {values} values. Left over: 1.")


def test_every_list_the_build_splits_has_a_limit():
    """Each name of the table takes as many values as it has fields, and not one more."""
    for name, fields in {**menu_values.VECTOR_PARAMS, "resolution": ("w", "h")}.items():
        assert len(_converted(_one(parameters={name: [1] * len(fields)})).operators) == 1
        problem, = _refused(_one(parameters={name: [1] * (len(fields) + 1)}))
        assert " Left over: 1" in problem or "no build splits a list" in problem, problem


# ---------------------------------------------------------------------------
# Through both tools
# ---------------------------------------------------------------------------
def _through_the_tools(server, monkeypatch, folder, design, mode):
    """(td_validate's answer, the build's answer, the files written)"""
    from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge
    from meta_agentic.execution.tox_builder import ToxBuilder

    def packed(ending):
        def write(self, name):
            path = Path(self.output_dir) / f"{name}.{ending}"
            path.write_bytes(b"packed " * 60)
            return path
        return write

    monkeypatch.setattr(ToeBuilderBridge, "_collapse", packed("toe"))
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", packed("tox"))
    ask = lambda tool, **arguments: json.loads(asyncio.run(  # noqa: E731
        server.call_tool(tool, copy.deepcopy(arguments)))[0].text)
    return (ask("td_validate", network=design),
            ask("td_build_project", design=design, project_name="p", output_dir=str(folder),
                mode=mode), _files(folder))


def _about_lists(sentences):
    return [s for s in sentences if "and the list gives" in s or "the knowledge base lists" in s]


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("place", list(PLACES))
@pytest.mark.parametrize("label", list(MORE_THAN_THIS_ONE_HAS))
def test_both_tools_warn_of_what_this_operator_has_no_field_for(
        server, tmp_path, monkeypatch, label, place, mode):
    kind, params, named, fields, values, left, lines, advice = MORE_THAN_THIS_ONE_HAS[label]
    verdict, answer, files = _through_the_tools(
        server, monkeypatch, tmp_path / "out", PLACES[place](kind, params), mode)
    where = "c/n1" if place == "inside a component" else "n1"
    want = (f"'{where}': {_said(named, fields, values, left)} Give one value for each field: "
            f"{advice}.")
    assert verdict["valid"] is True, verdict
    found, = [w for w in verdict["warnings"] if "and the list gives" in w["message"]]
    assert found["message"] == want and found["location"] == "parameters"
    assert answer["status"] == "SUCCESS", answer
    assert _about_lists(answer["warnings"]) == [want]
    parm = next(v for k, v in files.items() if k.endswith("n1.parm")).decode().splitlines()
    for line in lines:
        assert line in parm


def _not_listed(label, place="parameters"):
    token, named, values, written, advice = NOT_LISTED[label]
    where = "c/n1" if place == "inside a component" else "n1"
    return (f"'{where}': parameter '{named}' is written as {written}, and the knowledge base "
            f"lists no such parameter for {token}. {advice}")


# Under "params" td_validate refuses a name that is no parameter, a label among them.
_NO_PARAMETER = ("a label", "a label of two", "a name it knows nothing of")


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label,place", [(label, place) for label in NOT_LISTED for place in PLACES
                                         if place != "params" or label not in _NO_PARAMETER])
def test_both_tools_warn_of_a_list_written_under_names_the_operator_lacks(
        server, tmp_path, monkeypatch, label, place, mode):
    token, named, values, written, _advice = NOT_LISTED[label]
    design = PLACES[place]((token, token.partition(":")[0]), {named: values})
    verdict, answer, files = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    assert verdict["valid"] is True, verdict
    found, = [w for w in verdict["warnings"] if "the knowledge base lists" in w["message"]]
    assert found["message"] == _not_listed(label, place) and found["location"] == "parameters"
    assert answer["status"] == "SUCCESS", answer
    assert _about_lists(answer["warnings"]) == [_not_listed(label, place)]
    # written as before: the knowledge base may be behind TouchDesigner
    parm = next(v for k, v in files.items() if k.endswith("n1.parm")).decode()
    assert f"\n{written.split(',')[0]} " in "\n" + parm


def _about_this_list(sentences):
    return [s for s in sentences if "and the list gives" in s or "the knowledge base lists" in s
            or "number of blocks" in s]


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label,place", [(label, place) for label in OWN_FIELDS_NOW
                                         for place in PLACES
                                         if place != "params" or label not in _NO_PARAMETER])
def test_a_list_once_written_under_names_the_operator_lacks_goes_to_its_own_fields(
        server, tmp_path, monkeypatch, label, place, mode):
    """Ticket 242 warned of these and wrote the table's names; the operator's record in the
    KB names its fields, and they are written (ticket 254)."""
    token, named, values, lines, said = OWN_FIELDS_NOW[label]
    design = PLACES[place]((token, token.partition(":")[0]), {named: values})
    verdict, answer, files = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    where = "c/n1" if place == "inside a component" else "n1"
    want = [] if said is None else [f"'{where}': {said}"]
    assert verdict["valid"] is True, verdict
    assert _about_this_list(w["message"] for w in verdict["warnings"]) == want
    assert answer["status"] == "SUCCESS", answer
    assert _about_this_list(answer.get("warnings") or []) == want
    parm = next(v for k, v in files.items() if k.endswith("n1.parm")).decode().splitlines()
    assert [ln for ln in parm if ln.split(" ", 1)[0] in {x.split(" ", 1)[0] for x in lines}
            or ln.startswith(named + " ")] == lines


@pytest.mark.requires_kb
def test_a_name_it_is_told_to_write_is_in_the_knowledge_base():
    """Every operator of the knowledge base with every name of a list, with as many values as
    the build takes. Nothing is said of one whose record lists a name that is written."""
    from core import param_names
    tokens, said_of = param_names._by_token()[0], {}
    names = {**{n: len(f) for n, f in menu_values.VECTOR_PARAMS.items()}, "resolution": 2,
             **dict.fromkeys(menu_values.INDEXED_PARAMS, 2)}
    for token, codes in tokens.items():
        for name, count in names.items():
            values = list(range(count))
            more = menu_values.left_over(name, values, token)
            written = menu_values.component_names(name, values, token)
            if more is None or " is the number " not in more[0] and OWN_NAME not in more[0]:
                continue
            assert more[1] is False and not set(written) & set(codes), (token, name)
            if OWN_NAME in more[0]:
                shown = json.loads(more[0].split(OWN_NAME)[1].split("}.")[0] + "}")
                assert set(shown) <= set(codes) and shown, (token, name, more[0])
                assert list(shown.values()) == values[:len(shown)]
                said_of.setdefault(name, []).append(token)
    # Since ticket 254 a name the operator's record has goes to its own fields (pivot to px,
    # center to tx on 25 and 10 operators and more): none of them is advised so here.
    assert said_of == {}, said_of
    assert menu_values.split_list("pivot", [0, 1, 0], "COMP:geo").names == ("px", "py", "pz")
    assert menu_values.split_list("center", [0, 1, 0], "SOP:sphere").names == ("tx", "ty", "tz")


@pytest.mark.requires_kb
def test_the_names_beyond_the_knowledge_base_are_names_of_a_list():
    """Each entry is an operator the knowledge base has, and names a list is split into: any
    other would never be asked for."""
    from core import param_names
    split = {name for fields in menu_values.VECTOR_PARAMS.values() for name in fields}
    for token, names in param_names.TAKEN_BUT_NOT_LISTED.items():
        assert param_names.codes_of(token), token
        assert set(names) <= split, token


def test_without_a_knowledge_base_nothing_is_said_of_the_names(monkeypatch):
    from core import param_names

    def gone(*_a, **_k):
        raise FileNotFoundError("operators.json")
    monkeypatch.setattr(param_names, "load_kb", gone)
    assert menu_values.left_over("size", [1, 2, 3], "TOP:blur") is None


ALPHAS = [("TOP:constant", "color", "alpha"), ("TOP:constant", "rgba", "alpha"),
          ("MAT:constant", "color", "alpha"), ("MAT:pointsprite", "color", "alpha"),
          ("MAT:wireframe", "color", "alpha"), ("TOP:text", "bgcolor", "bgalpha"),
          ("COMP:container", "bgcolor", "bgalpha"), ("COMP:cam", "bgcolor", "bgcolora")]


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("token,name,alpha", ALPHAS)
def test_the_fourth_value_of_a_colour_is_the_alpha_the_operator_has(
        server, tmp_path, monkeypatch, token, name, alpha, mode):
    base = {"TOP:constant": "color"}.get(token) if name == "rgba" else name
    design = _one(kind=token, family=token.partition(":")[0],
                  parameters={name: [1, 0, 0, {"expr": "me.digits / 9"}]})
    verdict, answer, files = _through_the_tools(server, monkeypatch, tmp_path / "out", design, mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert _about_lists([w["message"] for w in verdict["warnings"]]
                        + list(answer.get("warnings") or [])) == []
    parm = next(v for k, v in files.items() if k.endswith("n1.parm")).decode().splitlines()
    written = [line for line in parm if line.split()[0] in
               (f"{base}r", f"{base}g", f"{base}b", f"{base}a", "alpha", "bgalpha")]
    assert [line.split()[0] for line in written] == [f"{base}r", f"{base}g", f"{base}b", alpha]
    assert written[3].split()[1] == "49" and "me.digits / 9" in written[3]


@pytest.mark.requires_kb
def test_every_operator_with_an_alpha_of_its_own_gets_it():
    """No operator the knowledge base lists is left with an alpha it does not have, where it
    has one under the other name. A name of one field there, or of a sequence, is no colour
    of four values (ticket 254)."""
    from core import param_groups, param_names
    tokens, changed = param_names._by_token()[0], []
    for token, codes in tokens.items():
        for name, own in (("color", "alpha"), ("bgcolor", "bgalpha")):
            found = param_groups.fields(token, name)
            if found is not None and found.kind != param_groups.GROUP:
                continue
            names = menu_values.component_names(name, [1, 0, 0, 1], token)
            last = names[3] if len(names) > 3 else None
            if f"{name}r" in codes and f"{name}a" not in codes and own in codes:
                assert last == own, token
                changed.append(token)
            elif found is not None:     # the KB's parts: a fourth, or none (left over)
                assert last == (f"{name}a" if f"{name}a" in codes else None), token
            else:
                assert last == f"{name}a", token
    assert {"TOP:constant", "MAT:constant", "TOP:text"} <= set(changed)


@pytest.mark.requires_kb
def test_an_alpha_in_the_list_and_by_itself_is_given_twice(server, tmp_path, monkeypatch):
    design = _one(kind="constant", parameters={"color": [1, 0, 0, 0.5], "alpha": 0.25})
    verdict, answer, _f = _through_the_tools(server, monkeypatch, tmp_path / "out", design, "tox")
    want = ("'n1': the parameter alpha is given more than once: \"color\": [1, 0, 0, 0.5], "
            "\"alpha\": 0.25. Only the last, \"alpha\", counts.")
    assert want in [w["message"] for w in verdict["warnings"]] and want in answer["warnings"]


@pytest.mark.requires_kb
@pytest.mark.parametrize("label", list(FITS))
def test_nothing_is_said_of_a_list_that_fits(server, tmp_path, monkeypatch, label):
    verdict, answer, _files_ = _through_the_tools(
        server, monkeypatch, tmp_path / "out", PLACES["parameters"](*FITS[label]), "tox")
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert _about_lists([w["message"] for w in verdict["warnings"]]
                        + list(answer.get("warnings") or [])) == []


@pytest.mark.requires_kb
def test_a_component_s_own_parameter_and_a_palette_component_are_left_alone(
        server, tmp_path, monkeypatch):
    """The value of a custom parameter has its own rule, and a palette component's
    parameters are not written, which has a warning of its own."""
    from core import custom_pars
    design = {"operators": [
        _op("c", "base", "COMP", customPars=[{"name": "T", "style": "Float", "size": 4}],
            parameters={"T": [1, 2, 3, 4]}),
        {"name": "b", "palette": "bloom", "parameters": {"t": [1, 2, 3, 4]}}]}
    if "T" not in custom_pars.declared_names(design["operators"][0]):
        pytest.skip("the design does not declare T")
    verdict, answer, _f = _through_the_tools(server, monkeypatch, tmp_path / "out", design, "tox")
    assert _about_lists([w["message"] for w in verdict["warnings"] + verdict["errors"]]
                        + [str(answer)]) == []


# ---------------------------------------------------------------------------
# A number where a text belongs
# ---------------------------------------------------------------------------
NO_TEXT = {"an integer": (5, "a number"), "a decimal": (1.5, "a number"), "zero": (0, "a number"),
           "true": (True, "true or false"),
           "an object": ({"code": "void main() {}"}, "an object")}
NO_TEXT_VALUES = pytest.mark.parametrize("label", list(NO_TEXT))


def _hosts():
    """role -> (an operator whose helper DAT has that role, the kind of the DAT, the fields
    its text is read from): every role of the table the builder docks helpers by."""
    out = {}
    for token, specs in sorted(node_layout.load_docked_specs().items()):
        pixel = any(s.get("role") == "pixel" for s in specs)
        for spec in specs:
            role = spec.get("role")
            if spec.get("dat") in ("text", "table"):
                generic = role == "compute" and not pixel
                out.setdefault((role, generic), (token, spec["dat"], design_parts.role_fields(
                    role, allow_generic=not pixel)))
    return out


HELPER_FIELDS = [(token, role, kind, field) for (role, _generic), (token, kind, fields)
                 in _hosts().items() for field in fields]


def test_the_helper_fields_are_all_there():
    """The cases below are made from the table: an empty one would test nothing."""
    roles = {role for _t, role, _k, _f in HELPER_FIELDS}
    assert {"pixel", "vertex", "compute", "callbacks", "rules", "keys", "ptCompute"} <= roles
    assert ("POP:glsl", "compute", "text", "shader") in HELPER_FIELDS \
        or ("POP:glsladv", "compute", "text", "shader") in HELPER_FIELDS


@NO_TEXT_VALUES
@pytest.mark.parametrize("token,field", [("DAT:text", f) for f in design_parts.SCRIPT_FIELDS]
                         + [("DAT:table", f) for f in design_parts.TEXT_FIELDS
                            if f in design_parts.SCRIPT_FIELDS + design_parts.ROWS_FIELDS])
def test_the_text_of_a_dat_is_text(token, field, label):
    value, said = NO_TEXT[label]
    design = _one(kind=token, family="DAT", **{field: value})
    for problem in (_refused(design), _refused(_in_a_box(design))):
        assert problem == [
            f"'n1' gives \"{field}\" as {said}, and no build writes it there: the text of a "
            f"DAT goes in \"content\" as one string, the rows of a table in \"rows\" as a "
            f"list of rows."]


@NO_TEXT_VALUES
@pytest.mark.parametrize("token,role,kind,field", HELPER_FIELDS)
def test_the_text_of_a_helper_dat_is_text(token, role, kind, field, label):
    value, said = NO_TEXT[label]
    how = "one string" if kind == "text" else "a list of rows"
    assert _refused(_one(kind=token, family=token.partition(":")[0], **{field: value})) == [
        f"'n1' gives the text of its {role} DAT in \"{field}\" as {said}: no build writes it. "
        f"Give it as {how}."]


@NO_TEXT_VALUES
def test_a_node_with_no_dat_for_it_says_so(label):
    """``"text": 5`` on a Text TOP is the value of a parameter, given in the wrong place."""
    value, said = NO_TEXT[label]
    problem, = _refused(_one(kind="text", text=value))
    assert problem.startswith(f"'n1' carries {said} in \"text\", and a TOP:text has no DAT ")
    assert problem.endswith("if it is the value of a parameter, give it under \"parameters\".")


@BOTH_MODES
@pytest.mark.parametrize("value", [5, 0, True])
@pytest.mark.parametrize("token,field", [("DAT:text", "text"), ("DAT:table", "rows"),
                                         ("TOP:glsl", "pixel_shader"), ("POP:glsl", "shader"),
                                         ("TOP:text", "text")])
def test_no_builder_ends_in_a_python_error(tmp_path, token, field, value, mode):
    design = _one(kind=token, family=token.partition(":")[0], **{field: value})
    assert _refused_by_the_builder(tmp_path, design, mode) == _refused(design)[0]


@pytest.mark.parametrize("value", [None, "", "  ", [], {}, False])
@pytest.mark.parametrize("token,field", [("DAT:text", "text"), ("DAT:table", "rows"),
                                         ("TOP:glsl", "pixel_shader"), ("TOP:noise", "text")])
def test_a_field_with_nothing_in_it_is_not_given(token, field, value):
    design = _one(kind=token, family=token.partition(":")[0], **{field: value})
    assert len(_converted(design).operators) == 1


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("token,name,field", [
    ("TOP:glsl", "glsl1", "compute"), ("TOP:script", "script1", "callbacks"),
    ("TOP:noise", "noise1", "text"), ("DAT:text", "text1", "text")])
def test_false_says_that_there_is_none(server, tmp_path, monkeypatch, token, name, field, mode):
    """The files are those of the design without the field."""
    kind = {"kind": token, "family": token.partition(":")[0], "name": name}
    text = {"shader": "void main() {}"} if token == "TOP:glsl" else {}
    out = []
    for i, given in enumerate(({field: False}, {})):
        verdict, answer, files = _through_the_tools(
            server, monkeypatch, tmp_path / str(i), _one(**kind, **text, **given), mode)
        assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
        out.append((verdict["warnings"], answer.get("warnings"), files))
    assert out[0] == out[1]


def test_false_does_not_hide_the_text_beside_it():
    assert len(_converted(_one(kind="glsl", shader=False, pixel="void main() {}")).operators) == 1


@pytest.mark.parametrize("first,second", [("text", "content"), ("content", "text"),
                                          ("script", "content")])
def test_a_text_beside_a_number_is_not_called_unwritable(first, second):
    """The number hid the text: the refusal said that no build writes a DAT's text in
    "content". The two fields are one text given twice."""
    problem, = _refused(_one(kind="text", family="DAT", **{first: 5, second: "abc"}))
    assert problem == (f"'n1' gives one text twice, in \"{second}\" and in \"{first}\", with "
                       f"two contents: only \"{second}\" would be built. Give it once.")


def test_an_empty_text_does_not_hide_the_number():
    problem, = _refused(_one(kind="glsl", shader="  ", pixel=5))
    assert problem.startswith("'n1' gives the text of its pixel DAT in \"pixel\" as a number")


def test_the_same_for_a_shader_beside_a_number():
    problem, = _refused(_one(kind="glsl", shader=0, pixel="void main() {}"))
    assert problem.startswith("'n1' gives one text twice, in \"pixel\" and in \"shader\"")


REFUSED_BY_BOTH = {
    **{f"list, {k}": PLACES["parameters"](*v[:2]) for k, v in TOO_MANY.items()},
    **{f"{field} of a {token} is {value!r}": _one(
        kind=token, family=token.partition(":")[0], **{field: value})
       for token, field in (("DAT:text", "text"), ("DAT:text", "content"), ("DAT:text", "script"),
                            ("DAT:table", "rows"), ("TOP:glsl", "pixel_shader"),
                            ("TOP:glsl", "compute"), ("MAT:glsl", "vertex"), ("POP:glsl", "shader"),
                            ("TOP:script", "callbacks"), ("TOP:ramp", "keys"))
       for value in (5, 1.5, 0, True)},
    "a shader in an object": _one(kind="glsl", shader={"code": "void main() {}"}),
}


@pytest.mark.requires_kb
@BOTH_MODES
@pytest.mark.parametrize("label", list(REFUSED_BY_BOTH))
def test_both_tools_refuse_in_one_sentence(server, tmp_path, monkeypatch, label, mode):
    verdict, answer, files = _through_the_tools(
        server, monkeypatch, tmp_path / "out", REFUSED_BY_BOTH[label], mode)
    assert verdict["valid"] is False
    said, = [e["message"] for e in verdict["errors"]]
    assert answer["status"] == "ERROR" and answer["message"] == said, answer
    assert files == {}


@pytest.mark.requires_kb
@BOTH_MODES
def test_the_number_as_a_text_is_written(server, tmp_path, monkeypatch, mode):
    verdict, answer, files = _through_the_tools(
        server, monkeypatch, tmp_path / "out", _one(kind="text", family="DAT", text="5"), mode)
    assert verdict["valid"] is True and answer["status"] == "SUCCESS", (verdict, answer)
    assert next(v for k, v in files.items() if k.endswith("n1.text")).endswith(b"5")
