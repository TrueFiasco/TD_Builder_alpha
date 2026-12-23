"""The KB build states only what its sources support.

HERMETIC: temporary folders and hand-built JSON only. No KB, no ML deps, no
real build, nothing read from the main tree.

WHY. Five ways a rebuild used to put things into the KB that its inputs do not
say:
  * a create token made up by stripping `_Class` from a retired operator's
    class (FreeD CHOP -> `freedCHOP`, which TouchDesigner cannot create);
  * no graph node for an operator added since the graph was made, so it stayed
    invisible to list_pop_operators;
  * grouped parameters whose components end in letters (tx/ty/tz,
    resolutionw/h) left as a bare group name;
  * Text DAT examples thrown away because a Text DAT is usually only a helper;
  * a hard-coded TouchDesigner build stamp older than the census it reads.
"""
from __future__ import annotations

import json
import pickle
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import build_kb  # noqa: E402
import common as C  # noqa: E402
import corrections  # noqa: E402
import ingest_examples  # noqa: E402
import rebuild_graph  # noqa: E402

BUILD = "099.2025.32820"
CENSUS_OPS = {"CHOP": ["freedinCHOP", "noiseCHOP"], "POP": ["pointPOP", "textPOP"]}


def _census(ops=CENSUS_OPS, td_build=BUILD) -> dict:
    doc = {"_schema": "td_census/1", "operators": ops,
           "by_family": {f: len(v) for f, v in ops.items()},
           "total_operators": sum(len(v) for v in ops.values())}
    if td_build:
        doc["td_build"] = td_build
    return doc


def _types(ops=CENSUS_OPS, td_build=BUILD) -> dict:
    names = {"freedinCHOP": "FreeD_In_CHOP", "noiseCHOP": "Noise_CHOP",
             "pointPOP": "Point_POP", "textPOP": "Text_POP"}
    return {"operators": {f: [{"name": names.get(t, t), "td_create": t} for t in v]
                          for f, v in ops.items()},
            "provenance": {"td_build": td_build}}


def _param_file(gt: Path, fam: str, name: str, params: dict):
    gt.mkdir(parents=True, exist_ok=True)
    (gt / f"{fam}_{name.replace(' ', '_')}_defaults.json").write_text(
        json.dumps({"operator": name, "family": fam, "parameters": params}), encoding="utf-8")


@pytest.fixture
def ground(tmp_path, monkeypatch):
    """A tiny registry + census + capture, wired into common's paths."""
    reg = {"operators": [
        {"name": "FreeD CHOP", "family": "CHOP", "python_class": "freedCHOP_Class",
         "parameters": []},
        {"name": "Noise CHOP", "family": "CHOP", "python_class": "noiseCHOP_Class",
         "parameters": []},
        {"name": "Point POP", "family": "POP", "python_class": None, "parameters": []},
    ]}
    (tmp_path / "operators.json").write_text(json.dumps(reg), encoding="utf-8")
    (tmp_path / "td_census.json").write_text(json.dumps(_census()), encoding="utf-8")
    (tmp_path / "operator_types.json").write_text(json.dumps(_types()), encoding="utf-8")
    monkeypatch.setattr(C, "REGROUNDED", tmp_path / "operators.json")
    monkeypatch.setattr(C, "GT_CENSUS", tmp_path / "td_census.json")
    monkeypatch.setattr(C, "GT_OPERATOR_TYPES", tmp_path / "operator_types.json")
    monkeypatch.setattr(C, "PARAMS_GT", tmp_path / "params")
    monkeypatch.setattr(C, "GT", tmp_path / "gt")
    # The approved corrections are for the real registry (test_kb_corrections.py).
    no_help = types.SimpleNamespace(param_description=lambda *a: None, summary=lambda *a: None)
    monkeypatch.setattr(C, "load_corrections",
                        lambda *a, **k: ({"td_build": "099.2025.33070"}, {}, no_help))
    return tmp_path


# --- C1: a create token only when the census knows it --------------------------

