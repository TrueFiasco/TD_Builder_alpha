#!/usr/bin/env python3
"""The four files that let the server search without torch, and find any parameter.

    py -3.11 kb_build/build_search_files.py --kb <built KB folder>

``build_kb.py`` calls it last; by hand it makes them for a KB that is built already.

- ``models/all-MiniLM-L6-v2/model.onnx``, with its ``tokenizer.json`` and ``config.json``:
  the embedding model. Output ``out``: the mean of the word vectors, one row for each text.
  Divide by its length to get what sentence-transformers gives.
- ``models/ms-marco-MiniLM-L-6-v2/model.onnx``: the re-score model, beside its weights.
- ``param_lane/entries.json``: every parameter of ``operators.json``. One entry for each
  distinct code, label and description, with the operators that share it.
- ``param_lane/vectors.npy``: float32, row *i* is entry *i*, each of length 1. Whole numbers
  of 8 bits would be smaller, and changed the first answer of 48 in 481 questions.

Nothing in 0.3.0 reads them; the code that does comes with 0.3.1 (search design, ticket 324).
``manifest.json`` gets their hashes, the shape and the embedding model's name, so that code
can refuse files that do not belong together.

Nothing is written before the checks pass: ONNX gives what torch gives, the tokenizer file
gives the model's own tokens, and every parameter stands in exactly one entry.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
from collections import Counter
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
from build_models import CE_DIRNAME  # noqa: E402

EMBEDDER = f"models/{C.MODEL_ID}/model.onnx"
RERANKER = f"models/{CE_DIRNAME}/model.onnx"
ENTRIES = "param_lane/entries.json"
VECTORS = "param_lane/vectors.npy"
FILES = (EMBEDDER, RERANKER, ENTRIES, VECTORS)
# The embedding model stands in the KB for this alone, so these two come and go with it.
BESIDE = tuple(EMBEDDER.replace("model.onnx", name) for name in ("tokenizer.json", "config.json"))
MADE_WITH = ("torch", "transformers", "sentence-transformers", "tokenizers", "onnxruntime")

INPUTS = ("input_ids", "attention_mask", "token_type_ids")
# Most a number may differ between ONNX and torch: ten times what rounding gave in the first
# trials (2.5e-7 and 5e-6), which moves with the processor and the library versions. A real
# fault is far larger: a model exported in the wrong mode was off by 9e-4 and more.
EMBEDDING_LIMIT, SCORE_LIMIT = 2e-6, 5e-5


class SearchFilesError(RuntimeError):
    """A check failed; nothing was written."""


# --- the parameter lane --------------------------------------------------------------
def _clean(description) -> str:
    return re.sub(r"\s+", " ", re.sub(r"^\W+", "", description or "")).strip()


def entries_of(operators: list[dict]) -> list[dict]:
    """One entry for each distinct (code, label, description), in the registry's order.
    ``ops``: [name, python class, family, page] of each operator that has it. The menu's
    words stay out: they help little, and TouchDesigner fills some from the computer."""
    found: dict[tuple, dict] = {}
    for op in operators:
        for par in op.get("parameters") or []:
            if not par.get("code"):
                continue
            key = (par["code"], par.get("display_name") or "", _clean(par.get("description")))
            entry = found.setdefault(key, {"code": key[0], "label": key[1], "desc": key[2],
                                           "type": par.get("type") or "", "ops": []})
            entry["ops"].append([op["name"], op.get("python_class"), op.get("family"), par.get("page") or ""])
    return list(found.values())


def text_of(entry: dict) -> str:
    """What is embedded for an entry: its label, whose it is, and what it does."""
    ops = entry["ops"]
    if len(ops) <= 3:
        who = ", ".join(op[0] for op in ops)
    else:
        who = "many " + "/".join(f"{family}s" for family, _ in Counter(op[2] for op in ops).most_common(2))
    return f"{entry['label']} ({who})" + (f": {entry['desc']}" if entry["desc"] else "")


def check_entries(entries: list[dict], operators: list[dict]) -> int:
    """Every parameter row of the registry stands in one entry. The number of rows."""
    want = Counter((op["name"], par["code"]) for op in operators for par in op.get("parameters") or []
                   if par.get("code"))
    got = Counter((op[0], entry["code"]) for entry in entries for op in entry["ops"])
    if want != got:
        raise SearchFilesError(f"{sum(((want - got) + (got - want)).values())} parameter rows of "
                               "operators.json are not in exactly one entry")
    return sum(want.values())


def check_vectors(vectors, n: int, width: int) -> None:
    import numpy as np
    if vectors.shape != (n, width) or vectors.dtype != np.float32:
        raise SearchFilesError(f"the vectors are {vectors.dtype} {vectors.shape}, not float32 {(n, width)}")
    if n and not np.abs(np.linalg.norm(vectors, axis=1) - 1.0).max() < 1e-5:    # nan is caught too
        raise SearchFilesError("a vector is not of length 1")


# --- the models ----------------------------------------------------------------------
def export(model, scores: bool) -> bytes:
    """A BERT as ONNX: its scores, or the mean of its word vectors."""
    import torch

    class Plain(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = model

        def forward(self, input_ids, attention_mask, token_type_ids):
            # The library's own mask code asks for the length while it runs; a ready mask
            # of four dimensions it takes as it is.
            low = torch.finfo(torch.float32).min
            mask = (1.0 - attention_mask[:, None, None, :].to(torch.float32)) * low
            out = self.model(input_ids=input_ids, attention_mask=mask, token_type_ids=token_type_ids)
            if scores:
                return out.logits
            words = attention_mask.unsqueeze(-1).to(torch.float32)
            return (out.last_hidden_state * words).sum(1) / words.sum(1).clamp(min=1e-9)

    try:
        import onnx  # noqa: F401
    except ImportError:
        # torch asks for the onnx package only to add functions of its own to the file;
        # these models have none.
        from torch.onnx._internal.torchscript_exporter import onnx_proto_utils
        onnx_proto_utils._add_onnxscript_fn = lambda model_bytes, _functions: model_bytes
    # In eval mode as a whole: the export puts back the mode it found, on the model too, and
    # in training mode the model answers with chance in it.
    plain = Plain().eval()
    # Two texts of different length, so that no size is taken for a fixed one.
    ids = torch.tensor([[1, 2, 3, 4], [1, 2, 0, 0]])
    mask = torch.tensor([[1, 1, 1, 1], [1, 1, 0, 0]])
    out = io.BytesIO()
    with torch.no_grad():
        torch.onnx.export(plain, (ids, mask, torch.zeros_like(ids)), out, dynamo=False,
                          opset_version=14, input_names=list(INPUTS), output_names=["out"],
                          dynamic_axes={**{k: {0: "texts", 1: "words"} for k in INPUTS}, "out": {0: "texts"}})
    return out.getvalue()


class Onnx:
    """An exported model with a tokenizer file, as a server without torch runs it."""

    def __init__(self, model: bytes, tokenizer: str, longest: int, threads: int = 2):
        import onnxruntime
        from tokenizers import Tokenizer
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
        self.session = onnxruntime.InferenceSession(model, options, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_str(tokenizer)
        self.tokenizer.enable_truncation(longest)
        self.tokenizer.enable_padding()

    def run(self, texts: list, batch: int = 64):
        """One row for each text (or pair of texts)."""
        import numpy as np
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]) if isinstance(texts[i], str)
                       else len(texts[i][1]))
        out = None
        for start in range(0, len(order), batch):
            part = order[start:start + batch]
            read = self.tokenizer.encode_batch([texts[i] for i in part])
            rows = self.session.run(None, {
                "input_ids": np.array([r.ids for r in read], dtype=np.int64),
                "attention_mask": np.array([r.attention_mask for r in read], dtype=np.int64),
                "token_type_ids": np.array([r.type_ids for r in read], dtype=np.int64)})[0]
            if out is None:
                out = np.zeros((len(texts), rows.shape[1]), dtype=np.float32)
            out[part] = rows
        return out

    def embed(self, texts: list):
        import numpy as np
        rows = self.run(texts)
        return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def check_same(what: str, onnx_rows, torch_rows, limit: float) -> float:
    """The largest difference, or SearchFilesError when it is over the limit."""
    import numpy as np
    most = float(np.abs(np.asarray(onnx_rows).reshape(-1) - np.asarray(torch_rows).reshape(-1)).max())
    if not most <= limit:               # nan is caught too
        raise SearchFilesError(f"{what}: ONNX and torch differ by {most:.2g}, allowed is {limit:.2g}")
    return most


# --- the build step ------------------------------------------------------------------
def clear(kb: Path) -> None:
    """Remove what an earlier build made: it belongs to that build's registry."""
    for name in (*FILES, *BESIDE):
        (Path(kb) / name).unlink(missing_ok=True)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(kb: Path, threads: int = 2) -> dict:
    """Make the four files in ``kb`` and return the manifest's record of them."""
    import numpy as np
    from sentence_transformers import CrossEncoder, SentenceTransformer

    kb = Path(kb)
    registry = (kb / "operators.json").read_bytes()
    operators = json.loads(registry)["operators"]
    entries = entries_of(operators)
    rows = check_entries(entries, operators)
    texts = [text_of(e) for e in entries]

    embedder = SentenceTransformer(C.MODEL_ID, device="cpu")
    reranker = CrossEncoder(str(kb / "models" / CE_DIRNAME), device="cpu")
    bert = embedder[0].auto_model
    words = embedder.tokenizer.backend_tokenizer.to_str()
    out: dict[str, bytes] = {
        EMBEDDER: export(bert, scores=False),
        RERANKER: export(reranker.model, scores=True),
        BESIDE[0]: words.encode("utf-8"),
        BESIDE[1]: bert.config.to_json_string().encode("utf-8"),
    }
    embed = Onnx(out[EMBEDDER], words, embedder.max_seq_length, threads)
    # The re-score model's tokenizer is in the KB already: read as the server will read it.
    score = Onnx(out[RERANKER], (kb / "models" / CE_DIRNAME / "tokenizer.json").read_text(encoding="utf-8"),
                 512, threads)

    # Short, long and longer than the model reads: a sample of every length.
    sample = sorted(texts, key=len)[::max(1, len(texts) // 200)] + [" ".join(texts[:40])]
    pairs = [("how do I make the corners round", t) for t in sample]
    differ = {
        "embedding": check_same("the embedding model", embed.embed(sample),
                                embedder.encode(sample, convert_to_numpy=True, normalize_embeddings=True),
                                EMBEDDING_LIMIT),
        "score": check_same("the re-score model", score.run(pairs, batch=16),
                            reranker.predict(pairs, show_progress_bar=False,
                                             activation_fn=_as_it_is()), SCORE_LIMIT)}

    vectors = embed.embed(texts)
    check_vectors(vectors, len(entries), bert.config.hidden_size)
    packed = io.BytesIO()
    np.save(packed, vectors)
    out[ENTRIES] = json.dumps(entries, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out[VECTORS] = packed.getvalue()

    for name, data in out.items():
        (kb / name).parent.mkdir(parents=True, exist_ok=True)
        (kb / name).write_bytes(data)
    print(f"[search files] {rows} parameters in {len(entries)} entries; ONNX and torch differ by at most "
          f"{differ['embedding']:.1g} (embedding) and {differ['score']:.1g} (score); "
          f"{sum(map(len, out.values())) / 1e6:.0f} MB")
    return {
        "sha256": {name: _sha256(data) for name, data in sorted(out.items())},
        "embedding_model": C.MODEL_ID,
        "embedding_model_revision": getattr(bert.config, "_commit_hash", None),
        "param_lane": {"entries": len(entries), "parameters": rows, "vectors": list(vectors.shape),
                       "operators_sha256": _sha256(registry)},
        "made_with": {name: metadata.version(name) for name in MADE_WITH},
        "most_different_from_torch": differ,
    }


def _as_it_is():
    import torch
    return torch.nn.Identity()


def main() -> int:
    ap = argparse.ArgumentParser(description="Make the four search files of a KB that is built already")
    ap.add_argument("--kb", type=Path, default=C.OUT, help="the KB folder (default: Output/KB)")
    ap.add_argument("--threads", type=int, default=2)
    a = ap.parse_args()
    path = a.kb / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["search_files"] = build(a.kb, a.threads)
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
