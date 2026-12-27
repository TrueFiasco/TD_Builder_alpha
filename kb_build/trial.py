"""A trial build of the KB: it starts from a finished KB and needs no TouchDesigner (tickets 349, 350).

    python kb_build/build_kb.py --trial-from <KB folder> --out <new folder> --sections operators,build

A trial is for trying a changed chunker and scoring the result. It is never published.

- The registry is the finished ``operators.json`` of the starting KB, as it is. No correction, no
  note and no tuplet is applied: a finished registry holds them already. Only the rule of
  ``machine_menus.py`` runs over it, so that values of a computer never reach a trial.
- The sections read the tracked files of the checkout this code sits in. The corpus folders point
  to an empty place while a trial runs: also on a computer that has the corpus, a trial reads none
  of it, so it gives the same chunks everywhere.
- The graph, the models and the registry are copied from the starting KB, not rebuilt.
- A section that is not named in ``--sections``, or whose source a trial does not have, takes its
  chunks unchanged from the starting KB. So does one guide without its page. No chunk disappears
  because a source is missing. A section that IS named must be cut anew, or the trial stops.
- Palette and concepts are cut anew from inputs recovered from the starting KB's chunks.
- A text the starting KB holds keeps its vector. First 100 of its texts are embedded and compared
  with the vectors it holds; a difference over 1e-5 stops the trial. With another embedding model
  or setting, every text is embedded anew.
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
import re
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


# The most a number of a vector may differ between the starting KB and the model of the trial,
# and how many texts are compared. Rounding gave 2.8e-7 over all texts of kb-v0.2.2 (ticket 340);
# a model that left out the step which sets vectors to length 1 was off by far more.
VECTOR_LIMIT = 1e-5
COMPARED = 100

# Which section made a chunk, by the store its metadata names.
SECTION_OF_STORE = {
    C.STORE_BLOCK: "palette", C.STORE_RECIPE: "recipes", C.STORE_GUIDE: "guides",
    C.STORE_EXAMPLE: "examples", C.STORE_OPERATOR: "operators", C.STORE_PARAM: "operators",
    C.STORE_PYTHON: "python", C.STORE_CONCEPT: "concepts", C.STORE_BUILD: "build",
}


class TrialError(RuntimeError):
    """Why a trial does not run, in one sentence. Nothing was written."""


class CannotRecover(RuntimeError):
    """Why a section's inputs could not be taken out of the starting KB's chunks."""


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
        truth = empty / "operator_ground_truth"
        new = {
            "RES": empty, "HAIKU": empty / "haiku_output", "PAL_LOSSLESS": empty / "palette_lossless",
            "SNIPPETS": empty / "snippets", "GT": truth, "PARAMS_GT": truth / "params",
            # The old corpus copy of the operator types: it is not there, and nothing may read it.
            "GT_OPERATOR_TYPES_LEGACY": truth / C.GT_OPERATOR_TYPES_LEGACY.name,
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


def load_model(start: Path, torch_way: Callable = _TorchModel, onnx_way: Callable = _OnnxModel,
               kb_model_fits: bool = True):
    """The embedding model of a trial: ``count(text)`` and ``encode(texts)``.

    Loaded as a real build loads it. Where that fails (no sentence-transformers, or the model
    cannot be fetched), the ONNX file of the same model in the starting KB is used: unless the
    trial embeds with another model or setting than that KB (``kb_model_fits`` False)."""
    try:
        return torch_way()
    except Exception as e:              # its message can hold a folder of this computer
        why = type(e).__name__
    if not kb_model_fits:
        raise TrialError(f"the embedding model {C.MODEL_ID} could not be loaded ({why}), and the file the "
                         f"starting KB holds is of another model or setting")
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


def corpus_needs(label: str) -> list[Path]:
    """The corpus files a section opens, beside the registry and tracked files. Under sources()
    they lie in the trial's own empty folder, so one is there only when the trial put it there.
    The guides are not here: each guide has a page of its own (ingest_guides.build, ``missing``).
    tests/unit/test_kb_build_trial_carry_over.py holds this list against the modules' INPUTS."""
    return {
        "palette": [C.PAL_LOSSLESS / "enriched_index.json", C.HAIKU / "palette_descriptions.yaml"],
        "concepts": [C.HAIKU / "concept_semantic_descriptions.yaml"],
        "examples": [C.SNIPPETS / "index.tsv"],
        "python": [C.HAIKU / name for name in (
            "base_class_semantics.yaml", "class_semantic_descriptions.yaml",
            "python_patterns_semantics.yaml", "python_callbacks_semantics.yaml")],
    }.get(label, [])


