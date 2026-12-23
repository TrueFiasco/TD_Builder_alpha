# Working in an open project

This file is part of the `td-builder-howto` skill. [SKILL.md](SKILL.md) says when to read it.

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

The rule that remains: **bind the names you use at the top level of the script.** Inside
nested functions normal Python scoping still applies. Each call starts with only `td`,
`tdu`, `op`, `app` and TD's other names, nothing from an earlier call: `import` what you
use (`os`, `numpy`) at the top of each script. `name 'X' is not defined` means X is
unbound: a typo or a missing `import`.

**`time.sleep()` is refused before your script runs**: on TD's single main thread it would
freeze TD and the live connection with no rescue (a best-effort check, not a sandbox).
Split a delay across tool calls.

**Keep every script short.** While a script runs, TD answers nothing else, and the tool
stops waiting after 120 s while the script may still be running. Split long work across
calls; for big data print counts, shapes or a sample, never the whole thing (an answer over
24 KB is cut in the middle).

**Work that only reads or writes files runs in a shell script, not in TD**: decoding,
comparing or encoding video, images or large arrays. Comparing two videos in TD once
stopped it answering for six minutes. TD's `bin` folder (`app.binFolder`) has a
`python.exe` with the same `numpy` and `cv2`, and `ffmpeg.exe` and `ffprobe.exe` (seen on
2025.33070 and 2025.33550). `execute_python_script` is for what needs the open project.

### 3. Saving: save often, never through a dialog

TD can crash, sometimes during heavy compute, sometimes for no obvious reason. When it does, you lose every change since the last save. Saving from a script is allowed; a save that can open a dialog is not.

- **To save work, call `save_td_project(mode="increment")`.** It saves the open project, unsaved changes included, to the next free numbered file beside it (`<name>.<N>.toe`), and the open project moves to that file. It refuses an untitled project, a missing folder and a target that exists. Use the file name the answer gives (read back from the project), not one you worked out. It also warns, without blocking, about components with cooking off, large operator storage (saved with its component) and the webserver component being saved in the project; remove that component before saving a file that ships (`MCP/td-webserver/README.md` says how). An older webserver component lacks this mode; the answer then says the project was not saved.
- **Why no dialogs:** the live connection runs on TD's **single main thread**. A dialog opened **by a script** (any `ui.*` dialog, an overwrite prompt) stops every later answer until someone clicks it, and nothing can dismiss it from code. A dialog the user opens from the menu does not stop answers. So in a script never call `ui.*` dialogs, and never `project.save()` with no path or onto a file that exists; the script tool refuses both (a deterrent: aliased or computed calls pass). A save is allowed if the file TD writes, often the next number, is new.
- **`save_td_project()` with no mode (`"checkpoint"`)** copies the last-saved `.toe` into the project's `Backup/` folder. It never touches the open project and never sees unsaved changes; `source_mtime` in the answer says how old the copy is.
- **The server takes an automatic pre-mutation restore point** — a pure filesystem copy of the last-saved on-disk `.toe`, once per server process, before the first mutation. Its outcome is in `get_td_info`'s `restorePoint` field: `status: ok` means a rollback copy exists (at `path`); `skipped`/`unavailable` means there is **no rollback point**. Either way it captures **last-saved state only** — unsaved in-session edits are never in it.
- **Each live edit is one undo step** (webserver component MCP API 1.9.0): a node tool, `exec_node_method` or one whole `execute_python_script` call shows in TouchDesigner's Edit > Undo as `TD Builder: <tool> <target>`, and Ctrl+Z there takes it back, a script that failed part way included. `get_mutation_status` does not see an undo the artist makes: after they undo, read the network again before building on it.

Save at milestones and before anything heavy (large bakes, big point ops, `.tox` exports).

After a client timeout, call `get_mutation_status` once (it queues behind TD's busy main
thread, so it answers when TD is free); if TD still does not answer, tell the user rather
than retrying in a loop. Rolling back to a snapshot restores last-saved state and loses **every** API
mutation since that save — surface that (`source_mtime` + the seq delta) before recommending it.

### Anti-pattern: live introspection instead of KB lookup

If you are about to write any of these in `execute_python_script`, **stop** and ask the KB first:

- `[p.name for p in op.pars()]` — listing param names → `get_operator_info` returns them
- `dir(op.par)` or `hasattr(op.par, 'thing')` — guessing if a param exists → `get_parameter_detail`
- Creating a "tmp_probe" op just to dump its params → `get_operator_info(compact=True)`
- Looping through candidate names like `['type','wave','wavetype']` until one works → `find_parameter_usage` or `get_operator_info`
- "Let me grep the param names for keywords" → `find_operator_examples` for a working configuration

In a recent session, ~10% of all `execute_python_script` calls were doing one of these. Every one of them was a KB query disguised as live introspection. Don't.

The two exceptions: the KB is **still loading**, or it **has no answer**. Then a live read of the op is allowed; say in your report that you made one and why.

## Debugging style: data first, eyes second

Eyeballing the viewport will mislead you. When something looks wrong:
1. Dump the data via `poptoCHOP` (centroid, bbox, std, per-point displacement, point count).
2. Compute the answer in Python (compare to expected, check ranges, look for outliers).
3. Then look at the viewport to confirm.

This caught real bugs that visual inspection missed in the prior session: bake corruption (visible via flow magnitudes), bbox clipping mistaken for a topology hole (visible via Z-range vs bake bound), "circulation" being a bake artifact (visible via path-length analysis), scale drift (visible via culled-centroid).
