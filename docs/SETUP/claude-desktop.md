# Setup — Claude Desktop

Register the two TD Builder MCP servers. Replace `<RELEASE_ROOT>` with this release folder's
absolute path. **No API key is needed.**

## 1. Config location
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`

## 2. Add the servers
(Template: `MCP/claude_desktop_config.json`.)
```jsonc
{
  "mcpServers": {
    "td-builder": {
      "command": "<RELEASE_ROOT>/.venv/Scripts/python.exe",
      "args": ["<RELEASE_ROOT>/MCP/server.py"],
      "env": { "PYTHONIOENCODING": "utf-8", "TD_BUILDER_ROOT": "<RELEASE_ROOT>" }
    },
    "td-builder-live": {
      "command": "<RELEASE_ROOT>/.venv/Scripts/python.exe",
      "args": ["<RELEASE_ROOT>/MCP/live_server.py"],
      "env": { "PYTHONIOENCODING": "utf-8", "TD_API_URL": "http://127.0.0.1:9981" }
    }
  }
}
```
- **`command` must be the venv's python** — the interpreter the quick start installed the
  dependencies into: `<RELEASE_ROOT>\.venv\Scripts\python.exe` (Windows) or
  `<RELEASE_ROOT>/.venv/bin/python` (macOS/Linux). A bare `"python"` is the system interpreter,
  which doesn't have the deps — the server dies with `ImportError` before it ever registers.
  Verify with `.venv\Scripts\python.exe scripts\check_deps.py` (all green) before restarting.
- Add **`td-builder-live`** only when TouchDesigner is open (it carries 23 extra tool schemas).

## 3. Restart Claude Desktop
Fully quit and reopen. Confirm with **`get_server_info`** — `version` should be `0.2.1`.

## 4. Live-TD tools
Open TouchDesigner 2025+ and import `<RELEASE_ROOT>/MCP/td-webserver/mcp_webserver_base.tox`. Its
WebServer DAT listens on port 9981 on **every network interface** by default; the live server calls
it at `http://127.0.0.1:9981` (change that with the `TD_API_URL` env var). Every request except the
health check needs a token. The component writes it to `~/.td_builder/api_token` the first time it
starts, and the live server reads that file itself, so on one machine there is nothing to set.

To let only this machine reach the port, set `TD_BUILDER_LIVE_LOCAL_ONLY=1` in the environment
**TouchDesigner** starts with (not in this config file) and restart TouchDesigner. It needs the
component from MCP API 1.8.0 on. See [`MCP/COMM_LAYER.md`](../../MCP/COMM_LAYER.md), "Local-only lock".

**On a network you do not control** (a venue, a shared office, public Wi-Fi), switch the lock on: the connection is plain HTTP, so the token crosses the network readable. A client on another machine then reaches TouchDesigner through an SSH tunnel or a VPN.

## 5. Get better results
- **Expert prompts** — before a complex build, ask Claude to call **`get_expert_prompt`** and follow
  it (experts: `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`,
  `critic`). This loads deep TD-specific rules the model won't otherwise apply.
- **Pre-prompts** — paste a primer from [`LLM/Pre-Prompts/README.md`](../../LLM/Pre-Prompts/README.md)
  at the start of a session (builder / GLSL / live-session variants).
- **Agent skills** — clients that support skills (e.g. Claude Code: see [claude-code.md](claude-code.md)) can load
  [`Agents/td-builder-howto/SKILL.md`](../../Agents/td-builder-howto/SKILL.md) (live-TD gotchas and
  tool preferences) and [`Agents/td-network-analysis/SKILL.md`](../../Agents/td-network-analysis/SKILL.md)
  (analyzing existing `.toe`/`.tox` files).
