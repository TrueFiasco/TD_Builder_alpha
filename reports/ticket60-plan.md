# Ticket 60: one bridge contract module in the live client — plan

Phase 1 of 2. Written 23 December 2026 on `origin/main` at `79853449` (pull request 133
merged). No code was changed, TouchDesigner was not contacted, no live tool was called.
Line numbers below are `MCP/live_client/td_live_client.py` on that commit unless another
file is named.

Updated the same day: the branch now holds `origin/main` at `5c9b50dd` (pull requests
134 to 136). None of them touched the live client, the live server, the risk file or
the webserver component, so every line number here still holds. The orchestrating
session has answered the seven questions; section 12 gives the rulings and the
sections they change are marked "Ruled".

Phase 2 starts only after live bridge batch 5 (tickets 64, 68, 61; MCP API 1.15.0) has
merged. Section 11 says what in this plan that batch is expected to move.

## 1. Summary

- The client is one file of 3,648 lines. Each tool is declared in three places in it
  (schema, handler, dispatch entry) and its facts are spread over nine more. About 40
  places handle an older webserver component; each one looks at the shape of the reply
  and carries its own sentence. Section 2 and section 3 list all of them.
- The plan adds `MCP/live_client/bridge_contract.py` with two tables: `CAPABILITIES`
  (what an older component lacks: what shows it, the version that added it, the
  sentence) and the types of the tool table. Each tool becomes one row. `TD_LIVE_TOOLS`,
  `TD_LIVE_HANDLERS`, the argument aliases and the error-check list are derived from
  the rows. `live_tool_risk.json`, `openapi.yaml`, the webserver's route tables and the
  README version list stay files that the webserver or a person reads, and a test
  checks each against the tables (section 5).
- Before anything moves, a test records every tool's schema and, for about 300 faked
  exchanges, the exact requests the client sends and the exact text it answers. The
  recorded file is committed green on the unchanged client and is not re-recorded
  during the refactor. That file not changing is the proof that no answer changed
  (section 6).
- Order: safety net, then the capability table, then all 24 rows declared, then the
  tools moved onto one runner in four groups, simplest first. There is a clean place
  to stop after each step (section 7).
- Two findings: one older-component sentence names the wrong version, and
  `openapi.yaml` has drifted in five places. Both are ruled on, with five other
  questions, in section 12.

## 2. Inventory: the 24 tools as they are

### 2.1 Where each tool's facts live

Every tool has: a `Tool(...)` entry in `TD_LIVE_TOOLS` (`:2580–3304`) holding name,
description, schema and risk annotation; a handler coroutine holding the route, the
read timeout (written twice, once for the client and once in the `except` branch), the
argument mapping and most of the answer text; an entry in `TD_LIVE_HANDLERS`
(`:3308–3336`); and a row in `MCP/live_tool_risk.json` keyed by the webserver's
operation id. The webserver registers 12 routes from `openapi.yaml` and 12 from
`*_ROUTES` dicts in `feedback_handlers.py:516`, `session_handlers.py:58` and
`node_handlers.py:40`.

