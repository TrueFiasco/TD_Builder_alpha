# The offline tools

Part of `td-builder-howto`. [SKILL.md](SKILL.md) says when to read this file.

### Offline tools — do not forget these

A lot of useful work does not need TD running. Use these whenever you can — they're faster, never time out, and let you inspect or build networks without disturbing the live session:

| Job | Offline tool | Why |
|---|---|---|
| Read a saved `.toe` / `.tox`: operators, parameters, wires | The `expand_toe_file` tool | Does the next two rows in one call; use them when the server is not there |
| Inspect a `.toe` / `.tox` structure | `toeexpand` CLI (TD's own) → produces `.toe.dir/` with `.n`/`.parm`/`.toc` files | Read the network as plain files instead of guessing from a screenshot |
| Parse + summarise an existing network | `MCP/engine` lossless parser (`parsers/lossless_parser.py`) (Python) — the round-trip pipeline `td_fixture_pipeline.py` reads with it | Gives you a `TDNetwork` object you can introspect — node list, params, connections, no TD needed |
| Check a design (JSON) before building it | `python "Tools/offline Builder tools/td_validate.py" network.json` | The checks of the `td_validate` tool, for when the server is not there |
| Check an expanded `.toe.dir` / `.tox.dir` before packing it | `python "Tools/offline Builder tools/td_validate_expanded.py" project.toe.dir` | Names the files its `.toc` lists and the folder lacks, the usual reason `toecollapse` fails. Needs the `.toc` beside the folder; does not look at parameters or references |
| Convert a design between formats (builder ↔ canonical) | `python "Tools/offline Builder tools/td_convert.py" network.json --from builder --to canonical` | The canonical form holds top-level operators, their `params` and wires. A design with more (containers, shader text) is refused with the parts named |
| **Build a `.tox` offline, then import live** | `python "Tools/offline Builder tools/td_build.py" network.json --output part.tox` → the packed `.tox` (`.toe` with `--output show.toe`), and `td_build_project`'s answer as JSON | For a component, when the `td_build_project` tool is not available. It is the same build: the same design, checks and files, so read `warnings`, `adjusted` and `files_needed` in the answer; exit code 1 means not built. Let the user drag the result in. Never load a test `.tox` into an open show project. |
| KB lookups (operator info, param names, examples, patterns) | `hybrid_search`, `get_operator_info`, `get_parameter_detail`, `find_operator_examples`, `find_operator_combination`, `find_parameter_usage`, `find_similar_networks`, `get_network_patterns`, `list_pop_operators` | These query the local vector DB / graph — no TD round-trip |

The repo's CLI entry points are in `MCP/engine/cli/` (also exposed as the launchers in `Tools/offline Builder tools/`) and the round-trip pipeline is `td_fixture_pipeline.py`. The operator ground-truth JSON at `KB/operators.json` (674 entries = 655 of TouchDesigner 2025.33550's 655 creatable operators + 19 retired names, each marked with its `lifecycle`) is the canonical reference if you need to read params directly (paths.py exposes it as `KB_OPERATORS`).

**Give `family` (or the type as `FAMILY:type`, e.g. `CHOP:null`) for every operator** of a design. Without one a top-level operator is refused. Inside a component a type that more than one family has (`null`, `noise`, `text`) is guessed: a DAT when it is given a DAT's text (`content`), else from a wire, else the operator listed just before it, else the builder's own choice. Both tools then warn, and list every guessed operator with the family taken in `families_guessed`; write that family in, or the one you meant.

**A parameter a design leaves out** starts where a new operator starts, if the KB in use records that. For some parameters this is not the declared default: `get_operator_info` lists them under `new_operator_starts_at`, `get_parameter_detail` says it in `default_note`. Where you want the declared default, write it in the design.

**Some menus have no list in the KB**: network addresses, fonts, audio and video devices, serial ports. TouchDesigner fills them from the computer it runs on. Never guess such a value: with TouchDesigner open, read `op('<path>').par.<name>.menuNames` with `execute_python_script`; otherwise leave the parameter out of the design.

**Looking at what is there** usually needs no live session: reach for the offline tools first. For building, choose by the job (*How to build* in `SKILL.md`). To explain, review or document a project file you did not build, load the `td-network-analysis` skill instead.
