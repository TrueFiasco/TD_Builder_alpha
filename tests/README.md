# tests/ — acceptance + smoke gate

A small, fast gate to confirm a working install. This is **not** a benchmark suite (the
quality-measurement harness lives in the dev repo, not the release).

## Run it
```powershell
py -3.11 -m pytest tests\acceptance tests\measure -q     # 54 checks
```

- **Offline checks** (server identity, tool inventory, KB search, `td_validate`/`td_convert`/
  `td_build_project`, `get_expert_prompt`, `expand_toe_file`) run against the **`td-builder`** server (18 tools).
- **Live checks** (identity / topology / capture / diagnostics / CRUD) run against the
  **`td-builder-live`** server (24 tools) and need TouchDesigner open (WebServer DAT on `:9981`).
  With TD down they still pass via the graceful "not running" path. The CRUD round-trip
  (P19) and the checkpoint (P20) additionally require `TD_ACCEPT_LIVE=1` — P19 mutates the
  open project (inside a throwaway sandbox container) and P20 writes a file beside it, so a
  reachable port alone is not treated as consent. To keep a run away from an open
  TouchDesigner altogether, set `TD_API_URL=http://127.0.0.1:9`.
- A pull request that adds or removes a live check updates
  [`docs/WHAT_IS_TESTED.md`](../docs/WHAT_IS_TESTED.md) in the same pull request. The docs lint
  fails when a live probe, or the webserver component's version on the branch, is not named there.
- The first KB-dependent test loads the knowledge base (about half a minute).

## Layout
| File | Role |
|---|---|
| `acceptance/test_acceptance.py` | The main probes P01–P21 (offline + live). |
| `measure/test_smoke.py` | Server-loads + tool-inventory + 7-stage validate smoke. |
| `measure/_server.py`, `measure/probe.py` | In-process loaders for the two servers + the probe used by `conftest.py`. |
| `engine/` | Unit tests for the TD-file engine (builder, expand, quoting, validators, …). Not part of the quick gate above — run with `py -3.11 -m pytest tests\engine -q`. |
| `conftest.py` | `probe` (offline) + `live_probe` (live) fixtures; warms the KB before KB tests. |
| `time_limit.py` | Ends a run in which a test hangs, with one thread for all tests (Windows). |
