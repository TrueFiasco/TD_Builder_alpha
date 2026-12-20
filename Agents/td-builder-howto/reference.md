# td-builder-howto: worked detail

Detail the skill's [SKILL.md](SKILL.md) links to. Read the part a rule there sends you to.

## Checking a GLSL compile by hand

From rule 2 of SKILL.md. `get_glsl_status(node_path)` does all of this in one call; use this when the tool is not there.

The manual recipe below is still valid (and is what the tools do under the hood).
After ANY edit to a GLSL TOP or GLSL POP, read its info DAT and scan for **both errors and warnings in the same pass**:

```python
info = op('<shader_node>_info').text
errors   = [ln for ln in info.splitlines() if 'ERROR:' in ln or 'Compile Failed' in ln]
warnings = [ln for ln in info.splitlines() if 'WARNING:' in ln]
print(f'errors: {len(errors)}  warnings: {len(warnings)}')
for ln in errors:   print('  E ' + ln)
for ln in warnings: print('  W ' + ln)
```

- `ERROR:` / `Compile Failed` — fatal. The shader is not running. Fix before doing anything else.
- `WARNING:` — informational, NOT fatal, but **read them** — they often surface real problems (uniform unassigned, deprecated feature, type-narrowing) that look fine until they bite later. Surface warnings to the user even when there are no errors.

The info DAT is the source of truth for shader compile status. Always check it after a shader edit.

**The info DAT is necessary but not sufficient.** Also read `op('<node>').warnings()` separately:

```python
node_warnings = op('<shader_node>').warnings()
if node_warnings:
    print('node.warnings():', node_warnings)
```

The info DAT carries GLSL compile output; `op.warnings()` carries TD's runtime parameter/binding warnings on the op itself. The two surfaces report different problem classes. The killer pattern: **"Compiled Successfully" in the info DAT + non-empty `op.warnings()` is a silent failure.** Typical cause: a uniform assigned on the wrong UI page (e.g. Constants instead of Vectors on a GLSL TOP), an unbound sampler, a deprecated feature still allowed but flagged. The shader runs; the uniform you assigned silently reads as 0 (GLSL TOP; on a GLSL MAT its value is undefined, seen on 2025.33550 only).

Surface `op.warnings()` content to the user whenever it's populated — even on a "clean" compile.

## Searching for an old name

From *How to build* in SKILL.md: before you rename or delete an op, or rename a channel, look for the old name in every `.expr` and `.bindExpr` (whatever the mode), exports, and the text of DATs, and fix what you find. One `execute_python_script` call:

```python
import re
old = re.compile(r'(?<!\w)' + re.escape('old_name') + r'(?!\w)')
hits = []
for o in op('/project1').findChildren():      # a very large project: one branch per call
    for p in o.pars():
        texts = [p.expr, p.bindExpr, p.val]
        if p.mode == ParMode.EXPORT and p.exportOP:
            texts.append(f'{p.exportOP.path} {p.exportSource!r}')  # !r: the channel's name, not its value
        for s in texts:
            if isinstance(s, str) and old.search(s):
                hits.append(f'{o.path}.{p.name}: {s[:120]}')
                break
    if o.family == 'DAT' and old.search(o.text):
        hits.append(f'{o.path} (text)')
result = hits[:200]
```

It cannot find a name that a script or a wildcard pattern builds.

## Wiring one input, listing by type, overlaps (MCP API 1.12.0)

**`wire_td_node`** connects output `output_index` of `source_path` into input
`input_index` of `node_path`, or with `action="disconnect"` removes the wire on
that input. One undo step each; an input with no wire is left alone and makes
no step. A wire already on the input is replaced, and the answer names it.
`source_path` may be the name of a node beside `node_path`. A component works as
the source and as the target (the tool passes connectors, so the "Invalid number
or type of arguments" trap of a script does not apply). Refused with nothing
changed: an index the node lacks (the answer says how many it has), a node into
itself, and two families that differ (a component's connector carries its
In/Out operator's family). The answer lists the node's inputs read back.
Several wires at once: one `execute_python_script`.

**`get_td_nodes`** with `op_type` (`glslTOP`, any case) or `family` (`TOP`,
`CHOP`, ...) keeps those nodes, from the direct children, or with `pattern`
(`"*"` for everything) from the whole tree below. The answer says how many
matched and how many the limit left out. An unknown name is refused with the
nearest names.

**`capture_network_layout`** ends with "Overlapping nodes" when tiles share
area, docked DATs marked, using the same check as `td_validate`. Nothing is added
when the layout is tidy.

An older webserver component says it cannot do these; swap the `.tox`.

## Cook cost, POP values, following the agent (MCP API 1.13.0)

**`get_cook_performance`** ranks the operators under `path` by their own cook
time (CPU + GPU; `sort="cpu"` or `"gpu"`), each with its share of the frame and
how many frames ago it last cooked. An operator that stopped cooking keeps its
old numbers: the answer marks it, and the frame totals count only what cooked
this frame or the one before. `limit`/`offset` page the list; the components
directly under `path` are listed with what cooked inside each, so a big project
is read one branch at a time. The webserver component is left out (it cooks
while it serves the request). One frame's numbers: right after a change a
recompile can show as a single slow cook; read again.

**`get_top_info` on a POP** gives the point, primitive and vertex counts,
`bounds()`, every attribute with its type and components, and a sample of values
(`sample_count`, at most 20; `sample_start`). It reads the POP itself, so the
values follow a change made just before, unlike a POP to CHOP.

**Follow Agent** is a toggle on the webserver component, off unless the user
switches it on. On, the open network editor moves to each node an edit creates
or changes (after a script, to the node it created last); nothing is selected.
`get_td_info` says whether it is on. Do not switch it yourself.

## The error check after each live edit

After `create_td_node`, `update_td_node_parameters`, `delete_td_node`, `wire_td_node`, `exec_node_method` and `execute_python_script`, the answer lists the errors and warnings that were not there before the edit: in the edited component, or in the whole project (without TouchDesigner's own `/ui` and `/sys`) after a rename or delete. Nothing is added when there is nothing new; one line says so when the check could not run. Give a script `check_path="/project1/your_piece"` when you know where it works; without it the whole project is read. The check cannot see two things: a node that nothing uses shows its errors only once it cooks, and an expression that still names a renamed or deleted operator shows only once its node cooks. That is what the check below is for.

What it reads: the edited component (`get_td_node_errors` on it, everything inside, warnings
included) just before the edit and again after it, as two separate requests, because results
land a frame later. After a rename (`update_td_node_parameters` with `name`), a delete or a
`destroy`, it reads every top-level operator except `/ui` and `/sys`, and adds one line on
what it cannot see. A failed script is checked too: what it did before the error may have
broken something. Cost, measured on 2025.33550: about 30 ms more for a component edit, about
90 ms when the whole project is read. `TD_LIVE_ERROR_CHECK=0` in the live server's
environment switches it off.

**A script that outlived the wait** (MCP API 1.14.0): TouchDesigner still finishes it, and the
webserver keeps the result and printed output of the last 8 scripts. Do not run it again: the
timeout message names its id, and `get_mutation_status(script_id="<id>")` (or `"last"`) returns
the kept result. A component older than 1.14.0 keeps none, and the tool says so.
