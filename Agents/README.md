# Agents — experts, expertise, skills

This folder is the canonical home for TD Builder's agent-facing knowledge. The offline MCP server
reads `experts/` and `expertise/` directly from here (via `TD_BUILDER_ROOT`/this folder).

| Path | What it is | Used by |
|---|---|---|
| `experts/` | 6 expert prompt sets (`td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`, `critic`). Each has `build.md` / `plan.md` / `self_improve.md`. | the `get_expert_prompt` tool — an LLM loads an expert's prompt to apply its TD knowledge |
| `expertise/` | Hand-curated YAML "working memory" (known problems, network patterns, GLSL/Python templates, build rules). | `get_expert_prompt` adds the files an expert's `config.yaml` lists under `expertise_inputs` to its prompt: 10 of the 11. `td_build_project` also reads `td_network_building.yaml`, and the KB build reads `palette_semantic_catalog.yaml`. Eight files nothing used were quarantined on 2026-12-18 (`quarantine/README.md`); `tests/unit/test_expert_guidance_reachable.py` fails on a new one. |
| `td-builder-howto/` | The `SKILL.md` how-to skill, and `reference.md` beside it: worked scripts the skill links to (installed with it). | Claude Code / skill-aware clients |
| `td-network-analysis/` | A short `SKILL.md` for one job: reading a `.toe`/`.tox` the agent did not build and explaining it, with the offline tools (`expand_toe_file` and the KB lookups). | Claude Code / skill-aware clients |
| `Strategies/` | Notes on rules/enforcement for using the experts well (with and without orchestration). | humans + prompt authors |

## How to use the experts
There is no automatic multi-agent runner in this release. Instead, an LLM calls
`get_expert_prompt(expert_name="td_glsl_expert")` to fetch that expert's full instructions, then
applies them while using the build/validate tools. This keeps everything **key-free** — the
"experts" are prompts, not API-spawned sub-agents.

> The GLSL expert is `experts/td_glsl_expert/`.

## Installing the skills (Claude Code)

The skills work from your Claude Code skills folder (`~/.claude/skills`). Do not copy them
there by hand: `scripts/install_skills.py` copies them, records what it copied, and tells you
later whether the copy still matches the repo. Run it from the repo folder after every update
of the repo:

```powershell
py -3.11 scripts\install_skills.py install --dry-run
py -3.11 scripts\install_skills.py install
py -3.11 scripts\install_skills.py check
```

- **What it installs.** Both skills, `td-builder-howto` and `td-network-analysis`: every
  `Agents/<folder>/SKILL.md` and the files beside it, into a folder named after the skill's
  `name:` (the skill lint, `scripts/skill_lint.py`, makes that name match the folder). Install
  both: `--skill NAME` installs one skill only, for a test. New sessions load the new copy.
- **What it changes in the copy.** A comment after the frontmatter naming the source file, the
  commit and the date; and links that leave the skill folder (such as the one to
  `docs/NON_NEGOTIABLES.md`) become plain text naming the repo path, since the copy has no repo
  beside it. Edit the repo file, never the copy.
- **Its record.** `.td-builder-skills.json` in the skills folder lists each skill it installed,
  the files, the commit, and a hash per file.
- **Only its own skills.** It never touches a folder it did not install: such folders are listed
  and left alone. `--adopt NAME` takes one over on purpose, for example a copy made by hand
  before this script existed. A copy edited after the install is left alone too, unless you add
  `--force`. Both keep the old files first, as a zip file in `.td-builder-skills-backups/`.
- **`check`** writes nothing. It reports a copy edited after the install, files gone from the
  copy, the repo changed since the install, and skills no longer in the repo. It exits 1 when it
  finds any of these.
- **Other commands.** `--target FOLDER` uses another skills folder (by default
  `$CLAUDE_CONFIG_DIR/skills` when that variable is set). `install --prune` removes skills it
  installed that the repo no longer has; `uninstall` removes the skills it installed and only
  the files it wrote.
