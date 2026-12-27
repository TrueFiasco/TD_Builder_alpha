"""A trial build of the KB: it starts from a finished KB and needs no TouchDesigner (ticket 349).

    python kb_build/build_kb.py --trial-from <KB folder> --out <new folder> --sections operators,build

A trial is for trying a changed chunker and scoring the result. It is never published.

- The registry is the finished ``operators.json`` of the starting KB, as it is. No correction, no
  note and no tuplet is applied: a finished registry holds them already. Only the rule of
  ``machine_menus.py`` runs over it, so that values of a computer never reach a trial.
- The sections read the tracked files of the checkout this code sits in. The corpus folders point
  to an empty place while a trial runs: also on a computer that has the corpus, a trial reads none
  of it, so it gives the same chunks everywhere.
- The graph, the models and the registry are copied from the starting KB, not rebuilt.
- The manifest says ``trial: true`` and names the starting KB. ``scan_this_computer.py`` and the
  zip step of docs/RELEASING.md refuse such a folder.

A real build does not come here: without ``--trial-from``, ``build_kb.py`` runs its preflight and
reads the main tree as before. ``common.MAIN`` is never changed, here or anywhere.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib
import inspect
import json
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Optional

import common as C
import machine_menus

MARK = "trial"
GRAPH = "knowledge_graph_enhanced.gpickle"
EMBEDDER = f"models/{C.MODEL_ID}/model.onnx"
# Copied from the starting KB when it has them. param_lane/ belongs to the registry, so it is
# copied only with a registry that was not changed on load.
COPIED = ("models", "docked_contents.json")
WITH_THE_REGISTRY = ("param_lane",)

# The paths of common.py a trial points elsewhere while its sections run (sources()). MAIN is
# not among them, and neither is OUT: a trial has no default output folder.
REPOINTED = ("RES", "HAIKU", "PAL_LOSSLESS", "SNIPPETS", "GT", "PARAMS_GT", "GT_OPERATOR_TYPES_LEGACY",
             "CONFIG", "WIKI", "WIKI_DOCS", "SHIPPED_KB", "WIKI_SUPPL", "GT_OPERATOR_TYPES", "GT_CENSUS")


class TrialError(RuntimeError):
    """Why a trial does not run, in one sentence. Nothing was written."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _json(path: Path) -> Optional[dict]:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def is_trial(kb: Path) -> bool:
    """True when the manifest of this KB folder, or of this zip, says it is a trial."""
    kb = Path(kb)
    try:
        if kb.is_dir():
            doc = _json(kb / "manifest.json")
        elif zipfile.is_zipfile(kb):
            with zipfile.ZipFile(kb) as z:
                doc = json.loads(z.read("manifest.json").decode("utf-8"))
        else:
            return False
    except (OSError, KeyError, ValueError):
        return False
    return isinstance(doc, dict) and bool(doc.get(MARK))


# --- what a trial refuses -----------------------------------------------------------------
def _same_or_inside(path: Path, folder: Path) -> bool:
    path, folder = Path(path).resolve(), Path(folder).resolve()
    return path == folder or folder in path.parents


def check_folders(start: Path, out: Optional[Path], repo: Path) -> None:
    """TrialError unless ``out`` is a folder of the trial's own. Reads no file of ``start``."""
    if not Path(start).is_dir():
        raise TrialError("--trial-from takes the folder of a finished KB, and this is no folder")
    if out is None or _same_or_inside(out, C.OUT):
        raise TrialError("a trial needs --out <a new folder>: the default output folder is for real builds")
    if _same_or_inside(out, start):
        raise TrialError("--out is the starting KB or lies in it: a trial only reads the KB it starts from")
    if _same_or_inside(start, out):
        raise TrialError("the starting KB lies in --out: a trial only reads the KB it starts from")
    for kb in (Path(repo) / "KB", C.SHIPPED_KB):
        if _same_or_inside(out, kb):
            raise TrialError("--out is KB/ or lies in it: that folder holds the KB the server reads, "
                             "and a trial never writes there")
    out = Path(out)
    if out.is_file():
        raise TrialError("--out is a file")
    if out.is_dir() and any(out.iterdir()) and not is_trial(out):
        raise TrialError("--out holds files and is no trial KB: a trial writes into a new folder, "
                         "or into the folder of an earlier trial")


