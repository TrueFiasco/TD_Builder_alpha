"""KB edits 5, 8, 12 and the graph side of 6 and 7.

HERMETIC (except the two tests at the end, which skip without an installed
TouchDesigner): hand-made type files, snippets and graphs in temporary
folders. No KB, no ML deps, nothing read from the main tree.

  * edit 5  -- Python facts read from TouchDesigner's own type files with
               `ast`, three topics only, one compact chunk per (class, member),
               no member twice;
  * edit 12 -- two authored python_pattern rules;
  * edit 8  -- OPSnippet examples read again with the operators inside
               components, fed to the chunks and to the graph alike;
  * edits 6/7 -- retired operators lose their graph node, kept old ones carry
               `lifecycle` / `successor` and leave the family listings.
"""
from __future__ import annotations

import json
import re
import struct
import sys
import threading
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build"), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

import common as C  # noqa: E402
import ingest_examples  # noqa: E402
import ingest_python  # noqa: E402
import opsnippets  # noqa: E402
import rebuild_graph  # noqa: E402
import td_stubs  # noqa: E402


# --- edit 5: type files --------------------------------------------------------

_PAR = '''
class Par:
\t"""A parameter."""
\tbindExpr : str
\t"""
\tAn expression for the bound object.
\t### Example:
\t```\tp.bindExpr = "op('a').par.b"
\t```
\t"""
\tbindMaster : OP
\t"""The bound object."""
\tbindReferences : list
\t"""What binds here."""
\tmenuIndex : int
\t"""The chosen entry's number."""
\tmenuNames : list
\t"""Entry names."""
\tmenuLabels : list
\t"""Entry labels."""
\tmode : ParMode
\t"""
\tThe mode.
\t### Example:
\t```\top('a').par.b.mode = ParMode.EXPRESSION
\t```
\tOne of `ParMode.CONSTANT`, `ParMode.EXPRESSION`, `ParMode.EXPORT`, `ParMode.BIND`.
\t"""
\texpr : str
\t"""The expression."""
\tval : Any
\t"""The constant value."""
\tdef eval(self):
\t\t"""The value now."""
\tdef copy(self, Par):
\t\t"""
\t\tNo Wiki Entry
\t\t"""
'''

_PAGE = '''
class Page:
\tdef appendFloat(self, name, label=None, size=1) -> ParGroup:
\t\t"""
\t\tMake a float. Returns the group.
\t\t### Arguments:
\t\t* name - The name of it.
\t\t* label - The label of it.
\t\t* size - How many values. More words here.
\t\t"""
\tdef appendMenu(self, name, label=None) -> ParGroup:
\t\t"""
\t\tMake a menu.
\t\t### Arguments:
\t\t* name - The name of it.
\t\t* label - The label of it.
\t\t"""
\tdef appendToggle(self, name, label=None) -> ParGroup:
\t\t"""
\t\tMake a toggle.
\t\t### Arguments:
\t\t* name - The name of it.
\t\t* label - The label of it.
\t\t"""
'''

_COMP = '''
class COMP(OP):
\tdef appendCustomPage(self, name) -> Page:
\t\t"""
\t\tAdd a custom page.
\t\t### Example:
\t\t```\tpage = op('base1').appendCustomPage('A')
\t\t```
\t\t"""
'''

_TOPICS = {"mode": {"Par": ["mode", "expr", "val", "eval"]},
           "bind": {"Par": ["bindExpr", "bindMaster"]},
           "custom": {"COMP": ["appendCustomPage"], "Page": ["append*"],
                      "Par": ["menuNames"]}}


@pytest.fixture
def td_root(tmp_path, monkeypatch):
    root = tmp_path / "TD"
    for cls, text in (("Par", _PAR), ("Page", _PAGE), ("COMP", _COMP)):
        f = td_stubs.stub_root(root) / td_stubs.STUB_FILES[cls]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    monkeypatch.setattr(td_stubs, "TOPICS", _TOPICS)
    return root


