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
when that variable is set. `scripts/install_skills.py` copies both skills there and records what it
copied. Do not copy the folders by hand.
```powershell
py -3.11 "$ROOT\scripts\install_skills.py" install
```
```powershell
py -3.11 "$ROOT\scripts\install_skills.py" check
```
- `install` copies both skills. `check` writes nothing; it ends in `No drift.` when the copy
  matches the repo.
- The copy does not follow later changes. Run `install` again after every update of TD Builder.
- **If you copied the folders by hand** (an earlier version of this page said to), `install` leaves
  them alone and says so. Take them over once; the old files are kept in a zip file first:
  ```powershell
  py -3.11 "$ROOT\scripts\install_skills.py" install --adopt td-builder-howto --adopt td-network-analysis
  ```
- What the script changes in the copy, and its other commands:
  [`Agents/README.md`](../../Agents/README.md), "Installing the skills".
- No link in either skill leaves its folder; the skill lint fails on one. The how-to skill names
  `docs/NON_NEGOTIABLES.md` as plain text. The same rules reach Claude from the servers
  themselves, and `get_server_info` returns them.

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
py -3.11 "$ROOT\scripts\install_skills.py" uninstall
```
`uninstall` removes the skills the script installed, and only the files it wrote. A copy edited after
the install is left alone unless you add `--force`, and folders copied by hand are not touched (take
them over with `--adopt` first, step 4). Zip files of replaced copies stay in the
`.td-builder-skills-backups` folder beside the skills; delete that folder by hand if you do not want
them.

## Get better results
- **Expert prompts** — before a complex build, ask Claude to call **`get_expert_prompt`** and follow
  it (experts: `td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`,
  `critic`).

## How this page was checked
On 2026-12-18, on Windows 11 with Windows PowerShell 5.1 and Claude Code 2.1.283, in a throwaway
configuration folder (`CLAUDE_CONFIG_DIR` set to an empty temporary folder, deleted afterwards), with
`$ROOT` a TD Builder checkout. These commands were run as written there: both `claude mcp add`
lines, the remote-machine variant, `claude mcp list` (both `Connected`), the token check and both
`claude mcp remove` lines.

The skill commands of steps 4 and 6 were run as written on 2026-12-23, on `main` at `0ee8f497`, in
Windows PowerShell 5.1 with `CLAUDE_CONFIG_DIR` set to an empty temporary folder:
- into the empty folder: `install`, `check` (`No drift.`), `install` again (`up to date`),
  `uninstall`;
- into a folder holding hand copies of both skill folders: `install` (both left alone, exit 1),
  `check` (both `NOT OURS`), `install --adopt …` (both adopted, the old files zipped), `check`
  (`No drift.`), `uninstall` (the zip files stayed);
- into a folder holding only a hand copy: `uninstall` (`nothing installed by this script here`,
  the copy stayed).

The `get_server_info` request in step 5 and the skill were checked without a model on 2026-12-18:
the real Claude Code ran with a scripted stand-in in place of the model, which called
`get_server_info` (answered, `version` `0.2.1`) and loaded the skill (listed to the model and loaded
from a hand copy of the folder). A copy written by the script differs from the repo files by one
comment after the frontmatter. On 2026-12-23 Claude Code on the maintainer's machine listed both
skills from copies the script had written.

Not run for this page: a session with a real model; `get_td_info` against a running TouchDesigner;
setting the lock; macOS or Linux (there, use `$ROOT/.venv/bin/python`, `python3` in place of
`py -3.11`, and `/` in the paths); loading the second skill, `Agents/td-network-analysis`, in a
session.
