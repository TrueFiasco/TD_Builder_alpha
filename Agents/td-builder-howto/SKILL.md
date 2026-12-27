---
name: td-builder-howto
description: Load when working in or with the TD Builder Alpha project — building, editing, or debugging TouchDesigner networks via the td-builder MCP. Triggers on TouchDesigner, TD, .toe, .tox, TouchDesigner operators (POP, TOP, CHOP, SOP, DAT, MAT, COMP), GLSL TOP/POP, compute shader, feedback POP, raymarch, SDF, or any mcp__td-builder__* / mcp__td-builder-live__* tool call. Load BEFORE acting — these are gotchas you cannot recover from by trial and error.
---

# Working in TD Builder Alpha

You are working against a live TouchDesigner instance via the `td-builder-live` MCP (and the offline `td-builder` MCP for build/validate/convert). Read this file, and the files the table below names for your task, before your first tool call — most of the failures here are silent or misleading, and the cost of one wrong call is large (TD crashes, lost work, hours debugging the wrong layer).

## Which file to read

This file is the core. The detail for each subject is in a file beside it, in this skill's folder. Read the files your task needs **before your first tool call**: one Read call per file, all in the same turn. A row fits when the task is about its subject; do not wait for something to fail. If the task moves to another subject, read that file then.

| The task involves | Read | It holds |
|---|---|---|
| A project open in TouchDesigner: any `td-builder-live` tool, a script, saving | [live.md](live.md) | Rule 1 (exec scope), rule 3 (saving), the KB before live introspection, menus set by a script, debugging style, the old-name search, wiring one input, cook cost, the error check after an edit |
| Creating or moving nodes in an open project | [layout.md](layout.md) | Rule 4 (place every node) |
| A GLSL TOP, GLSL POP or GLSL MAT, or any shader text | [glsl.md](glsl.md) | Rule 2 (compile errors do not show in `.errors()`), the check by hand, a new operator's DATs |
| A callback or an Execute DAT of any kind, an extension, a Script operator, time in a script | [python.md](python.md) | Rule 6 (when Execute DATs fire), extensions, time and name patterns |
| POPs, particles, a feedback loop, reading point data, instancing, materials, a Texture 3D or Movie File Out TOP | [pops-and-rendering.md](pops-and-rendering.md) | POP to CHOP lag, feedback POPs, what draws nothing, instancing, materials |
| Controls (sliders, custom parameters), a panel, a widget or a palette component | [ui.md](ui.md) | Speed controls, trying each control, loading a palette component, a Lister's column numbers |
| Building a `.toe` or `.tox` file, or reading one from disk | [offline.md](offline.md) | The offline tools |
| A call failed, or a result is wrong and you do not see why | [errors-and-symptoms.md](errors-and-symptoms.md) | Symptom to cause, one row each |

Rule 5 (relative paths) is in this file. Where a file says "rule 2", this table says which file holds it.

If a file named here cannot be read, this copy of the skill is incomplete: tell the user (`scripts/install_skills.py install` in the TD Builder repo repairs it) and work from the server's always-on rules.

After a context compaction the files you read are gone from context: load this skill again and read them again before the next edit.

## The non-negotiables

The always-on ≤2KB summary of these rules is the canonical single source at
`docs/NON_NEGOTIABLES.md` in the TD Builder repo (also delivered as the
MCP server `instructions=` and by `get_server_info`). This skill holds the **worked
detail** for most of them, as numbered rules: the exec-scope, GLSL, save and place
rules in the files the table above names, and the relative-path rule below (the
menu-token and build-pipeline rules live in the expert prompts). When a rule changes,
edit the canonical file; this skill elaborates, it does not compete as the source.

The numbered rules are the failure modes that burned hours in prior sessions. Internalize them.

### 5. Always use RELATIVE paths and keep assets local

Two related rules — break either one and the project becomes non-portable.

**A. Use relative paths for every op reference.** Whenever you set a parameter that points at another op (sampler `top` params, GLSL `top` inputs, POP `pop` params, compute DAT refs, `Geo.instanceop`, expressions like `op('foo')`):
- Prefer `op('siblingName')` or `op('../parent/foo')` over `op('/test/p02/foo')`.
- In a parameter a sibling is its bare name (`cloudSurf`), never `/test/p02/cloudSurf`; `../cloudSurf` climbs out of the op's network and finds nothing (seen on 2025.33550 only).
- `./name` in a parameter is a child of that operator. A path that finds nothing gives a warning at most. A relative **file** path starts at the `.toe` file's folder (seen on 2025.33550 only).
- When in doubt, use `op('node').relativePath(target)` to derive the right relative string.
- A container's Background TOP (`par.top`) set to `'bg'` resolves beside the container, in its parent. For a TOP inside the container write `'./bg'`.