| Tool | `Tool` entry | Handler | Risk class, operation id (risk file line) | Method and route (registered in) | Wait (s) | Answer written by |
|---|---|---|---|---|---|---|
| `capture_top_output` | `:2584` | `:657` | READ_ONLY, `captureTopOutput` (18) | POST `/api/feedback/capture/top` (feedback) | 60 | inline; `_top_capture_size_note` `:466` |
| `get_top_info` | `:2620` | `:817` | READ_ONLY, `getTopInfo` (19) | GET `/api/feedback/top/info` (feedback) | 20 | inline table; `_render_pop_info` `:750`; `_cook_time_lines` `:700` |
| `get_cook_performance` | `:2643` | `:938` | READ_ONLY, `getCookPerformance` (20) | GET `/api/feedback/cook/performance` (feedback) | 20 | `_render_cook_performance` `:876` |
| `get_cook_errors` | `:2670` | `:1003` | READ_ONLY, `getCookErrors` (21) | GET `/api/feedback/errors/cook` (feedback) | 20 | `_cook_error_lines` `:976`, `_interface_left_out_line` `:1050`, `_engine_note_lines` `:994`, `_cut_answer` |
| `get_error_summary` | `:2700` | `:1057` | READ_ONLY, `getErrorSummary` (22) | GET `/api/feedback/errors/summary` (feedback) | 20 | inline |
| `capture_network_layout` | `:2716` | `:1194` | READ_ONLY, `captureNetworkLayout` (23) | GET `/api/feedback/capture/network` (feedback) | 20 | inline; `_connection_line` `:1088`; `_overlap_lines` `:1153` |
| `get_python_exceptions` | `:2736` | `:1237` | READ_ONLY, `getPythonExceptions` (24) | GET `/api/feedback/errors/python` (feedback) | 20 | inline |
| `capture_op_viewer` | `:2757` | `:1317` | READ_ONLY, `captureOpViewer` (25) | POST `/api/feedback/capture/op`, up to 6 requests (feedback) | 60 | `_render_op_capture` `:1273` |
| `get_glsl_status` | `:2794` | `:1425` | READ_ONLY, `getGlslStatus` (26) | GET `/api/feedback/glsl/status` (feedback) | 20 | inline; `_glsl_status_lines` `:1402` |
| `get_td_info` | `:2827` | `:1529` | READ_ONLY, `get_td_info` (5) | GET `/api/td/server/td` (openapi) | 5 | inline; `_project_rows` `:1479`, `_timeline_rows` `:1507`, `_follow_row` `:548` |
| `get_td_nodes` | `:2837` | `:1606` | READ_ONLY, `get_nodes` (6) | GET `/api/nodes` (openapi) | 20 | inline; `_inputs_text` `:1582` |
| `get_td_node_parameters` | `:2874` | `:1788` | READ_ONLY, `get_node_detail` (7) | GET `/api/nodes/detail` (openapi) | 20 | JSON; `_page_here` `:1710`, `_shorten_values`, `_cap_parameters` `:1738`, `_parameters_note` `:1764` |
| `create_td_node` | `:2910` | `:1902` | DESTRUCTIVE, `create_node` (12) | POST `/api/nodes` (openapi) | 60 | inline; `_create_name_note` `:1881`, `_create_parameters_note` `:1975`, `_create_position_note` `:1850`, `_glsl_sidecar_note` `:589`, `_glsl_status_note` `:611`, `_edit_notes` `:578` |
| `update_td_node_parameters` | `:2963` | `:2028` | DESTRUCTIVE, `update_node` (13) | PATCH `/api/nodes/detail` (openapi) | 20 | inline; `_partial_update_text` `:2010`, `_read_back_note` `:1951`, `_glsl_status_note`, `_edit_notes` |
| `delete_td_node` | `:2993` | `:2067` | DESTRUCTIVE, `delete_node` (14) | DELETE `/api/nodes` (openapi) | 20 | inline; `_edit_notes` |
| `wire_td_node` | `:3012` | `:2116` | DESTRUCTIVE, `wireNode` (17) | POST `/api/nodes/wire` (node handlers) | 20 | inline; `_wire_sources` `:584`, `_inputs_text`, `_wire_refusal_notes` `:2089`, `_edit_notes` |
| `execute_python_script` | `:3038` | `:2171` | DESTRUCTIVE, `exec_python_script` (16) | POST `/api/td/server/exec` (openapi) | 120 | inline; `_script_failure` `:408`, `_cut_answer`, `_edit_notes` |
| `exec_node_method` | `:3096` | `:2208` | DESTRUCTIVE, `exec_node_method` (15) | POST `/api/td/nodes/exec` (openapi) | 20 | JSON; `_restore_point_note`, `_edit_notes`, `_cut_answer` |
| `get_td_node_errors` | `:3123` | `:2243` | READ_ONLY, `get_node_errors` (8) | GET `/api/nodes/errors` (openapi) | 20 | JSON of the reply |
| `get_td_classes` | `:3143` | `:2265` | READ_ONLY, `get_td_python_classes` (9) | GET `/api/td/classes` (openapi) | 20 | JSON of the reply |
| `get_td_class_details` | `:3165` | `:2329` | READ_ONLY, `get_td_python_class_details` (10) | GET `/api/td/classes/{className}` (openapi) | 20 | `_render_class_details` `:2302` |
| `get_td_module_help` | `:3194` | `:2358` | READ_ONLY, `get_module_help` (11) | GET `/api/td/modules/help` (openapi) | 20 | `helpText` of the reply |
| `save_td_project` | `:3221` | `:2433` | WRITE_CHECKPOINT, `saveProject` (27) | POST `/api/td/server/save` (session) | 60 | inline; `_render_increment_save` `:2413`, `_unnumbered_lines` `:2386` |
| `get_mutation_status` | `:3269` | `:2528` | READ_ONLY, `getMutationStatus` (28) | GET `/api/td/server/mutation_status` (session) | 20, or 120 with `script_id` | `_mutation_status_text` `:2510`, `_kept_script_text` `:2488` |

### 2.2 How arguments become the request

All of it is inside the handlers. Five sending rules are in use: always, always with a
default, only when given (not `None`), only when truthy, and checked or changed first.

| Tool | Argument → name on the wire (rule) |
|---|---|
| `capture_top_output` | `operator_path` (always); `resolution` (checked by `_normalise_top_resolution`, default `"original"`); `format` (default `"jpeg"`); `quality` (default 0.85). JSON body. |
| `get_top_info` | `operator_path` (always); `sample_count`, `sample_start` (when given). |
| `get_cook_performance` | `path` (default `"/"`); `limit`, `offset`, `sort`, `family` (when given). |
| `get_cook_errors` | `source_filter`, `severity_filter`, `limit` (when truthy); `include_interface` → `"true"`/`"false"` (always). |
| `get_error_summary` | `include_interface` → `"true"`/`"false"` (always). |
| `capture_network_layout` | `comp_path` (always); `depth` (default 1). |
| `get_python_exceptions` | `limit` (default 50); `include_interface` (always). |
| `capture_op_viewer` | first request: `operator_path`, `format`, `quality`, `phase: "prime"`, `resolution` (when given). Later requests: `phase: "pull"`, `handle`, `operator_path`, `format`, `quality`, `primed_bytes` (not on the last try). |
| `get_glsl_status` | `node_path`, `file_path` (when truthy); refused here when neither is given. |
| `get_td_info` | none. |
| `get_td_nodes` | `parent_path` → `parentPath`; `pattern`; `include_properties` → `includeProperties`; `limit`; `op_type` → `opType`; `family` (all but the first when truthy). The wire order differs from the schema order. |
| `get_td_node_parameters` | `node_path` → `nodePath`; `pattern` (truthy); `limit` (whole number, 1 or more); `offset` (whole number, sent when not 0). |
| `create_td_node` | `parent_path` → `parentPath`; `node_type` → `nodeType`; `node_name` → `nodeName` (always, `null` when absent); `nodeX`, `nodeY` (whole numbers, when given); `parameters` (an object, when given). Other spellings taken: `name`, `properties`. |
| `update_td_node_parameters` | `node_path` → `nodePath`; `properties`. |
| `delete_td_node` | `node_path` → `nodePath` (query). |
| `wire_td_node` | `node_path` → `nodePath`; `input_index` → `inputIndex` (default 0); `action` (checked); for connect also `source_path` → `sourcePath` (needed) and `output_index` → `outputIndex` (default 0). |
| `execute_python_script` | `script`; `script_id` made here for each call; `check_path` is read by the client only and never sent. |
| `exec_node_method` | `node_path` → `nodePath`; `method`; `args` (default `[]`); `kwargs` (default `{}`). |
| `get_td_node_errors` | `node_path` → `nodePath`; `recurse` (when given). |
| `get_td_classes` | `mode` (lower-cased; sent only for `summary` and `names`). |
| `get_td_class_details` | `class_name` → part of the route; `mode` (checked, default `"own"`, always). |
| `get_td_module_help` | `target` → `moduleName`; `mode` (default `"summary"`, always). |
| `save_td_project` | `mode` (checked): `{"mode": "increment"}`, or an empty body for a checkpoint. |
| `get_mutation_status` | `script_id` (trimmed; sent when set, else no query at all). |

