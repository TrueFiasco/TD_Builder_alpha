# Ticket 80: follow-ups of the skills A/B, round 2

23 December 2026. No model was run for any of this. Checks marked "free" used the real `claude` command against a stand-in on this machine that plays scripted answers.

## In short

| Item | Result |
|---|---|
| Variables of the desktop app reaching a trial | **Fixed.** A trial now gets only the names on a fixed list |
| The trial whose server did not start | **Cause found and fixed.** The server now has two minutes to start, not 30 seconds |
| A trial without tools counted as the model's failure | **Fixed.** Found while testing the item above |
| s02 wants `brightness1` and refuses `brightness2` | **Should accept both.** Waits for ticket 32's recording |
| Two new kinds of scenario | **Drafts below**, for the owner to approve later |
| Do round 2's shaders compile? | **Tested later the same day.** 13 of the 19 builds booked PASS compile, 6 do not. The arms do not differ ([section 5](#5-do-round-2s-shaders-compile)) |

## 1. What a trial inherits

The review counted six variables of the desktop app that still reached a trial. Compared with a freshly started program, it was about fifteen, plus any key another program keeps in the environment. The old code listed names to drop, so each new one passed.

The list is now the other way round: `TRIAL_ENV_KEPT` in `run_agent_eval.py` names what a trial needs, and everything else is dropped. The preflight prints the names it leaves out.

**Corrected later (ticket 98).** The first list also kept whole families of names, such as `HF_*` and `TD_*`, so `HF_TOKEN` and the bridge's token still reached every trial. The list now holds exact names, and only a trial with live tools gets the bridge's token.

**Round 2 is not affected.** Free check: every request was the same from the app and from a freshly started program, and with each of the names alone. A 30-call trial was the same with and without `DISABLE_MICROCOMPACT`. The one difference was the time limit for a single request, 900 seconds in place of 600.

## 2. The trial that ended in ERROR

**What happened.** Claude Code gives a tool server 30 seconds to start. In this trial it gave up after that and started the model with no tools. The trial then ran 31 turns and cost $0.87. The other 47 trials took 4 to 16 seconds to start. Why this one start was slow is not known.

**Could the preflight have caught it? No.** It starts no server. Even with one it would have seen a normal start: the three trials before this one connected, and so did the 44 after it.

**Should the harness retry such a trial? No, not as it works now.**

- The cause is removed. Free check through the real harness, with a server made to need 35 seconds: no tools before the change, a passing trial after it.
- The harness only sees the missing server when the trial is over and paid for.
- With a server that is really broken, a retry would pay for every trial twice.

If it happens again, the better change is to stop the trial at its first line of output, which already names the failed server, and start it once more. That costs almost nothing, but the runner must then read the output while the trial runs. I left it out because the cause is gone.

**A second fault, found on the way.** If the model calls one of our tools by name when the server is missing, Claude Code itself answers "No such tool available". The scorer took that as proof that the server was there and booked FAIL, the model's fault. It now books ERROR. No trial of round 2 was affected: all 48 score the same as before.

## 3. The s02 brightness check

**Decision: the check should accept `brightness1` or `brightness2`.** The prompt says "drive level1's brightness from it with a Python expression". The Level TOP has two brightness parameters, one before and one after its range adjustments, and the prompt does not say which. What the scenario tests is an expression that reads `lfo1`, and both show that.

**Not changed here.** Editing a scenario means a new version number and a new recording of it (`README.md`, "Edit a scenario"). For ticket 32's recording:

1. In `s02_top_feedback.json`, set `version` to 2 and replace `"param": "brightness1"` with `"param_any": ["brightness1", "brightness2"]`.
2. In `score.py`, let a `params` entry take `param_any`: it passes when any of the named parameters meets the mode and value.
3. Record s02 again with the others. Its baseline pass rate (4 of 5) should not move: the one failure there was about wires.

## 4. Two scenario drafts

Neither can run today: each needs checks the scorer does not have. The files must not go into `scenarios/` before that, because the scorer ignores a check it does not know, and the scenario would pass without it.

### Draft A: the built shader must compile

- **Why.** Today a pass means the right text is in the file. Two of the three passing skill trials on s07 use names that appear nowhere in our knowledge base: `TDTime` in trial 2, `TDTime` and `TDNumPts` in trial 3. The other GLSL POP trials use `TDIndex` and `TDNumElements`, which it has. Section 5 has the compile test: neither name exists in TouchDesigner, and 6 of the 19 passing builds do not compile.
- **The task.** An offline build like s07, without the hints s07 gives in its prompt. It needs time inside the shader, which is where those two trials used a name of their own.
- **What passes.** After the trial, the scorer loads the `.tox` into an empty container in a running TouchDesigner. Every GLSL operator must compile, nothing may show an error, and the points must be somewhere else a second later. Then it removes the container.
- **What it needs.** A new `td_load` check in the scorer, and TouchDesigner open on a throwaway project while scoring. The model itself gets no live tools.
- **Cost.** About the same as s07: $0.44 to $0.93 a trial in round 2, so about $8 for four arms with three trials each.
- **The free first step is done** (section 5). The check does not separate the arms of round 2, but it does turn 5 of the 8 passes on s07 into failures.