def cut(label: str, mod_name: str, idn: C.Identity, model) -> Optional[tuple[list[dict], list[str]]]:
    """(the rows of one section from the files a trial has, the page stems of the guides it
    could not read); None when the section has no module. FileNotFoundError when a source of
    the section is missing: the module is then not run at all, so nothing of an installed
    TouchDesigner is read on a computer that has one."""
    try:
        mod = importlib.import_module(mod_name)
    except ModuleNotFoundError:
        return None
    for path in corpus_needs(label):
        if not path.is_file():
            raise FileNotFoundError(2, "a source of the section is missing", str(path))
    takes = inspect.signature(mod.build).parameters
    more, missing = {}, []
    if "count" in takes:
        more["count"] = model.count
    if "missing" in takes:
        more["missing"] = missing
    return mod.build(idn, **more), missing


def by_section(chunks: list[dict], manifest: dict) -> dict[str, list[dict]]:
    """The chunks of the starting KB by the section that made them, each in the KB's order.
    TrialError when a chunk is of no known section, or the KB's manifest counts otherwise."""
    groups: dict[str, list[dict]] = {}
    for c in chunks:
        store = c["meta"].get("__source_store")
        if store not in SECTION_OF_STORE:
            raise TrialError(f"a chunk of the starting KB names the store {store!r}, which is of no "
                             f"section this code knows (trial.SECTION_OF_STORE)")
        groups.setdefault(SECTION_OF_STORE[store], []).append(c)
    told = manifest.get("sections")
    if isinstance(told, dict):
        got = {label: len(found) for label, found in groups.items()}
        want = {label: n for label, n in told.items() if n}
        differ = sorted(label for label in {*got, *want} if got.get(label, 0) != want.get(label, 0))
        if differ:
            raise TrialError("the chunks of the starting KB are not what its manifest counts: " + "; ".join(
                f"{label} has {got.get(label, 0)} chunks, the manifest says {want.get(label, 0)}"
                for label in differ))
    return groups


# --- vectors ----------------------------------------------------------------------------------
def embedding_setting() -> dict:
    """What decides a vector: the model, the length it reads, and whether the build asks the
    model to set the vector to length 1 (common.build_vector_db does not: the model does it)."""
    import chunking
    return {"model": C.MODEL_ID, "normalize": False, "max_tokens": chunking.EMBED_MAX_TOKENS}


def setting_of(manifest: dict) -> dict:
    """The embedding setting of a finished KB. A trial's manifest records it; a KB from a real
    build names its model, and every such build so far read 256 tokens and asked for no length."""
    kept = manifest.get("embedding")
    if isinstance(kept, dict):
        return kept
    return {"model": manifest.get("embedding_model"), "normalize": False, "max_tokens": 256}