def test_type_files_are_read_not_run(td_root):
    m = td_stubs.load(td_root)
    assert m["Par"]["bindExpr"]["kind"] == "attr"
    assert m["Par"]["eval"]["kind"] == "method" and m["Par"]["eval"]["sig"] == "()"
    assert "copy" not in m["Par"], "a member without a description is left out"
    assert m["Page"]["appendFloat"]["sig"] == "(name, label=None, size=1) -> ParGroup"
    assert td_stubs.parmode_values(m["Par"]) == ["CONSTANT", "EXPRESSION", "EXPORT", "BIND"]


def test_only_the_named_topics_and_a_renamed_member_stops(td_root, monkeypatch):
    m = td_stubs.load(td_root)
    picked = td_stubs.select(m)
    assert ("custom", "Page", "appendToggle") in picked     # append* = every append
    assert not any(mm == "menuIndex" for _, _, mm in picked)  # not in a topic
    monkeypatch.setitem(td_stubs.TOPICS, "bind", {"Par": ["bindExpression"]})
    with pytest.raises(RuntimeError, match="bindExpression"):
        td_stubs.select(m)


def test_compact_chunk_keeps_example_drops_repeated_arguments(td_root):
    m = td_stubs.load(td_root)
    picked = td_stubs.select(m)
    boiler = td_stubs.boilerplate_args(m, picked)
    assert "name - The name of it." in boiler
    t = td_stubs.compact_text("Page_Class", "appendFloat", m["Page"]["appendFloat"], boiler)
    assert t.startswith("Page_Class.appendFloat(name, label=None, size=1) -> ParGroup — Make a float.")
    assert "Arguments: size - How many values." in t and "name - " not in t
    t = td_stubs.compact_text("Par_Class", "bindExpr", m["Par"]["bindExpr"], boiler)
    assert t.endswith("Example: p.bindExpr = \"op('a').par.b\"")


def test_a_missing_type_file_stops_the_build(tmp_path):
    with pytest.raises(RuntimeError, match="type file missing"):
        td_stubs.load(tmp_path / "noTD")


def _haiku(tmp_path, monkeypatch, patterns=None):
    h = tmp_path / "haiku"
    h.mkdir()
    (h / "base_class_semantics.yaml").write_text(
        'Par_Class.mode: "old digest text"\nCHOP_Class.numChans: "count"\n', encoding="utf-8")
    (h / "class_semantic_descriptions.yaml").write_text(
        "COMP:\n  appendCustomPage: old page text\nPar_Class:\n  eval: old eval\n",
        encoding="utf-8")
    (h / "python_patterns_semantics.yaml").write_text(
        patterns or 'store_fetch:\n  description: "Store values."\n  code: "me.store(1, 2)"\n',
        encoding="utf-8")
    # The build stops if a callback it corrects is not in the corpus.
    (h / "python_callbacks_semantics.yaml").write_text(
        "".join(f"{nm}: {{description: Fires.}}\n" for nm in ingest_python.CALLBACK_FIXES), encoding="utf-8")
    monkeypatch.setattr(C, "HAIKU", h)


def test_python_rows_replace_never_duplicate(td_root, tmp_path, monkeypatch):
    _haiku(tmp_path, monkeypatch)
    rows = ingest_python.build(None, td_root=td_root)
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    pairs = [(r["meta"]["class"], r["meta"]["method"]) for r in rows
             if r["chunk_type"] == "class_method"]
    assert len(pairs) == len(set(pairs))
    by = {r["id"]: r for r in rows}
    mode = by["pym:par_class:mode"]
    assert "old digest" not in mode["text"] and mode["meta"]["topic"] == "mode"
    assert by["pym:comp:appendcustompage"]["meta"]["class"] == "COMP", "digest's spelling kept"
    assert by["pym:page_class:appendtoggle"]["meta"]["source"] == "td_type_file"
    assert by["pym:chop_class:numchans"]["text"] == "CHOP_Class.numChans — count"
    assert "ParMode.CONSTANT, ParMode.EXPRESSION, ParMode.EXPORT, ParMode.BIND" in \
        by["pym:parmode:values"]["text"]
    for nm in ("par_mode_switch", "par_bind", "custom_parameters",
               "bind_to_menu_parameter", "script_chop_store_on_callbacks_dat"):
        assert by[f"pyp:{nm}"]["chunk_type"] == "python_pattern"
    assert by["pyp:store_fetch"]["text"].startswith("Python pattern 'store_fetch'")


