# quarantine/ — dead code preserved under the quarantine-not-fix decision

Code in this directory is **out of service**: it is on no import path, collected by no
test runner, installed by no package, and scanned by no docs lint. It is kept — rather
than deleted — under the project's locked *quarantine-not-fix* decision, so the design
work it embodies stays reviewable in-tree instead of only in git history.

## Rules (established W2a, 2026-07-04, owner-approved)

1. **Never importable.** No `__init__.py` anywhere under `quarantine/`; nothing in the
   repo may add it to `sys.path` or import from it. Absence tests
   (`tests/engine/test_import_isolation.py`) pin that quarantined modules stay off the
   import path and out of `MCP/server_core/mcp_server.py`.
2. **Out of every automated surface.** pytest collects only `tests/` (`testpaths` in
   `pyproject.toml`); packaging installs nothing (`packages = []`); `quarantine` is in
   docs-lint `exclude_dirs` (`scripts/docs_lint_rules.json`) because this README
   legitimately describes dead patterns.
3. **Moved with `git mv`**, files stay tracked — quarantine is preservation, not a
   slow-motion delete.
4. **Every entry is manifested below**: what it is, why it's here, what knowledge was
   salvaged and where, what it would take to revive it, and when it can be disposed of.
5. **Reviving anything here is an owner decision executed by a dedicated wave**, never a
   drive-by re-import.

## Manifest

### meta_agentic_orchestration/ (quarantined 2026-07-04, W2a)

`orchestrator.py`, `blackboard.py`, `metrics.py` — the workflow-orchestration trio,
formerly `MCP/server_core/meta_agentic/execution/`.

- **What:** a Python-only multi-expert workflow engine: a §1-§7 sectioned "blackboard"
  project document with versioning/locking, a phase state machine
  (INIT→CREATIVE→TECHNICAL→RESOURCES→DESIGN→BUILD→COMPLETE) with critic-score
  thresholds and convergence rules, and a per-run metrics collector.
- **Why quarantined:** dead since the key-free release — no MCP tool path ever
  instantiated any of the three (verified by the H4 structural audit and again at W0/W2a).
  Until W0 their import even held the live builders hostage (one shared try/except flag);
  W0 split that, W2a removed the import entirely.
- **Knowledge salvaged:** schema + intent harvested to
  [docs/specs/blackboard_schema.md](../docs/specs/blackboard_schema.md) (input to the
  parked D6 cowork phase-loops proposal) and
  [docs/specs/metrics_shapes.md](../docs/specs/metrics_shapes.md) (input to the D4
  minimal feedback spine). The related unwired `delegate_to:` key in
  `Agents/expertise/td_network_patterns.yaml` was folded into its adjacent `notes:` line
  (nothing ever consumed the key).
- **Revival condition:** only via the D6 proposal if the owner green-lights it — and D6's
  premise is blackboard-as-*file* driven by cowork phase-loops, so revival would reuse
  the schema, almost certainly not these classes.
- **Disposal trigger:** once D6 ships (or is rejected) with the spec docs as its input,
  this entry can be deleted outright.

### ground_truth.py (quarantined 2026-07-04, W3a)

`ground_truth.py` — the `GroundTruth` param-schema validation singleton, formerly
`MCP/server_core/meta_agentic/execution/ground_truth.py`.

- **What:** a loader + validator for per-operator parameter schemas (menu label→value,
  param-name resolution, value validation), keyed off `*_defaults.json` files it globbed
  from an `operator_ground_truth/params` directory.
- **Why quarantined:** INERT SINCE BIRTH. `GROUND_TRUTH_DIR` resolved to
  `MCP/server_core/operator_ground_truth/params`, which has never existed in any release —
  `load()` warned "Ground truth directory not found" and returned nothing, so every lookup
  fail-soft returned `None`/`invalid`. Its sole consumer, `ToeBuilderBridge._param_lines`,
  therefore ALWAYS took its `if not validation["valid"]:` fallback (menu-resolve via
  `param_name_resolver`), making the whole validation layer — and its `else` branch — dead.
  Removing it is provably behavior-preserving and also silences the per-op warning spam.
  (The real param corpus lives in the dev tree at `New KB build/Resources/
  operator_ground_truth/params`, used only by the offline build gate — never shipped.)
