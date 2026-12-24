"""get_operator_info answers with TouchDesigner's Python classes (ticket 224), without the KB.

The class records of KB/operators.json repeat everything a class inherits; the answer gives
what a class adds and names the classes above it. The names: an operator keeps its name, a
guide page worth reading keeps its name, and both point at the class; 'class:X' forces the
class. On the real records: test_kb_answers_from_everything_it_holds.py.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "MCP" / "server_core"))

import guide_pages as gp  # noqa: E402
import mcp_server as srv  # noqa: E402
import python_classes as pcs  # noqa: E402

BUDGET = 24 * 1024


def _m(name, kind="None", text="Does it."):
    return {"name": name, "return_type": kind, "read_only": False, "description": text}


OP = [_m("name", "str", "Get or set the operator name ."), _m("nodeX", "int", "The x."),
      _m("unstore(*keys)")]
OPS = _m("ops(pattern1, pattern2..)", "list", "Operators that match.")
TOP = [_m("sample(x=None)", "tuple", "One pixel."), _m("save(filepath)", "str", "Save the image.")]
OP_ON_A_CHILD = OP[:2] + [_m("unstore(keys1, keys2..)")]


def _class(name, members, text=None, file=None):
    return {"type": "class", "name": name, "file": file or f"{name}_Class.htm",
            "description": text or f"The {name} class .", "members": members,
            "methods": [{"name": "left", "signature": "left()"}]}


def _child(name, members=(), family="TOP"):
    return _class(name, [*members, *TOP, OPS, *OP_ON_A_CHILD],
                  f"This class inherits from the {family} class . It references a {name} .")


RECORDS = [
    _class("OP", OP), _class("TOP", TOP + OP),
    _child("noiseTOP"), _child("levelTOP"),
    _child("scriptTOP", [_m("copyNumpyArray(numpyArray)", "None", "Copy an array.")]),
    _class("nvidiaflexTOP", [], "This class inherits from the TOP class .", "FlexTOP_Class.htm"),
    _class("Matrix", [_m("vals", "float", "The set of Matrix values."),
                      _m("insert(block\xa0: Matrix)", "Matrix", "A &#8594; B , then C .")]),
    _class("Channel", [_m("vals", "list", "Every value.")]),
    _class("Dependency", [_m("val", "Any", "The value.")]),
    _class("Project", [_m("name", "str", "The file name.")]),
    _class("Vector", [], "A vector ."),
    _class("Undo", []), _class("Preferences", []),
    _class("Long", [_m(f"member{i}()", "None", "word " * 40) for i in range(300)]),
]
PAGES = [{"type": "concept", "name": n, "file": f"{n}.htm", "full_content": "text " * 20,
          "sections": [{"title": "Main", "content": "text " * 20}]}
         for n in ("Channel", "Dependency", "Undo", "Books")] + [
    {"type": "concept", "name": n, "file": f"{n}.htm", "full_content": "Redirect to:",
     "sections": [{"title": "Main Content", "content": "Redirect to:"}]}
    for n in ("Preferences",)]
STUBS = {"pages": {f"{n}.htm": {"page": n, "use": u, "when": "w", "stub": f"{n} stub."}
                   for n, u in (("Channel", "not useful"), ("Dependency", "useful"),
                                ("Undo", "not useful"), ("Books", "useful"))}}
OPERATORS = {"noise top": ("Noise TOP", "noiseTOP"), "script top": ("Script TOP", "scriptTOP"),
             "project": ("Project SOP", "projectSOP"), "new top": ("New TOP", "newTOP")}


class _FakeGraph:
    nodes = ["x"]
    guide_records = PAGES
    class_records = pcs.light_records(RECORDS)

    def get_operator_info(self, name):
        if name == "Sequence":             # a name only the examples hold: no documentation
            return {"name": name, "family": "SOP", "has_wiki_docs": False,
                    "has_enriched": False}
        found = OPERATORS.get(name.lower())
        return found and {"name": found[0], "family": found[0].split()[-1], "op_type": found[1],
                          "summary": "An operator.", "wiki_parameters": {}}


@pytest.fixture(autouse=True)
def fake_kb(monkeypatch, tmp_path):
    stubs = tmp_path / "guide_stubs.json"
    stubs.write_text(json.dumps(STUBS), encoding="utf-8")
    monkeypatch.setattr(gp, "STUBS_PATH", stubs)
    monkeypatch.setattr(gp, "SUPPL_DIR", None)
    monkeypatch.setattr(srv, "_GUIDE_PAGES", None)
    monkeypatch.setattr(srv, "_PYTHON_CLASSES", None)
    monkeypatch.setattr(srv, "_KB_STATUS", "ready")
    monkeypatch.setattr(srv, "knowledge_graph", _FakeGraph())


def _text(name, **args):
    text = asyncio.run(srv.call_tool("get_operator_info", {"operator_name": name, **args}))[0].text
    assert len(text.encode("utf-8")) < BUDGET
    return text


def _ask(name, **args):
    return json.loads(_text(name, **args))


def _run(answer_text):
    """Run the call an answer spells, nothing added."""
    call = re.search(r"get_operator_info\((.*?)\)", answer_text).group(1)
    args = eval(f"dict({call})")
    return _ask(args.pop("operator_name"), **args)


# --- the answer -------------------------------------------------------------------
@pytest.mark.parametrize("asked", ["Matrix", "matrix", "Matrix Class", "matrix class",
                                   "Matrix_Class", "tdu.Matrix", "TDU.Matrix", "class:Matrix",
                                   "Class: Matrix"])
def test_every_spelling_of_a_class(asked):
    assert _ask(asked) == {
        "found": True, "python_class": "Matrix", "description": "The Matrix class.",
        "incomplete": (
            "Not the whole class: the knowledge base's record leaves out its read-only members "
            "(owner, path and width are such names). With TouchDesigner open, "
            "get_td_class_details(class_name='Matrix') or "
            "get_td_module_help(target='tdu.Matrix', mode='full') reads the class itself."),
        "members": {"vals": "float: The set of Matrix values.",
                    "insert(block: Matrix)": "Matrix: A \u2192 B, then C."}}


def test_every_answer_made_from_a_record_says_that_it_is_not_the_whole_class():
    told = ("Not the whole class: the knowledge base's record leaves out its read-only members "
            "(owner, path and width are such names). With TouchDesigner open, "
            "get_td_class_details(class_name='%s') reads the class itself.")
    for name in ("Channel", "TOP", "noiseTOP", "scriptTOP", "Undo", "OP"):
        assert _ask(f"class:{name}")["incomplete"] == told % name
        assert _ask(f"class:{name}", compact=False)["incomplete"] == told % name
    d = _ask("class:Long", compact=False, part=2)             # and in every part
    assert d["_part"]["part"] == 2 and d["results"]["incomplete"] == told % "Long"


def test_what_a_class_adds_is_told_from_what_it_inherits():
    d = _ask("class:scriptTOP")
    assert d["inherits"] == ["TOP", "OP"]
    assert d["members"] == {"copyNumpyArray(numpyArray)": "None: Copy an array."}
    assert _run(d["_note"])["python_class"] == "TOP"
    d = _ask("class:noiseTOP")
    assert d["members"] == {} and d["_note"].startswith(
        "The record adds no member to those of TOP and OP.")


def test_what_most_children_hold_is_the_parents_though_its_page_leaves_it_out():
    """`ops` stands on the page of every TOP and not on that of the TOP class; `save`, which
    each family has in its own way, stays TOP's."""
    assert list(_ask("class:TOP")["members"]) == ["sample(x=None)", "save(filepath)",
                                                 "ops(pattern1, pattern2..)"]