def test_authored_pattern_with_an_unknown_name_stops(td_root, tmp_path, monkeypatch):
    _haiku(tmp_path, monkeypatch)
    bad = [dict(ingest_python.AUTHORED_PATTERNS[0], requires=[("Par", "bindExpresion")])]
    monkeypatch.setattr(ingest_python, "AUTHORED_PATTERNS", bad)
    with pytest.raises(RuntimeError, match="bindExpresion"):
        ingest_python.build(None, td_root=td_root)


def test_authored_patterns_name_only_what_they_declare():
    """Every API name an authored pattern's code uses is declared, so the
    build-time check covers it (the rest are parameter / operator names)."""
    # parameter / operator names, OP.store / OP.fetch (rule b), and
    # absTime.frame from Derivative's own Par.expr example
    not_api = {"par", "tx", "Size", "Mode", "index", "store", "fetch", "frame"}
    for pat in ingest_python.AUTHORED_PATTERNS:
        used = set(re.findall(r"\.([A-Za-z_]\w*)", pat["code"]))
        declared = {m for _, m in pat["requires"]}
        assert used <= declared | not_api, (pat["name"], used - declared - not_api)


def test_the_two_rules_say_what_was_checked():
    by = {p["name"]: p for p in ingest_python.AUTHORED_PATTERNS}
    bind = by["bind_to_menu_parameter"]
    assert "bindExpr = \"op('ctl').par.Mode\"" in bind["code"]
    assert "menuIndex fails" in bind["description"]
    store = by["script_chop_store_on_callbacks_dat"]
    assert "me.store" in store["code"] and "cook" in store["description"]


# --- edit 8: OPSnippets ------------------------------------------------------------

def _td_text(s: str) -> bytes:
    """The Text DAT file format toe_builder_bridge._write_binary_text writes."""
    b = s.encode("utf-8")
    return b"2\n*" + struct.pack(">5I", 1, 1, 1, 1, 2) + struct.pack(">I", len(b)) + b


def test_text_dat_files_decode():
    assert opsnippets.decode_td_text(_td_text("void main() {}\n")) == "void main() {}\n"
    assert opsnippets.decode_td_text(b"plain") is None
    assert opsnippets.decode_td_text(_td_text("abc")[:-1]) is None


def _snippet_ops():
    R = "/glslPOP/example1"
    return [
        {"path": "/glslPOP", "type": "COMP:base", "parameters": {}},
        {"path": R, "type": "COMP:base", "parameters": {"Title": "x"}},
        {"path": f"{R}/readMe", "type": "DAT:text", "parameters": {}, "text": "Read me."},
        {"path": f"{R}/Inner", "type": "COMP:base", "parameters": {}},
        {"path": f"{R}/Inner/glsl1", "type": "POP:glsl",
         "parameters": {"computedat": "glsl1_compute", "pageindex": "3",
                        "outputattrs": "P Color", "npasses": "4", "file": "",
                        "comment": '"as it is"'}},
        {"path": f"{R}/Inner/glsl1_compute", "type": "DAT:text",
         "parameters": {"language": "glsl"}, "text": "void main() {}"},
        {"path": f"{R}/Inner/grid1", "type": "POP:grid", "parameters": {"cols": "2.5"}},
        {"path": f"{R}/annotate1", "type": "COMP:annotate", "parameters": {}},
        {"path": f"{R}/annotate1/annotation", "type": "COMP:container", "parameters": {}},
        {"path": f"{R}/viewer", "type": "COMP:container",
         "parameters": {"clone": "/xopViewer", "Pop": "glsl1"}},
        {"path": f"{R}/viewer/inside", "type": "TOP:null", "parameters": {}},
        {"path": "/glslPOP/example2/noise1", "type": "POP:noise", "parameters": {}},
    ]


