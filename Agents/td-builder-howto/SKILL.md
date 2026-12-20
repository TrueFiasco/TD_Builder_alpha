---
name: td-builder-howto
description: Load when working in or with the TD Builder Alpha project — building, editing, or debugging TouchDesigner networks via the td-builder MCP. Triggers on TouchDesigner, TD, .toe, .tox, TouchDesigner operators (POP, TOP, CHOP, SOP, DAT, MAT, COMP), GLSL TOP/POP, compute shader, feedback POP, raymarch, SDF, or any mcp__td-builder__* / mcp__td-builder-live__* tool call. Load BEFORE acting — these are gotchas you cannot recover from by trial and error.
---

# Working in TD Builder Alpha

You are working against a live TouchDesigner instance via the `td-builder-live` MCP (and the offline `td-builder` MCP for build/validate/convert). Read this whole file before your first tool call — most of the failures here are silent or misleading, and the cost of one wrong call is large (TD crashes, lost work, hours debugging the wrong layer).

## The non-negotiables

The always-on ≤2KB summary of these rules is the canonical single source at
`docs/NON_NEGOTIABLES.md` in the TD Builder repo (also delivered as the
MCP server `instructions=` and by `get_server_info`). This section is the **deep
layer** for most of them — worked detail for the exec-scope, GLSL, save, place,
and relative-path rules (the menu-token and build-pipeline rules live in the
expert prompts). When a rule changes, edit the canonical file; these layers
elaborate, they do not compete as the source.

These are the failure modes that burned hours in prior sessions. Internalize them.

### 1. Exec scope — top-level names are visible everywhere

`execute_python_script` runs your code as a **single module-level namespace** (globals
*is* locals). So comprehensions, generator expressions, and nested `def`s **can** see
names bound at the top level of the same script — imports, loop vars, helper vars:

```python
import numpy as np
arr = [np.zeros(3) for _ in range(4)]    # works — np resolves at module scope

def process():
    return np.sum(arr)                    # works — np and arr are module-level names
```