def load_registry(start: Path) -> dict:
    """The finished registry of the starting KB. A real build refuses this file
    (base_registry.load); a trial takes nothing else."""
    path = Path(start) / "operators.json"
    if not path.is_file():
        raise TrialError("the starting folder has no operators.json: it is no finished KB")
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        raise TrialError("operators.json of the starting folder is no JSON") from None
    if not (isinstance(registry, dict) and isinstance(registry.get("operators"), list)
            and (registry.get("metadata") or {}).get("td_build")):
        raise TrialError("operators.json of the starting folder is no finished registry: no KB build "
                         "wrote it (its metadata names no td_build)")
    return registry


class TrialIdentity(C.Identity):
    """The Identity of a trial: the starting KB's finished registry, as it is.

    Nothing is added and nothing corrected. The create tokens come from the tracked
    operator_types.json and census of ``repo``."""

    def __init__(self, start: Path, repo: Optional[Path] = None):
        repo = Path(repo) if repo is not None else C.REPO
        self.source_path = Path(start) / "operators.json"
        self.raw: dict = load_registry(start)
        self.operators: list[dict] = self.raw["operators"]
        self.classes: list = self.raw.get("classes", [])
        self.concepts: list = self.raw.get("concepts", [])
        self.td_build: str = str(self.raw["metadata"]["td_build"])
        # The one change: values of a computer never stay (kb-v0.2.2 still had seven such records).
        self.machine_menus_changed: int = sum(
            machine_menus.strip_all(o.get("parameters") or []) for o in self.operators)
        self.tuplets_injected = self.param_rules_applied = self.docked_attached = 0
        self.corrections: dict[str, int] = {}
        self.retired: set[tuple[str, str]] = set()
        self.menu_record: dict = {}
        self.python_class_filled = self.python_class_corrected = 0
        self.python_class_unverified: list = []
        types = _json(repo / "eval" / "ground_truth" / "operator_types.json")
        if types is None:
            raise TrialError("eval/ground_truth/operator_types.json of this checkout is missing or no JSON")
        self._token_maps(types)
        self._index_operators(repo / "eval" / "ground_truth" / "td_census.json")


@contextlib.contextmanager
def sources(repo: Path) -> Iterator[Path]:
    """While it is open, the section modules read the tracked files of ``repo``, and every corpus
    folder is an empty temporary folder (which it gives). The paths are put back at the end."""
    repo = Path(repo)
    before = {name: getattr(C, name) for name in REPOINTED}
    with tempfile.TemporaryDirectory(prefix="kb-trial-") as tmp:
        empty = Path(tmp) / "no corpus"
        new = {
            "RES": empty, "HAIKU": empty / "haiku_output", "PAL_LOSSLESS": empty / "palette_lossless",
            "SNIPPETS": empty / "snippets", "GT": empty / "operator_ground_truth",
            "PARAMS_GT": empty / "operator_ground_truth" / "params",
            "GT_OPERATOR_TYPES_LEGACY": empty / "operator_ground_truth" / "operator_types.json",
            "CONFIG": empty / "Config", "WIKI": empty / "Learn" / "OfflineHelp",
            "WIKI_DOCS": empty / "Learn" / "OfflineHelp" / "https.docs.derivative.ca",
            "SHIPPED_KB": repo / "KB", "WIKI_SUPPL": repo / "KB" / "wiki_supplemental",
            "GT_OPERATOR_TYPES": repo / "eval" / "ground_truth" / "operator_types.json",
            "GT_CENSUS": repo / "eval" / "ground_truth" / "td_census.json",
        }
        assert set(new) == set(REPOINTED)
        try:
            for name, path in new.items():
                setattr(C, name, path)
            yield empty
        finally:
            for name, path in before.items():
                setattr(C, name, path)


# --- the embedding model --------------------------------------------------------------------
class _TorchModel:
    """The model as a real build loads it (common.build_vector_db)."""
    how = "sentence-transformers, as a real build"

    def __init__(self):
        from sentence_transformers import SentenceTransformer
        import chunking
        self.model = SentenceTransformer(C.MODEL_ID)
        chunking.check_window(self.model, C.MODEL_ID)
        self.count = chunking.token_counter()
        self.count("a word")

    def encode(self, texts):
        import numpy as np
        return np.asarray(C._encode(self.model, list(texts)), dtype="float32")


def whole_text_counter(tokenizer_json: str) -> Callable[[str], int]:
    """count(text) with the tokenizer of a KB's model file, as chunking.token_counter counts:
    the whole text, without the model's start and end marks. The file is saved with the model's
    limit of 256 tokens switched on, and the chunkers ask whether a text is longer than that."""
    from tokenizers import Tokenizer
    words = Tokenizer.from_str(tokenizer_json)
    words.no_truncation()
    words.no_padding()
    return lambda text: len(words.encode(text, add_special_tokens=False).ids)