### 2.3 Tool facts kept somewhere else again

- Other spellings and hints for wrong argument names: `ARGUMENT_ALIASES` `:3345`,
  `_ARGUMENT_HINTS` `:3350`.
- Which tools get the error check after an edit, and where it looks:
  `ERROR_CHECK_TOOLS` `:3373`, six branches of `_error_check_plan` `:3414`, and a loop
  that appends `_ERROR_CHECK_SENTENCE` to six descriptions at import `:3388`.
- `execute_python_script` is named in `call_live_tool` `:3625` for its `check_path`
  refusal; `get_server_info` is named at `:3615` for the unknown-tool hint.
- Which failures say "the script may still be running": `script=True` in two `except`
  branches (`:2204`, `:2240`).
- The number 24: `tests/unit/test_live_tool_risk.py:139`,
  `tests/unit/test_output_budgets.py:383`, `scripts/docs_lint_rules.json`
  (`expected_live`), the docstring of `MCP/live_server.py`, and eleven documents the
  docs lint checks.
- `scripts/docs_lint.py:69` counts the live tools by matching `Tool(... name="..."`
  in the text of `td_live_client.py`. `tests/unit/test_execute_dat_docs.py` reads
  description fragments out of the same file as text.

Adding one live tool today means: the `Tool` entry, the handler, the dispatch entry,
the risk file row, the webserver route, two tests' 24, the lint's 24, and the documents.
Adding one argument means the schema property and the handler mapping, and
`openapi.yaml` when the route is one of its 12.

## 3. Inventory: every place that handles an older webserver component

The client never reads the version. `mcpApiVersion` is only printed (`:1551`). Every
check looks at the reply. "Since" is the MCP API version whose README paragraph
promises the thing; I checked each against the commit that added the field.

Eight of the rows below arrived between June and December 2026 while the stamp stayed
1.4.1 (each commit is an ancestor of the one that stamped 1.5.0), so no version number
tells a component with them from one without. They are marked "1.5.0 (not stamped)":
every component stamped 1.5.0 or later has them. This is the reason the checks must
keep looking at the reply.

### 3.1 The client says a sentence, or refuses

| # | Proposed row | Where today | Tool | What shows it | Since | What the answer says |
|---|---|---|---|---|---|---|
| 1 | `modules_found` | `_status_message` `:373` | all | HTTP 404 whose body is not a JSON error | 1.5.0 | "TD Error (404): the webserver component is loaded but its Python modules were not found. …" |
| 2 | `create_position` | `_create_position_note` `:1859` | `create_td_node` | reply has no `nodeX`/`nodeY` | 1.5.0 (not stamped) | asked: "⚠️ Not placed: this webserver did not report a position, so it is an older version that ignores nodeX/nodeY. …"; not asked: "Position not reported by this webserver. …" |
| 3 | `class_detail_modes` | `_render_class_details` `:2309` | `get_td_class_details` | reply has no `mode`, and `own` or `chain` was asked | 1.5.0 (not stamped) | "Note: this is an older webserver; it ignores mode='…' and sends every member, …"; the client lists names only |
| 4 | `save_increment` | `save_td_project` `:2458` | `save_td_project` | increment asked, reply `mode` is not `"increment"` | 1.5.0 (not stamped) | refuses: "⚠️ The project was NOT saved: this webserver does not support mode=\"increment\" (it is older than this client) …" |
| 5 | `project_block` | `_project_rows` `:1482` | `get_td_info` | `project` is not an object | 1.6.0 | "\| Project \| not reported: this webserver component is older than this client; swap in … \|" |
| 6 | `read_back` | `_read_back_note` `:1955` | `update_td_node_parameters` | no `readBackChecked` | 1.6.0 | " (not read back: this webserver component is older than this client)."; when partly done: "Not read back: this webserver component is older than this client." |
| 7 | `create_parameter_report` | `_create_parameters_note` `:1980` | `create_td_node` | parameters were asked and the reply's `parameters` is not an object | 1.6.0 | "⚠️ The webserver component did not report on the parameters: it is older than this client (MCP API before 1.6.0). …" |
| 8 | `interface_filter` | `get_cook_errors` `:1026`, `_is_interface_path` `:969` | `get_cook_errors` | no `interface_left_out`, and the interface was not asked for | 1.6.0 | the client leaves `/ui` and `/sys` out itself and counts them: "N more from TouchDesigner's own interface (/ui, /sys) left out; …" |
| 9 | `layout_output_indexes` | `capture_network_layout` `:1223` | `capture_network_layout` | no connection has `from_output` | 1.6.0 | "(This webserver component does not report output indexes or wires that cross a COMP; …)" |
| 10 | `undo_steps` | `_undo_note` `:521` | the six edit tools | no `undo` | 1.9.0 | "Not undoable: this webserver component is older than this client (MCP API before 1.9.0), …" |
| 11 | `taken_name_refused` | `_create_name_note` `:1889` | `create_td_node` | the name given differs from the name asked and there is no `nameChecked` | 1.10.0 | "⚠️ Asked for the name …. This webserver component is older than this client (MCP API before 1.10.0): it adds a number to a taken name …" |
| 12 | `increment_preference` | `_unnumbered_lines` `:2396` | `save_td_project` | no `increment_preference` | 1.10.0 | "- ⚠️ **Older webserver component** (MCP API before 1.10.0): it does not switch off TouchDesigner's Increment Filename preference …" |
| 13 | `parameter_paging` | `get_td_node_parameters` `:1814`, `_page_here` `:1710`, `_parameters_note` `:1766` | `get_td_node_parameters` | no `parameterCount` | 1.11.0 | the client filters and pages itself and says: "This webserver component is older than this client (MCP API before 1.11.0): it sent every parameter, …" |
| 14 | `cook_age` | `_cook_time_lines` `:706` | `get_top_info` | neither `frames_since_cook` nor `cook_abs_frame` | 1.11.0 | the row says "(age not reported)" and: "This webserver component is older than this client (MCP API before 1.11.0) and does not say when the operator last cooked: …" |
| 15 | `wire_route` | `wire_td_node` `:2140`, `_route_missing` `:2110` | `wire_td_node` | error holds "No route matched" | 1.12.0 | refuses: "wire_td_node is not in this webserver component (MCP API older than 1.12.0): nothing was wired. …" |
| 16 | `node_sizes` | `_overlap_lines` `:1159` | `capture_network_layout` | no node has `w` | 1.12.0 | "(This webserver component does not send node sizes, so overlapping nodes are not checked; …)" |
| 17 | `node_filter` | `get_td_nodes` `:1633` | `get_td_nodes` | a filter was asked and the reply has no `filter` object | 1.12.0 | refuses: "This webserver component cannot filter by type or family (MCP API older than 1.12.0): …" |
| 18 | `cook_performance_route` | `get_cook_performance` `:951` | `get_cook_performance` | error holds "No route matched" | 1.13.0 | refuses: "get_cook_performance is not in this webserver component (MCP API older than 1.13.0). …" |
| 19 | `pop_in_top_info` | `get_top_info` `:848`, `_OLD_TOP_INFO_POP_NOTE` `:806` | `get_top_info` | error starts "Operator is not a TOP:" | 1.13.0 | added to the failure: " If it is a POP: this webserver component (MCP API older than 1.13.0) reads TOPs only. …" |
| 20 | `follow_agent` | `_follow_row` `:550` | `get_td_info` | no `followAgent`; or `followAgent` is `"absent"` | 1.13.0 | "… not available: this webserver component is older than 1.13.0 and cannot follow the agent"; or "… has no Follow Agent toggle (it runs 1.13.0 code from disk); …" |
| 21 | `kept_script_results` | `_mutation_status_text` `:2517` | `get_mutation_status` | `script_id` was given and the reply has no `script` | 1.14.0 | "This webserver component keeps no script results (that needs MCP API 1.10.0 or newer; …" (the version in the sentence is wrong, see 4.1) |