def test_retired_operator_gets_no_invented_token(ground):
    idn = C.Identity()
    by = {o["name"]: o for o in idn.operators}
    assert idn.n_token(by["FreeD CHOP"]) is None, "freedCHOP is not creatable"
    assert idn.n_token(by["Noise CHOP"]) == "noiseCHOP"
    assert idn.n_token(by["Point POP"]) == "pointPOP"   # by name, class was null


@pytest.mark.parametrize("record", [
    {"summary": "Makes noise. NOTE: a note."},
    {"parameters": [{"code": "amp", "description": "Its help. A rule."}]},
])
@pytest.mark.parametrize("source", ["REGROUNDED", "SHIPPED_KB"])
def test_a_registry_that_already_holds_the_builds_notes_is_refused(ground, monkeypatch,
                                                                   record, source):
    """The build only adds its notes. Over the registry of an earlier build one removed since
    would stay and a reworded one would be there twice (code review of 23 December, 12)."""
    monkeypatch.setattr(C, "OP_SUMMARY_NOTES", {("CHOP", "Noise CHOP"): "NOTE: a note."})
    monkeypatch.setattr(C, "PARAM_RULES", {("CHOP", "Noise CHOP", "amp"): "A rule."})
    path = ground / "operators.json"
    clean = {"name": "Noise CHOP", "family": "CHOP", "python_class": "noiseCHOP_Class",
             "summary": "Makes noise.", "parameters": [{"code": "amp", "description": "Its help."}]}
    monkeypatch.setattr(C, "REGROUNDED", path if source == "REGROUNDED" else ground / "none.json")
    monkeypatch.setattr(C, "SHIPPED_KB", ground)
    path.write_text(json.dumps({"operators": [clean]}), encoding="utf-8")
    assert C.Identity().param_rules_applied == 2
    path.write_text(json.dumps({"operators": [{**clean, **record}]}), encoding="utf-8")
    with pytest.raises(corrections.CorrectionError, match="operators.json already holds 1 "):
        C.Identity()


def test_missing_token_is_listed_and_dropped_from_chunk_meta(ground):
    idn = C.Identity()
    assert [(f, n) for f, n, _ in idn.n_token_missing] == [("CHOP", "FreeD CHOP")]
    o = next(o for o in idn.operators if o["name"] == "FreeD CHOP")
    meta = C.coerce_meta(idn.identity_meta(o))
    assert "n_token" not in meta and meta["python_class"] == "freedCHOP_Class"


# --- C2: every census operator has a graph node --------------------------------

def _graph_nodes():
    return {
        "op:POP/pointPOP": {"type": "Operator", "id": "op:POP/pointPOP",
                            "name": "pointPOP", "family": "POP", "example_count": 2},
        "op:POP/masterPOP": {"type": "Operator", "id": "op:POP/masterPOP",
                             "name": "masterPOP", "family": "POP"},
        "ex:1": {"type": "ExampleNetwork", "operators": []},
    }


def test_new_census_operator_gets_a_node_and_extras_are_kept(ground):
    idn = C.Identity()
    nodes = _graph_nodes()
    rep = rebuild_graph.add_census_operator_nodes(nodes, idn.census, idn)
    assert rep["POP"]["created"] == ["textPOP"]
    assert rep["POP"]["not_in_census"] == ["masterPOP"]
    assert "op:POP/masterPOP" in nodes, "the owner decides on retired ones"
    assert nodes["op:POP/pointPOP"]["example_count"] == 2, "existing node untouched"
    new = nodes["op:POP/textPOP"]
    assert (new["type"], new["family"], new["name"], new["n_token"]) == \
        ("Operator", "POP", "textPOP", "textPOP")
    assert new["example_count"] == 0
    assert sorted(rep["CHOP"]["created"]) == ["freedinCHOP", "noiseCHOP"]
    assert nodes["op:CHOP/noiseCHOP"]["canonical_name"] == "Noise CHOP"
    for fam, real in idn.census.items():
        have = {n["name"] for n in nodes.values()
                if n.get("type") == "Operator" and n.get("family") == fam}
        assert set(real) <= have, fam


