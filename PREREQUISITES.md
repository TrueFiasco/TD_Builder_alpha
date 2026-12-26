# Prerequisites

## Required

| Requirement | Version / notes |
|---|---|
| **Python** | `>=3.10,<3.14`. **3.11 recommended.** Python 3.14+ is **not supported** (ChromaDB / its deps). |
| **pip packages** | `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"` from the release root. Core deps: `mcp`, `sentence-transformers`, `chromadb`, `numpy`, `scikit-learn`, `networkx`, `pyyaml`, `jsonschema`, `httpx`. **No API-key packages** — this release is key-free. |
| **An MCP-capable client** | Claude Code, Claude Desktop, ChatGPT Desktop, or Cursor (see `docs/SETUP/` and `MCP/README.md`). |

## Required only for some features

| Feature | Needs |
|---|---|
| The knowledge base (semantic search + operator/graph data) | `.\.venv\Scripts\python.exe scripts\fetch_vector_db.py` (public HTTPS download, ~287 MiB zip → ~410 MB extracted) |
| Live-TD tools (`create_td_node`, `capture_top_output`, …) via the `td-builder-live` server | **TouchDesigner 2025+** running, with `MCP/td-webserver/mcp_webserver_base.tox` imported. Its WebServer DAT listens on port 9981 on every network interface by default, guarded by a token; the live server calls `http://127.0.0.1:9981` (override via `TD_API_URL`). `TD_BUILDER_LIVE_LOCAL_ONLY=1` in TouchDesigner's own environment locks it to this machine (see `MCP/COMM_LAYER.md`). The lock needs TouchDesigner 2025.33070 or newer: with it on, the live tools get no answer on 2025.32820. |
| Final `.toe` file (not just `.toe.dir`) | TouchDesigner's `toecollapse` CLI, and `toeexpand` to check the file (both ship with TD). They are found in `C:\Program Files\Derivative`; if TouchDesigner is somewhere else, set `TD_BIN_DIR` to its `bin` folder in the `env` block of the `td-builder` server. |

> There is **no API key** anywhere in this release. KB search uses a local embedding model.

## Verify the install

```powershell
.\.venv\Scripts\python.exe scripts\check_deps.py     # green checklist: Python, deps, KB present
.\.venv\Scripts\python.exe -m pytest tests\acceptance tests\measure -q   # about 50 checks, none should fail
```

Both lines name the venv's Python on purpose: `py -3.11` starts the system Python, which does not
have the packages.