That is 21 rows and 24 sentences (rows 2, 6 and 20 have two each).

### 3.2 The client says nothing: the part is left out

| # | Proposed row | Where today | Tool | What shows it | Since |
|---|---|---|---|---|---|
| 22 | `capture_original_size` | `_top_capture_size_note` `:471` | both capture tools | no `original_width`/`original_height` | 1.5.0 (not stamped) |
| 23 | `two_phase_capture` | `capture_op_viewer` `:1352` | `capture_op_viewer` | no `two_phase`: the first reply is the answer | 1.5.0 (not stamped) |
| 24 | `restore_point` | `_restore_point_note` `:489`, `get_td_info` `:1560` | edit tools, `get_td_info` | no `restorePoint` | 1.5.0 (not stamped) |
| 25 | `glsl_receipt`, `glsl_sidecars` | `_glsl_status_note` `:616`, `_glsl_sidecar_note` `:594` | create, update | no `glslStatus`, no `glsl_sidecars` (on create: `glslStatus` since 1.11.0) | 1.5.0 (not stamped); 1.11.0 |
| 26 | `node_counts` | `get_td_nodes` `:1643` | `get_td_nodes` | no `returnedCount`/`totalCount`/`truncated`: counted from the list | 1.5.0 (not stamped) |
| 27 | `matched_count` | `_cook_error_lines` `:982` | `get_cook_errors` | no `matched_count`: the heading has no "of N" | 1.6.0 |
| 28 | `engine_notes` | `_engine_note_lines` `:996` | `get_cook_errors`, `get_error_summary` | no `notes` | 1.6.0 |
| 29 | `timeline` | `_timeline_rows` `:1510` | `get_td_info` | no `timeline` | 1.7.0 |
| 30 | `node_inputs` | `_inputs_text` `:1588` | `get_td_nodes` | no `inputs` list | 1.7.0 |
| 31 | `summary_interface_count` | `:1078`, `:1252` | `get_error_summary`, `get_python_exceptions` | no `interface_left_out` | 1.7.0 |
| 32 | `missing_output_attributes` | `_missing_output_attrs_note` `:638` | create, update | field absent | 1.10.0 |
| 33 | `create_read_back_count` | `_create_parameters_note` `:2003` | `create_td_node` | the report has no `readBackChecked`: "N parameters set." | 1.11.0 |
| 34 | `follow_note` | `_follow_note` `:565` | edit tools | no `follow` (also absent when the switch is off) | 1.13.0 |
| 35 | `wire_refusal_details` | `_wire_refusal_notes` `:2098` | `wire_td_node` | no `inputs` or `undo` beside the error | 1.13.1 |

### 3.3 README promises that no reply shows

The client cannot tell these apart, so the row holds the promise and no check:
multi-line errors kept together (1.6.0); failed Python callbacks reported (1.7.0); the
local-only lock (1.8.0); the node tools leaving the component alone (1.10.0); the
request size limit (1.11.0; the client refuses to send an oversized body itself,
`_check_request_size` `:114`, and reads the 413 answer at `:367`).