class _OnnxModel:
    """The ONNX file of the embedding model that the starting KB holds, with its tokenizer."""
    how = "the ONNX model the starting KB holds"

    def __init__(self, kb: Path):
        import build_search_files
        import chunking
        words = (Path(kb) / EMBEDDER).with_name("tokenizer.json").read_text(encoding="utf-8")
        self.model = build_search_files.Onnx((Path(kb) / EMBEDDER).read_bytes(), words, chunking.EMBED_MAX_TOKENS)
        self.count = whole_text_counter(words)

    def encode(self, texts):
        return self.model.embed(list(texts))


def load_model(start: Path, torch_way: Callable = _TorchModel, onnx_way: Callable = _OnnxModel):
    """The embedding model of a trial: ``count(text)`` and ``encode(texts)``.

    Loaded as a real build loads it. Where that fails (no sentence-transformers, or the model
    cannot be fetched), the ONNX file of the same model in the starting KB is used."""
    try:
        return torch_way()
    except Exception as e:              # its message can hold a folder of this computer
        why = type(e).__name__
    if not (Path(start) / EMBEDDER).is_file():
        raise TrialError(f"the embedding model {C.MODEL_ID} could not be loaded ({why}), and the starting "
                         f"KB holds no ONNX file of it ({EMBEDDER})")
    print(f"[trial] sentence-transformers did not give the embedding model ({why}); "
          f"using {EMBEDDER} of the starting KB")
    try:
        return onnx_way(start)
    except Exception as e:
        raise TrialError(f"the embedding model {C.MODEL_ID} could not be loaded ({why}), and neither could "
                         f"{EMBEDDER} of the starting KB ({type(e).__name__})") from None


# --- the index --------------------------------------------------------------------------------
class ChromaStore:
    """The chunks of a KB folder: read from its vector index, written as a real build writes them."""

    def check(self) -> None:
        """TrialError when a package the index needs is missing: before anything is written."""
        for package in ("numpy", "chromadb", "rank_bm25"):
            try:
                importlib.import_module(package)
            except ImportError:
                raise TrialError(f"the Python package {package} is missing: a trial writes its index "
                                 f"as a real build does") from None

    def read(self, kb: Path) -> list[dict]:
        """[{"id", "text", "meta", "vector"}] in the order the KB holds them. Chroma is opened on
        a copy: opening can change files, and the starting KB is only read."""
        import chromadb
        import numpy as np
        vdb = Path(kb) / "vector_db"
        if not (vdb / "chroma.sqlite3").is_file():
            raise TrialError("the starting folder has no vector_db: it is no finished KB")
        tmp = Path(tempfile.mkdtemp(prefix="kb-trial-read-"))
        try:
            shutil.copytree(vdb, tmp / "vector_db")
            client = chromadb.PersistentClient(path=str(tmp / "vector_db"))
            got = client.get_collection(C.COLLECTION).get(include=["documents", "metadatas", "embeddings"])
            vectors = np.asarray(got["embeddings"], dtype="float32")
            chunks = [{"id": i, "text": t, "meta": dict(m or {}), "vector": v}
                      for i, t, m, v in zip(got["ids"], got["documents"], got["metadatas"], vectors)]
            with contextlib.suppress(Exception):    # lets go of the files, where Chroma can
                client._system.stop()
            return chunks
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def write(self, out: Path, chunks: list[dict]) -> int:
        import numpy as np
        import build_bm25
        vdb = Path(out) / "vector_db"
        if vdb.exists():
            shutil.rmtree(vdb)
        vdb.mkdir(parents=True)
        count = C.write_collection(vdb, C.COLLECTION, [c["id"] for c in chunks],
                                   np.asarray([c["vector"] for c in chunks], dtype="float32"),
                                   [c["text"] for c in chunks], [c["meta"] for c in chunks])
        build_bm25.build_from_vectordb(Path(out))
        return count


def as_stored(rows: list[dict], taken: set[str]) -> list[dict]:
    """The rows of the section modules as a KB holds them (common.build_vector_db): a second
    row with the same id gets ``__dup<n>``, and every row keeps its own id as ``orig_id``.
    ``taken``: ids the KB holds already; they are added to."""
    seen: dict[str, int] = {}
    out = []
    for r in rows:
        n = seen.get(r["id"], 0)
        seen[r["id"]] = n + 1
        rid = r["id"] if n == 0 else f"{r['id']}__dup{n}"
        if rid in taken:
            raise TrialError(f"two chunks of the trial have the id {rid}")
        taken.add(rid)
        out.append({"id": rid, "text": r["text"], "vector": None,
                    "meta": {**C.coerce_meta(r["meta"]), "orig_id": r["id"]}})
    return out


