"""kb_build writes EVERY artifact to the folder it was given.

HERMETIC: temporary folders, a tiny fake graph and a fake Identity only. No KB,
no ML deps, no embedding, no real build.

WHY. `build_kb.py --out X` staged the registry, vector DB, manifest and receipt
in X, but the graph rebuild wrote to the default Output/KB folder: X got no
graph (or kept an old one) while the build reported success, and the default
folder was overwritten unasked. `reembed.py` deletes `<out>/vector_db` and
copies files over from the source, so an output folder that IS the source
folder destroyed the source before it was read.
"""
from __future__ import annotations

import json
import os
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
import rebuild_graph  # noqa: E402
import reembed  # noqa: E402

GPICKLE = "knowledge_graph_enhanced.gpickle"


def _fake_graph() -> dict:
    return {
        "nodes": {
            "op:noise": {"type": "Operator", "family": "TOP", "name": "noise"},
            "ex:1": {"type": "ExampleNetwork",
                     "operators": [{"name": "readme", "type": "DAT:text"},
                                   {"name": "geo1", "type": "COMP:geo"}]},
            "pat:1": {"type": "NetworkPattern",
                      "operator_types": json.dumps(["COMP:geo", "TOP:comp", "DAT:text"])},
        },
        "edges": [("op:noise", "ex:1")],
    }


class _FakeIdentity:
    def __init__(self, tmp: Path):
        self.operators = [{"name": "noise", "family": "TOP",
                           "python_class": "noiseTOP_Class"}]
        self.classes, self.concepts = [], []
        self.python_class_filled = self.python_class_corrected = 0
        self.python_class_unverified = []
        self.source_path = tmp / "operators.json"
        self.source_path.write_text('{"operators": []}', encoding="utf-8")
        self.raw = {"operators": self.operators}
        self.tuplets_injected = self.param_rules_applied = self.docked_attached = 0
        self.census = {"TOP": ["noiseTOP"]}
        self.n_token_missing = []
        self.measured_record = {"menus_digest": build_kb.corrections.menus_digest(self.operators)}

    def n_token(self, rec):
        return "TOP:noise"


@pytest.fixture
def kb_dirs(tmp_path, monkeypatch):
    """A shipped KB holding a tiny graph, and a default output folder that must
    stay untouched unless nothing else was asked for."""
    shipped = tmp_path / "shipped"
    shipped.mkdir()
    (shipped / GPICKLE).write_bytes(pickle.dumps(_fake_graph()))
    default = tmp_path / "default_out"
    default.mkdir()
    monkeypatch.setattr(C, "SHIPPED_KB", shipped)
    monkeypatch.setattr(C, "OUT", default)
    census = tmp_path / "td_census.json"
    census.write_text(json.dumps({"td_build": "099.2025.32820",
                                  "operators": {"TOP": ["noiseTOP"]}}), encoding="utf-8")
    monkeypatch.setattr(C, "GT_CENSUS", census)
    # No installed TouchDesigner here: no recaptured OPSnippet examples.
    monkeypatch.setattr(rebuild_graph.opsnippets, "recaptured", lambda *a, **k: {})
    return types.SimpleNamespace(tmp=tmp_path, shipped=shipped, default=default)


def _load(path: Path) -> dict:
    return pickle.loads(path.read_bytes())


# --- rebuild_graph.build ------------------------------------------------------

def test_graph_rebuild_writes_to_the_given_folder(kb_dirs):
    out = kb_dirs.tmp / "x"
    res = rebuild_graph.build(_FakeIdentity(kb_dirs.tmp), out)
    assert Path(res["out"]) == out / GPICKLE
    g = _load(out / GPICKLE)
    assert g["nodes"]["op:noise"]["canonical_name"] == "noise"
    assert not (kb_dirs.default / GPICKLE).exists(), "default folder written unasked"


def test_graph_rebuild_default_folder_unchanged(kb_dirs):
    rebuild_graph.build(_FakeIdentity(kb_dirs.tmp))
    assert (kb_dirs.default / GPICKLE).is_file()


def test_standalone_command_out_and_receipt_follow_the_folder(kb_dirs, monkeypatch):
    out = kb_dirs.tmp / "standalone"
    monkeypatch.setattr(C, "Identity", lambda: _FakeIdentity(kb_dirs.tmp))
    receipts = []
    monkeypatch.setattr(C, "write_kb_receipt", lambda d, src: receipts.append(Path(d)))
    rebuild_graph.main(["--out", str(out)])
    assert (out / GPICKLE).is_file()
    assert receipts == [out]
    assert not (kb_dirs.default / GPICKLE).exists()


