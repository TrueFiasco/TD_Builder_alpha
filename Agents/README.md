# Agents — experts, expertise, skills

This folder is the canonical home for TD Builder's agent-facing knowledge. The offline MCP server
reads `experts/` and `expertise/` directly from here (via `TD_BUILDER_ROOT`/this folder).

| Path | What it is | Used by |
|---|---|---|
| `experts/` | 6 expert prompt sets (`td_designer`, `network_builder`, `td_glsl_expert`, `td_python_expert`, `ui_expert`, `critic`). Each has `build.md` / `plan.md` / `self_improve.md`. | the `get_expert_prompt` tool — an LLM loads an expert's prompt to apply its TD knowledge |
| `expertise/` | Hand-curated YAML "working memory" (known problems, network patterns, GLSL/Python templates, build rules). | `get_expert_prompt` adds the files an expert's `config.yaml` lists under `expertise_inputs` to its prompt: 10 of the 11. `td_build_project` also reads `td_network_building.yaml`, and the KB build reads `palette_semantic_catalog.yaml`. Eight files nothing used were quarantined on 2026-12-18 (`quarantine/README.md`); `tests/unit/test_expert_guidance_reachable.py` fails on a new one. |
| `td-builder-howto/` | The `SKILL.md` how-to skill. | Claude Code / skill-aware clients |
| `td_network_analysis/` | A skill for analyzing existing TD networks. | Claude Code / skill-aware clients |
| `Strategies/` | Notes on rules/enforcement for using the experts well (with and without orchestration). | humans + prompt authors |

## How to use the experts
There is no automatic multi-agent runner in this release. Instead, an LLM calls
`get_expert_prompt(expert_name="td_glsl_expert")` to fetch that expert's full instructions, then
applies them while using the build/validate tools. This keeps everything **key-free** — the
"experts" are prompts, not API-spawned sub-agents.

> The GLSL expert is `experts/td_glsl_expert/`.
