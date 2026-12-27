# TD Builder — Tool Reference

42 tools across two MCP servers. All **offline** tools are key-free. The **live** tools require a
running TouchDesigner (WebServer DAT on `:9981`); with TD down they return a clear "not running"
message rather than failing.

---

## Offline server `td-builder` — 18 tools

### KB tools (search the knowledge base)
| Tool | Purpose | Key inputs |
|---|---|---|
| `hybrid_search` | Semantic + graph search of TD docs | `query`, `n_results` |
| `get_operator_info` | Operator spec (family, params, summary) | `operator_name`, `compact` |
| `get_parameter_detail` | Full detail for one parameter | `operator_name`, `parameter_name` |
| `query_graph` | Graph queries: params / related / family | `command`, `family`/`operator` |
| `list_pop_operators` | List all POP operators | — |
| `find_operator_examples` | Real example networks using an operator | `operator` (or `operator_name`), `family`, `limit` |
| `find_operator_combination` | Examples combining several operators | `operator_types`, `require_connection` |
| `find_parameter_usage` | Real parameter values from examples | `operator_type`, `parameter_name` (optional), `compact` |
| `find_similar_networks` | Networks with similar structure | `example_id`, `limit` |
| `get_network_patterns` | Common operator-chain patterns | `min_frequency` |

### offline Builder tools (build · validate · analyze `.toe`·`.tox`)
| Tool | Purpose | Key inputs |
|---|---|---|
| `td_validate` | 7-stage validation (schema→semantic→grounding→reference→component-source→logical→TD-rules) | `network`, `format_layer`, `verbose` |
| `td_convert` | Convert between format layers (builder/canonical) | `network`, `source_layer`, `target_layer` |
| `td_build_project` | Build a `.tox`/`.toe` from a design dict | `network_design`/`design`, `project_name` (the file's name alone), `output_dir` (its folder), `mode` |
| `td_build_status` | Poll an async build started with `td_build_project(async_build=true)` | `job_id` |
| `expand_toe_file` | Expand + parse a `.toe`/`.tox` → node/connection **summary** (non-default params with value+mode) or **full** lossless JSON | `toe_path`, `mode` (summary/full) |
| `register_component` | Register your own `.tox` comps as searchable + buildable palette components (prepare → author summary → commit; incremental user-store ingest) | `specs`/`directory`, `prepare`, `save_to_palette`, `folder`, `overwrite`, `confirm_shadow` |

*(Also available as command-line tools — see `Tools/offline Builder tools/`.)*

### Other
| Tool | Purpose | Key inputs |
|---|---|---|
| `get_expert_prompt` | Load a specialized TD expert's prompt to apply its knowledge. For a client that cannot load skills: a file of the `td-builder-howto` skill | `expert_name` (td_designer, network_builder, td_glsl_expert, td_python_expert, ui_expert, critic), `phase` (build/plan/self_improve); or `skill_file` (`list` names the files, `SKILL.md` is the core); `part` for an answer that comes in parts |
| `get_server_info` | Server identity (version, Python, paths, live status) | — |

---

## Live server `td-builder-live` — 24 tools (TouchDesigner must be open)

### Live tools — visual feedback
| Tool | Purpose | Key inputs |
|---|---|---|
| `capture_top_output` | Capture a TOP's rendered image (base64 JPEG/PNG) | `operator_path`, `format`, `resolution` |
| `get_top_info` | TOP metadata (resolution, format, GPU mem, cook age); on a POP its counts, bounds, attributes with types and a capped sample of values | `operator_path`, `sample_count`, `sample_start` |
| `capture_op_viewer` | Capture an operator's viewer | `operator_path` |
| `capture_network_layout` | Node positions and wires; lists nodes that overlap | `comp_path`, `depth` |

### Live tools — node CRUD + introspection
| Tool | Purpose | Key inputs |
|---|---|---|
| `get_td_info` | TD version / OS / API info | — |
| `get_td_nodes` | List nodes under a path | `parent_path`, `pattern`, `op_type`, `family`, `limit` |
| `get_td_node_parameters` | Read a node's parameters | `node_path` |
| `get_td_node_errors` | A node's cook/validation errors | `node_path` |
| `create_td_node` | Create an operator | `parent_path`, `node_type`, `node_name` |
| `delete_td_node` | Delete an operator | `node_path` |
| `update_td_node_parameters` | Set parameter values | `node_path`, `properties` |
| `exec_node_method` | Call a method on a node | `node_path`, `method`, `args` |
| `wire_td_node` | Connect or disconnect one input (one undo step) | `node_path`, `input_index`, `source_path`, `output_index`, `action` |
| `execute_python_script` | Run Python inside TD | `script`, `check_path` |
| `get_td_classes` / `get_td_class_details` / `get_td_module_help` | TD Python API introspection | class/module name |

The six tools that change the project (create, delete, update, wire, method, script) check for new
errors after the edit and say which are new, still there from before and gone: in the edited
component, or in the whole project without TouchDesigner's own `/ui` and `/sys` after a rename
or delete. A script is
checked where `check_path` says, else in the whole project. `TD_LIVE_ERROR_CHECK=0` switches it off.

### Live tools — diagnostics
| Tool | Purpose | Key inputs |
|---|---|---|
| `get_cook_errors` | All current cook errors | `severity_filter`, `limit` |
| `get_error_summary` | Summarized error report | — |
| `get_python_exceptions` | Python runtime exceptions | — |
| `get_glsl_status` | GLSL compile status (Info-DAT log + warnings; force-cooks first) | `node_path` or `file_path` |
| `get_cook_performance` | Operators ranked by own cook time (CPU, GPU, share of the frame, frames since the last cook); capped and paged, components listed per branch | `path`, `limit`, `offset`, `sort`, `family` |

### Live tools — session safety
| Tool | Purpose | Key inputs |
|---|---|---|
| `save_td_project` | Dialog-free checkpoint (copies the last-saved .toe to a restore point) | — |
| `get_mutation_status` | Mutation counter + restore-point staleness; with `script_id`, the kept result of a script whose call timed out | `script_id` |
