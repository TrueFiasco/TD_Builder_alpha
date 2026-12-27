# TD Builder — v0.3.0

A **key-free** Python system for AI-driven generation, validation, and conversion of
TouchDesigner networks, exposed to LLM clients as **two MCP servers**, plus live
TouchDesigner editing/feedback tools. Everything runs locally — **no API key required**.

## Folder layout

| Folder | What's in it |
|---|---|
| **`MCP/`** | The two MCP servers + all the code they run. `server.py` (offline) and `live_server.py` (live-TD) are the entry points; `server_core/` is the server brain, `engine/` is the TD-file engine, `live_client/` holds the live-TD client, `td-webserver/` is the TouchDesigner-side `.tox` asset. |
| **`KB/`** | The knowledge base (operator specs, graph, vector store, wiki guides). Fetched/placed on install — see `KB/README.md`. |
| **`Agents/`** | Expert prompts (`experts/`), learned expertise (`expertise/`), skills (`td-builder-howto/`, `td-network-analysis/`), and strategy notes (`Strategies/`). The server reads experts/expertise from here. |
| **`Tools/`** | LLM-facing documentation of every tool (`TOOLS.md` + the `KB tools/`, `Live tools/`, `offline Builder tools/`, `Other/` categories) and the offline CLI launchers. |
| **`Config/`** | User configuration: `.env.template`, `search_config.json`, and `SETTINGS.md`. |
| **`LLM/Pre-Prompts/`** | Reusable pre-prompts and when to use them. |
| `scripts/` | `fetch_vector_db.py` (downloads the KB bundle), `check_deps.py` (verifies your install). |
| `tests/` | Acceptance + smoke gate so you can confirm a working install. |

## The two MCP servers

| Server | Register as | Tools | When |
|---|---|---|---|
| `MCP/server.py` | `td-builder` | **18** key-free tools — KB search, `td_validate`/`td_convert`/`td_build_project`/`td_build_status`, `expand_toe_file`, `register_component`, `get_expert_prompt`, `get_server_info` | always |
| `MCP/live_server.py` | `td-builder-live` | **24** live tools — capture / node CRUD / introspection of a running TouchDesigner | only when TouchDesigner is open |

Keeping the live tools in a separate server means offline sessions don't carry their ~24 tool
schemas in the model's context. See [MCP/README.md](MCP/README.md) for the client config.

## Quick start (Windows + PowerShell)

> **Prerequisites:** Python 3.10–3.13 (3.11 recommended), TouchDesigner 2025+ (only for the live
> tools + final `.toe` collapse). See [PREREQUISITES.md](PREREQUISITES.md).