### 3.4 Requests shaped so an older component still understands them

Not rows, but the same knowledge, and each becomes the sending rule of one argument:
`opType`/`family` sent only when asked (`:1617`); `sample_count`/`sample_start` only
when given (`:821`); `resolution` of `capture_op_viewer` only when given (`:1338`); an
empty body for a checkpoint save (`:2447`); `mode` of `get_td_classes` only for
`summary` and `names` (`:2275`); `include_interface` always sent, ignored by an older
component (`:1045`).

Also related: `_why` `:396` answers a `success: true` with nothing in it with "the
webserver component in the project may not match this client"; `get_glsl_status`
`:1451` treats a file answer without `compile_failed` as failed; `_shader_source_lines`
`:1396` reads both `dat` and `dat_name`.

## 4. Findings while reading

### 4.1 One sentence names the wrong version

`_mutation_status_text` `:2518` says kept script results need "MCP API 1.10.0 or
newer". The README (`MCP/td-webserver/README.md:109`) says 1.14.0, and the history
agrees with the README: commit `930b249c` was written on a branch whose stamp was
1.10.0 and reached `main` as 1.14.0 (`0f0022a5`). A component of 1.10.0 to 1.13.1 is
told it is new enough when it is not. `tests/unit/test_late_script_results.py:421`
pins "1.10.0". Ruled: corrected as the last commit (section 12, 1).

### 4.2 `openapi.yaml` has drifted in five places

The webserver uses the file only for method, path and operation id of 12 routes
(`openapi_router.py`: the parameter lists are loaded and never read; every query
parameter is passed to the handler). So the drift breaks nothing today:

- `info.version` says 1.6.0; the component is 1.14.0. It is only logged.
- `create_node` does not declare `parameters`.
- `get_node_errors` does not declare `recurse`.
- `get_td_python_classes` does not declare `mode`.
- `get_module_help` does not declare `mode`.

The file is inside the component, so correcting it means rebuilding the `.tox`.
Ruled: the check comes with the gaps listed; the correction only if there is time
(section 12, 2).

### 4.3 What the tests hold on to

- 32 test files use the client. 26 of them replace `TDClient` on the client module
  (41 times). 22 of the 24 handlers are called by name (`live.get_td_nodes(...)`).
  14 private names are used directly (`_follow_note`, `_glsl_status_note`,
  `_cut_answer`, `_status_message`, `_TOOLS_BY_NAME`, …). One test replaces
  `ANSWER_MAX_BYTES` on the module.
- Several tests load the client by file path under their own module name, so more than
  one copy of the client can be in one test run. The stall probe is loaded by path once
  for that reason (`_load_stall_probe` `:30`).

Two rules follow. All those names stay on `td_live_client` and behave the same, so the
existing tests run unchanged through the move and act as a second safety net. And the
contract module imports nothing from the client; the client loads it by path, once,
the way it loads the stall probe.

### 4.4 Already done

The ticket's example of a later wording fix, ticket 58's note order in `wire_td_node`,
is already on `main` (pull request 129): `wire_td_node` uses `_edit_notes` like the
other edit tools.

## 5. Design

### 5.1 The capability table

In `MCP/live_client/bridge_contract.py`, standard library only:

```python
@dataclass(frozen=True)
class Capability:
    key: str                 # "undo_steps"
    since: str               # "1.9.0": the README paragraph that promises it
    stamped: bool            # False for the rows that arrived under 1.4.1
    tools: tuple[str, ...]   # the tools whose answer consults it
    shows: str               # in words: 'the reply has no "undo"'
    present: Callable | None # (reply, **context) -> bool; None when no reply shows it
    kind: str                # "says" | "refuses" | "does_it_here" | "leaves_out" | "cannot_tell"
    sentence: str | Callable | None   # the exact words; a function where they hold a name or a path
    readme: str | None       # a phrase that must stand in the README paragraph of `since`
    example: dict | None     # a reply that has it; the test removes the field from it

CAPABILITIES: dict[str, Capability]

def has(key, reply, **context) -> bool
def note_for(key, reply, **context) -> str | None   # the sentence when missing, else None
```

One row per sentence; rows that share a check share `present`. The sentence strings move
out of the handlers unchanged, character for character. Leading newlines and table
cells such as "(age not reported)" stay in the answer writer, which asks `has(...)`.
The checks keep looking at the reply. Nothing reads the version number.

### 5.2 The tool table

```python
@dataclass(frozen=True)
class Arg:
    name: str                # the tool argument
    schema: dict             # its JSON-schema property, word for word as today
    required: bool = False
    wire: str | None = ...   # the name the webserver reads; None = never sent (check_path)
    send: str = "given"      # "always" | "given" | "truthy"
    default: Any = MISSING   # sent when the caller gave none
    to_wire: Callable | None = None   # checks or changes the value; may refuse with a sentence

@dataclass(frozen=True)
class LiveTool:
    name: str
    description: str
    args: tuple[Arg, ...]
    risk: str                # READ_ONLY | WRITE_CHECKPOINT | DESTRUCTIVE
    operation: str           # the webserver's operation id: the key in live_tool_risk.json
    method: str
    route: str
    answer: Callable         # (reply data, arguments, context) -> content blocks, or a LiveFailure
    read_timeout: float | Callable = 20.0
    failed: str = "Failed"   # the words before TouchDesigner's reason
    # used by few tools:
    request: Callable | None = None     # a mapping the Arg rules cannot say (wire_td_node, save_td_project)
    refused: Callable | None = None     # what a success: false adds (route missing, POP note, "Nothing was set on …")
    data_optional: bool = False         # delete, wire, cook performance: success without data is an answer
    script: bool = False                # a timeout says the script may still be running
    error_check: Callable | None = None # where the check after an edit looks
    aliases: Mapping = EMPTY            # other spellings taken for an argument
    hints: Mapping = EMPTY              # what to say for a wrong name
    exchange: Callable | None = None    # a hand-written exchange, for a tool the runner does not fit
```

