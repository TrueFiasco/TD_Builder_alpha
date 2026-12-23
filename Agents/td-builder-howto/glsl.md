# Shaders: GLSL TOP, GLSL POP and GLSL MAT

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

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

**Without the tool** (it does the same): after ANY edit to a GLSL TOP or GLSL POP, read its Info DAT (`op('<node>_info').text`) for errors and warnings in the same pass, and read `op('<node>').warnings()` separately. The script is under [Checking a GLSL compile by hand](#checking-a-glsl-compile-by-hand). The Info DAT is the source of truth for compile status.

- `ERROR:` / `Compile Failed`: fatal, the shader is not running. Fix it before anything else.
- `WARNING:`: not fatal, but read them (an unassigned uniform, a deprecated feature, type narrowing) and surface them to the user even when there are no errors.
- **"Compiled Successfully" in the Info DAT + non-empty `op.warnings()` is a silent failure.** The Info DAT carries the compile output; `op.warnings()` the op's parameter and binding warnings. Typical cause: a uniform assigned on the wrong UI page (Constants instead of Vectors on a GLSL TOP), an unbound sampler. The shader runs; the uniform you assigned silently reads as 0 (GLSL TOP; on a GLSL MAT its value is undefined, seen on 2025.33550 only). Surface `op.warnings()` to the user whenever it is populated, even on a clean compile.

## Checking a GLSL compile by hand

```python
info = op('<shader_node>_info').text
errors   = [ln for ln in info.splitlines() if 'ERROR:' in ln or 'Compile Failed' in ln]
warnings = [ln for ln in info.splitlines() if 'WARNING:' in ln]
print(f'errors: {len(errors)}  warnings: {len(warnings)}')
for ln in errors:   print('  E ' + ln)
for ln in warnings: print('  W ' + ln)

node_warnings = op('<shader_node>').warnings()
if node_warnings:
    print('node.warnings():', node_warnings)
```

## A new GLSL operator brings its own DATs

`create()` in a script also makes the operator's shader DATs, docked to it (GLSL TOP: `<name>_pixel` and `<name>_compute`; GLSL POP: `<name>_compute`; GLSL MAT: `<name>_vertex` and `<name>_pixel`), and `<name>_info`. Write into those, do not make your own.

**Find the shader DAT by the operator's parameter, not by its name:** `op('glsl1').par.pixeldat.eval()`; the parameter is `computedat` on a GLSL POP, `vdat` and `pdat` on a GLSL MAT. If a DAT with the name is already there, the new one gets a `1` at the end, the parameter points at the new one, and the old DAT is used by nothing, with no warning (seen on a GLSL TOP, 2025.33550 only). `create_td_node` names the DATs in its answer.