def _snippet_conns():
    R = "/glslPOP/example1"
    return [(f"{R}/Inner/grid1", f"{R}/Inner/glsl1", 0),
            (f"{R}/annotate1/annotation", f"{R}/Inner/glsl1", 1),   # into a dropped op
            ("/glslPOP/example2/noise1", f"{R}/Inner/glsl1", 1)]    # across examples


def test_examples_include_operators_inside_components():
    exs = opsnippets.examples_from_ops(_snippet_ops(), _snippet_conns(), primary="POP:glsl")
    assert [e["name"] for e in exs] == ["example1", "example2"]
    ex = exs[0]
    names = [o["name"] for o in ex["operators"]]
    assert names == ["Inner", "Inner/glsl1", "Inner/glsl1_compute", "Inner/grid1",
                     "readMe", "viewer"], "annotate + its insides and the clone's insides left out"
    glsl = next(o for o in ex["operators"] if o["name"] == "Inner/glsl1")
    assert glsl["parameters"] == {"computedat": "glsl1_compute", "outputattrs": "P Color",
                                  "npasses": 4, "comment": '"as it is"'}, \
        "numbers typed, pageindex/empty dropped, quotation marks of the text itself kept"
    assert next(o for o in ex["operators"] if o["name"] == "Inner/grid1")["parameters"] == {"cols": 2.5}
    assert next(o for o in ex["operators"]
                if o["name"] == "Inner/glsl1_compute")["text"] == "void main() {}"
    assert ex["connections"] == [{"from": "Inner/grid1", "to": "Inner/glsl1", "to_input": "0"}]
    assert ex["network_pattern"]["operator_count"] == 6
    assert ex["network_pattern"]["operator_types"]["POP:glsl"] == 1
    assert opsnippets.readme_text(ex) == "Read me."


def test_budget_shortens_text_with_a_mark_and_keeps_own_parameters(monkeypatch):
    ops = _snippet_ops()
    ops[5]["text"] = "x" * 5000
    ops[6]["parameters"] = {f"p{i}": str(i) for i in range(40)}
    monkeypatch.setattr(opsnippets, "EXAMPLE_BUDGET", 1500)
    ex = opsnippets.examples_from_ops(ops, _snippet_conns(), primary="POP:glsl")[0]
    by = {o["name"]: o for o in ex["operators"]}
    assert "[shortened: " in by["Inner/glsl1_compute"]["text"]
    assert len(by["Inner/grid1"]["parameters"]) < 40, "other operators thinned"
    assert len(by["Inner/glsl1"]["parameters"]) == 4, "the example's own operator kept whole"
    assert len(ex["operators"]) == 6 and len(ex["connections"]) == 1, "never cut"


def test_an_example_that_cannot_fit_is_kept_whole(monkeypatch):
    ops = _snippet_ops()
    ops[5]["text"] = "y" * 1500
    ops[6]["parameters"] = {f"p{i}": str(i) for i in range(40)}
    monkeypatch.setattr(opsnippets, "EXAMPLE_BUDGET", 10)
    ex = opsnippets.examples_from_ops(ops, _snippet_conns(), primary="POP:glsl")[0]
    by = {o["name"]: o for o in ex["operators"]}
    assert by["Inner/glsl1_compute"]["text"] == "y" * 1500
    assert len(by["Inner/grid1"]["parameters"]) == 40


def test_install_root_comes_from_the_census(tmp_path):
    c = tmp_path / "td_census.json"
    c.write_text(json.dumps({"td_install_root": "X:/TD"}), encoding="utf-8")
    assert opsnippets.td_install_root(c) == Path("X:/TD")
    assert opsnippets.input_paths(c)[0] == Path(
        "X:/TD/Samples/Learn/OPSnippets/Snippets/POP/feedbackPOP.tox")
    c.write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="td_install_root"):
        opsnippets.td_install_root(c)
    assert opsnippets.input_paths(c) == []


