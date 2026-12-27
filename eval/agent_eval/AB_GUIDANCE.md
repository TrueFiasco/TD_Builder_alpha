# A/B of guidance delivery (model lane)

The question: does an agent take up TD Builder's guidance, and does it help? The
planned restructure (a small core skill plus domain skills, see the TDMCP
comparison of 2026-12-18, section 8) changes *how* guidance arrives, so it can
only be judged by an eval that sees how guidance arrives. Until 2026-12-18 the
model lane could not: it blocked the Skill tool and either pasted
`guidance.md` into the system prompt (`--config guided`) or gave nothing
(`--config bare`).

This page covers the arms, the command for each, what each arm's model sees,
what every trial records, and what it costs.

## The arms

Each arm adds one thing to the one before it, so a difference between two
neighbours has one cause.

| Arm | What the model gets | Flags |
|---|---|---|
| **none** | the scenario prompt and the 17 other td-builder tools; no guidance text, no skill, no expert tool | `--config bare --no-experts` |
| **pasted** | `guidance.md` appended to the system prompt | `--config guided --no-experts` |
| **skill** | the skill folders installed as the trial's project skills; the Skill tool to load them; Read for their files; nothing pasted | `--config skills --skill-dir Agents/td-builder-howto --no-experts` |
| **skill + experts** | the skill arm plus `get_expert_prompt` | `--config skills --skill-dir Agents/td-builder-howto` |

Two more cells exist and stay comparable with history: `--config guided` with
the expert tool on is **today's gate arm** (the arm `baseline.json` was
captured with), and `--config bare` alone is "none + experts".

`--skill-dir` names a skill folder with a `SKILL.md`; the folder is copied
whole (minus `.git` and `__pycache__`) to `.claude/skills/<folder name>/`.