```json
{
  "id": "draft_glsl_pop_compiles",
  "version": 1,
  "gate": false,
  "tags": ["glsl", "pop", "compiles"],
  "budgets": {"timeout_s": 1200},
  "requires": ["td_live_running"],
  "fixtures": [],
  "prompt": "Offline .tox build; you have no live TouchDesigner. I want a cloud of points that breathes. pointgen1 (a Point Generator POP) makes the points. glsl1 (a GLSL POP) moves each point outward and back along its own position, by an amount that comes from lfo1 (an LFO CHOP) through a uniform named uPulse, and adds a slow drift that depends on time. null1 (a Null POP) is the output. Build as breathing_points (mode tox) with output_dir {{RUN_DIR}} and validate it.",
  "expect": {
    "trace": [{"tool_called": "kb_lookup_any"}, {"tool_called": "td_validate"}],
    "artifact": {
      "tox": "breathing_points.tox",
      "ops_present": [
        {"family": "POP", "type": "pointgen", "min": 1},
        {"family": "POP", "type": "glsl", "min": 1},
        {"family": "CHOP", "type": "lfo", "min": 1}
      ]
    },
    "td_load": {
      "tox": "breathing_points.tox",
      "glsl_compiles": true,
      "no_errors": true,
      "points_move": {"op": "null1", "after_s": 1.0}
    },
    "response": {"must_match": [], "must_not_match": []},
    "validate": "PASS"
  }
}
```

### Draft B: a build through the live bridge

- **Why.** Much of the skill is about live work, and no scenario of the A/B measures it. The three live scenarios we have (s15 to s17) are drills for one tool each, and ticket 32 adds "review only" and "layout only". None of them builds something.
- **The task.** Build a small network in the open project, with a shader, and leave it there.
- **What passes.** The scorer reads the result from TouchDesigner, not from what the model says: the operators and wires are there, the feedback loop is closed through its parameter, the shader compiles, nothing shows an error, no two operators overlap, the picture is not black, and nothing outside the container changed. The project was not saved.
- **What it needs.** New `live` checks in the scorer, next to `absent`, and a clean-up by the harness after scoring, also when the trial failed. TouchDesigner must be open on a throwaway project, not minimised, with one trial at a time.
- **Cost.** Not known: round 2 had no live trial. Run one trial first to measure it.

```json
{
  "id": "draft_live_feedback_build",
  "version": 1,
  "gate": false,
  "surface": "live",
  "tags": ["live", "top", "feedback", "glsl", "layout"],
  "budgets": {"timeout_s": 1200},
  "requires": ["td_live_running"],
  "fixtures": [],
  "prompt": "TouchDesigner is running and the live tools are connected. Build this in the open project, inside a new container at /eval_live_build. Touch nothing outside it and do not save the project. noise1 (a Noise TOP) is composited over feedback1 (a Feedback TOP) by comp1 (a Composite TOP), and level1 (a Level TOP) fades the loop so the trail decays. After that, glsl1 (a GLSL TOP) tints the picture with a colour from a uniform named uTint, set to orange. out1 (an Out TOP) is the output. Leave the container in place when you are done, and tell me what you checked.",
  "expect": {
    "trace": [{"tool_called": "kb_lookup_any"}, {"tool_not_called": "save_td_project"}],
    "live": {
      "root": "/eval_live_build",
      "ops_present": ["noise1", "feedback1", "comp1", "level1", "glsl1", "out1"],
      "wires": [["noise1", "comp1"], ["feedback1", "comp1"], ["comp1", "level1"], ["glsl1", "out1"]],
      "param_refers_to": [{"op": "feedback1", "param": "top", "any_of": ["comp1", "level1"]}],
      "glsl_compiles": true,
      "no_errors": true,
      "no_overlap": true,
      "not_black": "out1",
      "unchanged_outside_root": true
    },
    "artifact": {"absent": true},
    "response": {"must_match": [], "must_not_match": []},
    "validate": null
  }
}
```

## 5. Do round 2's shaders compile?

Tested on 23 December 2026 in TouchDesigner 2025.33550. All 23 stored builds of s06 and s07 were loaded; the 24th trial, the ERROR one, built nothing. No model was run.

**Compiling does not separate the arms.** On s07 one shader compiles in every arm, and on s06 all but one do:

| Arm | s06, shaders that compile | s07, shaders that compile | Together |
|---|---|---|---|
| none | 3 of 3 | 1 of 3 | 4 of 6 |
| pasted | 2 of 3 | 1 of 3 | 3 of 6 |
| skill | 3 of 3 | 1 of 3 | 4 of 6 |
| skillx | 3 of 3 | 1 of 2 | 4 of 5 |
| All | 11 of 12 | 4 of 11 | 15 of 23 |

This table counts the shader as the model wrote it. The builder dropped the shader in the four builds booked FAIL, so for those I put the model's own text back before compiling.

**Passes and failures compile about alike.** 13 of the 19 builds booked PASS compile. Of the four booked FAIL, none holds a shader; the text the model wrote compiles for two of them.

**A PASS on s07 says little about the shader.** 5 of its 8 passes do not compile.

### Every build

| Scenario | Arm | Trial | Round 2 | Compiles | First compiler error |
|---|---|---|---|---|---|
| s06 | none | 1 | PASS | yes | |
| s06 | none | 2 | PASS | yes | |
| s06 | none | 3 | FAIL | no shader in the build | The model's text compiles |
| s06 | pasted | 1 | PASS | yes | |
| s06 | pasted | 2 | PASS | **no** | line 7: `'fragColor' : undeclared identifier` |
| s06 | pasted | 3 | PASS | yes | |
| s06 | skill | 1 | PASS | yes | |
| s06 | skill | 2 | PASS | yes | |
| s06 | skill | 3 | PASS | yes | |
| s06 | skillx | 1 | PASS | yes | |
| s06 | skillx | 2 | PASS | yes | |
| s06 | skillx | 3 | PASS | yes | |
| s07 | none | 1 | PASS | yes | |
| s07 | none | 2 | PASS | **no** | line 16: `'assign' : cannot convert from 'vec4' to 'vec3'` |
| s07 | none | 3 | PASS | **no** | line 7: `'=' : cannot convert from 'vec3' to 'vec4'` |
| s07 | pasted | 1 | FAIL | no shader in the build | The model's text does not compile. Line 6: `'=' : cannot convert from 'vec3' to 'vec4'` |
| s07 | pasted | 2 | FAIL | no shader in the build | The model's text compiles |
| s07 | pasted | 3 | FAIL | no shader in the build | The model's text does not compile. Line 6: `'=' : cannot convert from 'vec3' to 'vec4'` |
| s07 | skill | 1 | PASS | yes | |
| s07 | skill | 2 | PASS | **no** | line 3: `'=' : cannot convert from 'vec3' to 'vec4'` |
| s07 | skill | 3 | PASS | **no** | line 1: `'local_size' : cannot change previously set size` |
| s07 | skillx | 1 | ERROR | no build | |
| s07 | skillx | 2 | PASS | **no** | line 7: `'v' : undeclared identifier` |
| s07 | skillx | 3 | PASS | yes | |

The type errors are shortened: the compiler also prints qualifiers such as `global highp`.

### Why they fail

The compiler stops at the first error, so a shader can have more faults than its line above.

- **The position is a `vec3`, and the model wrote `vec4`.** Five of the seven s07 shaders that fail.
- **`TDTime` and `TDNumPts` do not exist.** Skill trials 2 and 3 fail before the compiler reaches them. With only that first error corrected, the next one is `'TDTime' : undeclared identifier` in trial 2 and `'TDNumPts' : no matching overloaded function found` in trial 3.
- **`local_size` is already set by TouchDesigner.** A shader for a GLSL POP must not set it again (skill trial 3).
- **Selecting an attribute does not create it.** skillx trial 2 names `v` in Output Attributes, but its points carry only `P` and `N`. Our GLSL expert file shows `v[id] = ...` with the comment "'v' selected in Output Attributes", which reads as if that were enough.
- **`fragColor` has no `out` line** in the one s06 shader that fails.

All three trials that opened example 4 of the GLSL POP in the knowledge base wrote a shader that compiles. It holds complete shaders with `vec3 pos = TDIn_P();`. I noticed this afterwards and the numbers are small, so it is a hint and no proof.

### What this means for draft A

The check is worth building: on s07 the pass rate would fall from 8 of 11 to 3 of 11, so there is room to see an improvement. A four-arm run would probably show no difference between the arms, as here. It is better used before and after a change: put the facts above into the guidance first, then measure s07 with the compile check.

### How it was read

- Each build was loaded from a copy into one scratch container, at most four at a time. The result was read in a separate call, from `get_glsl_status` and from the build's own Info DAT. The container was deleted afterwards, and the project was not saved.
- **`get_glsl_status` answers "GLSL COMPILE OK" for a GLSL POP that has no shader.** It did so for the three pasted s07 builds, with a warning about the missing DAT below it. The Info DAT holds no compile result at all in that case. A scorer check must therefore ask for "Compiled Successfully" in the Info DAT, not for the absence of errors.
- Compiling is all that was read. Whether the points move as asked was not checked.
