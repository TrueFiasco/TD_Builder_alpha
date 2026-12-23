# Does the model read the files the skill's map names? (ticket 123)

23 December 2026. Twelve trials of the skill arm with experts: s02, s04, s06 and s07, three each, on the how-to skill as a core with eight files beside it. Model claude-sonnet-4-6, Claude Code 2.1.354, on the maintainer's Claude subscription. Cost by the CLI's own estimate: **$7.35**. The owner approved twelve trials on 23 December, at an estimate of about 5 to 7 dollars. The stop at 8 dollars was set by the orchestrating session, not by the owner. The run ended above the approved estimate and below that stop.

## The answers

- **Does the model open the file its task calls for before it builds? Yes, every time.** 24 of 24 expected reads happened, all on turn 2, right after the skill loaded on turn 1. The first build came on turn 5 at the earliest. No skill file was read without being expected, and no read of a skill file failed.
- **Does a task cost less? No.** The average trial cost $0.61, against $0.55 in round 2. One trial of $1.67 makes the difference; without the dearest trial of each round it is $0.52 against $0.50.
- **Does the model still fetch the GLSL expert once it has `glsl.md`? Yes, in 5 of 6 GLSL trials.** It reads both.

## Reads per file

| File | Trials that called for it | Read | Before the first build | Missed | Read though not called for |
|---|---|---|---|---|---|
| `offline.md` | 12 | 12 | 12 | 0 | 0 |
| `glsl.md` | 6 (s06, s07) | 6 | 6 | 0 | 0 |
| `pops-and-rendering.md` | 6 (s04, s07) | 6 | 6 | 0 | 0 |
| `live.md`, `layout.md`, `python.md`, `ui.md`, `errors-and-symptoms.md` | 0 | 0 | 0 | 0 | 0 |

Five files were opened by nobody. No task called for them: all four are offline builds, and no call failed in a way that sent the model to the symptoms file. This says nothing about whether they are read when a task needs them.

## Verdicts and cost beside round 2

Round 2 ran the same arm with the one-file skill (`ticket31-ab-round-2.md`).

| Scenario | Verdicts, round 2 | Verdicts, now | Median cost, round 2 | Median cost, now | Median turns, round 2 | Median turns, now |
|---|---|---|---|---|---|---|
| s02 TOP feedback | 2 PASS, 1 FAIL | 2 PASS, 1 FAIL | $0.33 | $0.36 | 11 | 14 |
| s04 instancing | 3 FAIL | 3 PASS | $0.48 | $0.49 | 14 | 16 |
| s06 GLSL TOP | 3 PASS | 3 PASS | $0.45 | $0.45 | 14 | 14 |
| s07 GLSL POP | 2 PASS, 1 ERROR | 3 PASS | $0.87 | $0.94 | 27 | 34 |
| All twelve | 7 PASS, 4 FAIL, 1 ERROR | 11 PASS, 1 FAIL | $6.65 in total | $7.35 in total | | |

- **The better verdicts are not evidence for the new skill.** All three s04 failures of round 2 had one cause: the design described `geo1` twice and the builder lost part of it. The builder has kept both since #158. In this run one of the three s04 designs (trial 3) describes `geo1` twice again, and passes. The builder changed in a second way too: a parameter a design leaves out now starts where a new operator starts (#192).
- **The one FAIL (s02, trial 1)** is the model's: it wired feedback, level, composite where the task asks for feedback, composite, level. The build holds what the design said.
- **The eval does not check that a shader compiles.** Opened afterwards, all six GLSL builds do; see "What the stored builds hold".

## What the stored builds hold

**All six GLSL builds compile.** They were loaded one at a time into TouchDesigner 2025.33550 on 23 December 2026, after the run and without a model.

| Build | Verdict in the run | Shader | First compiler error | Warnings |
|---|---|---|---|---|
| s06, trials 1, 2 and 3 | PASS | compiled | none | none |
| s07, trials 1, 2 and 3 | PASS | compiled | none | none |

- **On s07 that is 3 of 3, against 4 of 11 in round 2** (1 of 2 in the same arm). By luck alone it would come up about 1 time in 10.
- **There is a likely reason, and it is the GLSL expert, not the new skill files.** Round 2's shaders failed on five facts about GLSL POPs: `P` is a `vec3`, there is no `TDTime`, the point count is `TDNumElements()`, `local_size` is already set, and a new attribute has to be created. #166 added or corrected them in the expert's text between the rounds. All three trials read them there before they built, and all five stand in the first of its three parts. None of the skill's nine files held them. That this made the difference is likely, not tested.
- **Every operator loaded as its own type,** with no warning on the container and no error on the shader.
- **Compiling is all that was read.** Whether the picture or the motion is what the task asks for was not looked at.