def test_census_pass_refuses_when_a_family_stays_short(ground, monkeypatch):
    idn = C.Identity()
    nodes = _graph_nodes()
    # A node pass that "creates" into the wrong family must fail the build.
    orig = dict.__setitem__

    class Swallow(dict):
        def __setitem__(self, k, v):
            if isinstance(v, dict) and v.get("name") == "textPOP":
                v = dict(v, family="TOP")
            orig(self, k, v)
    bad = Swallow(nodes)
    with pytest.raises(RuntimeError, match="census"):
        rebuild_graph.add_census_operator_nodes(bad, idn.census, idn)


def test_graph_rebuild_creates_nodes_and_keeps_optype_honest(ground, monkeypatch):
    shipped = ground / "shipped"
    shipped.mkdir()
    g = {"nodes": _graph_nodes(), "edges": []}
    g["nodes"]["op:CHOP/freedCHOP"] = {"type": "Operator", "name": "freedCHOP",
                                       "family": "CHOP"}
    (shipped / "knowledge_graph_enhanced.gpickle").write_bytes(pickle.dumps(g))
    monkeypatch.setattr(C, "SHIPPED_KB", shipped)
    idn = C.Identity()
    res = rebuild_graph.build(idn, ground / "out", fresh={})
    out = pickle.loads((ground / "out" / "knowledge_graph_enhanced.gpickle").read_bytes())
    fd = out["nodes"]["op:CHOP/freedCHOP"]
    assert fd["n_token"] is None and fd["optype"] == "", "no token stripped from the class"
    assert "op:POP/textPOP" in out["nodes"]
    assert res["stats"]["operator_nodes_created"] == 3
    assert res["census"]["CHOP"]["not_in_census"] == ["freedCHOP"]


# --- C3: letter-suffixed grouped parameters ------------------------------------

def _spec(default, label, page="Xform", typ="float"):
    return {"value": {"type": typ, "value": str(default)}, "default": default,
            "label": label, "page": page}


def test_letter_suffixed_groups_get_their_components(ground):
    _param_file(C.PARAMS_GT, "SOP", "Box SOP", {
        "tx": _spec(0.0, "Translate"), "ty": _spec(0.0, "Translate"),
        "tz": _spec(0.0, "Translate"),
        "resolutionw": _spec(1280, "Resolution", "Common", "int"),
        "resolutionh": _spec(720, "Resolution", "Common", "int"),
        "blendconstantr": _spec(0.0, "Blend Constant Color"),
        "blendconstantg": _spec(0.0, "Blend Constant Color"),
        "blendconstantb": _spec(0.0, "Blend Constant Color"),
        "blendconstanta": _spec(0.0, "Blend Constant Alpha"),
        "sizex": _spec(1.0, "Size"),          # lone component: not a group
        "lag1": _spec(0.2, "Lag"), "lag2": _spec(0.2, "Lag"),
    })
    ops = [{"name": "Box SOP", "family": "SOP", "parameters": [
        {"code": c, "default": None, "type": None, "page": "P", "section": "S"}
        for c in ("t", "resolution", "blendconstant", "size", "lag")]}]
    added = C.enrich_tuplets(ops)
    by = {p["code"]: p for p in ops[0]["parameters"]}
    assert by["t"]["tuple_components"] == ["tx", "ty", "tz"]
    assert by["resolution"]["tuple_components"] == ["resolutionw", "resolutionh"]
    assert by["blendconstant"]["tuple_components"] == [
        "blendconstantr", "blendconstantg", "blendconstantb"], "alpha has its own label"
    assert "tuple_group" not in by["size"] and "sizex" not in by
    assert by["lag"]["tuple_components"] == ["lag1", "lag2"], "numbered still works"
    assert added == 3 + 2 + 3 + 2
    assert by["resolutionw"]["default"] == 1280 and by["resolutionw"]["type"] == "int"
    assert by["tx"]["source"] == "ground_truth" and by["tx"]["display_name"] == "Translate"