- **Knowledge salvaged:** none needed — its live job (param-name resolution against the
  KB) is already done by `param_name_resolver.py`, which reads the shipped
  `KB/operators.json`. The menu-label→value mapping survives in
  `param_name_resolver.resolve_menu_value` + `MENU_VALUE_MAP`.
- **Revival condition:** only if a future release ships a real per-operator param-schema
  corpus AND an owner decides a second validation layer (beyond name resolution) earns its
  regression risk. Wire it against the shipped KB, never a dev-only path.
- **Disposal trigger:** deletable outright once the shipped param corpus question is
  settled — nothing depends on it.

### deadweight_2026_07/ (quarantined 2026-07-15, dead-weight sweep)

Items moved here by the 2026-07 dead-weight sweep (the full per-item forensics —
git history to the orphaning commit, replacement owner, revival costing — live in the
sweep report `DEADWEIGHT_REPORT_2026-07-15.md`, a session artifact held by the owner;
the load-bearing facts are carried inline below so each entry stands alone).
Absence pins: `tests/engine/test_import_isolation.py::test_deadweight_2026_07_absent_from_live_tree`.

#### openapi_codegen/ — `genHandlers.js` + `api_controller_handlers.mustache`

Formerly `MCP/td-webserver/genHandlers.js` and
`MCP/td-webserver/templates/mcp/api_controller_handlers.mustache`.

- **What:** the OpenAPI→handler codegen pair inherited from the upstream
  touchdesigner-mcp project: a Node script (imports fs-extra/mustache/yaml) that rendered
  `modules/mcp/controllers/generated_handlers.py` from `openapi.yaml` via the mustache
  template.
