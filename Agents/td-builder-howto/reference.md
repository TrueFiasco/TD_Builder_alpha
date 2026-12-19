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