def test_a_missing_snippet_stops_the_build(tmp_path):
    with pytest.raises(RuntimeError, match="OPSnippet missing"):
        opsnippets.capture("glslPOP", tmp_path, tmp_path)


@pytest.fixture
def read_with(monkeypatch):
    """``read_with(capture)`` -> what recaptured() makes of the four snippets with
    ``capture`` in the place of the real one."""
    monkeypatch.setattr(opsnippets, "_CACHE", {})
    monkeypatch.setattr(opsnippets, "td_install_root", lambda _census: Path("X:/TD"))

    def read(capture):
        monkeypatch.setattr(opsnippets, "capture", capture)
        return opsnippets.recaptured()
    return read


def test_the_snippets_are_read_side_by_side(read_with):
    """Each in an empty folder of its own, which is gone afterwards (ticket 178)."""
    all_at_once, folders = threading.Barrier(len(opsnippets.RECAPTURE), timeout=60), []

    def capture(optype, root, work):
        assert root == Path("X:/TD") and list(work.iterdir()) == []
        folders.append(work)
        (work / optype).write_text("unpacked", encoding="utf-8")
        all_at_once.wait()          # one after another, the first would wait for good
        return [optype]

    got = read_with(capture)
    assert list(got.items()) == [(t, [t]) for t in ("feedbackPOP", "glslPOP", "neighborPOP",
                                                    "textDAT")]
    assert len(set(folders)) == 4 and not [f for f in folders if f.exists()]
    assert opsnippets.recaptured() == got and len(folders) == 4, "read once per process"


def test_one_snippet_that_cannot_be_read_stops_the_build(read_with):
    def capture(optype, _root, _work):
        if optype == "neighborPOP":
            raise RuntimeError("OPSnippet missing: neighborPOP.tox")
        return [optype]
    with pytest.raises(RuntimeError, match="neighborPOP.tox"):
        read_with(capture)
    assert opsnippets._CACHE == {}, "the next call reads all four again"


_FRESH = {"glslPOP": opsnippets.examples_from_ops(_snippet_ops(), _snippet_conns(),
                                                  primary="POP:glsl")}


def test_chunks_use_the_recaptured_examples(tmp_path, monkeypatch):
    sn = tmp_path / "snippets"
    (sn / "semantic").mkdir(parents=True)
    (sn / "index.tsv").write_text("relpath\ttext\n", encoding="utf-8")
    (sn / "semantic" / "glslPOP_semantic.json").write_text(json.dumps({
        "operator_type": "glslPOP", "examples": [{"name": "example1", "operators": [
            {"name": "RayQuery", "type": "COMP:base"}]}]}), encoding="utf-8")
    (sn / "semantic" / "noiseTOP_semantic.json").write_text(json.dumps({
        "operator_type": "noiseTOP", "examples": [{"name": "example1", "operators": [
            {"name": "noise1", "type": "TOP:noise"}]}]}), encoding="utf-8")
    monkeypatch.setattr(C, "SNIPPETS", sn)
    idn = types.SimpleNamespace(by_pyclass={})
    rows = {r["meta"]["example_id"]: r for r in ingest_examples.build(idn, fresh=_FRESH)}
    assert "POP:glsl" in rows["glslPOP/example1"]["text"]
    assert "COMP:base" in rows["glslPOP/example1"]["text"]
    assert "Network: TOP:noise." in rows["noiseTOP/example1"]["text"], "others as before"


# --- graph: recaptured examples + lifecycle -----------------------------------

