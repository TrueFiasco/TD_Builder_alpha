# Placing nodes

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

### 4. Place every node you create — never leave ops at (0,0)

Every op you create gets an explicit position the same call. If you create three ops without setting `nodeX`/`nodeY`, they all stack at (0,0) and the user has to manually drag them apart. This is the most common visual landmine in agent-built networks.

**Default placement rules.** `nodeX` is a node's left edge, `nodeY` its **bottom** edge, and Y grows upward. A node is 130 wide and 90 tall, docked helpers included (measured on 2025.33070), so the steps below leave a gap of 20 across and 60 between rows:

- **Downstream of an existing op** (you just wired its input from `upstream`): `new.nodeX = upstream.nodeX + 150`, `new.nodeY = upstream.nodeY`
- **Right of a component**: a Base or Geometry COMP is larger, 160 wide and 130 tall (seen on 2025.33550 only), so a node 150 to its right overlaps it. Step 300
- **Sibling of an existing op** (parallel chain, no connection): `new.nodeX = sibling.nodeX`, `new.nodeY = sibling.nodeY + 150`
- **First op in an empty container**: set it to `(0, 0)` on purpose; the next one grows right or down from there. The rule "never (0,0)" means an op left where TouchDesigner drops it, not one you set there
- **Sidecar ops** (Info DATs, callback DATs, helper Text DATs documenting an op): place ~150 below the op they document — they're not part of the data flow
- **Ops with docked DATs** (GLSL ops, Script ops): the DATs lie in one row under their op, 120 below it and 160 apart, which is where a row 150 below would go. Put the next row 300 below such an op. **The step to the right is 150 for an op with one docked DAT or none (a component: 300), and 160 for each docked DAT of an op with more**, hidden ones counted (a click shows them): GLSL POP, DMX Out POP, Blob Track TOP 320; GLSL TOP, GLSL Multi TOP, GLSL MAT 480; GLSL Copy POP 640. The DATs of a component made in TouchDesigner are as large as it, so there it is 190 each: GLSL COMP 380, Engine COMP 570. The answer of `create_td_node` names the DATs, their places and the `nodeX` from which the next op is clear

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
has `place(host, x, y)`; it is the same code `create_td_node` uses, and it puts the DATs
where an offline build puts them: the shader that runs straight under the op, hidden DATs
last. An older webserver component lacks it; if the name is missing, this comes close:

```python
def place(host, x, y):
    """Position an op AND its docked children as a group: one row below, hidden ones last."""
    host.nodeX, host.nodeY = x, y
    for d in sorted(host.docked, key=lambda d: (not d.showDocked, d.type == 'info')):
        d.nodeX, d.nodeY = x, y - d.nodeHeight - 30
        x += d.nodeWidth + 30

place(op('/project1/glsl1'), 0, 0)   # NOT `glsl1.nodeX = ...` directly when it has docked DATs
place(op('/project1/glsl2'), 480, 0)   # a GLSL TOP docks three DATs: 3 * 160
```

Prefer creating an op at its final position (the auto-docked children land correctly and
you never move them); use `place()` for any *re-layout* of an existing group. (The offline
builder already positions docked children by the same rule at build time.)

**Anti-patterns to refuse:**

- Creating multiple ops in one script without setting positions for any of them
- Creating ops in a loop and giving them all the same position
- Setting `nodeX`/`nodeY` but reversing the data direction (downstream op left of upstream)
- Forgetting sidecar ops — leaving an Info DAT or callback DAT stacked on top of the op it serves
- Setting `host.nodeX/nodeY` directly on an op that has docked children — it strands the children; move the group with `place(host, x, y)`

**On `create_td_node`** (the MCP tool): pass `nodeX`/`nodeY` (whole numbers) and the node is placed at creation, docked helpers with it; the answer states the position read back from the node. An older webserver component ignores them, and the answer then says the node was not placed. When creating several nodes with wires and parameters, one `execute_python_script` lands them all in the same call.
