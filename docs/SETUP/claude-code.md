# Setup — Claude Code

Register the two TD Builder MCP servers with Claude Code, install the skills, and check that both
answer. **No API key is needed.** Do steps 1–4 of the quick start in the [README](../../README.md)
first (venv, install, knowledge base, `check_deps.py`). The commands below are for Windows
PowerShell; see "How this page was checked" at the end for what was and was not run.

## 1. Name your TD Builder folder
```powershell
$ROOT = "C:\path\to\TD_Builder"
```
Use the folder that holds `README.md` and `.venv`. Every command below uses `$ROOT`, so run them in
the same PowerShell window.

## 2. Add the servers
```powershell
claude mcp add td-builder --scope user -e PYTHONIOENCODING=utf-8 -e "TD_BUILDER_ROOT=$ROOT" -- "$ROOT\.venv\Scripts\python.exe" "$ROOT\MCP\server.py"
```
```powershell
claude mcp add td-builder-live --scope user -e PYTHONIOENCODING=utf-8 -e TD_API_URL=http://127.0.0.1:9981 -- "$ROOT\.venv\Scripts\python.exe" "$ROOT\MCP\live_server.py"
```
- **`td-builder`** is the offline server: knowledge base, validate, build. Add it always.
- **`td-builder-live`** talks to a running TouchDesigner. It is only useful with TouchDesigner open;
  leave it out if you only build files.
- `--scope user` makes both servers available in every project.
- The program after `--` **must be the venv's python**: a bare `python` is the system interpreter,
  which does not have the dependencies, and the server stops with `ImportError` before Claude Code
  can connect.

## 3. The token (live server only)
The webserver component inside TouchDesigner protects every request except its health check with a
token. The component writes the token to `~/.td_builder/api_token` the first time it starts, and the
live server reads that file by itself on every request: **on one machine there is nothing to set.**
To see that the file is there (this does not show the token):
```powershell
Test-Path "$HOME\.td_builder\api_token"
```
It prints `True` once the component has started at least once on this machine.

**TouchDesigner on another machine.** Copy the token from that machine's `~/.td_builder/api_token`,
then register the live server again with that machine's address and the token, replacing
`TD-MACHINE` and `PASTE-THE-TOKEN-HERE`:
```powershell
claude mcp remove td-builder-live --scope user
```
```powershell
claude mcp add td-builder-live --scope user -e PYTHONIOENCODING=utf-8 -e "TD_API_URL=http://TD-MACHINE:9981" -e "TD_API_TOKEN=PASTE-THE-TOKEN-HERE" -- "$ROOT\.venv\Scripts\python.exe" "$ROOT\MCP\live_server.py"
```
Claude Code then keeps the token in plain text in its configuration file (`.claude.json`), and
`claude mcp get td-builder-live` prints it: do not share that output.

**Who can reach TouchDesigner.** By default the component's port, 9981, is open on every network
interface, guarded by the token. To let only the machine TouchDesigner runs on reach it, set
`TD_BUILDER_LIVE_LOCAL_ONLY=1` in the environment **TouchDesigner** starts with (not in the
`claude mcp add` line) and restart TouchDesigner; it needs the component from MCP API 1.8.0 on. A
client on another machine is then refused, so the remote setup above works only with the lock off.
How to set it and what it does: [`MCP/COMM_LAYER.md`](../../MCP/COMM_LAYER.md), "Local-only lock".

**On a network you do not control** (a venue, a shared office, public Wi-Fi), switch the lock on: the connection is plain HTTP, so the token crosses the network readable. A client on another machine then reaches TouchDesigner through an SSH tunnel or a VPN.

## 4. Install the skills
The skill [`Agents/td-builder-howto/SKILL.md`](../../Agents/td-builder-howto/SKILL.md) teaches
Claude the TouchDesigner and TD Builder gotchas. The second,
[`Agents/td-network-analysis/SKILL.md`](../../Agents/td-network-analysis/SKILL.md), reads a `.toe`
or `.tox` you did not build and explains it, without TouchDesigner. Claude Code reads skills from the
`skills` folder of its configuration folder: `~\.claude\skills`, or `$env:CLAUDE_CONFIG_DIR\skills`
when that variable is set. Copy both there:
```powershell
$skills = if ($env:CLAUDE_CONFIG_DIR) { "$env:CLAUDE_CONFIG_DIR\skills" } else { "$HOME\.claude\skills" }
New-Item -ItemType Directory -Force $skills | Out-Null
Copy-Item -Recurse -Force "$ROOT\Agents\td-builder-howto" $skills
Copy-Item -Recurse -Force "$ROOT\Agents\td-network-analysis" $skills
```
- The copy does not follow later changes: run these four lines again after you update TD Builder,
  or use `scripts/install_skills.py`, which also tells you when a copy no longer matches the repo
  ([`Agents/README.md`](../../Agents/README.md), "Installing the skills").
- One link in the skill points into the TD Builder folder (`docs/NON_NEGOTIABLES.md`) and does not
  open from the copy. The same rules reach Claude from the servers themselves, and `get_server_info`
  returns them.

## 5. Check
```powershell
claude mcp list
```
Both lines should end in `Connected`. For the live server that means the server started; it does
not mean TouchDesigner answered.

Then start a new Claude Code session and ask: **"Call get_server_info."** The answer's `version`
should be `0.2.1`. With TouchDesigner open and the component in the project, ask for **`get_td_info`**
to check the live side.

## 6. Remove
```powershell
claude mcp remove td-builder --scope user
```
```powershell
claude mcp remove td-builder-live --scope user
```
```powershell
Remove-Item -Recurse -Force "$skills\td-builder-howto"
```
```powershell
Remove-Item -Recurse -Force "$skills\td-network-analysis"
```
(`$skills` is set by the first line of step 4.)

## Get better results
- **Expert prompts** — before a complex build, ask Claude to call **`get_expert_prompt`** and follow
  it (experts: `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`,
  `critic`).

## How this page was checked
On 2026-12-18, on Windows 11 with Windows PowerShell 5.1 and Claude Code 2.1.283, in a throwaway
configuration folder (`CLAUDE_CONFIG_DIR` set to an empty temporary folder, deleted afterwards), with
`$ROOT` a TD Builder checkout. Every command on this page was run as written there: both
`claude mcp add` lines, the remote-machine variant, `claude mcp list` (both `Connected`), the token
check, the skill copy and every removal.

The `get_server_info` request in step 5 and the skill were checked without a model: the real
Claude Code ran with a scripted stand-in in place of the model, which called `get_server_info`
(answered, `version` `0.2.1`) and loaded the skill (listed to the model and loaded from the copied
folder).

Not run for this page: a session with a real model; `get_td_info` against a running TouchDesigner;
setting the lock; macOS or Linux (there, use `$ROOT/.venv/bin/python` and `/` in the paths); loading
the second skill, `Agents/td-network-analysis`, in a session. Its copy line and its removal line were
added on 2026-12-19 and run as written in a throwaway configuration folder.
