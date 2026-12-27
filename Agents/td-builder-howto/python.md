# Python: callbacks, Execute DATs, extensions, time in a script

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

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
and While Off switched off. Switch on the one your callback needs. In a callback all panel
values are new already: in the one of `u`, `v` is too. The old value of the changed one is
`prev`; keep the others yourself (seen on 2025.33550 only).

Pulse/callback effects are not visible until the **next frame** — verify with a separate
call/read, not inline in the same script that fired the pulse. Exception: a
`reinitextensions` pulse acts at once (seen on 2025.33550 only).

### Extensions

An extension that failed to build says nothing where you would look: `errors()` and
`warnings()` on the component stay empty and its promoted members are missing
(`AttributeError`). The traceback is only in the **component's** `scriptErrors()`. Two
causes, both seen on a Base COMP (2025.33550 only):

- **`ext0object` in expression mode.** Keep the parameter in constant mode, holding the
  object expression as its text, for example `op('./MyExt').module.MyExt(me)`. In
  expression mode the build fails with a `SyntaxError`. Setting the mode back to constant
  repairs it without a pulse. In a design give the same text plainly, never as `{"expr": ...}`.
- **An exception in `__init__`.** The class DAT's own `scriptErrors()` is empty too.
  Correcting the DAT's text repairs it without a pulse.

After setting up or editing an extension, read `str(comp.extensions)` and the component's
`scriptErrors()` in a later call: a `None` in the list is a block that is empty or did
not build.

### Script operators

A failed `onCook` of a Script CHOP or Script DAT is in `errors()` of that operator until its
next cook (2025.33550). A failed callback of an Execute DAT leaves `errors()` and
`warnings()` empty; its traceback is only in `scriptErrors()` of that DAT. **Any write to
the DAT's text clears it**, the same broken text too: let the callback run before you call
it repaired (read on the Parameter, CHOP and DAT Execute DAT and the Execute DAT,
2025.33550). A syntax error in the new text is not reported when you write it, only when the
callback should run; `errors()` may show it then too (read on the last three).
`get_error_summary`, `get_cook_errors` and `get_td_node_errors` find both.

An `onStart` that your own script runs with `par.startpulse.pulse()` is the exception: its
failure is not on the DAT, so look in that script's Stderr (2025.33550).

A Script operator that cooks once and never again, cooks every frame or needs state between
cooks: see the Script operator rows of [errors-and-symptoms.md](errors-and-symptoms.md).

What `onCook` reads makes the operator cook again when it changes: a TOP's `.width`, a
channel, a parameter's value, a DAT's `.text`, `fetch()`. `passive(op(...))` did not
prevent it. To read a stored value without that, use `storage['k']` (seen on 2025.33550
only).

### Time, name patterns and class members in a script

- **The time step.** For the seconds since the last frame use `absTime.stepSeconds`. It is
  the real gap, so a dropped frame doubles it; `1/me.time.rate` is only the nominal one.
  `absTime.step` counts frames, and a component's time object (`me.time`) has no `step`
  (seen on 2025.33550 only).
- **`tdu.match` does not predict a CHOP's pattern parameter.** They are two matchers. In
  `tdu.match`, `[0-2]` is a set of characters (`chan[0-2]` gave `chan0` and `chan2`) and
  `^` excludes; in a CHOP parameter `[0-2]` is the numbers 0 1 2, `~` excludes and `^`
  does not. A pattern written for the wrong one gives a wrong set of channels and no
  error, so try a channel pattern on the CHOP itself (seen on 2025.33550 only).
- **The members of a class.** The KB knows common methods by name (`hybrid_search`). For the
  list of what a class itself defines, ask `get_td_class_details(class_name='COMP')` on the
  running TouchDesigner instead of guessing a name.
