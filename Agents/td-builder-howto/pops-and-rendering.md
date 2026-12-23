# POPs: reading points and feedback loops

This file is part of the `td-builder-howto` skill. [SKILL.md](SKILL.md) says when to read it.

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