**No stored build names an operator by a word the knowledge base does not have.** Until #168, a design that gave a type as TouchDesigner's type name and no family (`geometryCOMP` without `"family": "COMP"`) got a word TouchDesigner does not know (`COMP:geometry` for `COMP:geo`). Such an operator loads as an empty Base COMP, with no error on it. Both runs used a builder from before that fix. So on 23 December 2026 all their stored builds were expanded, and the word of each of their 389 operators was compared with the 647 build words of KB 0.2.2, which both runs used.

| Builds with an unknown word | s02 | s04 | s06 | s07 |
|---|---|---|---|---|
| Round 2, no guidance | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 3 |
| Round 2, pasted text | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 3 |
| Round 2, skill | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 3 |
| Round 2, skill and experts | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 2 |
| This run, skill and experts | 0 of 3 | 0 of 3 | 0 of 3 | 0 of 3 |

- **No verdict changes, here or in round 2.** Every s04 build booked PASS holds its Geometry COMP as `COMP:geo`. The trial missing from the table is round 2's ERROR, which built nothing.
- **Why there is none:** 25 operators in these designs are given by type name, and each one has its family beside it.
- **The seven s04 failures of round 2 are another fault.** They hold `geo1` as `COMP:container`, a word TouchDesigner knows, and were booked FAIL.
- **The scan can find one:** `COMP:geometry`, put into a copy of an s04 build and collapsed again, was reported.

## Where the saving went

| Average per trial | Round 2 | Now | Effect on cost |
|---|---|---|---|
| Tokens written to the cache | 46,700 | 51,900 | +$0.03 |
| Tokens read from the cache | 396,600 | 343,500 | -$0.02 |
| Tokens the model wrote | 10,300 | 13,200 | +$0.04 |
| Characters of expert text fetched | 22,800 | 34,000 | (in the first row) |

- **The core is smaller, and expert text filled the space.** The GLSL expert's text grew from 46,100 to 61,600 characters when its whole expertise file was included (ticket 118), and all three s07 trials read all of it. `network_builder` was fetched in 5 trials, against 1 in round 2.
- **One s07 trial wrote 44,800 tokens,** two to three times its siblings, and took twelve minutes. It is the $1.67 trial.

## The experts

| Scenario | Trials that fetched the GLSL expert | How much of it | Trials that fetched `network_builder` |
|---|---|---|---|
| s02 | 0 of 3 | | 1 (part 1 of 2) |
| s04 | 0 of 3 | | 3 (both parts) |
| s06 | 2 of 3 | part 1 of 3, both times | 1 (part 1 of 2) |
| s07 | 3 of 3 | all three parts | 0 |

A three-part text is read to the end on the GLSL POP and not on the simpler GLSL TOP. The one s06 trial that fetched no expert passed, and was the cheapest of the three ($0.38). That is one trial.

## Recommendation

1. **Go on with the shape.** The question it rests on is answered for offline work. No row of the map needs rewording: no file was missed.
2. **Narrow two lines of the experts table, not the map.** `td_glsl_expert`: for a new GLSL POP or compute shader, or when `glsl.md` does not answer the question; not for a small pixel shader. `network_builder`: its row says "more than a few ops", and it was fetched for designs of three to five operators. That is where a trial's cost can still fall. It is a proposal; no arm has tested it.
3. **Tell the owner that the cost did not fall.** What remains as the reason for the shape is that the whole core comes back after a context compaction.

## What this run cannot show

- **Live work.** Most of the skill's text is about an open project, and no scenario covers it.
- **A context compaction.** The trials are too short.
- **Whether the shaders look right.** They compile; nobody looked at the result.
- **A session that can read the guide pages.** The GLSL expert tells the model to read TouchDesigner's own page on GLSL, under `KB/wiki_supplemental/`. The harness denies every read of the KB folder, so all four trials that tried were refused, and went on without it. Round 2's expert arm had the same in 5 of 12 trials, so the two rounds compare fairly. A user's session is not refused.
- **Small differences.** With three trials a cell, only a large effect is visible.

## How it was run

- `run_agent_eval.py --lane model --config skills --skill-dir Agents/td-builder-howto` with the four scenarios, `--k 3 --no-escalation --no-stage --spend-cap 6.5`. `preflight.py` had passed with all nine files read.
- **A neutral commit.** Claude Code shows every trial the branch name and the last commit subjects, and `main`'s included "s04 also calls for pops-and-rendering.md". The run therefore used a local commit with exactly the files of `074285d3` and no history. A free check showed that nothing of the old subjects reached a trial.
- **No TouchDesigner.** An offline trial gets no bridge address and no bridge token, and the offline server does not load the bridge client.
- **The spend cap** was crossed by the last trial, so no trial was lost. The margin was thinner than planned: with $6.50 already spent, a trial of $1.67 would have ended at $8.17. The next run needs a cap at least two dollars below its limit.
- No baseline record changed.