def compare_vectors(chunks: list[dict], model) -> tuple[int, float]:
    """Embed COMPARED texts of the starting KB, spread over all of it, and compare with the
    vectors it holds: (how many, the largest difference in any number). TrialError over the limit."""
    import numpy as np
    n = len(chunks)
    k = min(COMPARED, n)
    sample = [chunks[i * n // k] for i in range(k)]
    got = np.asarray(model.encode([c["text"] for c in sample]), dtype="float32")
    held = np.asarray([c["vector"] for c in sample], dtype="float32")
    wrong = "the embedding model gives other vectors than the starting KB holds"
    then = ("No vector of that KB can be kept, so the trial stops. Check the model first: a model "
            "cache that is not whole can leave out the step that sets vectors to length 1")
    if got.shape != held.shape:
        raise TrialError(f"{wrong}: {got.shape[-1]} numbers for a text, where the KB has {held.shape[-1]}. {then}")
    most = float(np.abs(got - held).max())
    if not most <= VECTOR_LIMIT:            # nan is caught too
        raise TrialError(f"{wrong}: in {k} texts the largest difference of a number is {most:.2g}, "
                         f"and {VECTOR_LIMIT:.2g} is allowed. {then}")
    return k, most


# --- inputs recovered from the starting KB's chunks -------------------------------------------
# The corpus files of two sections can be taken out of the chunks a real build made from them.
# These functions know the form of those chunks, as kb-v0.3.0 holds them. They give the chunkers
# what the chunks show, which is not always what the file held:
#   - a palette description that came from the tracked catalog is recovered as a description,
#     so a later edit of the catalog's own summary does not show for that component;
#   - a concept whose page has a written stub shows that stub, not the term file's line;
#   - a concept note that was taken out of the code since stays in the recovered line.
_READ_CALL = re.compile(r" \[read: get_operator_info\(.*\)\]$")
_RELATED = re.compile(r" Related operators: [^.]+\.$")


def _write_as_read(path: Path, doc, as_yaml: bool) -> None:
    """Write ``doc`` and make sure the section module reads back the very same."""
    import yaml
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=10 ** 9) if as_yaml
            else json.dumps(doc, ensure_ascii=False))
    path.write_text(text, encoding="utf-8")
    back = yaml.safe_load(path.read_text(encoding="utf-8")) if as_yaml else json.loads(path.read_text(encoding="utf-8"))
    if back != doc or (isinstance(doc, dict) and list(back) != list(doc)):
        path.unlink()
        raise CannotRecover(f"{path.name} does not read back as it was written")


def _palette_summary(text: str, name: str, category) -> str:
    head = f"PALETTE USE-CASE: {name} ({category}). "
    rest = text[len(head):]
    # The tags stand in small letters before this, so the last "When you need" opens them.
    end = rest.rfind(f", use the prebuilt {name} component rather than building it from scratch. Tags: ")
    cut_at = rest.rfind(" When you need ", 0, end + 1) if end >= 0 else -1
    if not text.startswith(head) or cut_at < 0:
        raise CannotRecover("a palette use-case chunk is not in the form this code knows")
    return rest[:cut_at]


def recover_palette(chunks: list[dict], corpus: Path) -> None:
    """Write ``palette_lossless/enriched_index.json`` and ``haiku_output/palette_descriptions.yaml``
    under ``corpus`` from the palette chunks of the starting KB. CannotRecover when they are not
    in the form this code knows."""
    if not chunks:
        raise CannotRecover("the starting KB holds no palette chunks")
    inner: dict[str, dict] = {}
    described: dict[str, str] = {}
    for c in chunks:
        meta = c["meta"]
        name, kind = meta.get("name"), meta.get("type")
        if not isinstance(name, str) or not name:
            raise CannotRecover("a palette chunk names no component")
        entry = inner.setdefault(name, {})
        if kind == "block_overview":
            entry.update({key: meta[key] for key in ("operator_count", "complexity") if key in meta})
        elif kind == "block_io":
            listed = meta.get("contained_operators")
            if not isinstance(listed, str) or not listed:
                raise CannotRecover("a palette chunk does not list its inner operators as a build lists them")
            entry["contained_operators"] = listed.split("|")
        elif kind == "block_usecase":
            described[name] = _palette_summary(c["text"], name, meta.get("category"))
        else:
            raise CannotRecover(f"a palette chunk has the type {kind!r}, which this code does not know")
    if set(described) != set(inner):
        raise CannotRecover("a palette component has no use-case chunk")
    # The section looks both up by the name without case and marks: two names that read the
    # same there must say the same.
    for table in (inner, described):
        seen: dict[str, object] = {}
        for name, value in table.items():
            if seen.setdefault(C._norm(name), value) != value:
                raise CannotRecover("two palette components share a name and differ")
    _write_as_read(Path(corpus) / "palette_lossless" / "enriched_index.json", {"palettes": inner}, as_yaml=False)
    _write_as_read(Path(corpus) / "haiku_output" / "palette_descriptions.yaml",
                   {"recovered from the chunks of the starting KB": {n: d for n, d in described.items() if d}},
                   as_yaml=True)


