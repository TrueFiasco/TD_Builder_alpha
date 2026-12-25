# Setup — ChatGPT Desktop

The servers speak plain MCP over stdio, so registration is the only step. **No API key needed.**

In ChatGPT Desktop's MCP settings, add two servers (replace `<RELEASE_ROOT>` with this folder's path):

- **`td-builder`** — command `<RELEASE_ROOT>/.venv/Scripts/python.exe`, args
  `<RELEASE_ROOT>/MCP/server.py` — 18 offline tools.
- **`td-builder-live`** — command `<RELEASE_ROOT>/.venv/Scripts/python.exe`, args
  `<RELEASE_ROOT>/MCP/live_server.py` — 24 live tools; add only when TouchDesigner is open.

The command must be the **venv's python** (where the quick start installed the deps):
`<RELEASE_ROOT>\.venv\Scripts\python.exe` on Windows, `<RELEASE_ROOT>/.venv/bin/python` on
macOS/Linux. A bare `python` is the system interpreter — no deps, `ImportError`, dead server.

Set env `PYTHONIOENCODING=utf-8` (and `TD_BUILDER_ROOT=<RELEASE_ROOT>` for relocatability;
`TD_API_URL=http://127.0.0.1:9981` for the live server). The full config shape is in
[`../../MCP/README.md`](../../MCP/README.md) / `MCP/claude_desktop_config.json`. Confirm with
`get_server_info` (version `0.2.1`).

## Live-TD tools
Import `<RELEASE_ROOT>/MCP/td-webserver/mcp_webserver_base.tox` into TouchDesigner 2025+. Its
WebServer DAT listens on port 9981 on every network interface by default; the live server calls it
at `TD_API_URL` (default `http://127.0.0.1:9981`). The token the component writes to
`~/.td_builder/api_token` is read by the live server itself. To let only this machine reach the
port, set `TD_BUILDER_LIVE_LOCAL_ONLY=1` in TouchDesigner's own environment and restart it (see
[`MCP/COMM_LAYER.md`](../../MCP/COMM_LAYER.md), "Local-only lock"). It needs TouchDesigner
2025.33070 or newer: with the lock on, the live tools get no answer on 2025.32820.

**Two projects at once** need a port and a live server entry each: see
[claude-desktop.md](claude-desktop.md), section 4. The second entry has the same shape here.

**On a network you do not control** (a venue, a shared office, public Wi-Fi), switch the lock on: the connection is plain HTTP, so the token crosses the network readable. A client on another machine then reaches TouchDesigner through an SSH tunnel or a VPN.

## Get better results
- Before a complex build, ask the model to call **`get_expert_prompt`** and follow it (experts:
  `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`, `critic`).
- Paste a primer from [`LLM/Pre-Prompts/README.md`](../../LLM/Pre-Prompts/README.md) at the start of
  a session (builder / GLSL / live-session variants) — it teaches the verify-then-build workflow.
- For richer context, the guidance in [`Agents/td-builder-howto/`](../../Agents/td-builder-howto/)
  and [`Agents/td-network-analysis/`](../../Agents/td-network-analysis/) can be pasted or attached
  too. The how-to skill is a folder of files: `SKILL.md` is its core, and its table "Which file to
  read" names the file beside it that each task needs. Give the conversation the whole folder, or
  `SKILL.md` and the files its table names for the work at hand. With the `td-builder` server connected the model can also fetch the files itself, with no skill installed and nothing pasted: `get_expert_prompt(skill_file="list")` names them and `get_expert_prompt(skill_file="SKILL.md")` returns one (the same files `scripts/install_skills.py` copies; the server's always-on rules name the call). Without the server, and given `SKILL.md` alone, the model has the core rules and a table that points at files it cannot read, so the detail for each subject (live editing, GLSL, Python callbacks and the rest) is missing.
