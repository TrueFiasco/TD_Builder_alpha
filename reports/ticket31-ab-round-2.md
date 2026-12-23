# Ticket 31: the skills A/B, round 2

23 December 2026. 48 trials: four ways of giving the guidance, four scenarios, three trials each.

## The answer

**Recommendation: the hybrid, built as one listed skill.** A short core skill, the domain detail in 4 to 6 files inside that skill's own folder, and the experts kept. The reasons are cost and how Claude Code lists skills. They are not the pass counts: those do not separate the four arms.

**Fix the builder first.** 11 of the 12 failed trials have the same kind of cause, and it is not the guidance. The design named the right part, `td_build_project` dropped it without a word and answered SUCCESS, and `td_validate` answered valid. That fix is worth more than any change of shape.

Spent: **$20.98 of the $24 cap.** All 48 trials ran, no cap was reached, nothing was rerun. One trial ended in ERROR.

## Results

Passes out of 3, with round 1's single trial (18 December) in brackets.

| Arm | s02 feedback | s04 instancing | s06 GLSL TOP | s07 GLSL POP | Passed | Cost | Median turns |
|---|---|---|---|---|---|---|---|
| No guidance | 3 (pass) | 1 (fail) | 2 (pass) | 3 (fail) | 9 of 12 | $3.35 ($1.15) | 12 (8) |
| Pasted text | 3 (pass) | 3 (pass) | 3 (pass) | 0 (pass) | 9 of 12 | $4.61 ($1.36) | 12 (15) |
| Skill | 3 (pass) | 1 (pass) | 3 (pass) | 3 (pass) | 10 of 12 | $6.38 ($2.64) | 14 (16) |
| Skill and experts | 2 (pass) | 0 (pass) | 3 (pass) | 2, and 1 ERROR (pass) | 7 of 11 | $6.65 ($2.06) | 14 (12.5) |

- The ERROR trial is left out of its arm's pass count and median turns. Its $0.87 is in the cost.
- Costs are the list-price figures the `claude` command reports. The trials ran on the subscription login.
- The rounds should not be added together: the skill text, the experts, the server and the Claude Code version all changed in between.

## What decided the failures

The builder loses a part in two cases, and reports success in both:

1. **A component described twice.** The design lists `geo1` as a Geometry COMP with its instancing parameters, and also has a `containers` entry named `geo1` for what goes inside. The entry gives no type, so the builder writes a plain Container over the Geometry COMP. The instancing parameters and the material are gone.
2. **Shader text next to a link parameter.** The design gives the shader inline and also sets `computedat` or `pixeldat`. The builder then skips making the shader DAT and throws the text away.

I rebuilt every stored design offline, with no model:

- The rebuilt file got the same score as the trial in 47 of 47 trials that built something.
- Changing only the field at fault turned all 11 failures into passes.
- With that change the arms would stand at 12 of 12, 12 of 12, 12 of 12 and 10 of 11. This is the same designs repaired, not new trials.
- The builder of round 1, today's `main` (`cbcc6513`) and pull request 148 all lose the same parts. Round 1's s04 failure has this cause too.

**Looking at the built file is what saved a trial.** 14 trials hit one of the two losses on their first build. Three of them opened the result with `expand_toe_file`, saw the missing part and rebuilt; all three passed. The other 11 did not look, and all 11 failed. The skill never mentions `expand_toe_file`. The pasted text mentions it only for when the user asks.

## Each failed trial

| Trial | What went wrong |
|---|---|
| No guidance, s04, trial 2 | `geo1` described twice; written as a plain Container |
| No guidance, s04, trial 3 | Same |
| No guidance, s06, trial 3 | Inline pixel shader plus `pixeldat`; shader text dropped |
| Pasted, s07, trial 1 | Inline compute shader plus `computedat`; shader text dropped |
| Pasted, s07, trial 2 | Same |
| Pasted, s07, trial 3 | Same |
| Skill, s04, trial 1 | `geo1` described twice; written as a plain Container |
| Skill, s04, trial 2 | Same |
| Skill and experts, s04, trial 1 | Same |
| Skill and experts, s04, trial 2 | Same, after reading both parts of the `network_builder` expert's build text |
| Skill and experts, s04, trial 3 | Same |
| Skill and experts, s02, trial 1 | Drove the Level TOP's `brightness2`; the check wants `brightness1`. Both are real brightness parameters and the prompt only says "brightness", so the check is arguably too strict |
| Skill and experts, s07, trial 1 (ERROR) | The td-builder server did not connect in time. The trial had no tools and built nothing. Not a result about the guidance |

## Skill and expert use

- **Skill loading:** on turn 1 in all 24 skill trials, and in all 8 of round 1.
- **Experts:** fetched in 6 of the 11 trials that had a working server. Every fetch took both parts of the expert's build text, between turns 3 and 6, before the first build.

| Scenario | Trials that fetched an expert | Which |
|---|---|---|
| s06 GLSL TOP | 3 of 3 | `td_glsl_expert`, build, parts 1 and 2 of 2 |
| s07 GLSL POP | 2 of 2 | `td_glsl_expert`, build, parts 1 and 2 of 2 |
| s04 instancing | 1 of 3 | `network_builder`, build, parts 1 and 2 of 2 |
| s02 feedback | 0 of 3 | none |

