# Config — how to set up TD Builder

TD Builder is **key-free**: no API keys are required or used. Configuration is minimal, and there
is **one config story**. Precedence, highest first:

1. **Environment variables** — e.g. the `"env"` block of your MCP client config (see `MCP/README.md`).
2. **`.env` at the release root** — copy `Config/.env.template` there and edit.
3. **`Config/search_config.json`** — JSON defaults for the search stack.
4. Code defaults (identical to the shipped files above).

These are the locations the code actually loads (`MCP/server_core/config/__init__.py`); a legacy
`.env` / `search_config.json` under `MCP/server_core/` is still honored as a fallback, but don't
put new config there.

## Files here
| File | What it does |
|---|---|
| `.env.template` | Copy to `.env` at the **release root** and edit if needed. |
| `search_config.json` | JSON defaults for the KB search stack. Environment variables / `.env` override it. |

## The knobs

```ini
# .env  (copy from Config/.env.template, place at the release root)
EMBEDDING_PROVIDER=local            # local only — this release has no cloud providers
EMBEDDING_MODEL=all-MiniLM-L6-v2    # must match the store; KB/manifest.json is authoritative
UNIFIED_VECTORDB_PATH=KB/vector_db  # relative paths resolve against the release root
GRAPH_DATA_PATH=KB/knowledge_graph_enhanced.gpickle
# TD_BUILDER_ROOT=C:/path/to/this/release   # set to make the install relocatable
```

> **Why local-only?** The shipped vector store was embedded with `all-MiniLM-L6-v2`. A different
> query embedder would embed queries in a different vector space and break search — so the KB's own
> `KB/manifest.json` is authoritative for the model, and an `EMBEDDING_MODEL` that disagrees with it
> makes semantic search fail loudly at load instead of returning garbage. Local embedding is the
> correct — and key-free — path.

## `TD_BUILDER_ROOT` (relocation)
Set `TD_BUILDER_ROOT` to this release folder's absolute path (in the MCP client config, see
`MCP/README.md`). The servers then resolve `KB/`, `Agents/`, `Config/`, and the root `.env` from
there regardless of where you run them from — so you can move/copy the folder anywhere.

## `TD_USER_PALETTE_DIR` (register_component palette root)
`register_component(save_to_palette=true)` copies your `.tox` into TouchDesigner's user
palette so a build that references `app.userPaletteFolder + '/<folder>/<name>.tox'`
resolves when the project is opened in TD. The offline server resolves that palette root,
highest precedence first: **`TD_USER_PALETTE_DIR`** (env override) > the Windows
*Documents* known-folder (OneDrive-redirect aware) > home-based fallbacks
(`paths.user_palette_dir()`).

Set `TD_USER_PALETTE_DIR` to your real TD user-palette folder whenever the auto-resolved
root is wrong — a non-standard Documents location, a non-Windows host, or a TD install
whose `app.userPaletteFolder` differs. Point it at the same folder TouchDesigner reports
for `app.userPaletteFolder`; `register_component` writes there and the build's palette
reference reads back from it at open time. It is read from the process environment (or the
root `.env`), like the other offline knobs above.

## TouchDesigner endpoint (live server only)
- `TD_API_URL` (default `http://127.0.0.1:9981`) — the WebServer DAT the live tools talk to.
- `TD_API_TOKEN` — shared-secret token the live server presents to the TD webserver (local
  authentication). Generated automatically on first run if absent.
- `TD_API_TOKEN_FILE` — path to a file holding that token instead of the env var (default:
  `~/.td_builder/api_token`; see `MCP/COMM_LAYER.md` for the full auth story).

- `TD_LIVE_ERROR_CHECK` (default: on) — after each live edit the client reads the errors of the
  edited component before and after it and says which are new, still there and gone, or that
  nothing is new (two extra reads, the timeline read along with them). `0`, `off`, `false` or `no` switches it off.

- `TD_BUILDER_LIVE_ANY_ACCOUNT` (default: unset) — unset, the client sends a call only when every
  program that listens on TouchDesigner's port runs under its own account (on Windows, with
  TouchDesigner on the same computer). Set to `1` for a TouchDesigner under another account or
  started as administrator, or for a port that Windows itself forwards. See `MCP/COMM_LAYER.md`,
  "Who is on the port".