def _graph():
    eid = "POP/glslPOP/example1"
    nodes = {
        "op:POP/glslPOP": {"type": "Operator", "id": "op:POP/glslPOP", "name": "glslPOP",
                           "family": "POP"},
        f"ex:{eid}": {"type": "ExampleNetwork", "id": f"ex:{eid}", "example_id": eid,
                      "operator_type": "POP/glslPOP", "example_name": "example1",
                      "text_explanation": "", "operators": [], "connections": [],
                      "network_pattern": {}, "is_useful": False},
        f"inst:{eid}/old": {"type": "OperatorInstance", "id": f"inst:{eid}/old",
                            "operator_type": "COMP:base", "in_example": eid},
        f"param:inst:{eid}/old/x": {"type": "ParameterConfig", "id": f"param:inst:{eid}/old/x",
                                    "operator_instance": f"inst:{eid}/old"},
        "op:CHOP/wrnchaiCHOP": {"type": "Operator", "id": "op:CHOP/wrnchaiCHOP",
                                "name": "wrnchaiCHOP", "family": "CHOP",
                                "canonical_name": "wrnchAI CHOP"},
        "op:DAT/webDAT": {"type": "Operator", "id": "op:DAT/webDAT", "name": "webDAT",
                          "family": "DAT"},
        "op:CHOP/noiseCHOP": {"type": "Operator", "id": "op:CHOP/noiseCHOP",
                              "name": "noiseCHOP", "family": "CHOP"},
    }
    edges = [
        {"from": "op:POP/glslPOP", "to": f"ex:{eid}", "type": "DEMONSTRATES"},
        {"from": f"ex:{eid}", "to": f"inst:{eid}/old", "type": "CONTAINS_OPERATOR"},
        {"from": f"inst:{eid}/old", "to": f"param:inst:{eid}/old/x", "type": "HAS_PARAMETER"},
        {"from": "op:CHOP/wrnchaiCHOP", "to": "ex:x", "type": "DEMONSTRATES"},
    ]
    return nodes, edges


def test_graph_examples_get_the_recaptured_network():
    nodes, edges = _graph()
    st = rebuild_graph.inject_recaptured(nodes, edges, _FRESH)
    ex = nodes["ex:POP/glslPOP/example1"]
    assert ex["is_useful"] and ex["has_network"]
    assert {o["name"] for o in ex["operators"]} >= {"Inner/glsl1", "Inner/grid1"}
    assert ex["text_explanation"] == "Read me."
    assert "inst:POP/glslPOP/example1/old" not in nodes and st["stale_nodes_removed"] == 2
    assert not any("old" in e["to"] or "old" in e["from"] for e in edges)
    inst = nodes["inst:POP/glslPOP/example1/Inner/glsl1"]
    assert inst["operator_type"] == "POP:glsl" and inst["parameters"]["npasses"] == 4
    assert nodes["param:inst:POP/glslPOP/example1/Inner/glsl1/npasses"]["value"] == 4
    assert {"from": "inst:POP/glslPOP/example1/Inner/grid1",
            "to": "inst:POP/glslPOP/example1/Inner/glsl1", "type": "CONNECTS_TO",
            "properties": {"to_input": "0"}} in edges
    assert {(e["from"], e["type"]) for e in edges} >= {("op:POP/glslPOP", "DEMONSTRATES")}
    assert "ex:POP/glslPOP/example2" in nodes and st["examples_created"] == 1


def test_graph_examples_feed_find_operator_examples():
    import enhanced_graph_query as egq_mod
    nodes, edges = _graph()
    rebuild_graph.inject_recaptured(nodes, edges, _FRESH)
    q = egq_mod.EnhancedGraphQuery.__new__(egq_mod.EnhancedGraphQuery)
    q.nodes, q.edges = nodes, edges
    q._build_edge_indices()
    got = q.find_examples_by_operator("glslPOP", family="POP", allow_substring=False)
    assert [e["example_id"] for e in got] == ["POP/glslPOP/example1", "POP/glslPOP/example2"]
    assert got[0]["connection_count"] == 1
    assert q.parameter_census(["POP:glsl"])["instances"] == 1


def _idn(retired=None, ops=()):
    return types.SimpleNamespace(
        census={"CHOP": ["noiseCHOP"], "POP": ["glslPOP"]},
        operators=list(ops), **({"retired": retired} if retired is not None else {}))