def recover_concepts(chunks: list[dict], corpus: Path, idn) -> None:
    """Write ``haiku_output/concept_semantic_descriptions.yaml`` under ``corpus``: for every
    term of the term file, the line its chunk shows. A chunk made from a page record
    (``entry_source``) is not of the file: the section makes it again from the registry.

    A chunk reads ``CONCEPT: <term> — <line><related operators><note><call>``. The related
    operators and the note are worked out as the section does it, and taken off when the chunk
    ends in them. When it does not (the code changed since), they are found by their words."""
    import ingest_concepts
    if not chunks:
        raise CannotRecover("the starting KB holds no concept chunks")
    related = ingest_concepts._concept_to_ops(idn)
    terms: dict = {}
    for c in chunks:
        meta = c["meta"]
        if meta.get("type") != "concept":
            raise CannotRecover(f"a concept chunk has the type {meta.get('type')!r}, which this code does not know")
        if meta.get("entry_source"):
            continue
        term = meta.get("term")
        head = f"CONCEPT: {term} — "
        if term is None or term in terms or not c["text"].startswith(head):
            raise CannotRecover("a concept chunk is not in the form this code knows")
        rest = _READ_CALL.sub("", c["text"][len(head):])
        names = related.get(C._norm(term), [])[:5]
        tail = ((f" Related operators: {', '.join(names)}." if names else "")
                + (f" {ingest_concepts.CONCEPT_NOTES[term]}" if term in ingest_concepts.CONCEPT_NOTES else ""))
        if tail and rest.endswith(tail):
            rest = rest[:-len(tail)]
        elif tail:
            note = rest.rfind(" NOTE: ")
            rest = _RELATED.sub("", rest[:note] if note >= 0 else rest)
        terms[term] = rest
    if not terms:
        raise CannotRecover("the starting KB holds no concept chunk of a term")
    _write_as_read(Path(corpus) / "haiku_output" / "concept_semantic_descriptions.yaml", terms, as_yaml=True)


RECOVERED = {"palette": lambda chunks, corpus, idn: recover_palette(chunks, corpus),
             "concepts": recover_concepts}
FROM_CHUNKS = "inputs recovered from the starting KB's chunks, and tracked files"


