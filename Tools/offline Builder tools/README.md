# offline Builder tools (command-line)

These are the **command-line** front-ends to the same engine the `td_validate` / `td_convert` /
`td_build_project` MCP tools use. They run fully offline (no TouchDesigner, no API key).

| Script | Does | Example |
|---|---|---|
| `td_validate.py` | 7-stage validation of a network JSON | `python "Tools/offline Builder tools/td_validate.py" network.json --verbose` |
| `td_convert.py` | Convert between format layers (builder/canonical). The canonical form holds the top-level operators (type, flags, `"position": {"tile": [x, y]}`, values under `params`) and their wires; a design that holds anything more is refused, and the message names the parts | `python "...\td_convert.py" network.json --from builder --to canonical` |
| `td_build.py` | Build a packed `.toe`/`.tox` from a network design, with the build the `td_build_project` tool runs: the same design, files, refusals and answer. `--format lossless` writes a parsed file back instead | `python "...\td_build.py" network.json --output project.toe` |
| `td_validate_expanded.py` | Audit an expanded `.toe/.tox.dir` against its `.toc` — files listed but missing on disk, and extra unlisted files (the pre-`toecollapse` "why won't this collapse" check; the lossless parser silently skips missing files, so nothing else reports this) | `python "...\td_validate_expanded.py" project.toe.dir --strict-extra` |

Each script bootstraps the engine import path and calls into `MCP/engine/cli/`. Run them directly
with `python` as shown above — the install is deps-only (`pyproject.toml` has `packages = []`), so
**no console commands are installed**.

**What `td_validate.py` answers.** Without `--json` a report to read; with `--json` the answer of
the `td_validate` tool: `valid`, `total_errors`, `total_warnings`, `errors` and `warnings`, every
finding listed. The exit codes:

| Code | Means | With `--json` the output holds |
|---|---|---|
| 0 | The design is valid (it may have warnings) | The answer, `valid` true |
| 1 | The design has errors | The answer, `valid` false |
| 2 | The command could not check it: a file that is missing or not JSON, no knowledge base, wrong arguments | Nothing; the reason is on the error channel |

A design that is refused before its checks (an operator without a type, a value no build reads, a
wrapper no build reads) has errors like any other with `--json`: code 1. Without `--json` it is one
sentence on the error channel and code 2.

`td_convert.py` ends with 0 when it converted, and with 2 when it did not; the reason is on the
error channel.

**What `td_build.py` reads and answers.** It takes the design `td_build_project` and
`td_validate.py` take (`{"operators": [...], "connections": [...], "containers": [...]}`), so check
it with `td_validate.py` first. It writes the packed `.toe` or `.tox`, with the unpacked folder
(`.toe.dir`) and the `.toe.toc` beside it, and prints the tool's answer as JSON: `status`,
`output_file`, `operators`, `connections`, `files_needed`, and `warnings` and `adjusted` when there are
any. Read those two: they name what the build left out or wrote differently. `--verbose` shows the
builder's log on stderr. Exit code 0: built. 1: not built, and the answer says why. 2: the command
could not start (arguments, a file that is missing or not JSON, no knowledge base).

Packing needs TouchDesigner's `toecollapse` program (found in its default folder, or through
`TD_BIN_DIR` or `TD_TOECOLLAPSE`). Without it the unpacked project is still written, the exit code is 1,
and the command names the step to do by hand. It names that step only for a project this run wrote, and
says so when the packed file beside it is from before this run.

The name of the file may hold any characters a file name can have. The component inside a `.tox` gets
an underscore for each one TouchDesigner does not allow (`My Show.tox` holds `My_Show`), and `adjusted`
says so. A name inside the design may hold letters A to Z, digits and underscores; any other is refused.

A build keeps what it did not make. A built file you saved from TouchDesigner, a linked file you edited,
an unpacked folder (`show.toe.dir`, where `toeexpand` writes too) and a list of components
(`show.components.md`) are moved or copied to `Backup/` before the build puts its own there, and `warnings`
names each copy. A design that is refused changes nothing. A DAT cannot link a file that a build writes
for itself (`show.toe`, `show.toe.dir/...`, `show.components.md`, the folder's record
`.td_builder_written.json`), and a `.tox` is not built over a component file
that its own design loads. While a build is at work its files are in `show.toe.new`; such a folder left
by a program that was stopped can be deleted. `--format lossless` (below) does none of this yet: it
replaces the unpacked folder and the `.toc` of that name.

The packed file is read back with `toeexpand`, which comes with `toecollapse`: a file that lacks a part
of the project is removed, and the answer names the part.

A file that holds no design is refused in one sentence, and nothing is written: a list, a text or a
number, an empty object, a design inside a key no build reads (`{"design": {...}}`, the arguments of the
tool), a parsed `.toe`/`.tox` without `--format lossless`. An empty project is built when the design
asks for one: `{"operators": []}`. `td_validate.py` and `td_convert.py` refuse the same files.

The older shape with `"nodes"` is refused with a message that shows the one to write.

**Writing a parsed file back.** `--format lossless` takes the `.lossless.json` that
`MCP/engine/cli/td_fixture_pipeline.py` writes from an existing `.toe`/`.tox` and writes every file back as
it was read (byte-identical). It writes the folder and the `.toc`; run `toecollapse` on the `.toc`.