Each row is written with `name=` first, so the docs lint, which counts the live tools
by matching `Tool(... name="..."` in the text of `td_live_client.py`, keeps counting
24 without a change to its rules.

All 24 input schemas have the same three keys (`type`, `properties`, `required`) and
every `required` list follows the property order (checked by script), so each schema
can be rebuilt from its `Arg` list exactly. Each row gives: the `Tool` object
(description plus the error-check sentence when `error_check` is set, schema from the
args, annotation from `risk`), the dispatch entry, the aliases and hints, the
error-check plan.

One runner replaces the skeleton the 24 handlers repeat: check and map the arguments,
open `TDClient` with the row's wait, send, turn a status other than 200 into
`_status_message`, turn `success: false` into `"{failed}: {reason}"` plus what
`refused` adds, hand the data to `answer`, and turn an exception into
`_failure_message` with the same wait. The runner stays in `td_live_client.py` and
reads `TDClient` and `ANSWER_MAX_BYTES` from that module when called, which is what the
tests replace.

A row with `exchange` set is declared in the table (name, schema, risk, operation,
route, wait) while its request and answer are still its old coroutine. That is how a
tool looks before it is moved, and how `capture_op_viewer` may stay: its exchange is
up to six requests with waits between them. A test holds the list of rows with
`exchange` set, so the end state is visible and can only shrink.

"Adding an argument is one change" is then true for every moved tool: one `Arg` line
carries the schema property, the wire name and the sending rule.

### 5.3 Where the rows live

`bridge_contract.py` holds the types, the capability table, `has`, `note_for` and the
functions that derive things from rows (schema, request, the risk-file object). The
24 rows themselves stay in `td_live_client.py`, in the place of `TD_LIVE_TOOLS` and
`TD_LIVE_HANDLERS`, because each row points at its answer writer and the writers are
in that file, used by name in the tests. This keeps every diff small and in place:
a handler shrinks to a row, nothing else moves.

Moving the rows and their writers into `bridge_contract.py` as well would be one
commit that changes no line, only its file (the review's July candidate 4, "split the
file"). Ruled: the rows stay in `td_live_client.py`; that move is a follow-up, not
this pull request (section 12, 3).

### 5.4 Generated, or checked by a test

| Thing | Decision | Why |
|---|---|---|
| The 24 handlers and `TD_LIVE_HANDLERS` | Generated from the rows at import. `td_live_client.<tool name>` stays callable. | They are the repeated skeleton; nothing else reads them. 22 are called by name in tests, so the names stay. |
| `TD_LIVE_TOOLS`, `_TOOLS_BY_NAME`, `ARGUMENT_ALIASES`, `_ARGUMENT_HINTS`, `ERROR_CHECK_TOOLS`, the error-check sentence on six descriptions | Generated from the rows at import, and compared with the recorded schema file by a test that stays. | One source in the client. The recorded file makes any later description or schema change show up in a pull request; today the live inventory hash covers names only. |
| `MCP/live_tool_risk.json` | Checked. The test compares the file's whole `operations` object with what the rows give. The hard-coded 24 goes (also in `test_output_budgets.py`). | The webserver reads this file from disk inside TouchDesigner (`tier_policy.py`), where the client cannot be imported, and it fails closed. It has to stay a plain file that can be read without the client. |
| `openapi.yaml` and the three `*_ROUTES` dicts | Checked. Every row's method, route and operation id is registered by the webserver, and nothing else is. For the 12 routes in `openapi.yaml`, every name the row sends is declared there; the four known gaps are a list in the test that may only shrink. | It is the webserver's own routing source and is packed into the `.tox`. Generating it from the client would turn the dependency around and force a rebuild in a refactor. |
| README version list (`MCP/td-webserver/README.md:71–111`) | Checked. Every version paragraph has at least one row; every row's version has a paragraph, or the row says `readme=None`; each row's `readme` phrase stands in its paragraph. | The ticket asks for a check. The paragraphs hold measured detail (the 1.8.0 and 1.13.0 "code from disk" cases) that a generator would need free text for anyway. |
| `MCP_API_VERSION` in the webserver | Checked: no row is newer than it. | A row for a version that does not exist is a mistake. |
| The count in the docs lint and the documents | Unchanged. `expected_live` stays a number someone bumps on purpose. | It is the tripwire for "the tool surface changed, update the documents". |

## 6. The safety net

Built and committed before any other change, green on the unchanged client.

**What it records.** Two files under `tests/fixtures/live_answers/`:

1. `tools.json`: for each tool, in list order: name, the whole description (with the
   error-check sentence), the input schema with its key order, and the three risk
   hints. Not the whole `Tool` dump, which grows fields with the `mcp` release.
2. `answers.json`: for each case: the tool, the arguments, the faked replies, and what
   came out: every request sent (method, path, query string and body as sent, the wait
   the client was opened with, each pause between requests), whether the answer was a
   failure, and every content block (text in full; an image as its type and a hash).
   A text over 4 KB is stored as its hash, length, start and end; on a mismatch the
   test writes both whole texts to its temp folder and names them.

**How a case runs.** Through `call_live_tool`, so the argument check and the error
check after an edit are inside. The real `TDClient` talks to `httpx.MockTransport`
(the way `test_live_error_check.py` does), so headers, the size check and the status
bookkeeping are real. Fixed for the run: the script id (`secrets.token_hex`), the
stall check's answer, `TD_API_URL` (a made-up host, so no address is recorded),
`ANSWER_MAX_BYTES`, the error-check switch, the request size limit.

**The cases** (about 300), written as data in one module:

- Each tool's answer from the current component, in each shape it has (TOP and POP for
  `get_top_info`; node and file for `get_glsl_status`; image, DAT text, geometry and
  other for `capture_op_viewer`, direct and in two phases, warming then converged, and
  never converged; checkpoint and increment for `save_td_project`; with and without
  `script_id`; connect, disconnect, replace, refused; partly done updates; a create
  with failed parameters; GLSL compile failed and OK receipts; truncated lists; answers
  cut at the byte limit).