def assemble(idn, groups: dict[str, list[dict]], want: Optional[set[str]], model, repo: Path) -> tuple[list[dict], dict]:
    """(the chunks of the trial, {section: {"made", "carried_over", ...}}). A chunk that is made
    has no vector yet; one that is carried over is the starting KB's own."""
    chunks: list[dict] = []
    told: dict[str, dict] = {}
    taken: set[str] = set()
    with sources(repo) as corpus:
        for mod_name, label in section_modules():
            held = groups.get(label, [])
            named = want is not None and label in want
            rows, carried, why, source = [], [], None, None
            if want is not None and not named:
                if not held:
                    continue
                carried, why = held, "not named in --sections"
            else:
                try:
                    if label in RECOVERED:
                        RECOVERED[label](held, corpus, idn)
                        source = FROM_CHUNKS
                    got = cut(label, mod_name, idn, model)
                    if got is None and not held:
                        continue                    # a section without a module, as in a real build
                    if got is None:
                        why = "the build has no module for this section"
                    else:
                        rows, missing = got
                        if missing and not rows:
                            why = "the pages of all its guides are missing"
                        elif missing:
                            prefixes = tuple(f"guide:{C.slug(stem)}:" for stem in missing)
                            carried = [c for c in held if c["id"].startswith(prefixes)]
                            why = (f"the pages of {len(missing)} guides are missing "
                                   f"({', '.join(stem.replace('_', ' ') for stem in missing)})")
                except CannotRecover as e:
                    why = f"its inputs could not be recovered from the starting KB's chunks: {e}"
                except FileNotFoundError as e:
                    why = f"its source {Path(e.filename or '').name or '(a file)'} is missing"
                if why and not rows:
                    if named:
                        raise TrialError(f"the section {label} is named in --sections, but a trial cannot cut "
                                         f"it anew: {why}. Leave its name out and it is carried over from "
                                         f"the starting KB")
                    carried, source = held, None
            chunks.extend(as_stored(rows, taken))
            for c in carried:
                if c["id"] in taken:
                    raise TrialError(f"two chunks of the trial have the id {c['id']}")
                taken.add(c["id"])
                chunks.append(dict(c))
            told[label] = {"made": len(rows), "carried_over": len(carried),
                           **({"why": why} if why else {}), **({"from": source} if source else {})}
            print(f"[trial] {label:12s} {len(rows):5d} made, {len(carried):5d} carried over"
                  + (f"  ({why})" if why else ""))
    return chunks, told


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
    start_chunks = store.read(start)
    groups = by_section(start_chunks, start_manifest)
    setting = embedding_setting()
    keep = setting == setting_of(start_manifest)
    model = model if model is not None else load_model(start, kb_model_fits=keep)
    print(f"[trial] registry of the starting KB: operators={len(idn.operators)} "
          f"concepts={len(idn.concepts)}, TouchDesigner {idn.td_build}; "
          f"{idn.machine_menus_changed} menu records lost values of a computer")
    vectors = {"kept": 0, "embedded": 0, "compared": 0}
    if keep and start_chunks:
        vectors["compared"], vectors["largest_difference"] = compare_vectors(start_chunks, model)
        vectors["allowed"] = VECTOR_LIMIT
        print(f"[trial] {vectors['compared']} texts of the starting KB embedded and compared: the largest "
              f"difference is {vectors['largest_difference']:.2g} ({VECTOR_LIMIT:.2g} is allowed)")
    elif not keep:
        vectors["why"] = ("the embedding model or a setting is not the starting KB's "
                          f"({json.dumps(setting_of(start_manifest))} there), so every text is embedded anew")
        print(f"[trial] {vectors['why']}")

    chunks, told = assemble(idn, groups, want, model, repo)
    if not chunks:
        raise TrialError("no section gave a chunk")
    if idn.machine_menus_changed and told.get("operators", {}).get("carried_over"):
        raise TrialError(f"{idn.machine_menus_changed} menu records of the starting registry held values of a "
                         f"computer, and the operators chunks of that KB were cut from them: name operators "
                         f"in --sections, so that they are cut anew")

    known = {c["text"]: c["vector"] for c in start_chunks} if keep else {}
    for c in chunks:
        c["vector"] = known.get(c["text"])
    todo = [c for c in chunks if c["vector"] is None]
    if todo:
        for c, v in zip(todo, model.encode([c["text"] for c in todo])):
            c["vector"] = v
    vectors["kept"], vectors["embedded"] = len(chunks) - len(todo), len(todo)
    print(f"[trial] {vectors['kept']} vectors kept, {vectors['embedded']} texts embedded with {model.how}")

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
        "sections": {label: rec["made"] + rec["carried_over"] for label, rec in told.items()},
        "trial_sections": told,
        "embedding": setting,
        "vectors": vectors,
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