def test_letter_suffixes_are_never_guessed_from_names(ground):
    # No capture file at all: nothing is added, whatever the names look like.
    ops = [{"name": "Geo COMP", "family": "COMP", "parameters": [
        {"code": "t", "default": None, "type": None}]}]
    assert C.enrich_tuplets(ops) == 0
    assert ops[0]["parameters"] == [{"code": "t", "default": None, "type": None}]


def test_unrelated_x_y_parameters_are_not_a_group(ground):
    _param_file(C.PARAMS_GT, "TOP", "Fake TOP", {
        "offsetx": _spec(0.0, "Offset X", "A"), "offsety": _spec(0.0, "Offset Y", "A")})
    ops = [{"name": "Fake TOP", "family": "TOP", "parameters": [
        {"code": "offset", "default": None, "type": None}]}]
    assert C.enrich_tuplets(ops) == 0


# --- C4: the example's own operator is never a helper --------------------------

def test_text_dat_example_is_kept(tmp_path, monkeypatch):
    sn = tmp_path / "snippets"
    (sn / "semantic").mkdir(parents=True)
    (sn / "index.tsv").write_text("relpath\ttext\nDAT/textDAT/example1\tText DAT uses.\n",
                                  encoding="utf-8")
    (sn / "semantic" / "textDAT_semantic.json").write_text(json.dumps({
        "operator_type": "textDAT", "examples": [{"name": "example1", "operators": [
            {"name": "readMe", "type": "DAT:text"},
            {"name": "text1", "type": "DAT:text"},
            {"name": "text_python", "type": "DAT:text"}]}]}), encoding="utf-8")
    (sn / "semantic" / "nullCHOP_semantic.json").write_text(json.dumps({
        "operator_type": "nullCHOP", "examples": [{"name": "example1", "operators": [
            {"name": "lfo1", "type": "CHOP:lfo"},
            {"name": "null1", "type": "CHOP:null"},
            {"name": "out1", "type": "CHOP:out"}]}]}), encoding="utf-8")
    monkeypatch.setattr(C, "SNIPPETS", sn)
    rec = {"name": "Text DAT", "family": "DAT", "python_class": "textDAT_Class"}
    idn = types.SimpleNamespace(by_pyclass={"textDAT_Class": rec})
    rows = {r["meta"]["example_id"]: r for r in ingest_examples.build(idn, fresh={})}
    assert "textDAT/example1" in rows, "the Text DAT's own example was dropped"
    assert "Network: DAT:text." in rows["textDAT/example1"]["text"]
    assert "Network: CHOP:lfo, CHOP:null." in rows["nullCHOP/example1"]["text"], \
        "a Null CHOP example lists the Null CHOP, still strips the Out CHOP helper"


def test_graph_example_keeps_its_own_operator():
    own = "COMP/annotateCOMP"
    assert not rebuild_graph._is_helper({"name": "annotate1", "type": "COMP:annotate"}, own)
    assert rebuild_graph._is_helper({"name": "annotate1", "type": "COMP:annotate"}, "TOP/noiseTOP")
    assert not rebuild_graph._is_helper({"name": "text1", "type": "DAT:text"}, "DAT/textDAT")
    assert rebuild_graph._is_helper({"name": "readMe", "type": "DAT:text"}, "DAT/textDAT")


# --- C8: the build stamp comes from the census ---------------------------------

def test_stamp_is_the_census_build(tmp_path):
    cp = tmp_path / "td_census.json"
    cp.write_text(json.dumps(_census()), encoding="utf-8")
    assert C.source_td_build(cp) == BUILD
    cp.write_text(json.dumps(_census(td_build=None)), encoding="utf-8")
    assert C.source_td_build(cp) is None
    assert C.source_td_build(tmp_path / "absent.json") is None
    assert not hasattr(C, "TD_BUILD"), "no hard-coded stamp to drift again"


