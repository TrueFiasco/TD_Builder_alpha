# Setup — Cursor

Cursor speaks MCP over stdio. Add the two servers to your MCP config (`.cursor/mcp.json` or Cursor's
MCP settings) — same shape as `MCP/claude_desktop_config.json` (replace `<RELEASE_ROOT>`):

- **`td-builder`** → `<RELEASE_ROOT>/.venv/Scripts/python.exe <RELEASE_ROOT>/MCP/server.py` —
  18 offline tools, key-free.
- **`td-builder-live`** → `<RELEASE_ROOT>/.venv/Scripts/python.exe <RELEASE_ROOT>/MCP/live_server.py` —
  24 live tools; only with TouchDesigner open.

**Write the path with `/`**, also on Windows: `C:/TD_Builder_alpha/.venv/Scripts/python.exe`. A path
pasted from Explorer has `\`, which JSON reads as the start of a special character: the whole file is
refused, or the path is changed without a word (`\t` becomes a tab). `\\` in place of each `\`
works too.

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
[`MCP/COMM_LAYER.md`](../../MCP/COMM_LAYER.md), "Local-only lock"). It needs TouchDesigner
2025.33070 or newer: with the lock on, the live tools get no answer on 2025.32820.

**Two projects at once** need a port and a live server entry each: see
[claude-desktop.md](claude-desktop.md), section 4. The second entry has the same shape here.

**On a network you do not control** (a venue, a shared office, public Wi-Fi), switch the lock on: the connection is plain HTTP, so the token crosses the network readable. A client on another machine then reaches TouchDesigner through an SSH tunnel or a VPN.

## Get better results
- Before a complex build, have the model call **`get_expert_prompt`** and follow it (experts:
  `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`, `critic`).
- Paste a primer from [`LLM/Pre-Prompts/README.md`](../../LLM/Pre-Prompts/README.md) into your chat
  (or add it to your Cursor rules) — builder / GLSL / live-session variants.
- The agent skills in [`Agents/td-builder-howto/`](../../Agents/td-builder-howto/) (live-TD gotchas)
  and [`Agents/td-network-analysis/`](../../Agents/td-network-analysis/) (`.toe` analysis) also work
  well as rules/context files. The how-to skill is a folder of files: `SKILL.md` is its core, and its
  table "Which file to read" names the file beside it that each task needs. Add the whole folder, or
  `SKILL.md` and the files its table names for the work at hand. With the `td-builder` server connected the model can also fetch the files itself, with no skill installed and nothing pasted: `get_expert_prompt(skill_file="list")` names them and `get_expert_prompt(skill_file="SKILL.md")` returns one (the same files `scripts/install_skills.py` copies; the server's always-on rules name the call). Without the server, and given `SKILL.md` alone, the model has the core rules and a table that points at files it cannot read, so the detail for each subject (live editing, GLSL, Python callbacks and the rest) is missing.