Set these in the MCP client config's `"env"` block for `td-builder-live` (see `MCP/README.md`).
The **live server reads only the process environment** — it does not load the root `.env` (that
file feeds the offline server's search stack).

Five settings belong to **TouchDesigner's own environment**, not to the MCP client config, because
the webserver component inside TouchDesigner reads them:
- `TD_BUILDER_LIVE_LOCAL_ONLY` (default: unset) — unset, the component's port answers every
  machine on the network that presents the token. Set to `1`, the port is bound to `127.0.0.1`,
  and the component answers only while it is. Set it where TouchDesigner will inherit it
  (Windows: `setx TD_BUILDER_LIVE_LOCAL_ONLY 1`), then restart TouchDesigner. See
  `MCP/COMM_LAYER.md`, "Local-only lock".
- `TD_BUILDER_LIVE_UNDO` (default: unset = on) — unset, each live edit (a node tool,
  `exec_node_method`, one `execute_python_script` call) is one undo step in TouchDesigner's
  Edit > Undo. Set to `0` (or `false`/`no`/`off`) to make no undo steps, as before MCP API 1.9.0.
  Read on every edit. See `MCP/td-webserver/README.md`, "Undo".
- `TD_BUILDER_LIVE_MAX_REQUEST_BYTES` (default: 8388608, 8 MiB) — the largest request body the
  component acts on; a larger one is refused with HTTP 413 before any script runs. The live server
  reads the same variable from its own environment and does not send a larger body. Read on every
  request; a value that is not a whole number above 0 is ignored. Since MCP API 1.11.0. See
  `MCP/td-webserver/README.md`, "Request size limit".
- `TD_BUILDER_LIVE_READONLY` (default: unset) — set to `1` (or `true`/`yes`/`on`), the component
  answers only what changes nothing: no edit, no script, no save (HTTP 403). Read on every request.
  It works in the component on its own since MCP API 1.26.0; an older one refuses the reads too
  unless a TD Builder folder is beside it. See `MCP/td-webserver/README.md`, "Read-only mode".
- `TD_LIVE_TOOL_RISK_FILE` (default: unset) — the path of a list to use in that mode instead of the
  component's own (`MCP/live_tool_risk.json`: which operation is `READ_ONLY`). Read once, at the
  start of TouchDesigner.

One switch is a **parameter on the webserver component** itself, not an environment variable:
- **Follow Agent** (`Followagent`, a toggle; default: off) — off, the live tools never touch the
  network editor: no pane, view, selection or node colour. On, after each edit the network editor
  already open moves to the node created or changed (after a script, the node it created last);
  nothing is selected, no pane is opened, and it is not an undo step. To switch it: select the
  webserver component (`mcp_webserver_base`), open its parameters (`p`), and click **Follow Agent**.
  It is read on every edit, so no restart is needed; `get_td_info` shows whether it is on. A
  component older than MCP API 1.13.0 has no such toggle: drag in the current
  `mcp_webserver_base.tox`. See `MCP/td-webserver/README.md`, "Follow Agent".

The component's **Port** (default 9981) and **Local Address** (`Localaddress`, default empty: every
network interface; since MCP API 1.27.0) say where its server listens. While
`TD_BUILDER_LIVE_LOCAL_ONLY` is set it listens on `127.0.0.1`, whatever Local Address says.

## Feedback records (D4 — opt-in, local-only)
A diagnostic aid for your own debugging and for filing issue reports. **Off by default**;
set `TD_FEEDBACK_ENABLED=true` (env, `.env`, or `search_config.json → "feedback_enabled"`)
to turn it on. When enabled, each **offline** tool call appends one redacted JSON line to
`~/.td_builder/feedback/<server>-<pid>-<date>.jsonl` (same home as the live-server
`api_token`; outside `KB/`).

- **Local only, no network ever.** Neither the recorder nor the exporter opens a socket —
  records stay on your machine; you decide whether to attach a bundle.
- **What a record holds:** tool name, timestamp, latency, a three-state outcome
  (`success`/`error`/`unknown`), and *bounded, redacted* args. For build/validate calls it
  also classifies `build_failure`/`validation_error` events. Each file starts with an
  environment-identity header (server/KB/platform — never your model).
- **Privacy:** home/release-root/worktree paths are replaced with `<HOME>`/`<ROOT>` tokens
  (in args **and** error messages); keys matching `token|secret|key|password|auth` are
  masked; long strings are truncated and big payloads summarized; full tracebacks are not
  stored. Off is a byte-for-byte no-op — tool output is unchanged whether on or off.
- **Knobs:** `TD_FEEDBACK_DIR` (records dir), `TD_FEEDBACK_RETENTION_DAYS` (default 14),
  `TD_FEEDBACK_MAX_BYTES` (rotate over 8 MB).
- **Switch it on in one line**, in the release root: `Add-Content .env "TD_FEEDBACK_ENABLED=true"`, then
  restart your AI app. If you copied the template to `.env`, change its `TD_FEEDBACK_ENABLED=false`
  there instead: the first line with a name counts.
- **Export a bundle for an issue:** `.\.venv\Scripts\python.exe scripts\export_feedback.py [--since YYYY-MM-DD]
  [--last N] [--out PATH]` — writes a redacted `REPORT.md` + `records.jsonl` `.zip` to the
  current dir. Review it before attaching; nothing is uploaded.

## Debug/dev switches (env only, rarely needed)
- `RS_DISABLE=1` — bypass the Phase-2 hybrid retrieval stack (dense-only search).
- `EMBEDDING_ALLOW_MISMATCH=1` — allow an `EMBEDDING_MODEL` that disagrees with `KB/manifest.json`
  (search quality will be garbage; for experiments only).
- `TD_BUILDER_TRUST_KB=1` — **skip pickle integrity verification** for the KB (bm25 index + knowledge
  graph). The server normally refuses to unpickle files that match neither `KB/kb_receipt.json` nor
  the pinned hashes in `scripts/vector_db_release.json` — defense-in-depth against a KB corrupted in
  transit (bad download / poisoned build cache), not against a local writer of `KB/`. Set this only
  while actively rebuilding KB internals; the durable fix for your own KB is
  `python scripts/receipt_kb.py`. Never set it in a deployment.
