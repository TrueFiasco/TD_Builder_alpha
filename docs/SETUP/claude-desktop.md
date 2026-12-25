# Setup — Claude Desktop

Register the two TD Builder MCP servers. Replace `<RELEASE_ROOT>` with this release folder's
absolute path, written with `/` (see below). **No API key is needed.**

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
- **Write the path with `/`**, also on Windows: `C:/TD_Builder_alpha/.venv/Scripts/python.exe`. A path
  pasted from Explorer has `\`, which JSON reads as the start of a special character: the whole file is
  refused, or the path is changed without a word (`\t` becomes a tab). `\\` in place of each `\`
  works too.
- For a folder `C:/TD_Builder_alpha`, the first server reads:
  ```json
  "td-builder": {
    "command": "C:/TD_Builder_alpha/.venv/Scripts/python.exe",
    "args": ["C:/TD_Builder_alpha/MCP/server.py"],
    "env": { "PYTHONIOENCODING": "utf-8", "TD_BUILDER_ROOT": "C:/TD_Builder_alpha" }
  }
  ```
- If the file already holds other servers, add the two entries inside its `"mcpServers"`.
- **`command` must be the venv's python** — the interpreter the quick start installed the
  dependencies into: `<RELEASE_ROOT>\.venv\Scripts\python.exe` (Windows) or
  `<RELEASE_ROOT>/.venv/bin/python` (macOS/Linux). A bare `"python"` is the system interpreter,
  which doesn't have the deps — the server dies with `ImportError` before it ever registers.
  Verify with `.\.venv\Scripts\python.exe scripts\check_deps.py` (all green) before restarting.
- Add **`td-builder-live`** only when TouchDesigner is open (it carries 24 extra tool schemas).

## 3. Restart Claude Desktop
Fully quit and reopen. Confirm with **`get_server_info`** — `version` should be `0.2.1`.

If the servers do not appear, the file is most likely not valid JSON. In PowerShell,
`Get-Content "$env:APPDATA\Claude\claude_desktop_config.json" -Raw | ConvertFrom-Json` prints an error
when it is not.

## 4. Live-TD tools
Open TouchDesigner 2025+ and import `<RELEASE_ROOT>/MCP/td-webserver/mcp_webserver_base.tox`. Its
WebServer DAT listens on port 9981 on **every network interface** by default; the live server calls
it at `http://127.0.0.1:9981` (change that with the `TD_API_URL` env var). Every request except the
health check needs a token. The component writes it to `~/.td_builder/api_token` the first time it
starts, and the live server reads that file itself, so on one machine there is nothing to set.

**Two projects at once.** Two open projects with the component both use port 9981, and TouchDesigner
does not say so: only one of them gets the calls, whichever window is in front, and the other one
gets them when that one closes. `get_td_info` names the project that answers, and on Windows it says
when a second TouchDesigner listens on the port. To work in both, give the second project a port of
its own: set **Port** on its `mcp_webserver_base` component to 9982. It counts at once; save the
project to keep it. Then copy the `td-builder-live` entry of the config file under the name
`td-builder-live-2`, with `"TD_API_URL": "http://127.0.0.1:9982"` in it (the token is the same one),
and restart Claude Desktop. Claude then has every live tool twice: say which project you mean.

To let only this machine reach the port, set `TD_BUILDER_LIVE_LOCAL_ONLY=1` in the environment
**TouchDesigner** starts with (not in this config file) and restart TouchDesigner. It needs the
component from MCP API 1.8.0 on, and TouchDesigner 2025.33070 or newer: with the lock on, the live
tools get no answer on 2025.32820. See [`MCP/COMM_LAYER.md`](../../MCP/COMM_LAYER.md), "Local-only lock".

**On a network you do not control** (a venue, a shared office, public Wi-Fi), switch the lock on: the connection is plain HTTP, so the token crosses the network readable. A client on another machine then reaches TouchDesigner through an SSH tunnel or a VPN.

## 5. Get better results
- **Expert prompts** — before a complex build, ask Claude to call **`get_expert_prompt`** and follow
  it (experts: `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`,
  `critic`). This loads deep TD-specific rules the model won't otherwise apply.
- **Pre-prompts** — paste a primer from [`LLM/Pre-Prompts/README.md`](../../LLM/Pre-Prompts/README.md)
  at the start of a session (builder / GLSL / live-session variants).
- **Agent skills** — two skill folders: [`Agents/td-builder-howto/`](../../Agents/td-builder-howto/)
  (live-TD gotchas and tool preferences) and [`Agents/td-network-analysis/`](../../Agents/td-network-analysis/)
  (analyzing existing `.toe`/`.tox` files). Clients that support skills load them (e.g. Claude Code:
  see [claude-code.md](claude-code.md)). The how-to skill is a folder of files: `SKILL.md` is its core,
  and its table "Which file to read" names the file beside it that each task needs. A client that
  cannot load skills needs the whole folder added to the conversation, or `SKILL.md` and the files
  its table names for the work at hand. With the `td-builder` server connected the model can also fetch the files itself, with no skill installed and nothing pasted: `get_expert_prompt(skill_file="list")` names them and `get_expert_prompt(skill_file="SKILL.md")` returns one (the same files `scripts/install_skills.py` copies; the server's always-on rules name the call). Without the server, and given `SKILL.md` alone, the model has the core rules and a table that points at files it cannot read, so the detail for each subject (live editing, GLSL, Python callbacks and the rest) is missing.