- **Why quarantined:** born broken in this repo — all three of its paths resolve under a
  `td/` prefix that has never existed in any commit (it is the upstream repo's layout),
  no `package.json` ever existed so its deps were never installable, and nothing
  references it. Worse than dead, it is an **active footgun**: "fix the paths and re-run
  it" reads like maintenance, would silently replace the live, hand-maintained
  `generated_handlers.py` — 365 lines of explicit per-route validation, including the
  B17 recurse-threading and B25 mode-param handling and PR #24's F3 `get_nodes` limit
  guard — with a naive reflection dispatcher that debug-prints full request bodies
  (including `exec_python_script` source) to the TD textport, and would *look* fine:
  the 12 operationIds in `openapi.yaml` still match the module's `__all__`, so every
  route registers cleanly at startup while behavior silently degrades.
- **Knowledge salvaged:** the four repo comments that described the codegen as live were
  reworded in the same sweep commit (`bootstrap_mcp.py`, `api_controller.py` ×2,
  `session_handlers.py`); `generated_handlers.py` is now consistently described as the
  hand-maintained static handler module ("generated" in its name is upstream heritage).
- **Revival condition:** none as-is. New TD-side routes extend via dynamic registration
  (`feedback_handlers`/`session_handlers` `get_*_routes()` →
  `OpenAPIRouter.register_route`) — the live seam. Genuine codegen revival would mean
  porting the hand-written validation into the template plus a CI drift check (priced
  L and negative-value in the sweep report) and is an owner decision.
- **Disposal trigger:** deletable if the td-webserver asset ever drops the OpenAPI
  routing layer, or once upstream provenance stops being worth keeping in-tree.

#### track_d_grounding_prototype.py — gate-side `GroundingValidator` prototype

Formerly `eval/build_gate/grounding_validator.py`.

- **What:** the Track-D KB-grounding guardrail prototype (report-only): grounds a builder
  design's operator tokens against the dev-corpus captured live-TD `.n` tokens via
  `gate_common.CanonicalMap`, reporting `BUILD_TOKEN_MISMATCH` / `OP_NAME_NOT_GROUNDED`
  findings through `check_design()` / `ground_design()` (its declared `NO_TD_CAPTURE`
  check was never implemented). The Track-D design story stays intact in its docstring.
- **Why quarantined:** superseded — the reviewed follow-up shipped in the very commit
  that stamped this file SUPERSEDED (`b6c2470`, W3a / PR #13):
  `MCP/engine/validation/grounding_validator.py` grounds from the shipped
  `KB/operators.json` and runs as `ValidationPipeline` stage 2.5. The prototype was
  imported by nothing but kept a class-name collision (two `GroundingValidator`s with
  different grounding sources and different findings); post-sweep exactly one exists.
  Its dev-corpus dependency means it must never ship (its own docstring says so).
- **Knowledge salvaged:** within-family token mismatch is enforced at build time by the
  builder's `_grounded_build_token` / engine `ground_design()`; the stale
  "Deferred to a reviewed follow-up" prose that `build_gate.py` generated into every
  `PROPOSED_FIXES.md` was corrected in the same sweep commit (the follow-up shipped
  2026-07-04).
- **Revival condition:** none foreseen — both of its entry points have shipped owners
  (stage-2.5 validator; build-time grounding).
- **Disposal trigger:** deletable outright once the Track-D prototype era stops being
  referenced by build-gate docs — nothing depends on this copy.

#### lossless_writer.py — `LosslessWriter` (TDNetwork → expanded `.toe.dir`/`.tox.dir` writer)

Formerly `MCP/engine/writers/lossless_writer.py` (the `writers/` package, left holding only
a one-line `__init__.py`, was removed with it — no importer existed).

- **What:** a full TDNetwork→disk writer for the expanded `.toe.dir`/`.tox.dir` format
  (`.n` files with all sections in order, `.parm` files, extra files from
  `lossless_data.raw_files`, `.toc` generation), aimed at perfect round-trip fidelity.
- **Why quarantined:** never wired anywhere, ever — no external importer in any layout,
  including the pre-main `77de821` baseline. Tracked in `docs/KNOWN_ISSUES.md` since
  2026-06-30 for a "connect in or remove" decision; the 2026-07 dead-weight sweep is that
  decision. The live directory writer is `TOEBuilder._build_lossless`
  (`MCP/engine/builders/toe_builder.py`); `core/lossless_json.py` is a different layer
  (TDNetwork ⇄ JSON dict) and never writes TD's on-disk tree.
- **REVIVAL HAZARD — verbatim from its W2b docstring (still in the file):**
  > OUT OF SHIPPING PATH (W2b audit, 2026-07): no importers anywhere in the repo
  > (MCP/, tests/, eval/, scripts/). Its .parm emission is NOT quoting-aware --
  > values go raw into f-strings (_format_parameter/_format_parameter_value), so a
  > value or expression containing a space would truncate and desync TD's .parm
  > parser. Do NOT revive this module without routing every .parm body line through
  > the canonical writer: server_core/meta_agentic/execution/toe_builder_bridge._parm_line.
- **Knowledge salvaged:** none needed beyond the hazard above — writing is owned by
  `TOEBuilder._build_lossless`, `.parm` quoting by `toe_builder_bridge._parm_line`.
- **Revival condition:** owner decision only, and only with every `.parm` body line routed
  through `toe_builder_bridge._parm_line` plus round-trip fidelity proof (the
  `td_fixture_pipeline` byte-compare is the existing yardstick).
- **Disposal trigger:** deletable outright at the owner's convenience — nothing depends on
  this copy; it is kept because quarantine preserves design work for review.

#### lossless_v2.schema.json — JSON Schema for the lossless envelope (never wired)

Formerly `MCP/engine/schemas/lossless_v2.schema.json`.

- **What:** JSON Schema for the lossless format layer's envelope (the
  `format_layer: "lossless"` const, metadata fields, and the `lossless_data` quartet
  `raw_files`/`toc_order`/`toc_raw_lines`/`toc_disk_paths`) — the twin of the wired
  `unified_v2.schema.json`, added in the same PR #3 commit.
- **Why quarantined:** born orphaned — zero references in any commit (`git log -S` empty
  across all history); `SchemaValidator` hardcodes the unified sibling and no code path
  selects a schema by format layer. Sitting in `schemas/` it implied an enforcement that
  never existed. Owner decision 2026-07-15: quarantine over wire-in, because it is
  unconfirmed that lossless networks flow through `ValidationPipeline` at all — wiring it
  now would create a new hypothetical seam.
- **Accuracy note:** accurate as of 2026-07-15 — field-level match vs what
  `lossless_json.py` emits (all four top-level required keys, the format_layer const,
  metadata required/optional fields and types, the exact `lossless_data` quartet).
  Revisit wire-in if a lossless validation path becomes real.
- **Revival condition:** a real lossless validation path — lossless networks confirmed to
  flow through `ValidationPipeline`, then teach `SchemaValidator` to select by
  `format_layer` (~10–20 lines + a round-trip test covering the `raw_files` inner shape,
  which is not dataclass-enforced), re-verifying schema accuracy first.
- **Disposal trigger:** delete outright if a tagged release ships the lossless layer with
  a different validation story (or a decision to have none).

### offline_writer_2026_12/ (quarantined 2026-12-23, TDMCP comparison ticket 111)

`network_builder.py` — formerly `MCP/engine/api/network_builder.py`. Absence pin:
`tests/engine/test_import_isolation.py::test_the_offline_writer_is_absent_from_the_live_tree`.

- **What:** `NetworkBuilder`, a Python class to put a network together call by call
  (`add_operator`, `connect`, `set_parameter`, `auto_layout`, `validate`) and write it with
  `build_toe` / `build_tox`.
- **Why quarantined:** its one caller was the offline command line
  (`MCP/engine/cli/td_build.py`), which filled it from a design shape no other part of TD
  Builder read (`nodes`) and checked nothing: a design in the tool's shape was reported as
  "0 operators ... Success!", and a parameter or a wire the class could not take was left
  out. The owner ruled on 2026-12-23 that the command line goes through the build
  `td_build_project` runs (`MCP/server_core/design_build.py`). Nothing else used the class.
- **What was deleted with it, not moved:** the half of `TOEBuilder`
  (`MCP/engine/builders/toe_builder.py`) that wrote a new project from operators and
  connections: `_build_basic`, `_write_basic_metadata`, `_write_basic_operator`,
  `_generate_binary_text`, `_generate_binary_table`, the `.toc` it made, and
  `build_toe_from_json` with its own command line. It was part of a file that stays, for the
  byte-for-byte half; its text is in git at `9098e6b5`. So `build_toe` / `build_tox` in this copy
  would now stop with `TOEBuilder`'s refusal.
- **Knowledge salvaged:** none needed. The tool's builder writes these files with the KB's
  names, menus and starting values.
- **Revival condition:** a wish for a Python interface to build a network call by call. It would
  collect a design (`{"operators": [...], "connections": [...]}`) and hand it to
  `design_build.run_build`, never write files itself.
- **Disposal trigger:** deletable outright at the owner's convenience — nothing depends on this
  copy.

### guidance_2026_12/ (quarantined 2026-12-18, TDMCP comparison tickets 24 and 25)

Twelve guidance files that no agent could ever receive: eight expertise files that no
expert lists (`expertise/`) and four phase files that `get_expert_prompt` cannot return
(`experts/`). Absence pins:
`tests/engine/test_import_isolation.py::test_guidance_2026_12_absent_from_live_tree`. The
guards that stop a new file of either kind: `tests/unit/test_expert_guidance_reachable.py`.

#### expertise/ — eight files no expert lists

Formerly `Agents/expertise/`. `get_expert_prompt` sends an expert only the files its
`config.yaml` lists under `expertise_inputs`. On 2026-12-18 the six configs listed 10 of
the 19 files:

| Listed file | Listed by |
|---|---|
| `td_problems.yaml`, `td_parameters.yaml` | network_builder, td_designer, td_glsl_expert, td_python_expert |
| `td_network_patterns.yaml` | network_builder, td_designer |
| `td_network_building.yaml` | network_builder (and `td_build_project` reads it) |
| `td_glsl.yaml` | td_glsl_expert |
| `td_python.yaml` | td_python_expert |
| `critique_patterns.yaml`, `creative_vision.yaml`, `cg_concepts.yaml` | critic |
| `ui_design_patterns.yaml` | ui_expert |

Of the nine left, `palette_semantic_catalog.yaml` stays: the KB build reads it
(`kb_build/ingest_palette.py`, `kb_build/harvest_palette_components.py`) and so does
`eval/gen_coverage.py`. The other eight were listed by no expert and read by no tool or
build; four tests read `td_operators.yaml`, `td_operators_v2.yaml` and
`td_file_formats.yaml` only to keep them honest (those tests went with them).

| File | Size | What it was |
|---|---|---|
| `collaborative_workflow.yaml` | 22 KB | Script for a multi-expert discussion (creative, CG, palette, critic, orchestrator) |
| `orchestrator_patterns.yaml` | 15 KB | How an orchestrator runs that discussion |
| `prebuilt_solution_expert.yaml` | 18 KB | Palette-first workflow for that discussion, with a use-case list of palette components |
| `palette_expertise.yaml` | 7 KB | Loading palette widgets at runtime, widget wiring, an Xbox-pad layout |
| `td_file_formats.yaml` | 25 KB | Notes on the expanded `.toe`/`.tox` files from building them by hand, plus GLSL and CHOP lessons |
| `td_operators.yaml` | 232 KB | Operator catalogue: summary, Python class and parameter count per operator |
| `td_operators_trimmed.yaml` | 5 KB | A 20-operator extract of the same |
| `td_operators_v2.yaml` | 35 KB | A conversion-operator guide, a "Sweet 16" parameter list and an index of all 650 operators |

- **Why quarantined:** the owner's answer on ticket 25 (2026-12-18): quarantine all eight
  after lifting anything true and useful. Nothing delivered them, and some taught wrong
  facts that would reach agents the day someone listed the file again. Checked with the KB
  tools on 2026-12-18:
  - `td_operators_v2.yaml` says Constant CHOP channels are `name0`/`value0`, "NOT
    const0name". The parameter is `const0name`.
  - `td_file_formats.yaml` says the Speed CHOP's Time Slice is off by default. The KB's
    Speed CHOP summary says it is time-sliced by default. The same file says a Select
    CHOP given `tx ty` may select only the first channel (not supported by anything), and
    gives two different `.parm` codes (16 and 17) for an expression.
  - `td_operators.yaml` and `td_operators_trimmed.yaml` give the Filter CHOP a `filter`
    menu of Lowpass/Highpass/Bandpass. The Filter CHOP's menu is `type`, with `gauss`,
    `box`, `edge`, `despike` and others.
  - `palette_expertise.yaml` and `prebuilt_solution_expert.yaml` hold absolute folder paths
    from the machine they were written on, and a `.build` file for build 2023.11880.
  - The three workflow files describe experts and an orchestrator this release does not
    have: here an expert is a prompt an agent fetches with `get_expert_prompt`.
- **Knowledge salvaged:** the list for ticket 05 ("add the checked facts, each in its
  agreed home"), also in the description of the pull request that made this move:
  1. *Smooth speed control.* Drive an animation from a Speed CHOP's accumulated value,
     not from time multiplied by a speed control: the product jumps whenever the control
     changes, the accumulated value only changes rate. The Speed CHOP adds up its input
     (an input of 1 rises by 1 a second) and is time-sliced by default: **confirmed by the
     KB tools** (Speed CHOP summary). Said today only to the GLSL expert
     (`Agents/experts/td_glsl_expert/build.md`, `plan.md`), as `uPhase` instead of
     `uTime * uSpeed`; under ticket 05's rule it is a KB recipe. From
     `td_file_formats.yaml` `design_patterns.CRITICAL_SPEED_CONTROL`.
  2. *Check that every control does something.* Set each control to its minimum and its
     maximum and look for a clear change in the output. When nothing changes, look for a
     uniform the shader never uses, a uniform not set on the GLSL TOP's parameter page, or
     an expression that does not point at the CHOP. **Unchecked**: a way of working, not a
     TouchDesigner fact; its home under ticket 05's rule is the skill. From
     `td_file_formats.yaml` `design_patterns.control_connectivity`.

  Everything else true in the eight is said elsewhere or answered by the KB:
  - Parameter names and menu tokens, operator summaries, the operator list, palette
    components and their wiring, `COMP.loadTox()` and the custom-parameter Python API: the
    KB tools (`get_operator_info`, `get_parameter_detail`, `hybrid_search`).
  - Converters need their source parameter, ranges and transforms are separate values
    not lists, `absTime.stepSeconds`, Noise TOP centring: `td_problems.yaml`.
  - Multi-value custom parameter names (`Name1`, `Namex`, `Namer`...), Table DAT
    content (`table_data`), `dataformat` as a token: `Agents/experts/td_designer/build.md`.
  - `uTDOutputInfo` / `uTD2DInfos`, GLSL uniform parameters: the GLSL expert's prompts.
  - Palette widget outputs (`slider2D`, `buttonRadio` `Value0`): `ui_design_patterns.yaml`.
  - The layout of expanded `.toe`/`.tox` files (`.toc` order, `.n`, `.parm`, `.cparm`,
    `compinputs`, CHOP state files): owned by the builder code (`MCP/engine/core/`,
    `toe_builder_bridge.py`); agents read expanded files through `expand_toe_file`, which
    parses them.
- **Revival condition:** none as a file. A fact from here goes to its home under ticket
  05's rule (one operator: a KB note; several operators: a KB recipe; how to work: the
  skill), checked against the KB or live first. Listing one of these files in an expert's
  config again is an owner decision; the reachability test fails until it is listed.
- **Disposal trigger:** delete once ticket 05 has placed or turned down the two salvaged
  items.

#### experts/ — four phase files get_expert_prompt cannot return

`network_builder/question.md`, `network_builder/three_step.md`,
`td_glsl_expert/question.md`, `td_glsl_expert/three_step.md`, formerly under
`Agents/experts/`.

- **What:** `question.md` is a "question mode" prompt: answer one question from the KB
  tools as a YAML answer, with a `{{question}}` placeholder that nothing filled.
  `three_step.md` describes a `/three_step <expert> "task"` command that runs plan, build
  and self_improve in turn.
- **Why quarantined:** `get_expert_prompt` offers the phases `build`, `plan` and
  `self_improve` only, so no agent could fetch these. Nothing used them: no code, eval
  scenario or document named either phase, no `/three_step` command exists, and the one
  test that touched them (`tests/unit/test_expert_prompt_parts.py`) loops over every
  `.md` in an expert folder. They are leftovers of the multi-agent workflow removed in
  2026-07 (commits `c0be554`, `b620246`). The handler did return them to a client that
  ignored the schema; it now refuses any phase not in `EXPERT_PHASES`.
- **Knowledge salvaged:** none needed. The rules in `question.md` (ground every fact in
  the KB tools, flag gaps) are in every phase prompt and in `docs/NON_NEGOTIABLES.md`; the
  order in `three_step.md` is the order of the three phases the tool offers.
- **Revival condition:** owner decision: add the phase name to `EXPERT_PHASES` in
  `MCP/server_core/mcp_server.py` (the tool schema and the handler both read it) and move
  the file back; `tests/unit/test_expert_guidance_reachable.py` then passes.
- **Disposal trigger:** deletable outright; nothing depends on them.