def test_the_whole_class_names_where_each_member_is_from():
    members = _ask("class:scriptTOP", compact=False)["members"]
    origin = {m["name"]: m.get("from") for m in members}
    assert origin == {
        "copyNumpyArray(numpyArray)": None, "sample(x=None)": "TOP", "save(filepath)": "TOP",
        "ops(pattern1, pattern2..)": "TOP", "name": "OP", "nodeX": "OP",
        "unstore(keys1, keys2..)": "OP"}            # as the class itself writes it
    assert members[0] == {"name": "copyNumpyArray(numpyArray)", "type": "None",
                          "text": "Copy an array."}


def test_a_long_class_comes_in_parts_of_whole_members():
    d = _ask("class:Long", compact=False)
    names, seen = [], 0
    while True:
        meta, seen = d["_part"], seen + 1
        assert meta["part"] == seen
        assert d["results"]["python_class"] == "Long"
        names += [m["name"] for m in d["results"]["members"]]
        if not meta["next"]:
            break
        d = _run(meta["next"])
    assert seen == meta["of"] > 1
    assert names == [f"member{i}()" for i in range(300)]
    assert _text("class:Long", compact=False, part=99).startswith("ERROR: part 99 out of range")


def test_a_class_whose_record_has_no_member_says_so():
    d = _ask("Vector")
    assert d["description"] == "A vector." and d["members"] == {}
    assert d["_note"] == "The record names no member of this class."