**Why this matters specifically:** if a network was built using absolute references and then exported as `.tox`, re-importing it at any other path can break every sampler / compute DAT / POP ref. Building relative-from-the-start sidesteps it entirely.

**B. Copy any external asset into the project folder before referencing it.** If the user points you at a `.tox`, image, model, video, audio file, or any asset that lives outside the current project's folder:
1. Copy the file into the project's own assets folder first (create `assets/`, `tox/`, or similar under the project root if it doesn't exist).
2. Reference it from there with a project-relative path (`assets/foo.png`, not an absolute path like `C:/Users/<name>/Downloads/foo.png`).
3. Tell the user you copied it and where.

This makes the project self-contained: it survives being moved, zipped, shared, or opened on another machine. Hard-coded absolute asset paths break the moment any of those happen.

**Exception:** if the user explicitly says "reference it in place, don't copy" — honor that.

## How to build: choose by the job

| Job | How |
|---|---|
| A new project, or a self-contained component | **Offline**: `td_validate`, then `td_build_project`; always give `family` |
| Adding to or changing several nodes in an open project | **Live, with a script** (`execute_python_script`) |
| One or two nodes, or a few settings | **Live, with the node tools** (`create_td_node`, `update_td_node_parameters`, `wire_td_node`) |
| Adjusting look, timing or performance | **Live**: it can only be judged while it runs |

When a job fits more than one row:

- **It could stand alone as a component:** build it offline, bring it into the project, then adjust it live.
- **It depends on nodes already in the project:** build it live.
- **The project is running a show:** build and test offline or in a copy. Do not touch the live project unless the user says so.