- Answers from older components: for each row of 3.1 and 3.2 the current answer
  without that field, and for the tools with several rows a whole answer "as 1.4.1 sent
  it", "as 1.8.0 sent it" and so on, made by taking away every field a later version
  added.
- The same seven failures for every tool: `success: false` with a reason;
  `success: true` with nothing; HTTP 401; 404 without JSON; 500; connection refused;
  no answer in time. Plus "No route matched" for every tool, 413, 503, a lost
  connection, a body that is not JSON, a request over the size limit.
- Refusals made in the client: each argument check in the handlers, unknown and
  missing arguments on a read tool and on an edit tool, both alias cases, the hints, an
  unknown tool name, `get_server_info`.
- The error check after an edit: nothing new, new problems, more than ten, the check
  not run before and after, the scope gone, a rename, switched off.

The faked replies come from the replies the existing unit tests already use and from
the fields the webserver code sends today. Older shapes are derived from them by
taking fields away, which is the capability table's own claim and the thing the table
has to get right. Real replies from TouchDesigner come in at the live proof
(section 10).

**How it proves the refactor.** The recorded files are written once by an explicit
command (`py -3.11 tests/unit/record_live_answers.py`, never by the test) and
committed with the unchanged client. No later commit of the refactor touches them. The
test replays every case on every commit. The pull request states the hash of both
files at the safety-net commit and at the tip: equal hashes, same answers. A listed
intended difference would be its own commit that changes the recorded file, so the
diff of that file is the complete list of changed answers.

The test stays after the refactor. From then on any change of a live answer shows as a
diff of `answers.json` in its pull request, which is the list the tickets keep asking
for by hand ("the pull request lists every tool answer whose text changed").

The existing tests are the second net: the 32 test files that use the client run
unchanged at every commit, except the ones section 8 names.

## 7. Order of work, and where it can stop

Each step is one or a few small commits. The recorded answers are identical at every
commit; the quick lane and the client's tests are run at every step.

