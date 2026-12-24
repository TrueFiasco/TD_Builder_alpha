# Errors and symptoms

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

## Error → root cause cheat sheet

| Symptom | Real cause |
|---|---|
| `name 'np' / 'p' / 's' is not defined` | The name is genuinely unbound — a typo or a missing top-level `import` (top-level names ARE visible in comprehensions and nested defs) |
| `time.sleep() is not allowed in execute_python_script` | Static guard rejects `time.sleep()` (freezes TD's main thread) — split the delay across multiple tool calls |
| `'operator_path' Required` | You passed `node_path` to `capture_top_output` — it wants `operator_path` |
| Shader runs but outputs zeros / a uniform does not arrive / custom attr missing downstream | Op-specific setup gotcha — search KB for the exemplar (don't guess at params) |
| Fix verified in-script but a POP to CHOP shows the old value | Its `downloadtype` `nextframe` lags one cook: cook it once, or set `immediate` |
| Feedback sim won't iterate from `cook(force=True)` | Pulse `initializepulse` then `startpulse` via script and check the `play` toggle is on; something must cook the loop's end every frame; verify with poptoCHOP |
| A render is empty, black or nearly black, and nothing reports an error | See *POPs that draw nothing* and *Materials and lights*, `pops-and-rendering.md` |
| An animation jumps when its speed control moves | See the speed control in `ui.md` |
| A menu sits on its first entry after a script set it | See *Setting a menu from a script*, `live.md` |
| `node.errors()` clean but shader is broken | Read `<node>_info.text` — that's where GLSL errors actually live |
| `"Compiled Successfully"` in info DAT + `op.warnings()` populated | Silent failure — typically a uniform assigned on the WRONG UI page (e.g. Constants instead of Vectors on a GLSL TOP), or on none. The shader runs; a uniform that no page assigns reads 0 or a stray value (GLSL TOP; undefined on a GLSL MAT), so do not look for a 0. Check `op.warnings()` separately from the info DAT. |
| GLSL TOP: `uPhase` is an undeclared identifier, or it compiles and holds 0 or a stray value | A TOP needs both: `uniform float uPhase;` in the shader (it does NOT auto-declare Vectors-page uniforms) and the value on the Vectors page (`vec0name`, `vec0valuex`). |
| GLSL POP shader fails: `uPhase already defined` or `uPhase is not defined` | POP auto-declares Arrays-page uniforms as a `float[]`. Use `uLfo[0]`, do NOT redeclare. (TOP and POP differ — symptom flips by op family.) |
| An operator of a built or loaded file comes out as a Base COMP at (0, 0), with no error or warning on it | The file names a type TouchDesigner does not know (tried: `COMP:geometry`, `CHOP:audiospectrum`, `TOP:threshold`, `COMP:buttonCOMP`; seen on 2025.33550 only). The trace is a warning on the component the file was loaded into, `Bad node type found`, with the type: read it with `get_td_node_errors` on that component. |
| Built `.toe` or `.tox`, file-sync isn't pulling on-disk edits | By design: every build embeds its shader text and links no file. Design-level `"standalone": false` links each shader by relative path (`shaders/<op>_pixel.glsl`, or `shaders/<project>/<op>_pixel.glsl` when another project in the folder links that name) with sync on and the answer's `files_needed` lists them; one DAT can then ask for its own file: `"file": "shaders/x.glsl", "sync": true`. |
| Accents, dashes or quotes turn to garbage in a file-synced DAT, or its script fails with `invalid character` | The DAT reads the file as `cp1252`. Write the file as UTF-8 with no byte order mark (`open(path, "w", encoding="utf-8")`) and set `defaultreadencoding` to `utf8` on the DAT. |
| A file-synced Text DAT module "forgot" its global variables | Editing the file on disk reloads the module: same module object, its globals back to their starting values, and an extension made from it starts anew. Keep state in `store()`, not in a variable of the module. |
| `comp.inputConnectors[i].connect(x)` → `Invalid number or type of arguments` | `x` is a component. Pass `x.outputConnectors[0]` (rule 4, `layout.md`) |
| `No module named 'PIL'` / `'scipy'` | Not installed in TD's Python. `numpy`, `cv2`, `requests` and `yaml` are. For work only on files, use them from a shell with the `python.exe` in TD's `bin` folder (rule 1, `live.md`). |
| `OSError: source code not available` from `inspect.getsource` on a DAT module or its function | Read the DAT's `.text` instead |
| A Script operator cooked once and never again | It cooks when something asks for its result, then again only when something it reads changes (time, another operator). With nothing to depend on it stays at its first result. |
| A Script operator cooks every frame | It reads a TOP that cooks every frame, so it does too. |
| A GLSL TOP needs a 4th input | GLSL TOP has 3 inputs. GLSL Multi TOP starts with one connector that takes many. |
| Constant TOP colour reads lower than set when alpha is below 1 | Its `premultrgbbyalpha` toggle is on by default, so colour is multiplied by alpha (1, 0.5, 0.25 at alpha 0.5 reads 0.5, 0.25, 0.125). |
| A live tool says TD "accepted the connection but did not answer" | The message names the reason Windows sees: busy, frozen, a dialog a script opened, minimized, cooking switched off, or closed. Call `get_td_info` once (it says why within a few seconds), then tell the user; do not retry in a loop. After a script, do not run it again: `get_mutation_status(script_id="last")` gives its result. |
| A live tool stops answering right after a script called `loadTox()` | TouchDesigner may be waiting on a "File load version conflict" window: the `.tox` names a newer build than the running TouchDesigner (rule 3, `live.md`). Ask the user to look for that window and answer it; the row above says what to do next. |
| `create_td_node`: name already exists | Use that node or pick another name |
| Re-imported `.tox` has all-broken references | Export wrote absolute paths — should have built with relative refs from the start (see rule 5, `SKILL.md`) |
| Project breaks when moved/zipped/opened elsewhere | Asset referenced by absolute path — copy assets into project folder, reference relatively |
| Phase / uniform value won't change | Read `.mode`: in expression mode `.expr` decides, not the constant value. In a script `par.x = value` ends the expression: it sets the constant value and puts the parameter in constant mode. |
| Need to know what a uniform holds on the GPU | No call reads it back (a GLSL TOP offers only `compileResult`). Write it into a pixel (`fragColor = vec4(uMyValue);`) and read the first three values of `op.sample(x=0, y=0)` (on 2025.33550 the fourth is red again, not alpha: read alpha with `op.numpyArray()`); on a GLSL POP write it into an attribute and read `points()`. |
| Script operator needs state between cooks | `me.store('k', v)` in the callbacks (`me` is the callbacks DAT), read back with `me.storage['k']`: a read with `me.fetch('k')` makes the operator cook again when the value changes. `scriptOp.store()` on the Script CHOP itself gives "Cook dependency loop detected". |
| Bind a parameter to a menu | Bind to the parameter itself: `par.index.bindExpr = "op('ctl').par.Mode"` (an integer parameter gets the menu's index). `.par.Mode.menuIndex` is a plain number: use it in an expression; binding it fails ("Unsupported bind type"). |
| Points of a Line/Point/Primitive POP (`pt0pos`, `pt0color`), layers of a Layer Mix TOP (`lay0top`) | The names are real, but TouchDesigner lists them only once the op has cooked and the list is that long: create the op, `o.cook(force=True)`, set the count (`o.seq.pt.numBlocks = 4`), then `o.par.pt0posx`. In an offline design write `pt0pos: [x, y, z]`. Other fields exist only once the op is set up for them: `pt0color` needs `attr0name: "color"`, `pt0linebreak` needs `multiplelinestrips`; after switching one on, cook again. A Line POP's point without a colour is black: it takes `attr0value0` to `3` (0, 0, 0, 1) when it is made, so set those before you add points (white before 2025.33550). A Primitive POP makes its points only with `addpts` on. A Layer Mix TOP without a wire needs `size: "outputres"`: its default takes the size from the first wire and shows an error. |
| A Script CHOP/DAT or Execute DAT callback does nothing | The callback raised: `get_td_node_errors` on the op (or `get_cook_errors`) shows the traceback. `errors()` of an Execute DAT stays clean. If your own script made the op cook, the traceback is in that script's Stderr instead. |
| Execute DAT callback never fires, button looks dead | NOT the edit source — `onValueChange` fires for scripted/bind/UI changes alike. Check the `op`/`pars` scope (next row); for pulse pars use `onPulse` + `par.pulse()` (a value write doesn't pulse a button) |
| Parameter/DAT Execute DAT wired but nothing happens, no error | Empty `op`/`pars` scope matches nothing and fails silently; check `op` (`.`=self, `..`=parent) and `pars` are non-empty |
| Pulse callback silent even though "enabled" | Toggle is named `onpulse`, not `pulse` — check the actual par name |
