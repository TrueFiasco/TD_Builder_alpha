# Python callbacks and Execute DATs

This file is part of the `td-builder-howto` skill. [SKILL.md](SKILL.md) says when to read it.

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