# --- the sections -----------------------------------------------------------------------------
def section_modules() -> list[tuple[str, str]]:
    import build_kb
    return list(build_kb.SECTION_ORDER)


def wanted_sections(sections: str) -> Optional[set[str]]:
    """The sections named on the command line, or None for all."""
    if sections.strip() == "all":
        return None
    want = {s.strip() for s in sections.split(",") if s.strip()}
    known = [label for _, label in section_modules()]
    unknown = sorted(want - set(known))
    if unknown or not want:
        raise TrialError(f"--sections names no section the build has: {', '.join(unknown) or '(nothing)'}. "
                         f"The sections are {', '.join(known)}")
    return want


def cut(label: str, mod_name: str, idn: C.Identity, model) -> Optional[list[dict]]:
    """The rows of one section from the files a trial has; None when the section has no module."""
    try:
        mod = importlib.import_module(mod_name)
    except ModuleNotFoundError:
        return None
    more = {}
    if "count" in inspect.signature(mod.build).parameters:
        more["count"] = model.count
    return mod.build(idn, **more)


def _checkout(repo: Path) -> dict:
    """The commit of the checkout whose tracked files and chunkers the trial used."""
    def git(*words: str) -> Optional[str]:
        try:
            done = subprocess.run(["git", "-C", str(repo), *words], capture_output=True, text=True)
        except OSError:
            return None
        return done.stdout.strip() if done.returncode == 0 else None
    status = git("status", "--porcelain")
    return {"commit": git("rev-parse", "HEAD"),
            "uncommitted_changes": None if status is None else bool(status)}


def named(start: Path, manifest: dict, registry_sha256: str) -> dict:
    """How the trial's manifest names the KB it started from: by what the KB says of itself and
    by hashes, never by its folder."""
    out = {"version": manifest.get("version"), "tag": (manifest.get("release") or {}).get("tag"),
           "td_build": manifest.get("td_build"), "generated": manifest.get("generated"),
           "chunk_count": manifest.get("chunk_count"), "embedding_model": manifest.get("embedding_model"),
           "operators_sha256": registry_sha256, "manifest_sha256": _sha256(Path(start) / "manifest.json")}
    if manifest.get(MARK):
        out[MARK] = True
        out["trial_from"] = manifest.get("trial_from")
    return out


def _vouched_graph(start: Path) -> Optional[Path]:
    """The graph of the starting KB, once its own receipt or the release pins know its bytes.
    The trial writes a receipt for its folder, and a receipt is a statement of trust."""
    graph = Path(start) / GRAPH
    if not graph.is_file():
        return None
    import importlib.util
    import sys
    ki = sys.modules.get("td_kb_integrity")
    if ki is None:
        path = Path(__file__).resolve().parents[1] / "MCP" / "server_core" / "kb_integrity.py"
        spec = importlib.util.spec_from_file_location("td_kb_integrity", str(path))
        ki = importlib.util.module_from_spec(spec)
        sys.modules["td_kb_integrity"] = ki
        spec.loader.exec_module(ki)
    if not ki.verify_pickle_bytes(graph.read_bytes(), graph, Path(start)):
        raise TrialError("the graph of the starting KB is not the one its receipt or the release names: "
                         "a trial does not copy it and vouch for it")
    return graph