**First get the code.** With [git](https://git-scm.com/downloads), in the folder that should hold it:

```powershell
git clone https://github.com/TrueFiasco/TD_Builder_alpha.git
cd TD_Builder_alpha
```

Without git: on the [project page](https://github.com/TrueFiasco/TD_Builder_alpha) choose **Code >
Download ZIP**, unpack it, and open PowerShell in the folder that holds `README.md` (with "Extract
All" that is the inner one of two folders of the same name). Both ways give the newest code; the
numbered versions are on the [releases page](https://github.com/TrueFiasco/TD_Builder_alpha/releases).

**Then, in that folder:**

```powershell
# 1. Create a venv on Python 3.11
py -3.11 -m venv .venv

# 2. Install (single editable install + dev/test extras): the largest step, several minutes
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 3. Download the knowledge base (~287 MiB zip) — public HTTPS, no GitHub account needed
#    Run it again after updating the code: it fetches the KB only if the release changed.
#    Close your AI app first when updating: its running server keeps the KB files in use.
#    If the connection breaks off, it asks for the rest by itself; if it gives up, run it again.
.\.venv\Scripts\python.exe scripts\fetch_vector_db.py

# 4. Verify your install
.\.venv\Scripts\python.exe scripts\check_deps.py        # expect all green; the first run can take some minutes

# 5. Register the MCP server(s) with your client — see MCP/README.md
#    IMPORTANT: point the client's "command" at THIS venv's python
#    (<ROOT>\.venv\Scripts\python.exe; macOS/Linux: <ROOT>/.venv/bin/python) —
#    a bare "python" is the system interpreter and dies with ImportError.
#    Offline:  .venv\Scripts\python.exe MCP\server.py       (td-builder, 18 tools)
#    Live:     .venv\Scripts\python.exe MCP\live_server.py  (td-builder-live, 24 tools — only with TD open)
```

- **Nothing has to be activated.** Each line names the venv's own Python, because Windows refuses
  `Activate.ps1` until you allow scripts. Where a message or another page says `python ...` or
  `pip ...`, type `.\.venv\Scripts\python.exe ...` or `.\.venv\Scripts\python.exe -m pip ...`.
- **`py` is not found, or finds no 3.11:** install Python 3.11 from
  [python.org](https://www.python.org/downloads/windows/) and open a new PowerShell window. Python
  3.10, 3.12 and 3.13 are allowed too, but nobody has recorded a run on them.

Step 5 for your client: [Claude Code](docs/SETUP/claude-code.md) ·
[Claude Desktop](docs/SETUP/claude-desktop.md) · [Cursor](docs/SETUP/cursor.md) ·
[ChatGPT Desktop](docs/SETUP/chatgpt-desktop.md).

> **After each start** the server loads the knowledge base in the background: exact lookups answer
> within seconds, searches after about half a minute (14–26 s measured on a 6-core PC). Until then a
> search waits, up to 25 seconds, and after that answers "still loading" and says when to retry.
> The very first run also downloads the small embedding model once.

> **Live tools** need TouchDesigner open with `MCP/td-webserver/mcp_webserver_base.tox` in the
> project. Its port, 9981, is open to the network by default; every request except the health check
> needs the token the component writes to `~/.td_builder/api_token`, which the live server reads by
> itself. To let only this machine in, set `TD_BUILDER_LIVE_LOCAL_ONLY=1` in TouchDesigner's own
> environment and restart TouchDesigner: see [MCP/COMM_LAYER.md](MCP/COMM_LAYER.md), "Local-only lock".
> It needs TouchDesigner 2025.33070 or newer: with the lock on, the live tools get no answer on
> 2025.32820.

## Modes

There is **one mode: key-free**. KB semantic search uses a local embedding model
(`all-MiniLM-L6-v2`) — no Voyage/OpenAI/Anthropic key, no cloud calls. (Agent-spawning and the
multi-agent strategy runner were removed in this release; the experts ship as prompts you load via
`get_expert_prompt`.)

## Measured, not promised

The eval harness is published ([eval/](eval/)). Each number says when it was measured and what
repeats it; none of them is a promise about a later version.

- **Build correctness**: every operator built offline, unpacked again with TouchDesigner's own
  `toeexpand` and compared with the same operator captured from a running TouchDesigner 2025.32820:
  **the operator type was exact for all 636 that could be compared** (26 December 2026, with the
  builder and knowledge base of this release and the `toeexpand` of 2025.33550). With their
  parameters 667 of 674 entries passed; the other seven are names TouchDesigner retired, which a
  build refuses. The check needs TouchDesigner, so no automatic job runs it.
- **Retrieval quality**: on the 84 labeled questions the right entry is among the first five answers
  in **99%** of cases (knowledge base 0.3.0, 27 December 2026). That is not a gain over the 93% of
  knowledge base 0.2.2: twelve questions are new and seven accept one more answer. Counted as
  before it is 93% again. A nightly job asks the same questions and fails when the scores drop. Before release 0.2.0, hybrid retrieval (dense + BM25 +
  reranker) took this score from 0.86 to 0.93 over dense-only. Two more sets, held-out paraphrases
  and a wide one that covers **at least 90% of the operators of every family**, are run by hand.
- **Name integrity**: in the same measurement of 27 December 2026 no answer gave an operator name
  in a mangled form (294 did before the redesign of 0.2.0).

What has and has not been tested — operating systems, TouchDesigner builds, clients and kinds of
project — is listed in [docs/WHAT_IS_TESTED.md](docs/WHAT_IS_TESTED.md).

## Run the gate

```powershell
.\.venv\Scripts\python.exe -m pytest tests\acceptance tests\measure -q   # about 50 checks
```

No check should fail. Those that need a TouchDesigner that is not there are skipped, or pass on its
"not running" answer.

## For developers

- What runs in CI, and what a pull request has to pass: [docs/CI.md](docs/CI.md).
- Cutting a release, step by step, from a ready `main` to a public tag:
  [docs/RELEASING.md](docs/RELEASING.md).

## Updating the TouchDesigner component

Some fixes live in the webserver component inside your TouchDesigner project, not
only in this folder. After an update, swap it: delete the old component and drag in
`MCP/td-webserver/mcp_webserver_base.tox` (same `Port`), or restart TouchDesigner if
the component loads its code from a `modules` folder on disk. `get_td_info` shows the
version running ("MCP API"); see [MCP/td-webserver/README.md](MCP/td-webserver/README.md).
An older component keeps working with a newer client, without the newer answers.

## What it does not do yet

- **Other systems:** it is tested on Windows with Python 3.11 only, and the tools have recorded runs
  from Claude Code only. The macOS and Linux lines and the other three client pages are untested.
- **Judging the result:** a build is checked for what was written, not for what it shows. Open the
  file in TouchDesigner: a shader that does not compile, for example, shows only there.
- **Everything inside a new component:** a new Button, Slider, Field, Table, Animation or Time COMP
  is built empty; use the palette's widget or a saved `.tox`.
- **Working by itself:** no automatic run of planning, building and review; the expert prompts are
  loaded one at a time.
- **Encryption:** the connection to TouchDesigner is protected by a token but not encrypted. On a
  network you do not control, let only this machine in (see "Live tools" above).

The full list, with what to do in each case: [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

## Report a problem

Fill in the [bug form](https://github.com/TrueFiasco/TD_Builder_alpha/issues/new?template=bug_report.yml).
It asks for the versions (`get_server_info`, and `get_td_info` when TouchDesigner was involved), the
design or the call, and the answer. Everything on GitHub is public: **leave out tokens, licence keys,
names and private folder paths.**

If the problem comes back, a record of the offline tool calls helps. In the TD Builder folder, run
`Add-Content .env "TD_FEEDBACK_ENABLED=true"`, restart your AI app, make the problem happen again,
then run `.\.venv\Scripts\python.exe scripts\export_feedback.py`: it writes a `.zip` with your
home folder and token fields masked. Other names can still be in it, so read it through before you
attach it. Nothing is sent by itself ([what a record holds](Config/SETTINGS.md)).

## License

TD Builder is licensed under the **GNU Affero General Public License v3.0 or later
(AGPL-3.0-or-later)** — see [LICENSE](LICENSE). Note AGPL **§13 (Remote Network Interaction)**: if you
run a modified version of these MCP servers for others to interact with over a network, you must offer
those users the Corresponding Source of your modified version.

Built by TRUE FIASCO. I take TouchDesigner development work: https://truefiasco.org/services/consulting/
