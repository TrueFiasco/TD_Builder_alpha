# KB — TD Builder knowledge base

This folder is TD Builder's knowledge base. Most of it is **not committed to git** — the large
generated artifacts (~410 MB extracted, ~287 MiB zipped) ship as a single GitHub Release asset and are
fetched on install, which keeps the repo lean.

## Populate it (one command)

```powershell
.\.venv\Scripts\python.exe scripts\fetch_vector_db.py
```

Downloads `td_builder_kb_v0.3.0.zip` over public HTTPS (no API key, no `gh`, no GitHub account),
verifies its sha256, and extracts the runtime artifacts below into this folder. Re-running does
nothing while that release is in place, and updates a KB fetched from an older one (the old files
move to `previous-<date>/` here). `.\.venv\Scripts\python.exe scripts\check_deps.py` confirms the result.

**When updating, close your AI app first** (Claude, Cursor, ChatGPT): its running TD Builder server
keeps these files in use, and the script then stops without changing anything. Open the app again
afterwards; the server reads the knowledge base only when it starts.

## Contents

| File / dir | What it is | Ships how |
|---|---|---|
| `operators.json` (~38 MB) | Enriched operator specs — the source of truth for validation + lookups | **fetched** |
| `operators.base.json.xz` (~1.3 MB) | The registry the KB was built from, for the next KB build; nothing else reads it | **fetched** |
| `knowledge_graph_enhanced.gpickle` (~10 MB) | The knowledge graph (operators, params, examples, patterns) | **fetched** |
| `vector_db/` (~53 MB) | ChromaDB vector store — 7,950 condensed pointer chunks, embedded with **all-MiniLM-L6-v2** (local, key-free) | **fetched** |
| `lexical_index/bm25.pkl` (~11 MB) | BM25 lexical index backing hybrid (dense + sparse) retrieval | **fetched** |
| `param_lane/` (~18 MB) | A vector for each parameter's own text. Nothing in 0.3.0 reads it: the search that does follows in 0.3.1 | **fetched** |
| `models/ms-marco-MiniLM-L-6-v2/` (~175 MB) | Bundled cross-encoder reranker (offline, key-free). `model.safetensors` is what the server reads; `model.onnx` is not read by 0.3.0: the search that reads it follows in 0.3.1 | **fetched** |
| `models/all-MiniLM-L6-v2/` (~87 MB) | The embedding model as `model.onnx`. Nothing in 0.3.0 reads it: the search that does follows in 0.3.1 | **fetched** |
| `sources.lock.json` | Build provenance (pinned source revisions) | **fetched** |
| `kb_receipt.json` | Load-time trust receipt — sha256 of the pickled artifacts, written by the fetch/build that produced them (machine-local, never committed) | written on fetch |
| `wiki_supplemental/` | Hand-authored GLSL how-to guides (`Write_a_GLSL_TOP.md`, `Write_GLSL_POPs.md`, `Write_a_GLSL_Material.md`) | committed |
| `docked_dats.json` | Per-op docked-DAT specs used by the builder | committed |
| `guide_stubs.json` | Own-words stub, use and "read when" for each guide page (the `concepts` of `operators.json` and the `wiki_supplemental/` guides), keyed by page file, each with its raw source file and hash; `get_operator_info` serves pages with them (ticket 56); `scripts/check_guide_stubs.py` checks them (own words, no machine or personal data) and lists stubs whose source changed | committed |
| `manifest.json` | KB bundle metadata (sections, chunk histogram, retrieval stack) | committed |

## Retrieval stack (v0.2)

Search runs a hybrid pipeline: **dense (all-MiniLM-L6-v2) + BM25 → RRF(k=60) → operator-aware router →
cross-encoder rerank → calibrated score-floor + dedup** (see `MCP/server_core/search/retrieval_stack.py`).
The `graphrag.json` chunk file from v0.1.x is gone — those chunks now live as condensed pointer chunks in
`vector_db/` and hydrate from `operators.json` at query time.

## Embedding model — do not change

The vector store was built with `all-MiniLM-L6-v2` (384-dim). Query-time embedding **must** use the
same model — it does by default (`EMBEDDING_PROVIDER=local` in `Config/.env`). Pointing the embedding
provider at a cloud model would mismatch the store and break search. This is what keeps the whole
system key-free. (`models/` holds both: the embedder and the reranker, which is a *cross-encoder*.)

## Pickle integrity (load-time trust boundary)

The server **refuses to unpickle** `lexical_index/bm25.pkl` and
`knowledge_graph_enhanced.gpickle` unless their sha256 matches `kb_receipt.json` here or the
pinned `artifact_sha256` map in `scripts/vector_db_release.json`. A fetched release KB verifies
automatically; if you rebuilt or hand-edited the KB, bless it with `python scripts/receipt_kb.py`
(`--check` audits without writing). On refusal the server keeps running with that channel off:
BM25 refused → dense-only search, graph refused → graph features off — the fix is a re-fetch or a
receipt, never ignoring the error.

**Scope:** this is defense-in-depth against a KB that arrived **corrupted through the distribution
path** (a bad download — caught by the zip sha256 before extraction — or a poisoned build cache —
caught here at load time). It is **not** protection against someone who can already write this
folder: such an attacker can forge `kb_receipt.json` too, and write access to the install already
means the machine is compromised.

## Notes

- The bundle is version-pinned + sha256-verified in `scripts/vector_db_release.json`; a new KB build
  bumps the tag + hash there **and** the `artifact_sha256` pins (`scripts/receipt_kb.py --print-pins`).
- `sources/` (snippet/palette capture inputs) and the KB-build QA artifacts are **not shipped** — they
  live only in the dev repo.

See `docs/KB_CONTENTS.md` for the longer write-up.
