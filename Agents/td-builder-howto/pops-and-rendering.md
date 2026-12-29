# POPs, instancing and materials

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

## Reading point data: POP to CHOP lags one cook

`poptoCHOP`:
- Reads its POP via the `pop` parameter (NOT a wired input).
- Needs `attribscope='*'` and `scope='*'` to actually see attributes.

A POP to CHOP on its default `downloadtype='nextframe'` shows the old values until it cooks again (a Delete POP before it is not the cause; seen on 2025.33550 only). Either `cook(force=True)` the POP to CHOP once before reading, set `downloadtype='immediate'`, or read the POP itself.

The POP is never behind: `op('pop1').points('P', startIndex=0, count=5)` and `op('pop1').bounds()` answer with the new value in the same call as the change. Start and count work only as keywords; by position they are ignored and every point comes back. `computeBounds()` returns zeros on a POP.

Symptom of hitting this: your fix obviously worked (you verified it in the script that set it) but the POP to CHOP still shows the old value.

The reads (`points()`, `prims()`, `verts()`, `bounds()`, `numPoints()`, `numPrims()`, `numVerts()`) make TouchDesigner wait for the graphics card. With `delayed=True` it does not wait: a call hands over its result at the next call.

`pointAttributes`, `vertAttributes` and `primAttributes` are looked up by name: `op('pop1').pointAttributes['P']`. An index gives `None`, with no error. An attribute is an object: `.size` is its number of components (there is no `numComps`), beside `.name`, `.type` and `.default`. The list `points()` returns cannot be sliced; wrap it in `list()` first (seen on 2025.33550 only).

## Feedback POPs — drive them yourself, then hand off

A Feedback POP or Particle POP loop steps once per frame in which something cooks its end (a viewed render, a reader). Nothing pulling it: it does not advance; several `cook(force=True)` in one frame add no step (seen on 2025.33550 only). Two phases:

**During the task — you drive the controls yourself.** Every feedback POP has two pulse params, `initializepulse` (snapshot the input and wait) and `startpulse` (begin the loop), and one toggle, `play` (on by default; off pauses the loop). Pulse via script (`op('fb').par.initializepulse.pulse()`, then `op('fb').par.startpulse.pulse()`), make sure `play` is on (`op('fb').par.play = True`; do not pulse it, a pulse holds it on for one frame only), keep something pulling the loop's end every frame (a viewed render, or a frame-start Execute DAT cooking the end Null), then verify state with `poptoCHOP`. Do not tell the user to press anything mid-task.

**At hand-off — point the user at the interactive control.** The convention is keys `1`/`2`/`3` → `initializepulse`/`startpulse`/`play` (key 3 flips the toggle). Before telling the user to press them, check whether a keyboard CHOP wired to these controls already exists in the project. If it does, use the convention. If it doesn't, **search the KB for a feedback POP + keyboard-wiring exemplar** (`find_operator_examples(operator='keyboardinCHOP')`, `hybrid_search` with the right keywords) — the exemplar is the source of truth for the create-and-wire tool calls. If the KB has no such exemplar, tell the user it's missing rather than improvising, and fall back to telling them how to drive the controls from a Text DAT (`op('fb').par.initializepulse.pulse()` etc.). Flag the missing exemplar — it's worth adding to the KB.

You cannot read keyboard input via the MCP. Keys 1/2/3 are for the user after hand-off, not your input channel.

## POPs that draw nothing

Both leave the render empty and report nothing (seen on 2025.33550 only):

- **A POP or SOP inside a Geometry COMP starts with its render flag off**, made by a script or built from a design. Switch it on for the last one of the chain: `op('geo1/null1').render = True`, in a design `"flags": {"render": true, "display": true}` (`td_validate` and the build warn when none is on). The display flag is not needed for the render.
- **Points without primitives are not drawn.** `op('pop1').numPrims()` is 0 then. How an operator makes point primitives is in the KB: `hybrid_search('render the points of a POP')`.

## Instancing: read the field names from the source

A field parameter of a Geometry COMP (`instancetx` and the others) takes a name its source offers. Before you set one, read the names: `op('geo1').par.instancetx.menuNames` lists them as soon as `instanceop` is set, in the same script too. The KB says what the names look like for each kind of source, not which ones yours has (seen on 2025.33550 only).

## TOPs that keep pictures: Feedback, Texture 3D, Movie File Out

All seen on 2025.33550 only.

- **The Feedback TOP's wire comes from the start of the chain** (a source); its `top` parameter names the end. With the wire from the end the loop runs, but `reset` has no effect and the end operator warns "Cook dependency loop detected". With no `top` it only passes the picture on, without any message.
- **The picture wired into a Feedback TOP is what the loop starts from**, and what `reset` puts back. A new Constant TOP is white: a height or a velocity then starts at 1 everywhere, and the field sloshes after every reset. Set its colour to 0 (`colorr`, `colorg`, `colorb`; `alpha` too when the fourth channel holds a value) and its `format` to a float one: `rgba32float`, `rg32float` for two values, `mono32float` for one. The TOPs of the loop follow while their own `format` is `useinput`; an 8-bit picture keeps only 0 to 1.
- **Keep counters and clocks out of the picture that holds a simulation.** A pass that sums or blurs the field reads those cells as data (a wave that starts in one corner). Give them a small picture of their own, or leave those cells out of every pass that reads the field.
- **A feedback loop that goes on cooking.** A loop sleeps when nobody asks for it, also behind a Switch TOP. If it goes on, look for a second reader of the Feedback TOP or of an operator in the loop.
- **Filling a Texture 3D TOP for good:** `active` off, `replacesingle` on; for each slice set `replaceindex` and `cook(force=True)`. A copy, and one that was saved and loaded, has lost its slices: fill it again, or lock the TOP. `resetpulse` empties the slices but does not move the write position. After `active` was on, a Constant MAT adds the TOP's `newestSliceWOffset` to W; a GLSL TOP does not.
- **A Movie File Out TOP of the type `movie` writes the same picture again** for a frame that was held up (Realtime on). For one picture per state use the type `stopframemovie` and pulse `addframe`.

## Materials and lights

**A PBR or Phong render that is black or nearly black, with no warning:** check that the render has a light (with none, both materials are black), that `metallic` on the PBR MAT is 0 unless the surface is a metal (at its default 1, a point light alone leaves it nearly black), and that an Environment Light COMP has a map in `envlightmap` (without one it adds no light). Seen on 2025.33550 only; more causes: `hybrid_search('black or empty render')`.

**Never pulse `outputshader` on a PBR MAT or Phong MAT from a script.** It opens a dialog, and a dialog opened by a script stops every later answer (rule 3, `live.md`).