The rule that remains: **bind the names you use at the top level of the script.** Normal
Python scoping still applies *inside* nested functions (a name defined in one nested
`def` isn't visible in a different one), but anything at the script's top level is global
to the whole script.

Two consequences of the single-namespace model:
- Your script no longer has implicit access to the MCP service module's own globals
  (`os`, `io`, `ast`, …) — `import` what you need explicitly. `td`/`tdu`/`op`/… are still
  injected for you.
- If you still see `name 'X' is not defined`, X is genuinely unbound — a typo or a
  missing top-level `import`, not a scope quirk.

**`time.sleep()` is rejected before your script runs.** It executes on TD's single main
thread and would freeze TD and the live connection for the whole duration with no rescue,
so a static check returns an error naming `time.sleep` (best-effort — it can be
obfuscated, don't rely on it as a sandbox). Split any delay across multiple tool calls.

**Keep every script short.** While a script runs, TD answers nothing else, and the tool
stops waiting after 120 s while the script may still be running. Split long work across
calls; for big data print counts, shapes or a sample, never the whole thing (an answer over
24 KB is cut in the middle).

### 2. GLSL compile errors are invisible via `.errors()`

`node.errors()` **never carries the compiler's own messages**. Measured on 2025.33070: on a GLSL TOP a failed compile leaves `errors()` empty and shows only as a warning; on a GLSL MAT or GLSL POP `errors()` says the compile failed but not why. The reason is only in the Info DAT. A broken shader runs as a no-op, and without the Info DAT you will debug the wrong layer for hours.

**The fast path (use this first):** call **`get_glsl_status(node_path)`** — it reads the
shader's Info DAT AND folds in `op.warnings()` in one call, and answers with the
verdict, the compiler's ERROR lines, the op's errors and warnings and, when it is not
OK, the DAT (and synced file) holding each shader stage. It is also
woven into the surrounding tools so a failure is hard to miss:

- `get_error_summary` / `get_cook_errors` / `get_td_node_errors` now surface
  `op.warnings()` too, and PROMOTE a GLSL compile-failure warning to an **error**
  (listed first) — so "any errors?" after a shader edit no longer answers 0.
- A failed Python callback (Script CHOP/DAT `onCook`, an Execute DAT) leaves `errors()`
  and `warnings()` empty; its traceback is only in `scriptErrors()` of the DAT holding
  it. The same three tools list it once, with that DAT and the op it is docked to;
  `get_td_node_errors` on the Script CHOP reads its callbacks DAT too.
- `update_td_node_parameters` auto-appends the compile status to its receipt when the
  edit touched a GLSL op (or a shader-source DAT) — you don't have to remember to check.

**Edited a shader FILE on disk** (a `.glsl`/`.frag` a DAT is synced to via Sync-to-File)?
Nothing fires automatically — TD reloads the synced DAT on its own, but the op only
recompiles on its next cook, and no mutation receipt exists for a file edit. Call
**`get_glsl_status(file_path=<the file you edited>)`** right after: it resolves every
GLSL op fed by a DAT synced to that file, force-cooks them (so the recompile actually
happens), and reports each one's status in one call.

**Without the tool** (it does the same): after ANY edit to a GLSL TOP or GLSL POP, read its Info DAT (`op('<node>_info').text`) for errors and warnings in the same pass, and read `op('<node>').warnings()` separately. The script is in [reference.md](reference.md#checking-a-glsl-compile-by-hand). The Info DAT is the source of truth for compile status.

- `ERROR:` / `Compile Failed`: fatal, the shader is not running. Fix it before anything else.
- `WARNING:`: not fatal, but read them (an unassigned uniform, a deprecated feature, type narrowing) and surface them to the user even when there are no errors.
- **"Compiled Successfully" in the Info DAT + non-empty `op.warnings()` is a silent failure.** The Info DAT carries the compile output; `op.warnings()` the op's parameter and binding warnings. Typical cause: a uniform assigned on the wrong UI page (Constants instead of Vectors on a GLSL TOP), an unbound sampler. The shader runs; the uniform you assigned silently reads as 0 (GLSL TOP; on a GLSL MAT its value is undefined, seen on 2025.33550 only). Surface `op.warnings()` to the user whenever it is populated, even on a clean compile.

### 3. Saving: save often, never through a dialog

TD can crash, sometimes during heavy compute, sometimes for no obvious reason. When it does, you lose every change since the last save. Saving from a script is allowed; a save that can open a dialog is not.

- **To save work, call `save_td_project(mode="increment")`.** It saves the open project, unsaved changes included, to the next free numbered file beside it (`<name>.<N>.toe`), and the open project moves to that file. It refuses an untitled project, a missing folder and a target that exists. Use the file name the answer gives (read back from the project), not one you worked out. It also warns, without blocking, about components with cooking off, large operator storage (saved with its component) and the webserver component being saved in the project; remove that component before saving a file that ships (`MCP/td-webserver/README.md` says how). An older webserver component lacks this mode; the answer then says the project was not saved.
- **Why no dialogs:** the live connection runs on TD's **single main thread**. A dialog opened **by a script** (any `ui.*` dialog, an overwrite prompt) stops every later answer until someone clicks it, and nothing can dismiss it from code. A dialog the user opens from the menu does not stop answers. So in a script never call `ui.*` dialogs, and never `project.save()` with no path or onto a file that exists; the script tool refuses both forms (a deterrent: an aliased or computed call gets through). A save to a new path that does not exist yet is allowed.
- **`save_td_project()` with no mode (`"checkpoint"`)** copies the last-saved `.toe` into the project's `Backup/` folder. It never touches the open project and never sees unsaved changes; `source_mtime` in the answer says how old the copy is.
- **The server takes an automatic pre-mutation restore point** — a pure filesystem copy of the last-saved on-disk `.toe`, once per server process, before the first mutation. Its outcome is in `get_td_info`'s `restorePoint` field: `status: ok` means a rollback copy exists (at `path`); `skipped`/`unavailable` means there is **no rollback point**. Either way it captures **last-saved state only** — unsaved in-session edits are never in it.
- **Each live edit is one undo step** (webserver component MCP API 1.9.0): a node tool, `exec_node_method` or one whole `execute_python_script` call shows in TouchDesigner's Edit > Undo as `TD Builder: <tool> <target>`, and Ctrl+Z there takes it back, a script that failed part way included. `get_mutation_status` does not see an undo the artist makes: after they undo, read the network again before building on it.

Save at milestones and before anything heavy (large bakes, big point ops, `.tox` exports).

After a client timeout, call `get_mutation_status` once (it queues behind TD's busy main
thread, so it answers when TD is free); if TD still does not answer, tell the user rather
than retrying in a loop. A script whose call timed out or was cut off still finishes, and its
result is kept: do not run it again, call `get_mutation_status(script_id="last")` (or the id
the timeout message names) to get its result and printed output. Rolling back to a snapshot restores last-saved state and loses **every** API
mutation since that save — surface that (`source_mtime` + the seq delta) before recommending it.

### 4. Place every node you create — never leave ops at (0,0)

Every op you create gets an explicit position the same call. If you create three ops without setting `nodeX`/`nodeY`, they all stack at (0,0) and the user has to manually drag them apart. This is the most common visual landmine in agent-built networks.

**Default placement rules.** A node is 130 wide and 90 tall, docked helpers included (measured on 2025.33070), so the steps below leave a gap of 20 across and 60 between rows:

- **Downstream of an existing op** (you just wired its input from `upstream`): `new.nodeX = upstream.nodeX + 150`, `new.nodeY = upstream.nodeY`
- **Sibling of an existing op** (parallel chain, no connection): `new.nodeX = sibling.nodeX`, `new.nodeY = sibling.nodeY + 150`
- **First op in an empty container**: start at `(0, 0)`; the next one grows right or down from there
- **Sidecar ops** (Info DATs, callback DATs, helper Text DATs documenting an op): place ~150 below the op they document — they're not part of the data flow
- **Ops with docked helpers** (GLSL ops, Script ops): the helpers sit 120 below their op and 160 apart to the right, which is where a row 150 below would go. Put the next row 300 below such an op, and when the op to its right has helpers too, step right 160 for each helper of the left op (a GLSL TOP has three: 480)

Read direction in TD networks is **left → right** (data) with **control/ancillary ops below**. Don't break that.

**One-shot create + position pattern:**

```python
g = op('/project1').create(td.geometryCOMP, 'jelly_geo')   # no parent()/me in scripts: absolute paths
g.nodeX, g.nodeY = 0, 0

# A live-created geometryCOMP ships with a default torus1 child (render flag ON)
# that gets rendered/instanced alongside your geometry — destroy it FIRST.
# (Live-create only: offline-built .tox geos have no stray torus1. PROB-017.)
if g.op('torus1'):
    g.op('torus1').destroy()

script_sop = g.create(td.scriptSOP, 'build')
script_sop.nodeX, script_sop.nodeY = 0, 0

out_sop = g.create(td.outSOP, 'out1')
out_sop.nodeX, out_sop.nodeY = 150, 0
out_sop.inputConnectors[0].connect(script_sop)

callback_dat = g.create(td.textDAT, 'build_callbacks')
callback_dat.nodeX, callback_dat.nodeY = 0, -150   # sidecar, below
script_sop.par.callbacks = callback_dat.path
```

**Wiring into a component's input: pass a connector when the source is a component.**
`connect()` takes an operator or a connector, but a component as the argument fails:

```python
comp = op('/project1/fx')
comp.inputConnectors[0].connect(op('/project1/source_comp'))                   # fails: "Invalid number or type of arguments"
comp.inputConnectors[0].connect(op('/project1/source_comp').outputConnectors[0])  # works
comp.inputConnectors[1].connect(op('/project1/constant1'))                     # a plain TOP works directly
```

**Move an op *with* its docked children — they don't follow on their own.**

When an op has docked DATs (GLSL shader/`info`, callback DATs, a Ramp's table, …),
setting the host's `nodeX`/`nodeY` moves **only the host** — the docked children keep
their own positions and visibly separate. TD's network editor moves the group when you
*drag*, but the Python API has **no group-move**: you only get `op.docked` (read the
children) plus per-op `nodeX`/`nodeY`. So the unit of layout is **the op plus its docked
helpers**, and you position it with one primitive. Every `execute_python_script` already
has `place(host, x, y)`; it is the same code `create_td_node` uses. An older webserver
component lacks it, so define it yourself if the name is missing:

```python
def place(host, x, y):
    """Position an op AND its docked children as a group (children laid out below)."""
    host.nodeX, host.nodeY = x, y
    for i, child in enumerate(host.docked):   # reads docking live — generic, no per-op data
        child.nodeX, child.nodeY = x + i * 160, y - 120

place(op('/project1/glsl1'), 0, 0)   # NOT `glsl1.nodeX = ...` directly when it has docked DATs
```

Prefer creating an op at its final position (the auto-docked children land correctly and
you never move them); use `place()` for any *re-layout* of an existing group. (The offline
builder already positions docked children at `host + offset` at build time — `place()` is
the live-side equivalent.)

**Anti-patterns to refuse:**

- Creating multiple ops in one script without setting positions for any of them
- Creating ops in a loop and giving them all the same position
- Setting `nodeX`/`nodeY` but reversing the data direction (downstream op left of upstream)
- Forgetting sidecar ops — leaving an Info DAT or callback DAT stacked on top of the op it serves
- Setting `host.nodeX/nodeY` directly on an op that has docked children — it strands the children; move the group with `place(host, x, y)`

**On `create_td_node`** (the MCP tool): pass `nodeX`/`nodeY` (whole numbers) and the node is placed at creation, docked helpers with it; the answer states the position read back from the node. An older webserver component ignores them, and the answer then says the node was not placed. When creating several nodes with wires and parameters, one `execute_python_script` lands them all in the same call.

### 5. Always use RELATIVE paths and keep assets local

Two related rules — break either one and the project becomes non-portable.

**A. Use relative paths for every op reference.** Whenever you set a parameter that points at another op (sampler `top` params, GLSL `top` inputs, POP `pop` params, compute DAT refs, `Geo.instanceop`, expressions like `op('foo')`):
- Prefer `op('siblingName')` or `op('../parent/foo')` over `op('/test/p02/foo')`.
- In a parameter a sibling is its bare name (`cloudSurf`), never `/test/p02/cloudSurf`; `../cloudSurf` climbs out of the op's network and finds nothing (seen on 2025.33550 only).
- When in doubt, use `op('node').relativePath(target)` to derive the right relative string.
- A container's Background TOP (`par.top`) set to `'bg'` resolves beside the container, in its parent. For a TOP inside the container write `'./bg'`.

**Why this matters specifically:** if a network was built using absolute references and then exported as `.tox`, re-importing it at any other path can break every sampler / compute DAT / POP ref. Building relative-from-the-start sidesteps it entirely.

**B. Copy any external asset into the project folder before referencing it.** If the user points you at a `.tox`, image, model, video, audio file, or any asset that lives outside the current project's folder:
1. Copy the file into the project's own assets folder first (create `assets/`, `tox/`, or similar under the project root if it doesn't exist).
2. Reference it from there with a project-relative path (`assets/foo.png`, not an absolute path like `C:/Users/<name>/Downloads/foo.png`).
3. Tell the user you copied it and where.

This makes the project self-contained: it survives being moved, zipped, shared, or opened on another machine. Hard-coded absolute asset paths break the moment any of those happen.

**Exception:** if the user explicitly says "reference it in place, don't copy" — honor that.

### 6. Execute DAT firing semantics — parexec gotchas

`onValueChange` on a Parameter Execute DAT fires for programmatic `par.val = x` writes
(including `update_td_node_parameters` or any script), bind-driven changes, and UI edits
alike — the mechanism is a value diff at the frame boundary, **source-blind** (live-verified
TD 2025.32820; DAT Execute `onTableChange` likewise fires on scripted `.text=` writes).
Rewriting an unchanged value fires nothing, and an expression-driven par fires **every
frame**. `onPulse` fires on `par.pulse()`; a value write does not pulse a pulse par. If a
callback "never fires", suspect the scope (below), not the edit's source.

On the Execute DAT's `op`/`pars` (or channel-scope) parameters: `.` means the DAT itself —
use `..` to watch the parent. An empty `op` or `pars` scope matches nothing and fails
**SILENTLY** (no error, the callback just never fires — don't assume "no error" means
"wired correctly").

The pulse-enable toggle on the Execute DAT is named `onpulse`, not `pulse` — enabling the
wrong-named par leaves `onPulse` dark with no error.

A new Panel Execute DAT has Off to On switched on, and Value Change, On to Off, While On
and While Off switched off. Switch on the one your callback needs.

Pulse/callback effects are not visible until the **next frame** — verify with a separate
call/read, not inline in the same script that fired the pulse. Exception: a
`reinitextensions` pulse acts at once (seen on 2025.33550 only).

## How to build: choose by the job

| Job | How |
|---|---|
| A new project, or a self-contained component | **Offline**: `td_validate`, then `td_build_project` |
| Adding to or changing several nodes in an open project | **Live, with a script** (`execute_python_script`) |
| One or two nodes, or a few settings | **Live, with the node tools** (`create_td_node`, `update_td_node_parameters`, `wire_td_node`) |
| Adjusting look, timing or performance | **Live**: it can only be judged while it runs |

When a job fits more than one row:

- **It could stand alone as a component:** build it offline, bring it into the project, then adjust it live.
- **It depends on nodes already in the project:** build it live.
- **The project is running a show:** build and test offline or in a copy. Do not touch the live project unless the user says so.

**The live edit tools check for new errors themselves.** After `create_td_node`, `update_td_node_parameters`, `delete_td_node`, `wire_td_node`, `exec_node_method` and `execute_python_script`, the answer lists the errors and warnings that were not there before the edit: in the edited component, or in the whole project (without TouchDesigner's own `/ui` and `/sys`) after a rename or delete. Nothing is added when there is nothing new; one line says so when the check could not run. Give a script `check_path="/project1/your_piece"` when you know where it works; without it the whole project is read. The check cannot see two things: a node that nothing uses shows its errors only once it cooks, and an expression that still names a renamed or deleted operator shows only once its node cooks. That is what the check below is for.

**Check for errors before you say a piece is done**, however it was built: once per finished piece, when it is in TouchDesigner, not after every small edit. How widely depends on what you changed:

| What you changed | Check |
|---|---|
| Only created nodes or edited parameters | The component you worked on: `get_td_node_errors(node_path="/project1/your_piece")`, which includes everything inside it |
| Renamed or deleted an op, renamed a channel, or changed anything that could be referenced from outside the component | The whole project: `get_cook_errors()`, **and** a search for the old name (below) |

Both report warnings, GLSL compile failures and failed Python callbacks that `errors()` misses. The whole-project list leaves out TouchDesigner's own interface (`/ui`, `/sys`) and says how many it left out, but it still holds problems that were there before: read it before and after a rename or delete, and compare. (`get_error_summary` gives the same totals as counts only.) If the piece is not in TouchDesigner yet, say that this check is still to do.

**A rename or delete needs the search too.** "No references found" is true only if you looked at every `.expr` and `.bindExpr` (whatever the mode), exports, and the text of DATs (a Parameter Execute DAT callback reads a parameter by name). Renaming an op or channel from a script does not update what refers to it, and a broken reference is reported only once the node holding it cooks, or the script holding it runs. A node nobody is viewing can stay silent. Look for the old name before the change, with the search script in [reference.md](reference.md#searching-for-an-old-name), and fix what you find. It cannot find a name that a script or a wildcard pattern builds.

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
| Run anything complex / loops / data | `execute_python_script` | — |
| Change a value for a test | Read it first, then put back the value you read | Restoring the default |
| Render capture | `capture_top_output` (param is `operator_path`, NOT `node_path`) | — |
| Node errors (non-GLSL) | `get_td_node_errors` | — |
| GLSL compile status | `get_glsl_status(node_path)` — reads the Info DAT + folds in `op.warnings()`, returns `{ok, compile_failed, compiler_errors, warnings}` | Reading `op('<node>_info').text` by hand (still fine, but the tool is the one-call answer) |
| Find operator info | `get_operator_info`, `hybrid_search`, `find_operator_examples` | Guessing |

`capture_top_output` uses parameter name `operator_path` (not `node_path`). Getting this wrong returns "Input validation error".

`create_td_node` refuses a taken name: nothing is created and the answer names the node there (a timed-out earlier call may have made it). Use it or pick another name. An older webserver component adds a number and says so.

### Offline tools — do not forget these

A lot of useful work does not need TD running. Use these whenever you can — they're faster, never time out, and let you inspect or build networks without disturbing the live session:

| Job | Offline tool | Why |
|---|---|---|
| Inspect a `.toe` / `.tox` structure | `toeexpand` CLI (TD's own) → produces `.toe.dir/` with `.n`/`.parm`/`.toc` files | Read the network as plain files instead of guessing from a screenshot |
| Parse + summarise an existing network | `MCP/engine` lossless parser (`parsers/lossless_parser.py`) (Python) — backs the `td_validate.py` / `td_convert.py` launchers | Gives you a `TDNetwork` object you can introspect — node list, params, connections, no TD needed |
| Validate a `.toe.dir` before importing | `python "Tools/offline Builder tools/td_validate.py" <path>` | 7-stage validator; catches mode-0/17 parm issues and orphan refs |
| Convert format (LOSSLESS ↔ BASIC) | `python "Tools/offline Builder tools/td_convert.py"` | Same engine (`MCP/engine`) |
| **Build a `.tox` offline, then import live** | `python "Tools/offline Builder tools/td_build.py"` or `TOEBuilder._build_lossless()` directly → produces `.toe.dir/` → `toecollapse` → `.tox` → drop into the live network | For a self-contained component, when the `td_build_project` tool is not available. Let the user drag the result in. Never load a test `.tox` into an open show project. |
| KB lookups (operator info, param names, examples, patterns) | `hybrid_search`, `get_operator_info`, `get_parameter_detail`, `find_operator_examples`, `find_operator_combination`, `find_parameter_usage`, `find_similar_networks`, `get_network_patterns`, `list_pop_operators` | These query the local vector DB / graph — no TD round-trip |

The repo's CLI entry points are in `MCP/engine/cli/` (also exposed as the launchers in `Tools/offline Builder tools/`) and the round-trip pipeline is `td_fixture_pipeline.py`. The operator ground-truth JSON at `KB/operators.json` (669 entries = 650 of TouchDesigner 2025.33550's 655 creatable operators + 19 retired names, each marked with its `lifecycle`; the 5 operators 2025.33550 added arrive with the next KB rebuild) is the canonical reference if you need to read params directly (paths.py exposes it as `KB_OPERATORS`).

**Looking at what is there** usually needs no live session: reach for the offline tools first. For building, choose by the job (*How to build* above).

## Expert prompts

`get_expert_prompt(expert_name=...)` returns an expert's prompt with its expertise files (`phase` `build` by default, or `plan`, `self_improve`). Fetch it before the job:

| Expert | Purpose | Fetch it |
|---|---|---|
| `td_designer` | Brief → network design: ops, parameters, wires | Before designing a network to build |
| `network_builder` | Design → validated `.toe`/`.tox` | Before building a design of more than a few ops |
| `td_glsl_expert` | GLSL shaders (TOP, POP, MAT) and their uniforms | Before writing or fixing a shader |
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
6. `hybrid_search(query=...)` — fallback semantic search

Take the exemplar's tool calls and adapt — don't paraphrase from memory.

### Anti-pattern: live introspection instead of KB lookup

If you are about to write any of these in `execute_python_script`, **stop** and ask the KB first:

- `[p.name for p in op.pars()]` — listing param names → `get_operator_info` returns them
- `dir(op.par)` or `hasattr(op.par, 'thing')` — guessing if a param exists → `get_parameter_detail`
- Creating a "tmp_probe" op just to dump its params → `get_operator_info(compact=True)`
- Looping through candidate names like `['type','wave','wavetype']` until one works → `find_parameter_usage` or `get_operator_info`
- "Let me grep the param names for keywords" → `find_operator_examples` for a working configuration

In a recent session, ~10% of all `execute_python_script` calls were doing one of these. Every one of them was a KB query disguised as live introspection. Don't.

The two exceptions: the KB is **still loading**, or it **has no answer**. Then a live read of the op is allowed; say in your report that you made one and why.

### What to do when the KB returns "warming"

Exact lookups (`get_operator_info`, `get_parameter_detail`, `query_graph`, `find_operator_examples`, …) answer as soon as the knowledge graph has loaded, usually seconds after server start; `get_server_info` then reports `kb_status: "graph_ready"`. Semantic search usually follows within a minute, and until then `hybrid_search` and `register_component` return `{"status": "kb_warming", "retry_after_seconds": N}`. Use the exact lookups meanwhile and retry the search after `retry_after_seconds`. If even exact lookups say `kb_warming`, wait the given seconds and retry; a live read is allowed while that lasts.

### What to do when the KB returns no exemplar

Tell the user explicitly. That's a real KB gap worth filling, not a license to guess. A live read of the op is allowed now. Configure minimally, verify each param read-back, and surface any unexpected behavior immediately. Flag the missing exemplar in your final report so it can be added.

## Reading point data: POP to CHOP lags one cook

`poptoCHOP`:
- Reads its POP via the `pop` parameter (NOT a wired input).
- Needs `attribscope='*'` and `scope='*'` to actually see attributes.

A POP to CHOP on its default `downloadtype='nextframe'` shows the old values until it cooks again (a Delete POP before it is not the cause; seen on 2025.33550 only). Either `cook(force=True)` the POP to CHOP once before reading, set `downloadtype='immediate'`, or read the POP itself.

The POP is never behind: `op('pop1').points('P', startIndex=0, count=5)` and `op('pop1').bounds()` answer with the new value in the same call as the change. Start and count work only as keywords; by position they are ignored and every point comes back. `computeBounds()` returns zeros on a POP.

Symptom of hitting this: your fix obviously worked (you verified it in the script that set it) but the POP to CHOP still shows the old value.

## Feedback POPs — drive them yourself, then hand off

A Feedback POP loop steps once per frame in which something cooks its end (a viewed render, a reader). Nothing pulling it: it does not advance; several `cook(force=True)` in one frame add no step (seen on 2025.33550 only). Two phases:

**During the task — you drive the controls yourself.** Every feedback POP has two pulse params, `initializepulse` (snapshot the input and wait) and `startpulse` (begin the loop), and one toggle, `play` (on by default; off pauses the loop). Pulse via script (`op('fb').par.initializepulse.pulse()`, then `op('fb').par.startpulse.pulse()`), make sure `play` is on (`op('fb').par.play = True`; do not pulse it, a pulse holds it on for one frame only), keep something pulling the loop's end every frame (a viewed render, or a frame-start Execute DAT cooking the end Null), then verify state with `poptoCHOP`. Do not tell the user to press anything mid-task.

**At hand-off — point the user at the interactive control.** The convention is keys `1`/`2`/`3` → `initializepulse`/`startpulse`/`play` (key 3 flips the toggle). Before telling the user to press them, check whether a keyboard CHOP wired to these controls already exists in the project. If it does, use the convention. If it doesn't, **search the KB for a feedback POP + keyboard-wiring exemplar** (`find_operator_examples('keyboardinCHOP')`, `find_similar_networks` with the right keywords) — the exemplar is the source of truth for the create-and-wire tool calls. If the KB has no such exemplar, tell the user it's missing rather than improvising, and fall back to telling them how to drive the controls from a Text DAT (`op('fb').par.initializepulse.pulse()` etc.). Flag the missing exemplar — it's worth adding to the KB.

You cannot read keyboard input via the MCP. Keys 1/2/3 are for the user after hand-off, not your input channel.

## Error → root cause cheat sheet

| Symptom | Real cause |
|---|---|
| `name 'np' / 'p' / 's' is not defined` | The name is genuinely unbound — a typo or a missing top-level `import` (top-level names ARE visible in comprehensions and nested defs) |
| `time.sleep() is not allowed in execute_python_script` | Static guard rejects `time.sleep()` (freezes TD's main thread) — split the delay across multiple tool calls |
| `'operator_path' Required` | You passed `node_path` to `capture_top_output` — it wants `operator_path` |
| Shader runs but outputs zeros / uniform reads as 0 / custom attr missing downstream | Op-specific setup gotcha — search KB for the exemplar (don't guess at params) |
| Fix verified in-script but a POP to CHOP shows the old value | Its `downloadtype` `nextframe` lags one cook: cook it once, or set `immediate` |
| Feedback sim won't iterate from `cook(force=True)` | Pulse `initializepulse` then `startpulse` via script and check the `play` toggle is on; something must cook the loop's end every frame; verify with poptoCHOP |
| `node.errors()` clean but shader is broken | Read `<node>_info.text` — that's where GLSL errors actually live |
| `"Compiled Successfully"` in info DAT + `op.warnings()` populated | Silent failure — typically a uniform assigned on the WRONG UI page (e.g. Constants instead of Vectors on a GLSL TOP). The shader runs; the uniform reads as 0 (GLSL TOP; undefined on a GLSL MAT). Check `op.warnings()` separately from the info DAT. |
| GLSL TOP shader compiles but `uPhase` (or any scalar uniform) reads as 0 | TOP does NOT auto-declare Vectors-page uniforms — your shader must include `uniform float uPhase;` explicitly. |
| GLSL POP shader fails: `uPhase already defined` or `uPhase is not defined` | POP auto-declares Arrays-page uniforms as a `float[]`. Use `uLfo[0]`, do NOT redeclare. (TOP and POP differ — symptom flips by op family.) |
| Imported `.tox` from `td_build_project`, file-sync isn't pulling on-disk edits | By design: a `.tox` build is standalone, its shader text embedded and no file linked. A `.toe` build, or a `.tox` with design-level `"standalone": false`, links each shader by relative path (`shaders/<op>.glsl`) with sync on; one DAT can ask for its own file with `"file": "shaders/x.glsl", "sync": true`. |
| Accents, dashes or quotes turn to garbage in a file-synced DAT, or its script fails with `invalid character` | The DAT reads the file as `cp1252`. Write the file as UTF-8 with no byte order mark (`open(path, "w", encoding="utf-8")`) and set `defaultreadencoding` to `utf8` on the DAT. |
| A file-synced Text DAT module "forgot" its global variables | Editing the file on disk reloads the module: same module object, its globals back to their starting values. |
| `comp.inputConnectors[i].connect(x)` → `Invalid number or type of arguments` | `x` is a component. Pass `x.outputConnectors[0]` (rule 4) |
| `No module named 'PIL'` / `'scipy'` | Not installed in TD's Python. `numpy`, `cv2`, `requests` and `yaml` are. |
| `OSError: source code not available` from `inspect.getsource` on a DAT module or its function | Read the DAT's `.text` instead |
| A Script operator cooked once and never again | It cooks when something asks for its result, then again only when something it reads changes (time, another operator). With nothing to depend on it stays at its first result. |
| A Script operator cooks every frame | It reads a TOP that cooks every frame, so it does too. |
| A GLSL TOP needs a 4th input | GLSL TOP has 3 inputs. GLSL Multi TOP starts with one connector that takes many. |
| Constant TOP colour reads lower than set when alpha is below 1 | Its `premultrgbbyalpha` toggle is on by default, so colour is multiplied by alpha (1, 0.5, 0.25 at alpha 0.5 reads 0.5, 0.25, 0.125). |
| A live tool says TD "accepted the connection but did not answer" | The message names the reason Windows sees: busy, frozen, a dialog a script opened, minimized, cooking switched off, or closed. Call `get_td_info` once (it says why within a few seconds), then tell the user; do not retry in a loop. After a script, do not run it again: `get_mutation_status(script_id="last")` returns its result once TD is free. |
| `create_td_node`: name already exists | Use that node or pick another name |
| Re-imported `.tox` has all-broken references | Export wrote absolute paths — should have built with relative refs from the start (see rule 5) |
| Project breaks when moved/zipped/opened elsewhere | Asset referenced by absolute path — copy assets into project folder, reference relatively |
| Phase / uniform value won't change | Check `.expr` not just `.val` — an expression binding will override fixed values; clear the expr |
| Need to know what a uniform holds on the GPU | No call reads it back (a GLSL TOP offers only `compileResult`). Write it into a pixel (`fragColor = vec4(uMyValue);`) and read `op.sample(x=0, y=0)`; on a GLSL POP write it into an attribute and read `points()`. |
| Script operator needs state between cooks | `me.store()` / `me.fetch()` in the callbacks (`me` is the callbacks DAT). `scriptOp.store()` on the Script CHOP itself gives "Cook dependency loop detected". |
| Bind a parameter to a menu | Bind to the parameter itself: `par.index.bindExpr = "op('ctl').par.Mode"` (an integer parameter gets the menu's index). `.par.Mode.menuIndex` is a plain number: use it in an expression; binding it fails ("Unsupported bind type"). |
| Points of a Line/Point/Primitive POP (`pt0pos`, `pt0color`), layers of a Layer Mix TOP (`lay0top`) | The names are real, but TouchDesigner lists them only once the op has cooked and the list is that long: create the op, `o.cook(force=True)`, set the count (`o.seq.pt.numBlocks = 4`), then `o.par.pt0posx`. In an offline design write `pt0pos: [x, y, z]`. Other fields exist only once the op is set up for them: `pt0color` needs `attr0name: "color"`, `pt0linebreak` needs `multiplelinestrips`; after switching one on, cook again. A Primitive POP makes its points only with `addpts` on. A Layer Mix TOP without a wire needs `size: "outputres"`: its default takes the size from the first wire and shows an error. |
| A Script CHOP/DAT or Execute DAT callback does nothing, `errors()` is clean | The callback raised: `get_td_node_errors` on the op (or `get_cook_errors`) shows the traceback from `scriptErrors()` of its DAT. If your own script made the op cook, the traceback is in that script's Stderr instead. |
| Execute DAT callback never fires, button looks dead | NOT the edit source — `onValueChange` fires for scripted/bind/UI changes alike. Check the `op`/`pars` scope (next row); for pulse pars use `onPulse` + `par.pulse()` (a value write doesn't pulse a button) |
| Parameter/DAT Execute DAT wired but nothing happens, no error | Empty `op`/`pars` scope matches nothing and fails silently; check `op` (`.`=self, `..`=parent) and `pars` are non-empty |
| Pulse callback silent even though "enabled" | Toggle is named `onpulse`, not `pulse` — check the actual par name |

## Debugging style: data first, eyes second

Eyeballing the viewport will mislead you. When something looks wrong:
1. Dump the data via `poptoCHOP` (centroid, bbox, std, per-point displacement, point count).
2. Compute the answer in Python (compare to expected, check ranges, look for outliers).
3. Then look at the viewport to confirm.

This caught real bugs that visual inspection missed in the prior session: bake corruption (visible via flow magnitudes), bbox clipping mistaken for a topology hole (visible via Z-range vs bake bound), "circulation" being a bake artifact (visible via path-length analysis), scale drift (visible via culled-centroid).

## Key-free — no API key, no modes

This release has no API key and a single mode. Every tool (18 offline + 24 live)
works with no credentials; KB search uses a local embedding model. There are no
agent-spawning tools.

## At session start

Before your first substantive tool call:
1. `get_td_info` to confirm TD is reachable (the live server has no `get_server_info`).
2. Note the current project file and frame (so a crash + reload is recoverable).
3. If the user hasn't said which project / network they're working on, ask.

Do not run a `td-preflight` skill if one isn't available — just do these three checks inline.