**Edit tools check for new errors themselves**: the answer says what is new, still there and gone since the edit. Give a script `check_path="/project1/piece"`. Unused nodes and stale old names stay unseen ([details](live.md#the-error-check-after-each-live-edit)), hence the check below.

**Check for errors before you say a piece is done**, however it was built: once per finished piece, when it is in TouchDesigner, not after every small edit. How widely depends on what you changed:

| What you changed | Check |
|---|---|
| Only created nodes or edited parameters | The component you worked on: `get_td_node_errors(node_path="/project1/your_piece")`, which includes everything inside it |
| Renamed or deleted an op, renamed a channel, or changed anything that could be referenced from outside the component | The whole project: `get_cook_errors()`, **and** a search for the old name (below) |

Both report warnings, GLSL compile failures and failed Python callbacks that `errors()` misses. The whole-project list leaves out TouchDesigner's own interface (`/ui`, `/sys`) and says how many it left out, but it still holds problems that were there before: read it before and after a rename or delete, and compare. (`get_error_summary` gives the same totals as counts only.) If the piece is not in TouchDesigner yet, say that this check is still to do.

**A rename or delete needs the search too.** "No references found" is true only if you looked at every `.expr` and `.bindExpr` (whatever the mode), exports, and the text of DATs (a Parameter Execute DAT callback reads a parameter by name). Renaming an op or channel from a script does not update what refers to it, and a broken reference is reported only once the node holding it cooks, or the script holding it runs. A node nobody is viewing can stay silent. Look for the old name before the change, with the search script in [live.md](live.md#searching-for-an-old-name), and fix what you find. It cannot find a name that a script or a wildcard pattern builds.

**Leave no build scripts in the user's project.** Send a script straight to TouchDesigner; the session transcript keeps it. A long script you rerun again and again may sit in the session's temporary folder: write it so a second run changes nothing it already made, and run it with `exec(open(path, encoding='utf-8').read())` (without the encoding Windows garbles non-ASCII text). Save one in the project only when the user asks.

## Tool preferences

Always prefer `td-builder` / `td-builder-live` namespace tools over generic ones. Within that namespace:

| Job | Use | Don't use |
|---|---|---|
| Health check | `get_server_info` (offline server); `get_td_info` on the live server (also: the open project file, its save number, unsaved changes) | Anything else |
| Create one or two ops | `create_td_node` with `nodeX`/`nodeY` and starting `parameters` | `execute_python_script` for a single `op('/path').create(...)` |
| Add or change several nodes live | `execute_python_script`, sent directly (see *How to build* above) | One node-tool call per node; a script file left in the project |
| Save work | `save_td_project(mode="increment")` | `project.save()` in a script |
| Before you say a piece is done | `get_td_node_errors` on the component; after a rename or delete `get_cook_errors()` for the whole project (see *How to build* above) | Calling `errors()` by hand on each op |
| Set one or a few params | `update_td_node_parameters` | A script |
| Set many params at once | `execute_python_script` (one script, one call) | N separate `update_td_node_parameters` calls |
| Wire or unwire one input | `wire_td_node` (one undo step) | A script |
| Find every op of a type | `get_td_nodes` with `op_type` or `family` | A script |
| Read one param | `get_td_node_parameters` (`pattern` narrows it; it shows what drives a bound or exported one) | A script |
| Change the webserver component (`mcp_webserver_base`) or its contents | Ask the user (it cuts the connection; node tools refuse) | A script |
| See what a POP holds (counts, bounds, attributes, some values) | `get_top_info` on the POP, right after a change too | A POP to CHOP (it lags one cook) |
| Loops or data on the open project | `execute_python_script` | — |
| Work only on files (video, images, large arrays) | A shell script (rule 1, `live.md`) | `execute_python_script` |
| Change a value for a test | Read it first, then put back the value you read | Restoring the default |
| Render capture | `capture_top_output` (param is `operator_path`, NOT `node_path`) | — |
| Node errors (non-GLSL) | `get_td_node_errors` | — |
| GLSL compile status | `get_glsl_status(node_path)`: the Info DAT and `op.warnings()` in one call (rule 2, `glsl.md`) | Reading the Info DAT by hand (the fallback) |
| Find operator info | `get_operator_info`, `hybrid_search`, `find_operator_examples` | Guessing |

`create_td_node` refuses a taken name: nothing is created and the answer names the node there (a timed-out earlier call may have made it). Use it or pick another name. An older webserver component adds a number and says so.

## Expert prompts

`get_expert_prompt(expert_name=...)` returns an expert's prompt with its expertise files. Fetch one if its row fits:

| Expert | Purpose | Fetch it |
|---|---|---|
| `td_designer` | Brief → network design: ops, parameters, wires | Before designing a network to build |
| `network_builder` | Design → validated `.toe`/`.tox` | Before building ten or more ops |
| `td_glsl_expert` | GLSL shaders (TOP, POP, MAT) and their uniforms | Before a new GLSL POP or compute shader, or if `glsl.md` does not answer; not for a small pixel shader |
| `td_python_expert` | Expressions, callbacks, extensions, DAT scripts | Before an extension, callback or long script |
| `ui_expert` | Control panels and widgets | Before building a panel |
| `critic` | Scores a design, lists fixes | Before calling a large design done |

## KB-first is mandatory, not a recommendation

The KB is the source of truth for per-operator setup — exemplars, parameter defaults, the actual tool calls to create and wire each op. Configuring an op without consulting the KB **first** is a violation, not a shortcut.

Concretely: before you call `create_td_node` for any op type, OR set non-trivial parameters in `execute_python_script`, OR write a shader for a GLSL TOP/POP — you must first run a KB query for an exemplar. Param names are routinely non-obvious (menu params vs custom-name params, sequence counts that gate child params, type fields that silently change how a value is interpreted) and guessing them is the #1 cause of wasted cycles in prior sessions.

**Search order:**
1. `find_operator_examples(operator=...)` — working snippets, short by default (operators, wiring, that op's settings); add `example_id=` for one example with every parameter
2. `find_operator_combination(operator_types=['CHOP:noise', 'TOP:level'])` — multi-op patterns
3. `find_similar_networks(example_id=...)` — broader pattern match
4. `get_operator_info(operator_name=..., compact=True)` — params, families, descriptions
5. `get_parameter_detail(operator_name=..., parameter_name=...)` — defaults, types, valid values for one specific param
6. `hybrid_search(query=...)` — fallback semantic search. Its answer is short: texts and parameter names. One parameter's record is step 5

Take the exemplar's tool calls and adapt — don't paraphrase from memory.

### What to do when the KB returns "warming"

Exact lookups (`get_operator_info`, `get_parameter_detail`, `query_graph`, `find_operator_examples`, …) answer as soon as the knowledge graph has loaded, usually seconds after server start; `get_server_info` then reports `kb_status: "graph_ready"`. Semantic search usually follows within a minute. A call that comes too early waits by itself, up to 25 s, then returns `{"status": "kb_warming", "retry_after_seconds": N}`: retry after that time, and use the exact lookups meanwhile. If even they say `kb_warming`, a live read is allowed while that lasts.

### What to do when the KB returns no exemplar

Tell the user explicitly. That's a real KB gap worth filling, not a license to guess. A live read of the op is allowed now. Configure minimally, verify each param read-back, and surface any unexpected behavior immediately. Flag the missing exemplar in your final report so it can be added.

## Key-free — no API key, no modes

This release has no API key and a single mode. Every tool (18 offline + 24 live)
works with no credentials; KB search uses a local embedding model. There are no
agent-spawning tools.

## At session start

Before your first substantive tool call on a project open in TouchDesigner (an offline build needs none of these steps):
1. `get_td_info` to confirm TD is reachable (the live server has no `get_server_info`).
2. Note the current project file and frame (so a crash + reload is recoverable).
3. If the user hasn't said which project / network they're working on, ask.

Do not run a `td-preflight` skill if one isn't available — just do these three checks inline.