def run(start: Path, out: Optional[Path], sections: str = "all", version: Optional[str] = None,
        repo: Optional[Path] = None, store=None, model=None) -> dict:
    """Make the trial KB in ``out`` and return its manifest. TrialError before anything is
    written when the trial cannot run."""
    repo = Path(repo) if repo is not None else C.REPO
    if version is not None:
        raise TrialError("a trial takes no --version: a trial KB is never published")
    start = Path(start)
    check_folders(start, out, repo)
    out = Path(out)
    want = wanted_sections(sections)
    start_manifest = _json(start / "manifest.json")
    if start_manifest is None:
        raise TrialError("the starting folder has no manifest.json: it is no finished KB")
    idn = TrialIdentity(start, repo)
    graph = _vouched_graph(start)
    store = store if store is not None else ChromaStore()
    store.check()
    model = model if model is not None else load_model(start)
    print(f"[trial] registry of the starting KB: operators={len(idn.operators)} "
          f"concepts={len(idn.concepts)}, TouchDesigner {idn.td_build}; "
          f"{idn.machine_menus_changed} menu records lost values of a computer")

    chunks: list[dict] = []
    counts: dict[str, int] = {}
    taken: set[str] = set()
    with sources(repo):
        for mod_name, label in section_modules():
            if want is not None and label not in want:
                continue
            try:
                rows = cut(label, mod_name, idn, model)
            except FileNotFoundError as e:
                raise TrialError(f"the section {label} cannot be cut in a trial: its source "
                                 f"{Path(e.filename or '').name or 'file'} is missing") from None
            if rows is None:
                continue
            chunks.extend(as_stored(rows, taken))
            counts[label] = len(rows)
            print(f"[trial] {label:12s} -> {len(rows):5d} chunks")
    if not chunks:
        raise TrialError("no section gave a chunk")

    todo = [c for c in chunks if c["vector"] is None]
    for c, v in zip(todo, model.encode([c["text"] for c in todo])):
        c["vector"] = v
    print(f"[trial] {len(todo)} texts embedded with {model.how}")

    # --- everything is checked; now the folder is written ---
    out.mkdir(parents=True, exist_ok=True)
    registry_sha256 = _sha256(start / "operators.json")
    # The word first: from here on nothing can take the folder for a real KB, half written or whole.
    (out / "manifest.json").write_text(json.dumps({
        MARK: True, "complete": False, "trial_from": named(start, start_manifest, registry_sha256)},
        indent=2), encoding="utf-8")
    if idn.machine_menus_changed:
        (out / "operators.json").write_text(json.dumps(idn.raw, indent=2, ensure_ascii=False), encoding="utf-8")
    else:
        shutil.copy2(start / "operators.json", out / "operators.json")
    copied = ["operators.json"]
    if graph is not None:
        shutil.copy2(graph, out / GRAPH)
        copied.append(GRAPH)
    for name in COPIED + WITH_THE_REGISTRY:
        target = out / name
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        if name in WITH_THE_REGISTRY and idn.machine_menus_changed:
            continue
        if (start / name).is_dir():
            shutil.copytree(start / name, target)
            copied.append(name + "/")
        elif (start / name).is_file():
            shutil.copy2(start / name, target)
            copied.append(name)
    count = store.write(out, chunks)

    manifest = {
        MARK: True,
        "trial_from": named(start, start_manifest, registry_sha256),
        "trial_checkout": _checkout(repo),
        "phase": "2-retrieval-stack",
        "generated": datetime.now(timezone.utc).isoformat(),
        "td_build": idn.td_build,
        "embedding_model": C.MODEL_ID,
        "collection": C.COLLECTION,
        "chunk_count": len(chunks),
        "vectordb_count": count,
        "sections": counts,
        "chunk_type_histogram": dict(Counter(c["meta"].get("type") for c in chunks)),
        "store_histogram": dict(Counter(c["meta"].get("__source_store") for c in chunks)),
        "copied_from_the_starting_kb": copied,
        "machine_menu_records_changed": idn.machine_menus_changed,
        "embedded_with": model.how,
        "search_files": start_manifest.get("search_files") if "param_lane/" in copied else None,
        "notes": "A trial KB (kb_build/trial.py): made to score a chunking, never published. Registry, "
                 "graph and models are those of the starting KB.",
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out / "sources.lock.json").write_text(json.dumps({
        MARK: True, "td_build": idn.td_build, "embedding_model": C.MODEL_ID,
        "generated": manifest["generated"], "inputs": [
            {"path": "operators.json of the starting KB", "sha256": registry_sha256}]}, indent=2), encoding="utf-8")
    C.write_kb_receipt(out, "kb_build trial")
    print(f"[trial] staged {len(chunks)} chunks. This KB is a TRIAL: it is scored, never published.")
    return manifest


def main(args) -> int:
    """For build_kb.py: 0, or 2 with the reason when the trial does not run."""
    print("[trial] TRIAL build from a finished KB: no TouchDesigner, no main tree, no corpus")
    try:
        for option in ("no_vectordb", "no_models"):
            if getattr(args, option, False):
                raise TrialError(f"a trial takes no --{option.replace('_', '-')}: it copies the models and "
                                 f"always writes its index")
        run(Path(args.trial_from), None if args.out == str(C.OUT) else Path(args.out), args.sections,
            version=args.version)
    except TrialError as e:
        print(f"[trial] REFUSED -- {e}. Nothing was written.")
        return 2
    return 0
