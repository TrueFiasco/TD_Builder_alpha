# Agents — experts, expertise, skills

This folder is the canonical home for TD Builder's agent-facing knowledge. The offline MCP server
reads `experts/` and `expertise/` directly from here (via `TD_BUILDER_ROOT`/this folder).

| Path | What it is | Used by |
|---|---|---|
| `experts/` | 6 expert prompt sets (`td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`, `critic`). Each has `build.md` / `plan.md` / `self_improve.md`. | the `get_expert_prompt` tool — an LLM loads an expert's prompt to apply its TD knowledge |
| `expertise/` | Hand-curated YAML "working memory" (known problems, network patterns, GLSL/Python templates, build rules). | `get_expert_prompt` adds the files an expert's `config.yaml` lists under `expertise_inputs` to its prompt: 16 of the 17 (`tests/unit/test_expert_guidance_reachable.py` holds the count). `td_build_project` also reads `td_network_building.yaml`, and the KB build reads `td_network_patterns.yaml` and `palette_semantic_catalog.yaml` (`kb_build/common.py`, `EXPERTISE_INPUTS`). Eight files nothing used were quarantined on 2026-12-18 (`quarantine/README.md`); `tests/unit/test_expert_guidance_reachable.py` fails on a new one. |
| `td-builder-howto/` | The how-to skill, a folder of files. `SKILL.md` is its core: how to choose a build method, which tool for which job, and a table, "Which file to read", that names the file beside it each task needs. The other `.md` files in the folder are those files; every one installs with the core. | Claude Code / skill-aware clients. A client that cannot load skills gets the same files from the offline server: `get_expert_prompt(skill_file="list")` names them, `skill_file="<name>"` returns one (`tests/unit/test_skill_files_reachable.py`) |
| `td-network-analysis/` | A short `SKILL.md` for one job: reading a `.toe`/`.tox` the agent did not build and explaining it, with the offline tools (`expand_toe_file` and the KB lookups). | Claude Code / skill-aware clients |
| `Strategies/` | Notes on rules/enforcement for using the experts well (with and without orchestration). | humans + prompt authors |

## How to use the experts
There is no automatic multi-agent runner in this release. Instead, an LLM calls
`get_expert_prompt(expert_name="td_glsl_expert")` to fetch that expert's full instructions, then
applies them while using the build/validate tools. This keeps everything **key-free** — the
"experts" are prompts, not API-spawned sub-agents.

> The GLSL expert is `experts/td_glsl_expert/`.

## Installing the skills (Claude Code)

The skills work from your Claude Code skills folder (`~/.claude/skills`, or
`$CLAUDE_CONFIG_DIR/skills` when that variable is set). Do not copy them there by hand:
`scripts/install_skills.py` copies them, records what it copied, and tells you later whether the
copy still matches the repo. Run it from the repo folder after every update of the repo (the
Claude Code setup page, [`docs/SETUP/claude-code.md`](../docs/SETUP/claude-code.md), runs the
same commands with the script's full path):

```powershell
py -3.11 scripts\install_skills.py install
py -3.11 scripts\install_skills.py check
```

- **Folders copied by hand** (the setup page once said to) are left alone by `install`, and
  `check` reports them as `NOT OURS`. Take them over once:
  `py -3.11 scripts\install_skills.py install --adopt td-builder-howto --adopt td-network-analysis`.
  The old files are kept in a zip file first.
- **What it installs.** Both skills, `td-builder-howto` and `td-network-analysis`: every
  `Agents/<folder>/SKILL.md` and the files beside it, into a folder named after the skill's
  `name:` (the skill lint, `scripts/skill_lint.py`, makes that name match the folder). Install
  both: `--skill NAME` installs one skill only, for a test. New sessions load the new copy.
- **What it changes in the copy.** A comment after the frontmatter naming the source file, the
  commit and the date. A link that leaves the skill folder would become plain text naming the
  repo path, since the copy has no repo beside it; today no link does (the skill lint fails on
  one), and the how-to skill names `docs/NON_NEGOTIABLES.md` as plain text. Edit the repo file,
  never the copy.
- **Its record.** `.td-builder-skills.json` in the skills folder lists each skill it installed,
  the files, the commit, and a hash per file.
- **Only its own skills.** It never touches a folder it did not install: such folders are listed
  and left alone. `--adopt NAME` takes one over on purpose, for example a copy made by hand
  before this script existed. A copy edited after the install is left alone too, unless you add
  `--force`. Both keep the old files first, as a zip file in `.td-builder-skills-backups/`. On
  `--adopt`, the folder's files that the repo does not have are then removed (they stay in the
  zip), and the output names them.
- **A skill of several files.** `SKILL.md` is written last, and files the repo no longer has are
  removed after it, so a copy whose install stops part-way still has its old `SKILL.md`; run
  `install` again once the cause is fixed.
- **`check`** writes nothing. It reports a copy edited after the install, files gone from the
  copy, the repo changed since the install, skills no longer in the repo, an installed
  `SKILL.md` that links a file the folder does not have (a `SKILL.md` copied alone), and a
  skill's folder it did not install (`NOT OURS`, with the repo's files it lacks and the files it
  has that the repo does not). It exits 1 when it finds any of these.
- **Other commands.** `--dry-run` says what `install` or `uninstall` would do and writes
  nothing. `--target FOLDER` uses another skills folder. `install --prune` removes skills it
  installed that the repo no longer has; `uninstall` removes the skills it installed and only
  the files it wrote (the zip files in `.td-builder-skills-backups/` stay).