- **One folder** (today's layout, since ticket 112):
  `--skill-dir Agents/td-builder-howto`. Loading the skill puts its `SKILL.md`
  in front of the model, a short core with a map; the files beside it arrive
  only when the model reads them. Which ones it read, and when, is what
  "Which files were read" below counts. To try another text or split of the
  same skill, put it in a folder of the same name (`candidates/a/td-builder-howto`),
  so its files are counted under the same names.
- **Several skills**: the flag is repeatable, for example
  `--skill-dir candidates/core --skill-dir candidates/glsl`. Each is a skill of
  its own in the model's skill list, with its own description.

A skill that points to its own files by relative path works: the model gets
Read for the skill folders. It gets no Glob, Grep or Bash, so a skill must name
its files rather than ask the model to look around.

### Commands

First, free: check what each arm's model would see on the Claude Code you
have now (no model, see "What each arm's model sees"). Exit 0 means nothing
outside the arm reaches the model and, in the skill arm, that the model can
read every Markdown file of each skill under test (one scripted Read per file;
a refused or missing one is named, with Claude Code's answer):

```powershell
py -3.11 eval/agent_eval/preflight.py --config skills --skill-dir Agents/td-builder-howto
```

Run each arm with its own `--run-id` so the rows can be told apart, with
`--no-escalation` (a FAIL would otherwise trigger two reruns) and a
`--spend-cap`. From the repository root:

```powershell
py -3.11 eval/agent_eval/run_agent_eval.py --lane model --config bare --no-experts --scenario s02_top_feedback --scenario s04_instancing --scenario s06_glsl_top --scenario s07_glsl_pop --no-escalation --spend-cap 3 --run-id ab-none-1
```

```powershell
py -3.11 eval/agent_eval/run_agent_eval.py --lane model --config guided --no-experts --scenario s02_top_feedback --scenario s04_instancing --scenario s06_glsl_top --scenario s07_glsl_pop --no-escalation --spend-cap 3 --run-id ab-pasted-1
```

```powershell
py -3.11 eval/agent_eval/run_agent_eval.py --lane model --config skills --skill-dir Agents/td-builder-howto --no-experts --scenario s02_top_feedback --scenario s04_instancing --scenario s06_glsl_top --scenario s07_glsl_pop --no-escalation --spend-cap 3 --run-id ab-skill-1
```

```powershell
py -3.11 eval/agent_eval/run_agent_eval.py --lane model --config skills --skill-dir Agents/td-builder-howto --scenario s02_top_feedback --scenario s04_instancing --scenario s06_glsl_top --scenario s07_glsl_pop --no-escalation --spend-cap 3 --run-id ab-skillx-1
```

Then count them:

```powershell
py -3.11 eval/agent_eval/ab_report.py ab-none-1 ab-pasted-1 ab-skill-1 ab-skillx-1 --by-scenario
```

The scenarios above are the four that were aspirational in the July baseline
(pass rates 0.6 to 0.8; the 0.3.0 capture has s04, s06 and s07 at 5/5), where
guidance had room to matter; the gate scenarios of that baseline already passed
5/5 with pasted guidance, so pass/fail could not separate the arms there. Add
`--k 3` for three trials per scenario (three times the cost).

Refused on purpose: the arm flags with `--lane replay` (no model there) and
with `--capture-baseline` (`baseline.json` is the gate arm's yardstick and a
capture overwrites it). A/B results live in `runs/` only.

## What each arm's model sees

Checked on 2026-12-18 with CLI 2.1.283 by running the harness's own command
against a local stand-in for the API, with a fake key, a scripted stand-in
model and no real model: the request the CLI would send was recorded, and the
CLI then really executed the scripted Skill, Read, Write and expert calls.
`preflight.py` is that check, kept: it runs the arm's real command against
the stand-in and reports what reached the model. Run it again after any
Claude Code update (2.1.81 to 2.1.283 is how auto-memory slipped in). The same
stand-in, driving the real harness end to end on s01 (real CLI, real MCP
server, real build and scorer), passed in both the skill arm and today's gate
arm.

- **Every arm: auto-memory is off.** Before this change every trial's first
  message carried the maintainer's whole `MEMORY.md` for this repository
  (project notes and TouchDesigner gotchas, under "these instructions OVERRIDE
  any default behavior"), because Claude Code keys auto-memory to the git
  repository and trials run inside it. The 2.1.81 CLI that captured
  the July `baseline.json` (last at `8d1d4ec7`) had no auto-memory; the runs on 2.1.283 (17 Dec) had it. The
  runner now sets `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, and the scorer books
  ERROR for any trial whose transcript still reports an auto-memory path.
- **Every arm: no user settings** (ticket 67; CLI 2.1.354, 2026-12-23). Only
  the skill arm passed `--setting-sources project`, so the guided and bare
  arms loaded the user's `settings.json`. With their old command, hooks in a
  stand-in user config (`CLAUDE_CONFIG_DIR` pointed at a temporary folder)
  ran on all five events of a one-call trial (SessionStart, UserPromptSubmit,
  PreToolUse, PostToolUse, Stop) and their output reached the model's
  requests; with the maintainer's real config, the enabled plugin and a
  claude.ai-synced plugin loaded. Every arm now passes the flag: no user hooks,
  plugins or model settings, no synced plugins. `preflight.py` checks this on
  every run (the init event's plugin list, `--include-hook-events`, and a
  second run with the stand-in user config). Still loaded in every arm:
  Claude Code's own `@builtin` plugins (seven on 2.1.354), which come with the
  CLI; `cli_version` is in the identity. Baseline captures before this ran the
  guided arm with the maintainer's settings loaded. The identity's
  `setting_sources` field records this (`"project"` from ticket 67); a
  model-lane compare against a run from before it refuses (README,
  "Versioning & identity").
- **The maintainer's own skills never reach today's arms.** Before ticket 67
  the CLI loaded them (`~/.claude/skills`, the enabled plugin, claude.ai-synced
  skills: 60 names in the init event), but without the Skill tool the request
  carried no skill list and no skill text. With project settings only, the
  user skills and plugins no longer load at all.
- **The skill arm sees only the skills under test, plus Claude Code's own
  bundled skills** (debug, simplify, update-config and the like; the list varied
  slightly between runs and is recorded per trial in `skills_offered`). Like every arm, it runs with
  `--setting-sources project`, which drops user skills, user-enabled plugins,
  synced skills and local settings; loading a user skill then fails with
  "Unknown skill". This matters: a user skill beats a project skill of the same
  name, and `td-builder-howto` is normally installed at user level, where the
  installed copy can differ from the repository's.
- **The skill arm's files.** The CLI's working folder is the trial's
  `skills_home/`, which holds only `.claude/skills/`. Read works there and is
  refused anywhere else (the scored `work/` folder, the KB, the repository);
  writing into the skills is refused. One exception needed a rule: when a
  tool answer is too big, Claude Code saves it under its own folder
  (`~/.claude/projects/<project>/<session>/tool-results/`) and lets the session
  Read it with no permission rule, so a skill-arm model could read in full
  what every other arm only sees as a 2 KB preview (one s04 trial of the first
  round tried; it failed only on size). The arm therefore denies Read on
  Claude Code's whole folder (`~/.claude`, or `CLAUDE_CONFIG_DIR`); reproduced
  and checked free with the real CLI, the real td-builder server and the
  stand-in. The scored `work/` folder is where it is
  in every arm, so scoring is unchanged. Before running, every arm checks every
  folder above the trial for `CLAUDE.md`, `AGENTS.md`, `.claude/CLAUDE.md`,
  `.claude/rules` and `.claude/settings.json` (the skill arm also for
  `.claude/skills` and `.claude/commands`), and refuses (ERROR, no model call)
  if one exists; none does today. Until ticket 67 only the skill arm checked.
  A skill-arm runs folder under your home folder is refused for the same
  reason (`~/.claude/skills` is above it).
- **The skill's description must be in the skill list.** Claude Code limits the
  list to about 1 % of the model's context (8,000 characters for the pinned
  model) and, when it is longer, lists some skills by name only, the installed
  ones among them, and says nothing. Claude Code 2.1.354's own skills take about
  7,000. `preflight.py` fails when a skill under test is listed without its
  description, and prints the list's length. Measured the same way on
  2026-12-23 with made-up skills of about 330 characters of description each:
  three fit, a fourth pushes one out; on a model with a 1M context all twelve
  tried fit. Count this in when trying a layout of several skills.
- **Shared by every arm, not guidance:** Claude Code adds the repository's git
  status (branch, last commit subjects) to the first message, because the
  trial runs inside the repository: commit nothing while a round runs.
- **The same from a terminal and from the app.** A trial gets only the
  environment variables on a fixed list (`TRIAL_ENV_KEPT` in
  `run_agent_eval.py`: system names, proxy and certificate names, the names our
  server reads, the CLI's login; a live scenario adds the bridge's address and
  token, `TRIAL_ENV_KEPT_LIVE`) and three the runner sets: auto-memory off, no
  CLI update during a run, and two minutes for the td-builder server to start.
  `preflight.py` prints the names it leaves out; if your machine needs one of
  them, add it to the list. What stays different is what the shell itself sets:
  the values of `PATH`, `PATHEXT` and `PSMODULEPATH`, and `HOME` and `SHELL`
  from Git Bash. It changed no request in either shell.
  - Until 2026-12-23 a trial inherited everything: extra bundled skills, an
    extra instruction paragraph and the account e-mail. On 2.1.354 those extra
    skills pushed `td-builder-howto`'s description out of the list; on 2.1.283,
    in the round of 18 December, it was still there in all eight skill trials.
  - Round 2 (23 December) ran with those dropped by name, and about fifteen
    other names of the app still arrived. They did not change what the model
    was sent: with the stand-in API, every request of a short trial was the same
    from the app, from a freshly started program's environment and with each
    name alone, and so was a 30-call trial with and without
    `DISABLE_MICROCOMPACT`. The one difference was the limit for one API request
    (`API_TIMEOUT_MS`), 900 seconds in place of 600.
- **A trial whose server did not start has no tools and books ERROR.** Claude
  Code waits 30 seconds for an MCP server by default, then starts the model
  without it; this ended one trial of round 2. The runner now gives it two
  minutes. The preflight starts no server, so it cannot see this.

## What every trial records

Every model-lane trial, in any arm, writes `advisory.guidance` into its
`score.json` (and `report.json`). The replay lane writes nothing new.

| Field | Meaning |
|---|---|
| `skills_offered` | skill names the model was shown; `null` when it had no Skill tool |
| `skill_loads` | every Skill call: `skill`, `turn`, `ok`, and `from_trial_skills` (the CLI's "Base directory for this skill" line, checked against the trial's skills folder) |
| `skills_loaded` | distinct skills loaded successfully |
| `first_skill_load_turn` | turn of the first successful load |
| `skill_file_reads` | Read calls inside the skills folder: `file` (`<skill folder>/<path>`, whether the model gave an absolute path or one relative to its working folder), `turn`, `ok`. A relative path that finds no file keeps the name the model typed |
| `other_reads` | Read calls anywhere else (all refused by the CLI; one that returned content books ERROR) |
| `expert_fetches` | every `get_expert_prompt` call: `expert`, `phase`, `part` (tool defaults filled in), `turn`, `ok`, and `parts` (the N of "part k of N"). A call for a file of the how-to skill (`skill_file`, ticket 307) has `expert` null and `skill_file` in place of `phase` |
| `experts_fetched` | distinct expert/phase pairs fetched successfully; a skill file fetched through the tool is not one |
| `first_build_turn` | turn of the first `td_build_project`, to tell guidance read before building from guidance read after |

A turn is one model response (the CLI streams each content block of a response
as its own event under one message id; they count once). `report.json` also
carries `arm` (`config`, `experts`, `skills`, and in the skill arm `skill_files`,
every Markdown file the skills have), and the identity block of a
skill-arm run gains `skills` (folder names) and `skills_hash` (every file of
every skill folder), and `experts: "off"` with `--no-experts`. These are
stamped only when an arm is on, so today's runs and the committed baseline
compare exactly as before; a skill-arm run compared against a run without it,
or with other skill files, refuses like any identity drift.

A skill loaded from outside the trial's skills folder books ERROR (that would
be a user or plugin skill shadowing the one under test). A Skill call in any
other arm is still a tool leak and books ERROR, as before.

## Which files were read

For skill-arm runs `ab_report.py` prints three more tables (with `--json`:
`skill_files`, `failed_skill_file_reads` and `trial_files` in each row). Add
`--by-scenario` to see each file on the tasks that call for it.

**Skill files**: one row per file of the skill, also for a file nobody opened.

| Column | Meaning |
|---|---|
| `n` | trials that gave a verdict (PASS or FAIL) |
| `read` | of those, trials that read the file |
| `early` | of those, trials that read it before their first `td_build_project` call. A read in the same response as the build is not early: the model had not seen the text. In a trial without a build every read is |
| `expected` | trials whose task calls for the file |
| `missed` | expected, and never read |
| `extra` | read, though the task does not call for it |
| `E.read` | ERROR trials that read it. The other columns leave ERROR trials out, so a trial that broke down is never a miss |

`SKILL.md` itself arrives with the Skill call; it has a row only when a trial
also read it with Read.

**Reads that failed**: the names the model tried and did not get. A guessed
name is a file the model expected the skill to have.

**Per trial**: the expected files it read, the expected files it did not read,
what else it read (`glsl.md@6 late` = turn 6, after the first build) and the
experts it fetched.

What a task calls for is in `expected_skill_files.json`, scenario by scenario,
by the rows of the map in the skill's `SKILL.md`. It is advisory: no verdict,
baseline or compare reads it. It is a file of its own because a baseline record
is tied to its scenario's `version`. Three cases are not a miss, and the report
says which it is: a scenario that is not listed ("no expectation"), a run made
before `skill_files` was recorded ("skill's files not recorded", all of round
2), and a skill that has no file of that name. A harness test fails when a
listed file is not in the skill's folder or its map no longer links it, so a
renamed file is changed here in the same pull request. No test sees a map row
that takes in a new subject: whoever widens a row checks this file by hand.

## Cost

The ledger of past runs: the July `baseline.json` (last at `8d1d4ec7`; n=5 per
scenario, guided arm, CLI 2.1.81) gives per-trial medians of $0.17 to $0.67, median $0.26; the 17
baseline scenarios sum to $4.98 per pass. The 17 Dec round (CLI 2.1.283, auto-
memory on) ran 17 scenarios once for $6.50; its trials fit the plan's pricing
exactly with cache writes at $6/M tokens, cache reads $0.30/M and output $15/M
(s08: 23,825 written, 156,433 read, 4,349 out = $0.2552, as reported). Of
the other arms only the smoke trial below exists, so they are priced from the
content they add, at those rates, at about 4 bytes per token (the smoke trial
landed inside its estimate):

| Added to the context | Size | Per trial |
|---|---|---|
| `guidance.md` (pasted) | 4.9 KB, ~1.2k tokens | about $0.01 |
| skill list in the skill arm (bundled skills' descriptions) | ~8 KB, ~2k tokens | about $0.02 |
| `td-builder-howto` once loaded, one file (round 2, before ticket 112) | 41.9K characters, 11,866 tokens measured | about $0.11 |
| `td-builder-howto` once loaded, the core (since ticket 112) | at most 16K characters, ~4.5k tokens | about $0.04 |
| one of the core's files, when read | 1.6K to 12.8K characters, ~0.4k to 3.6k tokens | about $0.01 to $0.03 |
| one expert part (at most 24 KB; experts are 16 to 67 KB, 1 to 3 parts) | ~6k tokens | about $0.05 per part |
| auto-memory, now removed (`MEMORY.md` plus the memory instructions) | ~31 KB, ~8k tokens | saves about $0.07 |

| Arm | Per trial (M = the scenario's guided median) | The four scenarios once (aspirational in the July baseline) |
|---|---|---|
| none | M − $0.01 | ~$1.3 |
| pasted | M | ~$1.3 |
| skill | M + ~$0.10 when the skill is loaded | ~$1.7 |
| skill + experts | skill + ~$0.05 per expert part fetched | ~$1.7 to $2.3 |

Those four (s02, s04, s06, s07) have guided medians, in the July baseline, of $0.27, $0.43, $0.22 and
$0.39. All four arms once: about $6 to $6.6. One full pass of the 17 baseline
scenarios: about $5 to $5.6 for none or pasted, $6.7 to $7.3 for skill, more
with experts. The arms may also change the number of turns, which these
estimates cannot know; that is part of what the A/B measures. Round 2 did
measure it on those four, with the one-file skill of before ticket 112 (12
trials per arm): on average $0.28 a trial for none, $0.38 for pasted, $0.53 for
skill and $0.55 for skill + experts. Its dearest trial cost $1.20.

`--spend-cap` is checked after each trial: the trial that crosses it is the last
one that runs, and the rest are booked ERROR. So set it below your real limit by
the price of one dear trial. A trial cut off at its time limit reports no cost,
and the cap counts it as $0; none of round 2's 48 was.

The costs are the CLI's own estimate (`total_cost_usd`); on a Claude
subscription they count against the plan's usage allowance, not money. Hold
them against whatever share of that allowance model-run tests may use: k=3
costs three rounds.

## Not verified without a real model

- Whether a model, shown the skill list, chooses to load the skill. That is
  the thing the A/B measures; the stand-in model was told to.
- Token counts of the skill and the expert parts (estimated from bytes).
- The CLI's "Base directory for this skill" line is how `from_trial_skills` is
  known. A future CLI that changes or drops it leaves that field out (the
  isolation itself does not depend on it); check it in the first real run.
- One edge, no scenario has it: a scenario opting in Write without Read gets
  an Edit rule for its run folder in the skill arm (Write needs it outside the
  CLI's working folder), and Claude Code lets an Edit rule read too, so a Read
  of the run folder would succeed and book ERROR.

## A first smoke trial

One trial of the skill arm with experts, on s01 (simple, 5/5 in the
baseline), about $0.40 (range $0.30 to $0.55):

```powershell
py -3.11 eval/agent_eval/run_agent_eval.py --lane model --config skills --skill-dir Agents/td-builder-howto --scenario s01_chop_chain --no-escalation --spend-cap 1 --run-id smoke-skill-1
```

Check in `runs/smoke-skill-1/s01_chop_chain/`: `meta.json` lists the skill and
the `skills_home` cwd; `score.json` `advisory.guidance` shows `skills_offered`
with `td-builder-howto` and no maintainer skills, and, if the model loaded it,
`from_trial_skills: true`.

**Result, 2026-12-18** (claude-sonnet-4-6, CLI 2.1.283, one trial; a first
data point, not a measurement): PASS, $0.45, 15 turns, 91 s.

- The model loaded `td-builder-howto` as its very first action (turn 1), from
  the trial's own folder (`from_trial_skills: true`), before ToolSearch or any
  KB lookup.
- It fetched one expert, `network_builder/build`, and read part 1 of 3 only,
  though the answer tells it to read every part.
- Six KB lookups, then `td_validate`, then `td_build_project` (turn 9);
  KB-first ratio 0.75.
- Isolation held: the init event shows no auto-memory, only Claude Code's own
  plugins, and Read, Skill and ToolSearch as the only built-ins.
- Cost: 48,283 tokens written to the cache ($0.29), 288,971 read ($0.09),
  4,743 out ($0.07). The writes are about twice a guided trial's, the skill
  (about 40K characters) and the expert part being in the context; s01's
  guided median is $0.29, so this arm added about $0.15 here.
