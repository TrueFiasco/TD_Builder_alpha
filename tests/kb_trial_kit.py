"""Made-up parts for the tests of a trial KB build (kb_build/trial.py; tickets 349 and 350).

A small starting KB in a temporary folder, a stand-in for the embedding model and a stand-in
for the vector index. No published KB, no model and no chromadb are needed.
"""
from __future__ import annotations

import hashlib
import json
import pickle
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for _p in (str(REPO), str(REPO / "kb_build")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import common as C  # noqa: E402

GRAPH = "knowledge_graph_enhanced.gpickle"
TD_BUILD = "099.2025.33550"
WIDTH = 8


def vector(text: str) -> list[float]:
    """A vector of length 1 that depends on the text alone."""
    raw = hashlib.sha256(text.encode("utf-8")).digest()[:WIDTH]
    nums = [b / 255.0 + 0.01 for b in raw]
    length = sum(n * n for n in nums) ** 0.5
    return [n / length for n in nums]


class Model:
    """Stands in for the embedding model: counts words, and remembers what it embedded."""
    how = "a stand-in"

    def __init__(self, off: float = 0.0):
        self.off = off
        self.embedded: list[list[str]] = []

    def count(self, text: str) -> int:
        return len(text.split())

    def encode(self, texts):
        import numpy as np
        self.embedded.append(list(texts))
        return np.array([[n + self.off for n in vector(t)] for t in texts], dtype="float32").reshape(-1, WIDTH)


class Store:
    """Stands in for the vector index and the word index: one JSON file in the KB folder."""
    NAME = "chunks.json"

    def check(self) -> None:
        pass

    def read(self, kb: Path) -> list[dict]:
        import numpy as np
        chunks = json.loads((Path(kb) / self.NAME).read_text(encoding="utf-8"))
        for c in chunks:
            c["vector"] = np.array(c["vector"], dtype="float32")
        return chunks

    def write(self, out: Path, chunks: list[dict]) -> int:
        (Path(out) / self.NAME).write_text(json.dumps(
            [{**c, "vector": [float(n) for n in c["vector"]]} for c in chunks]), encoding="utf-8")
        return len(chunks)


def chunk(rid: str, text: str, store: str, ctype: str = "made_up", **meta) -> dict:
    """A chunk as a KB holds it."""
    return {"id": rid, "text": text, "vector": vector(text),
            "meta": {"type": ctype, "__source_store": store, "orig_id": rid, **meta}}


def stored(rows: list[dict]) -> list[dict]:
    """The rows of a section's chunker as a KB holds them."""
    return [{"id": r["id"], "text": r["text"], "vector": vector(r["text"]),
             "meta": {**C.coerce_meta(r["meta"]), "orig_id": r["id"]}} for r in rows]


def operator(name: str, family: str, python_class: str, parameters: list[dict], summary: str = "") -> dict:
    return {"name": name, "family": family, "python_class": python_class, "parameters": parameters,
            "summary": summary or f"The {name} does something."}


def operators() -> list[dict]:
    return [
        operator("Noise TOP", "TOP", "noiseTOP_Class", [
            {"code": "seed", "display_name": "Seed", "page": "Noise", "type": "float", "default": 1,
             "description": "The seed of the noise."}]),
        operator("CHOP to TOP", "TOP", "choptoTOP_Class", [
            {"code": "chop", "display_name": "CHOP", "page": "CHOP", "type": "op",
             "description": "The CHOP to read."}]),
    ]


SECTION_OF = {"td_block": "palette", "td_recipe": "recipes", "td_guide": "guides", "td_example": "examples",
              "td_operator": "operators", "td_param": "operators", "td_python": "python",
              "td_concept": "concepts", "td_build": "build"}


def make_kb(folder: Path, chunks: list[dict], ops: list[dict] = None, registry: dict = None,
            manifest: dict = None, concepts: list = None) -> Path:
    """A finished KB in ``folder``: registry, manifest, graph, a model file, chunks, receipt."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if registry is None:
        registry = {"metadata": {"td_build": TD_BUILD, "total_operators": 0},
                    "operators": operators() if ops is None else ops, "classes": [],
                    "concepts": concepts or []}
    (folder / "operators.json").write_text(json.dumps(registry, indent=2), encoding="utf-8")
    sections: dict[str, int] = {}
    for c in chunks:
        label = SECTION_OF.get(c["meta"].get("__source_store"))
        if label:
            sections[label] = sections.get(label, 0) + 1
    doc = {"name": "td-builder-mega-kb", "version": "0.0.1",
           "release": {"tag": "kb-v0.0.1", "asset": "td_builder_kb_v0.0.1.zip"},
           "td_build": TD_BUILD, "embedding_model": C.MODEL_ID, "collection": C.COLLECTION,
           "chunk_count": len(chunks), "sections": sections}
    doc.update(manifest or {})
    (folder / "manifest.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")
    (folder / GRAPH).write_bytes(pickle.dumps({"nodes": {"op:noise": {"type": "Operator"}}, "edges": []}))
    model = folder / "models" / "made-up-model"
    model.mkdir(parents=True, exist_ok=True)
    (model / "weights.bin").write_bytes(b"the weights of a made-up model")
    (folder / "docked_contents.json").write_text("{}", encoding="utf-8")
    Store().write(folder, chunks)
    C.write_kb_receipt(folder, "a test")
    return folder


def files(folder: Path) -> dict[str, str]:
    """{name: sha256} of every file under ``folder``."""
    folder = Path(folder)
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}
