# Design corpus: compare what td_validate answers and the builders write, before and after a change

Use this for any change to how a design is read or built: the builder, the `.tox` builder,
`td_validate`, or a module they share (`core/design.py`, `core/wires.py`, `core/node_layout.py`,
`core/op_types.py`). It runs many designs through `td_validate`, a `.toe` build and a `.tox` build with
the code before the change and the code after it, and names every design whose answer or files differ.
A refactor should show none. A fix should show the designs it is meant to change and no others.

It was written for tickets 65, 59 and 74 (the one design reader) and used again for ticket 78 (a build
drops no part). No TouchDesigner program runs and no model is called.

## The three steps

Keep the corpus and the snapshots outside the repository (a scratch folder): they are working files.

**1. Collect the designs**, once, from the commit you start from:

```
py -3.11 scripts/design_corpus/collect.py <scratch>/corpus.jsonl --tests --track-a <scratch>/stage
```

- always: the designs in the replay traces, the hand-written ones in `handwritten.py`, and the
  `td_build_project` calls of the skills A/B rounds whose built file lost a part
  (`tests/fixtures/ab_rounds_lost_parts.json`, ticket 78);
- `--tests`: every design the engine, unit and agent-eval tests build or validate (the tests run with
  the recorder, about ten minutes; nothing is sent to a running TouchDesigner: the `live_td` tests
  are left out, and so is the one test file that opens a connection when it is imported);
- `--track-a`: one design for each operator of the ground truth, the ones the Track A gate builds.

On 23 December 2026 this gave 1,595 designs: 816 from the tests, 669 from Track A, 107 written by
hand, 3 from the traces (most trace designs are also built by a test); ticket 78 brought it to 1,794
with the 12 stored A/B builds, 42 more by hand and 145 from its tests. A set of designs from
elsewhere (a review's, a stored run's) goes into the same file with `collect.add(path, rows)`, rows
of `(source, name, design)`. When your change adds tests,
run `collect.py --tests` again on your branch into the same file: a design already there is not
added twice. (A design that holds a temporary path, such as a test's own `.tox` file, is a new design
on every run: about 25 of them. Both snapshots answer them alike.)

**2. Take a snapshot with the code before the change and one with the code after:**

```
py -3.11 scripts/design_corpus/snapshot.py <scratch>/corpus.jsonl <scratch>/before.json --repo <checkout of the base commit>
py -3.11 scripts/design_corpus/snapshot.py <scratch>/corpus.jsonl <scratch>/after.json
```

`--repo` runs another checkout's code, so you do not switch branches here. An export is enough:
`git archive <commit> | tar -x -C <scratch>/base`, then copy the KB files into `<scratch>/base/KB`
(copies, never a directory junction). A build that writes a parameter reads `KB/operators.json`, so
both checkouts need the KB.

**3. Compare:**

```
py -3.11 scripts/design_corpus/compare.py <scratch>/before.json <scratch>/after.json <scratch>/corpus.jsonl
```

It prints the count of identical designs, each design that differs with every value that changed, and
the verdicts that moved: designs `td_validate` now refuses or now passes, designs a build now refuses
or now builds, designs whose operator types `td_build_project` now refuses or now accepts. Put the
counts and each intended difference in the pull request.

## What a snapshot holds

It runs `td_validate`'s converter and stages, the two builder classes, and the type check
`td_build_project` makes before it calls a builder (`ValidationPipeline.type_findings`, ticket 84). The
builds are the builder classes' own: a design that part `toe` shows as built is one the tool refuses
when part `types` holds a sentence. A checkout from before ticket 84 has no such check to ask, and its
`types` part says so.

For each design: the full `td_validate` answer (valid or not, every error and warning with its stage, or
the sentence the design is refused with); the sentences the type check refuses it with and the types it
names; and for each of the two builds the sha256 of every file written, the warnings, the adjusted
lines, the wire count, where every node was placed, what the answer says the built file needs beside
it (`files_needed`), the sentence a refused build stops with, and whether the build changed the design
it was given.

## There and back through `td_convert`

`td_convert` converts a design whole or refuses it, so what comes back from the canonical form has to
build the same files (ticket 239). This converts every design of a corpus that converts, builds both and
names each one whose files differ, or that builds only before or only after; the exit code is then 1:

```
py -3.11 scripts/design_corpus/there_and_back.py <scratch>/corpus.jsonl --out <scratch>/found.json
```

A test runs it over the hand-written designs. Run it over a whole corpus after a change to
`core/format_converter.py` or to how a build reads a name.

## The Track A gate, before and after

`eval/build_gate/track_a_offline.py` writes its working files under the main checkout. To run it twice
without touching the tree:

```
py -3.11 scripts/design_corpus/track_a.py run <scratch>/stage_before --all     (in the base checkout)
py -3.11 scripts/design_corpus/track_a.py run <scratch>/stage_after --all
```

and compare the two result files record by record. In an export without `.git` set `TRACK_A_GT` to the
ground truth folder of the main checkout, or every record reads `no_tox_capture`.

## Files

| File | What it does |
|---|---|
| `collect.py` | builds the corpus file from the tests, the traces, the hand-written designs and Track A |
| `corpus_recorder.py` | the pytest plugin `collect.py --tests` runs the tests with |
| `handwritten.py` | designs for shapes no test builds; add one when a change meets such a shape |
| `snapshot.py` | runs a corpus through `td_validate` and both builders |
| `compare.py` | names what differs between two snapshots |
| `there_and_back.py` | converts a corpus to the canonical form and back, compares the built files, and converts once more |
| `track_a.py` | Track A's designs, and Track A with its working files outside the tree |