def test_preflight_refuses_when_sources_name_different_builds(tmp_path):
    cp, tp = tmp_path / "c.json", tmp_path / "t.json"
    cp.write_text(json.dumps(_census()), encoding="utf-8")
    tp.write_text(json.dumps(_types(td_build="099.2025.32460")), encoding="utf-8")
    problems = build_kb.preflight(cp, tp)
    assert len(problems) == 1 and BUILD in problems[0] and "32460" in problems[0]
    assert "gen_operator_types" in problems[0]
    tp.write_text(json.dumps(_types()), encoding="utf-8")
    assert build_kb.preflight(cp, tp) == []


def test_main_refuses_a_census_without_a_build(tmp_path, monkeypatch):
    cp, tp = tmp_path / "c.json", tmp_path / "t.json"
    cp.write_text(json.dumps(_census(td_build=None)), encoding="utf-8")
    tp.write_text(json.dumps(_types(td_build=None)), encoding="utf-8")
    monkeypatch.setattr(C, "GT_CENSUS", cp)
    monkeypatch.setattr(C, "GT_OPERATOR_TYPES", tp)

    def _must_not_run(*a, **k):
        raise AssertionError("build work started without a TouchDesigner build")
    monkeypatch.setattr(C, "Identity", _must_not_run)
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--out", str(tmp_path / "out")])
    with pytest.raises(SystemExit) as ei:
        build_kb.main()
    assert ei.value.code == 2
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------------------
# the lock ships in the public download: no folder of this machine in it
# ---------------------------------------------------------------------------
def test_sources_lock_names_its_inputs_without_local_folders(tmp_path, monkeypatch):
    main = tmp_path / "somebody" / "main"
    repo = main / ".claude" / "worktrees" / "wt"
    td = tmp_path / "Program Files" / "Derivative" / "TouchDesigner.2025.33070"
    res = main / "New KB build" / "Resources"
    files = {res / "expertise" / "a.yaml": "expertise/a.yaml",
             repo / "kb_build" / "corrections_data" / "kb.json": "kb_build/corrections_data/kb.json",
             main / "KB" / "operators.json": "KB/operators.json",
             td / "Config" / "Help.json": "TouchDesigner/Config/Help.json",
             tmp_path / "elsewhere" / "x.json": "x.json",
             tmp_path / "TouchDesigner Projects" / "a client" / "y.json": "y.json"}
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("{}", encoding="utf-8")
    missing = main / "KB" / "gone.json"
    monkeypatch.setattr(build_kb.C, "MAIN", main)
    monkeypatch.setattr(build_kb.C, "RES", res)
    monkeypatch.setattr(build_kb, "REPO", repo)
    build_kb.write_sources_lock([*files, missing], tmp_path, "099.2025.33070")
    text = (tmp_path / "sources.lock.json").read_text(encoding="utf-8")
    lock = json.loads(text)
    assert {r["path"] for r in lock["inputs"]} == set(files.values()) | {"KB/gone.json"}
    assert [r["path"] for r in lock["inputs"] if r.get("missing")] == ["KB/gone.json"]
    assert lock["corpus_root"] == "New KB build/Resources"
    assert not any(w in text for w in ("somebody", "worktrees", "Projects", "client"))


def test_registry_header_counts_this_build():
    old = {"total_operators": 673, "parsed_at": "2025-12-05",
           "regrounded": {"build_tokens_added": 637, "operators_out": 663}}
    old["menus_digest"] = "an earlier build's"
    new = build_kb.registry_header(old, 669, "099.2025.33070", {"menus_digest": "this build's"})
    assert new == {"total_operators": 669, "td_build": "099.2025.33070",
                   "parsed_at": "2025-12-05", "regrounded": {"build_tokens_added": 637},
                   "menus_digest": "this build's"}
    assert old["total_operators"] == 673
    assert build_kb.registry_header(None, 1, "b", {})["td_build"] == "b"