In round 1 one trial of four fetched an expert, and only its first part.

## Which differences are real

**Not carried by these numbers:**

- **Passes per arm.** 9, 9 and 10 of 12, and 7 of 11. The widest gap (10 of 12 against 7 of 11) comes up by chance about 4 times in 10. Telling 75 % from 90 % reliably takes about 100 trials per arm.
- **Any single cell.** With three trials, 3 of 3 against 2 of 3 is no difference. 3 of 3 against 1 of 3 comes up by chance 4 times in 10, and even 3 of 3 against 0 of 3 comes up 1 time in 10.
- **Pasted text on s07, 0 of 3 against 8 of 8 in the other arms.** This is the most striking cell. All three trials set `computedat` themselves, which no other trial with an inline shader did on s07. But nothing in the pasted text tells the model to, the same cell passed in round 1, and I picked it out after seeing 16 cells. Treat it as a hint.
- **Experts against no experts.** No difference in passes, turns or cost ($0.03 a trial).

**Carried by these numbers:**

- **The skill costs more than no guidance.** On average $0.25 more per trial, $0.28 with experts, which is about double. On s02, s04 and s06 every skill trial cost more than every trial without guidance. The chance of that by luck is below 1 in 1,000.
- **It also takes about four more turns** per trial than no guidance.
- Pasted text falls between the two on cost, but its gap to either side is not firm.

## What this says about the three shapes

No arm tested a split or a hybrid. The round tested one long skill, with and without experts, against pasted text and nothing.

| Shape | What the result says | What it cannot say |
|---|---|---|
| **One skill** | Loading works: 32 of 32 over both rounds. It roughly doubles the cost of these tasks with no measured gain in passes. | Whether it earns that cost on live work, which much of its text is about |
| **Many small skills** | There is no loading problem left for a split to solve. A free check speaks against it: on Sonnet 4.6, Claude Code's list has room for the descriptions of only three of our skills. From the fourth on, some are listed by name only. On Opus 5.6 all twelve kept theirs. | How often the model would pick the right small skill |
| **Hybrid** | The habit it relies on is there when the subject is obvious: the GLSL expert was fetched in 5 of 5 GLSL trials. It is weak otherwise (1 of 3 and 0 of 3). | Whether a short core keeps what the long skill gives, and how much it saves |

Three limits apply to all of it:

- **Offline only.** All four scenarios are offline builds. Nothing here measures the live bridge.
- **Shaders are not compiled.** A pass means the right text is in the file. Two of the three passing skill trials on s07 use names (`TDTime`, `TDNumPts`) that appear nowhere in our knowledge base, so those shaders may not compile. No other GLSL trial did this. I did not test them, because TouchDesigner was not to be started.
- **Too easy.** With the builder repaired, almost every trial passes, with or without guidance. These four scenarios cannot choose a shape.

## Recommendation

1. **Fix the two losses in the builder**, and make `td_validate` refuse or report the same designs. I found no ticket for either.
2. **Add one rule to the skill:** after a build, open the file with `expand_toe_file` and check that every operator and shader is there. It worked 3 times out of 3.
3. **Then take the hybrid shape as one listed skill.** One skill keeps the loading that works. A short core cuts the cost every task pays today. Detail kept in files inside the skill avoids the list limit, which 4 to 6 separate domain skills would exceed on Sonnet 4.6. Name each file by its subject, since that is when the model fetches.
4. **Do not repeat this A/B on these scenarios.** To measure the shape, first add scenarios that compile the shader and that use the live bridge. Any such round needs a new yes from the owner.

If the work of a hybrid is not wanted now, keeping the one skill is safe: nothing in this round shows it doing harm beyond its cost. The split is the one shape I advise against.

## How the round was run

- Commit under test: `76b8721c` (`main` at `8b857dcc` plus the isolation fix of pull request 138). All 48 trials record the same commit, server, tools and knowledge base.
- Model `claude-sonnet-4-6`, Claude Code 2.1.354, subscription login, no API key. No memory, no plugins except Claude Code's own.
- One trial at a time, 02:46 to about 05:00. A free check of all four arms was clean before the start.
- Total for both rounds: $28.19 ($7.21 and $20.98).
- The trial records are in `eval/agent_eval/runs/ab2-*` on the machine that ran them. That folder is not in git.

## Added later the same day

- The two losses in the builder are now ticket 78.
- The follow-ups are in [ticket80-eval-follow-ups.md](ticket80-eval-follow-ups.md): the server gets two minutes to start, the `brightness2` check waits for ticket 32's recording, and there are drafts for a scenario that compiles the shader and one that uses the live bridge.
- The shaders of s06 and s07 have now been compiled in TouchDesigner: 13 of the 19 builds booked PASS compile and 6 do not, with no difference between the arms. `TDTime` and `TDNumPts` do not exist ([details](ticket80-eval-follow-ups.md#5-do-round-2s-shaders-compile)).
- All 48 trials also inherited about fifteen variables from the desktop app. A free check found that they did not change what the model was sent.