# --- whose name it is --------------------------------------------------------------------
def test_an_operator_keeps_its_name_and_points_at_the_class():
    d = _ask("Project")
    assert d["family"] == "SOP" and _run(d["python_class"])["python_class"] == "Project"
    d = _ask("Script TOP")
    assert "with 1 recorded member of its own" in d["python_class"]
    assert _run(d["python_class"])["python_class"] == "scriptTOP"
    assert _run(_ask("Noise TOP")["python_class"])["python_class"] == "TOP"
    assert "python_class" not in _ask("New TOP")            # the KB has no record of it
    assert _run(_ask("Script TOP", compact=False)["python_class"])["python_class"] == "scriptTOP"


def test_a_guide_page_keeps_its_name_and_points_at_the_class():
    """Whatever the page is marked: 'Channel' and 'Undo' are not useful, 'Preferences' is a
    redirect without text."""
    for name in ("Dependency", "Channel", "Undo", "Preferences"):
        d = _ask(name)
        assert d["page"] == name and _run(d["python_class"])["python_class"] == name
        assert _ask(f"{name} Class")["python_class"] == name
    assert "Channel" in _ask("Channel Class")["guide_page"]
    assert "python_class" not in _ask("Books")


def test_a_name_without_documentation_is_no_operator_when_a_class_has_it(monkeypatch):
    monkeypatch.setattr(_FakeGraph, "class_records",
                        pcs.light_records([_class("Sequence", [_m("numBlocks", "int", "How many.")])]))
    d = _ask("Sequence")
    assert d["members"] == {"numBlocks": "int: How many."} and "family" not in d


def test_a_miss_names_near_classes_and_the_class_of_the_family():
    d = _ask("Matrx")
    assert d["found"] is False and d["class_suggestions"] == ["Matrix"]
    for asked in ("New TOP Class", "class:newTOP"):
        d = _ask(asked)
        assert d["found"] is False and _run(d["message"])["python_class"] == "TOP"
    assert _ask("class:Nope")["message"] == "No Python class named 'Nope'."


def test_the_name_of_the_page_finds_a_class_too():
    assert _ask("flexTOP Class")["python_class"] == "nvidiaflexTOP"


def test_a_graph_without_class_records_answers_as_before(monkeypatch):
    monkeypatch.delattr(_FakeGraph, "class_records")
    assert _ask("Vector")["found"] is False and _ask("class:Matrix")["found"] is False
    assert "python_class" not in _ask("Noise TOP") and _ask("Channel")["page"] == "Channel"


def test_each_member_is_kept_once():
    """34,143 members of the real records are 750 different ones."""
    by = {r[0]: r[3] for r in pcs.light_records(RECORDS)}
    assert by["noiseTOP"][0] is by["levelTOP"][0]
    assert pcs.light_records(None) == [] == pcs.light_records([{"name": ""}, 7])
