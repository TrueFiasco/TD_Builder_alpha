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
  They list a Python callback that raised too: [python.md](python.md#script-operators).
  **A GLSL COMP** that does not compile has no error and no warning (2025.33550). Since MCP
  API 1.19.0 these three list it all the same, or name it as **not checked**: then call
  `get_glsl_status` on it. An older component calls it clean, so call it there every time.
- `update_td_node_parameters` auto-appends the compile status to its receipt when the
  edit touched a GLSL op (or a shader-source DAT) — you don't have to remember to check.

**Edited a shader FILE on disk** (a `.glsl`/`.frag` a DAT is synced to via Sync-to-File)?
Nothing fires automatically — TD reloads the synced DAT on its own, but the op only
recompiles on its next cook, and no mutation receipt exists for a file edit. Call
**`get_glsl_status(file_path=<the file you edited>)`** right after: it resolves every
GLSL op fed by a DAT synced to that file, force-cooks them (so the recompile actually
happens), and reports each one's status in one call.

**Without the tool** (it does the same): after ANY edit to a GLSL TOP, GLSL POP or GLSL COMP, read its Info DAT (`op('<node>_info').text`) for errors and warnings in the same pass, and read `op('<node>').warnings()` separately. The script is under [Checking a GLSL compile by hand](#checking-a-glsl-compile-by-hand). The Info DAT is the source of truth for compile status.

- `ERROR:` / `Compile Failed`: fatal, the shader is not running. Fix it before anything else.
- `WARNING:`: not fatal, but read them (an unassigned uniform, a deprecated feature, type narrowing) and surface them to the user even when there are no errors.
- **"Compiled Successfully" in the Info DAT + non-empty `op.warnings()` is a silent failure.** The Info DAT carries the compile output; `op.warnings()` the op's parameter and binding warnings. Typical cause: a uniform assigned on the wrong UI page (Constants instead of Vectors on a GLSL TOP) or on none, an unbound sampler. The shader runs all the same. Never look for a 0 to find it: a uniform that no page assigns reads 0 or a stray value on a GLSL TOP (0.5 and 1 in one shader), and an undefined one on a GLSL MAT (both seen on 2025.33550 only). Surface `op.warnings()` to the user whenever it is populated, even on a clean compile.

## A small GLSL TOP pixel shader

Start from this text. (The KB's `glslTOP` example gives the operators and their settings, not the text of its shaders.)

```glsl
// No #version line, and do not declare vUV, sTD2DInputs or uTDOutputInfo: TouchDesigner adds them.
uniform float uGain;   // you declare it, and set it on the Vectors page: vec0name = 'uGain', vec0valuex
out vec4 fragColor;    // you declare it
void main() {
    vec2 uv = vUV.st;                  // 0 to 1; vUV is a vec3
    vec2 size = uTDOutputInfo.res.zw;  // width and height in pixels; .xy holds 1/width and 1/height
    vec2 p = (uv - 0.5) * vec2(size.x / size.y, 1.0);
    vec4 color = vec4(vec3(step(length(p), 0.25) * uGain), 1.0);
    fragColor = TDOutputSwizzle(color);  // RGBA: no change; an alpha-only (one-channel) format stores red as alpha without it
}
```

With an input wired, sample it: `texture(sTD2DInputs[0], uv)`. `uTD2DInfos` exists only then; with no input it is an undeclared identifier. A uniform that is declared but not set on a page reads 0 or a stray value, and only `op.warnings()` says so.

In an open project the text goes into the DAT that the operator's `pixeldat` names. In a design for `td_build_project` it goes into the operator's `shader` field (a compute shader on a GLSL TOP into `compute_shader`, whatever `mode` says), and the value into its `uniforms`: `[{"name": "uGain", "value": 1.0}]`.

**An array from a CHOP (the Arrays page of a GLSL TOP) has one element for each sample, not for each channel.** The channels are the parts of one element, and `array0type` says how many are sent: `float` sends one, `vec4` four, which is the most. A CHOP with eight channels and one sample, sent as `float`, is an array of one value: `uVals[0]` is the first channel, the other seven never arrive (the next elements read 0 or a stray number), and no error says so. For a list of values give it one channel with a sample for each (a Shuffle CHOP with `method` `swap` turns channels into samples) and declare it with its length (`uniform float uVals[8];`). For a handful of controls use the Vectors page, one named uniform each.

On 2025.33550 `op.sample()` gives red again as its fourth value (a GLSL TOP and a Constant TOP; no other build was read): read alpha with `op.numpyArray()`.

For a larger shader, a compute shader or any GLSL POP, load the GLSL expert first: `get_expert_prompt(expert_name="td_glsl_expert", phase="build")`.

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

**Do not cook a new GLSL MAT by force and delete it in the same script.** Read it, then delete its container as a whole in a later call. TouchDesigner 2025.33550 ended once when a script did this with six of them; why is not known.
