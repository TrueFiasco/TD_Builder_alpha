"""The lock names only the files a build really read (ticket 73, fault 5).

HERMETIC: temporary folders, a fake Identity, the real section modules run on
two made-up operators. No KB, no corpus, no ML deps, no embedding.

WHY. `ingest_operators` and `ingest_build` pinned `KB/operators.json` in
`sources.lock.json`. Neither opens it: they read the Identity, and the Identity
reads the regrounded registry when there is one (there is, on the build
machine). So the lock that ships in the KB download named a file the build had
not read. The same run checks that the page files the build reads again
(wiki_pages) are in the lock, and that the registry says which parse wrote its
page text.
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
import ingest_build  # noqa: E402
import ingest_operators  # noqa: E402
import rebuild_graph  # noqa: E402

GPICKLE = "knowledge_graph_enhanced.gpickle"


def test_sections_that_read_only_the_identity_pin_no_registry_file():
    assert ingest_operators.INPUTS == []
    assert ingest_build.INPUTS == [C.SHIPPED_KB / "docked_dats.json"]
    for mod in (ingest_operators, ingest_build):
        assert not [p for p in mod.INPUTS if Path(p).name == "operators.json"]


class _FakeIdentity:
    def __init__(self, tmp: Path, concepts: list):
        self.operators = [
            {"name": "Noise TOP", "family": "TOP", "python_class": "noiseTOP_Class",
             "summary": "Makes noise.", "parameters": [
                 {"code": "seed", "display_name": "Seed", "default": 1, "type": "float",
                  "page": "Noise"}]},
            {"name": "CHOP to TOP", "family": "TOP", "python_class": "choptoTOP_Class",
             "summary": "Reads a CHOP.", "parameters": []}]
        self.classes, self.concepts = [], concepts
        self.python_class_filled = self.python_class_corrected = 0
        self.python_class_unverified = []
        self.source_path = tmp / "build_gate" / "operators.regrounded.json"
        self.source_path.parent.mkdir(parents=True)
        self.source_path.write_text('{"operators": []}', encoding="utf-8")
        self.raw = {"operators": self.operators, "concepts": concepts,
                    "metadata": {"parser_version": "1.0.0-unlimited"}}
        self.tuplets_injected = self.param_rules_applied = self.docked_attached = 0
        self.census = {"TOP": ["noiseTOP", "choptoTOP"]}
        self.n_token_missing = []
        self.measured_record = {"menus_digest": build_kb.corrections.menus_digest(self.operators)}

    def n_token(self, rec):
        return rec["python_class"][:-6]

    def identity_meta(self, o):
        return {"name": o["name"], "operator_name": o["name"], "family": o["family"],
                "python_class": o["python_class"], "n_token": self.n_token(o)}


@pytest.fixture
def staged(tmp_path, monkeypatch):
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / GPICKLE).write_bytes(pickle.dumps({"nodes": {}, "edges": []}))
    (shipped / "docked_dats.json").write_text(json.dumps(
        {"TOP:noise": [{"role": "callbacks", "dat": "text", "suffix": "_callbacks",
                        "host_param": "callbacks", "language": "python"}]}), encoding="utf-8")
    (shipped / "operators.json").write_text("{}", encoding="utf-8")   # present, and NOT read
    wiki = tmp_path / "docs"
    wiki.mkdir()
    (wiki / "Instance.htm").write_text(
        '<title>Instance - Derivative</title><h1 id="firstHeading">Instance</h1>'
        '<div class="mw-parser-output"><p>An instance is a copy.</p><ul><li>fast</li></ul></div>',
        encoding="utf-8")
    concepts = [{"name": "Instance", "type": "concept", "file": "Instance.htm",
                 "sections": [{"title": "Main Content", "content": "An instance is a copy."}],
                 "full_content": "An instance is a copy.", "related_operators": [],
                 "related_concepts": []}]
    census = tmp_path / "td_census.json"
    census.write_text(json.dumps({"td_build": "099.2025.32820",
                                  "operators": {"TOP": ["noiseTOP", "choptoTOP"]}}),
                      encoding="utf-8")
    monkeypatch.setattr(C, "SHIPPED_KB", shipped)
    monkeypatch.setattr(C, "OUT", tmp_path / "default_out")
    monkeypatch.setattr(C, "GT_CENSUS", census)
    monkeypatch.setattr(C, "GT", tmp_path / "no_gt")
    monkeypatch.setattr(C, "WIKI_DOCS", wiki)
    monkeypatch.setattr(ingest_build, "INPUTS", [shipped / "docked_dats.json"])
    monkeypatch.setattr(rebuild_graph.opsnippets, "recaptured", lambda *a, **k: {})
    monkeypatch.setattr(build_kb, "preflight", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_corrections", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_expertise", lambda *a: [])
    monkeypatch.setattr(build_kb.corrections, "help_paths", lambda *a: [])
    monkeypatch.setattr(C, "Identity", lambda: _FakeIdentity(tmp_path, concepts))
    monkeypatch.setattr(build_kb, "SECTION_ORDER", [("ingest_operators", "operators"),
                                                    ("ingest_build", "build")])
    monkeypatch.setattr(C, "write_kb_receipt", lambda d, src: None)
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--out", str(out), "--no-vectordb"])
    build_kb.main()
    return types.SimpleNamespace(out=out, tmp=tmp_path)


def test_lock_names_the_registry_the_identity_read_and_no_other(staged):
    lock = json.loads((staged.out / "sources.lock.json").read_text(encoding="utf-8"))
    paths = [r["path"] for r in lock["inputs"]]
    assert "operators.regrounded.json" in paths
    assert "operators.json" not in paths and "KB/operators.json" not in paths
    assert "docked_dats.json" in paths          # ingest_build does read this one


def test_lock_names_the_page_files_read_again(staged):
    lock = json.loads((staged.out / "sources.lock.json").read_text(encoding="utf-8"))
    rec = [r for r in lock["inputs"] if r["path"] == "Instance.htm"]
    assert len(rec) == 1 and rec[0].get("sha256") and not rec[0].get("missing")


def test_registry_carries_the_reread_pages_and_says_which_parse(staged):
    reg = json.loads((staged.out / "operators.json").read_text(encoding="utf-8"))
    assert reg["concepts"][0]["full_content"] == "An instance is a copy.\n\n- fast"
    pages = reg["metadata"]["concept_pages"]
    assert pages["parser"] == "kb_build/wiki_html.py"
    assert (pages["records"], pages["reparsed"], pages["renamed"]) == (1, 1, 0)
    assert "inputs" not in pages
    assert reg["metadata"]["parser_version"] == "1.0.0-unlimited"     # the old stamp stays