| Step | What | State if the work stops after it |
|---|---|---|
| 0 | Merge `origin/main` after batch 5. Bring sections 2 and 3 up to date (1.15.0, the error tools, what the batch's report names). | — |
| 1 | The safety net, green on the unchanged client. | A lasting test that shows every answer change. The ticket stays open. |
| 2 | `bridge_contract.py` with `CAPABILITIES`, `has`, `note_for`. The checks in the client call it, a few rows per commit, in the order of section 3. The parametrised test, the README test. | Criteria 2, 3 and 4 met. Tools still declared as before. |
| 3 | All 24 rows declared, each with `exchange` set to its old handler. `TD_LIVE_TOOLS`, the dispatch map, aliases, hints and the error-check list derived. The risk-file, route and `openapi.yaml` tests; the two hard-coded 24s in the tests go. | Criteria 5 and 7 met. Criterion 1 in part: name, schema, risk, operation, route and wait are declared once; request and answer are still in the old handlers. |
| 4a | The runner, and the tools that pass the reply through: `get_td_node_errors`, `get_td_classes`, `get_td_module_help`, `get_error_summary`, `get_python_exceptions`. | 5 of 24 moved. |
| 4b | Read tools with capability rows: `get_td_info`, `get_td_nodes`, `get_td_node_parameters`, `get_td_class_details`, `get_cook_errors`, `capture_network_layout`, `get_top_info`, `get_cook_performance`, `get_glsl_status`, `get_mutation_status`. | 15 of 24 moved. |
| 4c | Edit tools: `delete_td_node`, `update_td_node_parameters`, `create_td_node`, `wire_td_node`, `exec_node_method`, `execute_python_script`, `save_td_project`. | 22 of 24 moved. |
| 4d | The captures: `capture_top_output`, then `capture_op_viewer` (moved if its exchange fits the runner cleanly, else it keeps `exchange` and the report says so). | Criterion 1 met. |
| 5 | Documents (the risk file's comment, `docs/TOOL_RISK_ANNOTATIONS.md` "adding a live tool", `MCP/README.md`), the contract module's docstring, `CHANGELOG.md` under Unreleased. | The refactor is complete; no answer has changed. |
| 6 | The live proof, when the lane is handed over (section 10). | Proven against TouchDesigner. |
| 7 | The one intended difference: the script-results sentence names the version that is true on `main` then (1.14.0 unless batch 5 moved it), with its test line and its recorded answer. Its own commit. | — |
| 8 | Only if there is time while I hold the lane: the five `openapi.yaml` corrections, the component rebuilt with its hashes file, the reloaded component included in the live proof. Its own commit, listed as an intended difference. If there is no time the gaps stay listed and the report says so. | — |
| 9 | Last commit: this plan file is removed; what a reader needs is in the pull request description and the module's docstring. Then the pull request. | Done. |

Read tools go before edit tools because a mistake there cannot change a project, and
the edit tools carry the most notes (restore point, undo, follow, receipts, the error
check). Within a group, the tool with the fewest notes goes first.

If the whole does not fit before the 24th, I stop at the end of a step, never inside
one, and the pull request says which rows still have `exchange` set. The earliest stop
I would still open a pull request for ticket 60 at is the end of step 3; a stop after
step 1 or 2 would be opened as a part of ticket 60 and say so in its title.

I also stop and report, instead of pressing on, if a recorded answer changes and the
cause is not found inside that tool's commit.

## 8. Tests

Added:
- `tests/unit/test_live_answers_recorded.py` and its recorded files (section 6).
- `tests/unit/test_bridge_contract.py`: one parametrised test over `CAPABILITIES`
  (the example reply without the field gives exactly the sentence, with it gives
  none; a `leaves_out` row gives nothing; a `cannot_tell` row has no check and no
  sentence); every sentence that names a version names its row's version; each row's
  tools exist; the README checks; the risk-file, route and `openapi.yaml` checks; the
  list of rows with `exchange` set.

Changed, and only these:
- `tests/unit/test_live_tool_risk.py:139` and `tests/unit/test_output_budgets.py:383`:
  the hard-coded 24 goes; the count comes from the table.
- `tests/unit/test_late_script_results.py:421`: the version it pins, in the commit of
  step 7.
- `tests/unit/test_execute_dat_docs.py` and `scripts/docs_lint_rules.json` stay as they
  are: the descriptions stay in `td_live_client.py`.

Not deleted in this pull request: the existing older-component tests
(`test_live_tools_after_upgrade.py`, `_Old` in `test_live_network_tools.py`,
`test_editor_follows_agent.py`, `test_save_increment.py` and others). The review lists
them as tests the table lets us delete. Deleting tests in the pull request that moves
the code they guard takes away the second net, so I leave them and name them in the
report as a follow-up. Ruled: they stay (section 12, 7).

`docs/WHAT_IS_TESTED.md` (its rule arrived with pull request 136) says a pull request
that records a run against a running TouchDesigner updates that page. In phase 2 I
check whether the live proof needs a line there.

Run at every step: `py -3.11 -m pytest -m "not requires_kb and not live_td" -q`, and
the replay lane before the pull request (free). Baseline on `79853449`, run for this
plan: 2447 passed, 10 skipped, 552 deselected, in 3 minutes 15 seconds. The baseline is
taken again after batch 5 has merged.

## 9. Intended differences

Ruled: one, and a second only if there is time.

1. The script-results sentence names the right version (4.1): one sentence, one test
   line, one recorded answer, in its own commit after the refactor is proven. The
   number is checked against `main` as batch 5 leaves it before it is written.
2. Only if step 8 happens: `openapi.yaml` gains the four missing parameters and the
   current version, and the component is rebuilt. No answer text changes; the
   difference is in the component's files.

Apart from these, no tool name, description, schema, request or answer text changes.
The diff of the recorded file is the proof of the size of each.

## 10. Live proof, when the lane is handed over

On TouchDesigner 2025.33550 with `tests\test2.toe`, in a scratch container that is
deleted afterwards, with no save, no `ui.*`, no `time.sleep`:

1. Each of the 24 tools is called once through the new client; edits happen only inside
   the scratch container. The answers are read for errors.
2. The stronger half (ruled: yes, once I hold the lane): the same 24 calls are first made through
   the old client (the file from the safety-net commit, loaded by path) with a
   transport that records the raw replies; then those exact replies are replayed
   through the new client offline and the answers compared byte for byte. That shows
   the new client writes the same answer for what TouchDesigner really sends, not only
   for faked replies. The recordings hold this machine's paths and system details, so
   they stay in the scratchpad, out of git, and are never printed; the report gives
   the counts and any difference. Read-only tools are called freely; edits only inside
   the scratch container; no save.

`save_td_project` is the one tool whose every real call writes a file. Ruled: the live
proof only shows the tool is reached, with a refused mode, so nothing is sent and
nothing is written; its answers stay with the recorded cases.

## 11. What batch 5 is expected to change here

To be confirmed from its report when it has merged:

- MCP API 1.15.0: a new README paragraph, so at least one new row.
- Ticket 61: the five error tools read one collector. The answer shapes are to stay,
  but rows 8, 27, 28 and 31 and the client's copy of the interface filter
  (`_INTERFACE_ROOTS` `:964`) may change; the review wants that copy kept only as the
  capability row for components before 1.6.0.
- Ticket 68: `_cap_parameters` (the empty page that repeats), `_cut_answer` on JSON
  answers, and a sentence on edit answers when an older component has no Follow Agent
  switch (row 34 would move from "leaves out" to "says").
- Ticket 64 is in the webserver; the client may gain a refusal text.

The safety net is recorded after that merge, on the client as the batch leaves it.

## 12. Questions and rulings

Answered by the orchestrating session on 23 December 2026.

1. **The script-results sentence says 1.10.0; the right version is 1.14.0 (4.1).**
   Ruled: correct it, as the last commit of the change, listed as the one intended
   difference (sentence, test line, recorded answer). Before writing the number, check
   it against what batch 5 merges: if that batch moves the feature or the stamp, use
   what is true on `main` then.
2. **`openapi.yaml` (4.2).** Ruled: batch 5 is not disturbed. This pull request adds
   the check with the five gaps listed as known. If there is time after the refactor
   is proven and while I hold the live lane, the five places are corrected in one
   separate final commit with the component rebuild and its hashes file, listed as an
   intended difference, and the reloaded component is part of the live proof. If
   there is no time, the gaps stay listed, the report says so, and the orchestrating
   session files the follow-up.
3. **Where the rows live (5.3).** Ruled: in `td_live_client.py` beside their writers.
   The move into the new file is a follow-up.
4. **`save_td_project` in the live proof.** Ruled: only show the tool is reached, with
   a refused mode; nothing written. Its answers stay with the recorded cases.
5. **Recording real replies (section 10).** Ruled: yes, once I hold the live lane.
   Read-only tools freely; edits only inside a scratch container that is deleted; no
   save. The raw replies stay in the scratchpad, outside git, and are never printed.
6. **This file.** Ruled: removed in the last commit. What a reader needs goes into the
   pull request description and the module's docstring.
7. **Older-component tests.** Ruled: they stay in place in this pull request; their
   removal is proposed in the report.