def test_standalone_command_default_is_output_kb(kb_dirs, monkeypatch):
    monkeypatch.setattr(C, "Identity", lambda: _FakeIdentity(kb_dirs.tmp))
    receipts = []
    monkeypatch.setattr(C, "write_kb_receipt", lambda d, src: receipts.append(Path(d)))
    rebuild_graph.main([])
    assert (kb_dirs.default / GPICKLE).is_file()
    assert receipts == [kb_dirs.default]


# --- build_kb.main --out ------------------------------------------------------

def test_build_kb_out_gets_graph_and_receipt_default_untouched(kb_dirs, monkeypatch):
    out = kb_dirs.tmp / "x"
    old = kb_dirs.default / GPICKLE
    old.write_bytes(b"previous default-folder graph")

    monkeypatch.setattr(build_kb, "preflight", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_corrections", lambda *a: [])
    monkeypatch.setattr(build_kb, "preflight_expertise", lambda *a: [])
    monkeypatch.setattr(C, "Identity", lambda: _FakeIdentity(kb_dirs.tmp))
    monkeypatch.setattr(C, "GT", kb_dirs.tmp / "no_gt")
    fake_ingest = types.SimpleNamespace(
        build=lambda idn: [{"chunk_type": "fake", "text": "t", "meta": {}}], INPUTS=[])
    monkeypatch.setitem(sys.modules, "fake_ingest", fake_ingest)
    monkeypatch.setattr(build_kb, "SECTION_ORDER", [("fake_ingest", "fake")])

    def _no_embed(*a, **k):
        raise AssertionError("--no-vectordb must not embed")
    monkeypatch.setattr(C, "build_vector_db", _no_embed)
    receipts = []
    monkeypatch.setattr(C, "write_kb_receipt", lambda d, src: receipts.append(Path(d)))
    monkeypatch.setattr(sys, "argv", ["build_kb.py", "--out", str(out), "--no-vectordb"])

    build_kb.main()

    assert (out / GPICKLE).is_file(), "--out folder got no graph"
    assert _load(out / GPICKLE)["nodes"]["op:noise"]["canonical_name"] == "noise"
    assert old.read_bytes() == b"previous default-folder graph", "default folder overwritten"
    assert receipts == [out]
    for name in ("operators.json", "manifest.json", "sources.lock.json"):
        assert (out / name).is_file(), name
        assert not (kb_dirs.default / name).exists(), name
    for name in ("manifest.json", "sources.lock.json"):
        stamp = json.loads((out / name).read_text(encoding="utf-8"))["td_build"]
        assert stamp == "099.2025.32820", name


# --- reembed: output folder == source folder ---------------------------------

def _seed_source(root: Path) -> Path:
    (root / "vector_db").mkdir(parents=True)
    (root / "vector_db" / "chroma.sqlite3").write_bytes(b"source rows")
    (root / "lexical_index").mkdir()
    (root / "lexical_index" / "bm25.pkl").write_bytes(b"bm25")
    return root


def _refuse_to_load(*a, **k):
    raise AssertionError("loaded the source before checking the output folder")


def test_reembed_refuses_out_equal_to_source(tmp_path, monkeypatch):
    arm = "minilm_norm"
    out_root = tmp_path / "Output"
    src = _seed_source(out_root / reembed.ARMS[arm]["out"])
    monkeypatch.setattr(reembed, "_read_collection", _refuse_to_load)
    with pytest.raises(ValueError, match="source"):
        reembed.reembed(arm, src, out_root)
    assert (src / "vector_db" / "chroma.sqlite3").read_bytes() == b"source rows"
    assert (src / "lexical_index" / "bm25.pkl").is_file()


def test_reembed_refuses_same_folder_spelled_differently(tmp_path, monkeypatch):
    arm = "bge"
    out_root = tmp_path / "Output"
    src = _seed_source(out_root / reembed.ARMS[arm]["out"])
    monkeypatch.setattr(reembed, "_read_collection", _refuse_to_load)
    # Same folder via a '..' detour.
    detour = out_root / "KB_bge" / ".." / "KB_bge"
    with pytest.raises(ValueError):
        reembed.reembed(arm, detour, out_root)
    if os.name == "nt":  # Windows paths are case-insensitive
        with pytest.raises(ValueError):
            reembed.reembed(arm, Path(str(src).upper()), out_root)
    assert (src / "vector_db" / "chroma.sqlite3").read_bytes() == b"source rows"


def test_reembed_distinct_folders_pass_the_guard(tmp_path, monkeypatch):
    src = _seed_source(tmp_path / "KB")

    class _Reached(Exception):
        pass

    def _reached(*a, **k):
        raise _Reached
    monkeypatch.setattr(reembed, "_read_collection", _reached)
    with pytest.raises(_Reached):
        reembed.reembed("minilm_norm", src, tmp_path / "Output")
