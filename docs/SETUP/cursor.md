# Setup — Cursor

Cursor speaks MCP over stdio. Add the two servers to your MCP config (`.cursor/mcp.json` or Cursor's
MCP settings) — same shape as `MCP/claude_desktop_config.json` (replace `<RELEASE_ROOT>`):

- **`td-builder`** → `<RELEASE_ROOT>/.venv/Scripts/python.exe <RELEASE_ROOT>/MCP/server.py` —
  18 offline tools, key-free.
- **`td-builder-live`** → `<RELEASE_ROOT>/.venv/Scripts/python.exe <RELEASE_ROOT>/MCP/live_server.py` —
  24 live tools; only with TouchDesigner open.

The command must be the **venv's python** (the interpreter `pip install -e ".[dev]"` ran in):
`<RELEASE_ROOT>\.venv\Scripts\python.exe` on Windows, `<RELEASE_ROOT>/.venv/bin/python` on
macOS/Linux — a bare `python` is the system interpreter and fails with `ImportError`.

Env: `PYTHONIOENCODING=utf-8`, `TD_BUILDER_ROOT=<RELEASE_ROOT>` (+ `TD_API_URL` for the live server).
No API key. Run `.venv/Scripts/python.exe scripts/check_deps.py` to verify your install, then confirm
with `get_server_info` (version `0.2.1`).

## Live-TD tools
Import `<RELEASE_ROOT>/MCP/td-webserver/mcp_webserver_base.tox` into TouchDesigner 2025+. Its
WebServer DAT listens on port 9981 on every network interface by default; the live server calls it
at `TD_API_URL` (default `http://127.0.0.1:9981`) and reads the token from
`~/.td_builder/api_token` by itself. To let only this machine reach the port, set
`TD_BUILDER_LIVE_LOCAL_ONLY=1` in TouchDesigner's own environment and restart it (see
[`MCP/COMM_LAYER.md`](../../MCP/COMM_LAYER.md), "Local-only lock").

**On a network you do not control** (a venue, a shared office, public Wi-Fi), switch the lock on: the connection is plain HTTP, so the token crosses the network readable. A client on another machine then reaches TouchDesigner through an SSH tunnel or a VPN.

## Get better results
- Before a complex build, have the model call **`get_expert_prompt`** and follow it (experts:
  `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`, `critic`).
- Paste a primer from [`LLM/Pre-Prompts/README.md`](../../LLM/Pre-Prompts/README.md) into your chat
  (or add it to your Cursor rules) — builder / GLSL / live-session variants.
- The agent skills in [`Agents/td-builder-howto/SKILL.md`](../../Agents/td-builder-howto/SKILL.md)
  (live-TD gotchas) and [`Agents/td-network-analysis/SKILL.md`](../../Agents/td-network-analysis/SKILL.md)
  (`.toe` analysis) also work well as rules/context files.