def test_retired_nodes_go_kept_old_ones_carry_the_pointer():
    nodes, edges = _graph()
    idn = _idn(retired={("CHOP", "wrnchAI CHOP"), ("CHOP", "Noise CHOP")},
               ops=[{"name": "Web DAT", "family": "DAT", "lifecycle": "deprecated",
                     "successor": "Web Client DAT"}])
    rep = rebuild_graph.apply_lifecycle(nodes, edges, idn)
    assert rep == {"removed": ["op:CHOP/wrnchaiCHOP"], "tagged": ["op:DAT/webDAT"]}
    assert not any(e["from"] == "op:CHOP/wrnchaiCHOP" for e in edges)
    assert "op:CHOP/noiseCHOP" in nodes, "a census operator is never removed"
    assert (nodes["op:DAT/webDAT"]["lifecycle"], nodes["op:DAT/webDAT"]["successor"]) == \
        ("deprecated", "Web Client DAT")


def test_lifecycle_works_before_the_registry_has_retired():
    nodes, edges = _graph()
    rep = rebuild_graph.apply_lifecycle(nodes, edges, _idn())
    assert rep == {"removed": [], "tagged": []}


def test_family_listing_leaves_out_kept_old_operators():
    import unified_graph_query as ugq
    kg = ugq.UnifiedGraphQuery.__new__(ugq.UnifiedGraphQuery)
    kg.wiki_loaded = False
    kg.enhanced_graph_query = types.SimpleNamespace(get_operators_by_family=lambda f: [
        {"name": "forceradialPOP", "family": "POP"},
        {"name": "forcePOP", "family": "POP", "lifecycle": "renamed",
         "successor": "Force Radial POP"}])
    assert [o["name"] for o in kg.get_operators_by_family("POP")] == ["forceradialPOP"]


# --- the real TouchDesigner, when installed -----------------------------------

def _real_root():
    try:
        root = opsnippets.td_install_root(REPO / "eval" / "ground_truth" / "td_census.json")
    except RuntimeError:
        return None
    return root if (root / opsnippets.TOEEXPAND_REL).is_file() else None


@pytest.mark.skipif(_real_root() is None, reason="needs an installed TouchDesigner")
def test_real_type_files_have_every_named_member():
    root = _real_root()
    m = td_stubs.load(root)
    picked = td_stubs.select(m)
    assert len(picked) > 50
    assert td_stubs.parmode_values(m["Par"]) == ["CONSTANT", "EXPRESSION", "EXPORT", "BIND"]
    ingest_python._check_authored(m, set())


@pytest.mark.skipif(_real_root() is None, reason="needs an installed TouchDesigner")
def test_real_snippets_expand_into_networks(monkeypatch):
    # recaptured() expands in the system temp folder, as the build does: the
    # deepest snippet paths do not fit under pytest's longer tmp_path.
    monkeypatch.setattr(opsnippets, "_CACHE", {})
    got = opsnippets.recaptured(REPO / "eval" / "ground_truth" / "td_census.json")
    assert set(got) == set(opsnippets.RECAPTURE)
    for optype, exs in got.items():
        own = opsnippets.primary_type(optype)
        assert any(o["type"] == own for e in exs for o in e["operators"]), optype
        assert all(json.dumps(e) for e in exs)


def test_toeexpand_saying_unable_is_a_failure(tmp_path, monkeypatch):
    root = tmp_path / "TD"
    tox = opsnippets.snippet_tox("textDAT", root)
    tox.parent.mkdir(parents=True)
    tox.write_bytes(b"x")
    (root / opsnippets.TOEEXPAND_REL).parent.mkdir(parents=True)
    (root / opsnippets.TOEEXPAND_REL).write_bytes(b"")

    def fake_run(cmd, cwd, **kw):
        (Path(cwd) / "textDAT.tox.dir").mkdir()
        return types.SimpleNamespace(returncode=0, stderr="",
                                     stdout="Unable to create file 'textDAT/a/b.n'")
    monkeypatch.setattr(opsnippets.subprocess, "run", fake_run)
    work = tmp_path / "w"
    work.mkdir()
    with pytest.raises(RuntimeError, match="could not expand"):
        opsnippets.capture("textDAT", root, work)
