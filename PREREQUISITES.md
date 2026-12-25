# Prerequisites

## Required

| Requirement | Version / notes |
|---|---|
| **Python** | `>=3.10,<3.14`. **3.11 recommended.** Python 3.14+ is **not supported** (ChromaDB / its deps). |
| **pip packages** | `pip install -e ".[dev]"` from the release root. Core deps: `mcp`, `sentence-transformers`, `chromadb`, `numpy`, `scikit-learn`, `networkx`, `pyyaml`, `jsonschema`, `httpx`. **No API-key packages** — this release is key-free. |
| **An MCP-capable client** | Claude Code, Claude Desktop, ChatGPT Desktop, or Cursor (see `docs/SETUP/` and `MCP/README.md`). |

## Required only for some features

| Feature | Needs |
|---|---|
| The knowledge base (semantic search + operator/graph data) | `python scripts/fetch_vector_db.py` (public HTTPS download, ~108 MB zip → ~180 MB extracted) |
| Live-TD tools (`create_td_node`, `capture_top_output`, …) via the `td-builder-live` server | **TouchDesigner 2025+** running, with `MCP/td-webserver/mcp_webserver_base.tox` imported. Its WebServer DAT listens on port 9981 on every network interface by default, guarded by a token; the live server calls `http://127.0.0.1:9981` (override via `TD_API_URL`). `TD_BUILDER_LIVE_LOCAL_ONLY=1` in TouchDesigner's own environment locks it to this machine (see `MCP/COMM_LAYER.md`). The lock needs TouchDesigner 2025.33070 or newer: with it on, the live tools get no answer on 2025.32820. |
| Final `.toe` file (not just `.toe.dir`) | TouchDesigner's `toecollapse` CLI, and `toeexpand` to check the file (both ship with TD). |

> There is **no API key** anywhere in this release. KB search uses a local embedding model.

## Verify the install

```powershell
python scripts\check_deps.py     # green checklist: Python, deps, KB present
py -3.11 -m pytest tests\acceptance tests\measure -q   # ~22 checks (live tests need TD open)
```
