# CI — lane matrix, floors, and the build-gate disposition

Stood up by harness remediation **W1** (2026-07-04, design owner-approved).
Workflows: [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) (every
PR/push to `main`), [`.github/workflows/kb-full.yml`](../.github/workflows/kb-full.yml)
(nightly 03:17 UTC + `workflow_dispatch`),
[`.github/workflows/retrieval-pr.yml`](../.github/workflows/retrieval-pr.yml)
(PRs that touch the retrieval/KB surface),
[`.github/workflows/fresh-install.yml`](../.github/workflows/fresh-install.yml)
(weekly + `workflow_dispatch`) and
[`.github/workflows/ranking-experiment.yml`](../.github/workflows/ranking-experiment.yml)
(by hand only, no gate). Hosted runners only — **no
self-hosted** (pre-CLA public-PR RCE risk).

## Lane matrix

| Job | Trigger | Runner | Deps | KB | Runs | Gate |
|---|---|---|---|---|---|---|
| `docs-lint` | PR + push | ubuntu | none (stdlib) | – | `python scripts/docs_lint.py`, then `python scripts/skill_lint.py` (rules and known faults: `scripts/skill_lint_rules.json`) | exit code of each |
| `hermetic` | PR + push | ubuntu **+** windows | `.github/requirements-light.txt` | **absent** (guard step enforces) | `pytest tests/engine tests/unit -m "not requires_kb" -q --every-file-runs`, then the agent-eval harness tests `pytest eval/agent_eval/tests -q` (no KB, no model, no TouchDesigner) | 0 failures + collection floor + no test file that ran nothing (see [Floors](#floors-silent-shrink-guards)); harness tests: 0 failures + pass floor **282** (`EVAL_TESTS_FLOOR`) |
| `engine-kb` | PR + push | windows | same light list | cached release fetch | `pytest tests/engine tests/unit -q --every-file-runs` | 0 failures + collection floor + no test file that ran nothing (see [Floors](#floors-silent-shrink-guards)) |
| `kb-full` | nightly + dispatch | windows | full `pip install ".[dev]"` | cached release fetch + HF model cache | KF1 chroma guard (`tests/engine/test_chroma_guard.py`), then acceptance+measure, then `tests/retrieval_user`, then retrieval eval vs committed baseline, then the agent-eval scorer tests (`pytest eval/agent_eval/tests`), then agent-eval Lane R `--compare` | 0 failures + pass floors **6** (chroma guard) / **22** (acceptance) / **12** (retrieval_user); a clean tree after the eval (`git status --porcelain`); `scripts/ci_compare_eval.py` exit code; scorer tests exit code; Lane R exit code (see [Lane R](#agent-eval-lane-r-kb-full)) |
| `fresh-install` | **weekly** (Mon 04:41 UTC) + dispatch (optional `ref`, e.g. a release tag) | windows | the README quick start in a venv, **no pip cache** | **no cache**: real `fetch_vector_db.py` download over public HTTPS + first-run HF download | clean-machine guard, `check_deps.py`, acceptance+measure | fetch must print `SHA256 verified` without the `gh` fallback; acceptance pass floor **22** — see [Fresh install](#fresh-install-weekly) |
| `retrieval-pr` | PR, **path-filtered** + dispatch | windows | full `pip install ".[dev]"` | cached release fetch + HF model cache | KF1 chroma guard, the whole-index test (`tests/unit/test_kb_index_saved_whole.py`), then `tests/retrieval_user` | 0 failures + pass floors **6** (chroma guard) / **12** (retrieval_user) — see [retrieval-pr](#retrieval-pr-path-filtered) |
| `ranking-experiment` | **by hand only** (inputs: `branch`, and `queries`, the question file) | windows | full `pip install ".[dev]"`, of the ref it is started from | cached release fetch + HF model cache, both read and never saved | the retrieval eval of `main`, of the branch, and of `main` again, in one job; the summary compares them | **none**: red only when it could not measure — see [Ranking experiment](#ranking-experiment-by-hand) |

**A pull request that changes what is tested updates
[`WHAT_IS_TESTED.md`](WHAT_IS_TESTED.md) in the same pull request**: a CI lane, runner operating
system or Python version added or removed; a check against a running TouchDesigner or its file
tools added, removed or moved in or out of CI; a run recorded on a TouchDesigner build, operating
system or client that page does not list. The full list is on that page, "When this page
changes". The docs lint fails when a live acceptance probe, a live eval scenario or the webserver
component's version on the branch (`MCP API` and its number) is not named there.

**Runner rationale.** The repo is public (hosted minutes are free), so the
trade is fidelity vs queue time. Local truth is **Windows py3.11**, and the
committed `eval/baseline.json` numbers were measured on Windows — every
KB-touching lane runs `windows-latest`. The hermetic lane adds `ubuntu-latest`
as a fast canary for POSIX path regressions (the codebase is pathlib-only).
Python 3.11 only; a 3.13 forward-probe leg is a possible later addition, not
built (non-blocking jobs train ignored-red habits).

**Light deps as an import-hygiene canary.** `hermetic` and `engine-kb`
deliberately install `.github/requirements-light.txt` (pyproject minus
`sentence-transformers`/`chromadb`) instead of `pip install .`. W1's rehearsal
proved **all 143** engine+unit tests pass without the ML stack — if
engine/builder code ever grows a heavy import, these lanes go red. That
extends W0's de-hostage guarantee into CI. Corollary: a **new light
dependency added to pyproject must also be added to requirements-light.txt**
(drift fails loud as an ImportError in CI, never silent).

**Temp folders.** In both Windows lanes of `ci.yml`, `TEMP` and `TMP` name the runner's
own temp folder on its work drive, where the checkout is too. By default they lie on the
system drive, and the tests write tens of thousands of small files there. The same tests on
one machine with each of the two (ticket 178, 2026-12-24): 289 s and 221 s with the KB, 105 s
and 79 s without it. The drives of a developer's computer do not change by this.

## Test partition (`requires_kb`)

Two mechanisms, both required:

1. `tests/conftest.py::pytest_collection_modifyitems` auto-marks any test
   using the `server`/`probe` fixtures (the `server` fixture fails loudly
   without `KB/operators.json`). The live fixtures (`live_server`/
   `live_probe`) are deliberately NOT auto-marked (narrowed 2026-07-17):
   `MCP/live_server.py` imports no KB artifacts — only `mcp`/`httpx`, both in
   requirements-light — so live-fixture tests are hermetic-lane safe.
2. Module-level `pytestmark = pytest.mark.requires_kb` in the 13 test files
   that read KB artifacts **directly** (offline `ToxBuilder`/
   `ToeBuilderBridge` builds resolve types against `KB/operators.json` at
   build time — fixture inspection cannot see that).
   `test_import_isolation.py` is the one mixed file: its W2a absence pins are
   hermetic source/path checks, so only its server-importing ground-state test
   carries a per-test marker.

Enforcement is physical, not honor-system: the hermetic runner **has no
fetched KB and no ML deps**, so a mismarked test fails there loudly; it cannot
silently pass. Measured partition (2026-07-04, after W2b's GLSL suite + W2d's
+32 integrity tests): `tests/engine + tests/unit` collect **185** tests =
**87 hermetic** (11 engine + 76 unit) + **98 requires_kb**.
Re-measured 2026-07-17 (test-hardening catch-up, incl. the
`test_feedback_spine.py` move into `tests/unit/`, then W3 Census Lock):
**724** collected = **555 hermetic + 169 requires_kb** (CI-measured; a dev box with chromadb installed sees 6 more in each, from `tests/engine/test_chroma_guard.py`).

## Floors (silent-shrink guards)

| Floor | Value | Measured by | Meaning |
|---|---|---|---|
| hermetic collection | in `ci.yml` | The number and its history stand beside the step in `ci.yml`, and only there. Last measured on 2026-07-18 (555, W3 Census Lock). Some tickets then added the number of their own tests, until 2026-12-24: it was 1,266 that day, and the lane collected 13,203 | deselection can't quietly eat the lane. It sees a lane that is nearly empty, not a lost file |
| engine-kb collection | in `ci.yml` | As above: 724 measured on 2026-07-18; on 2026-12-24 it was 1,691, and the lane collected 18,202 | the engine+unit surface stays collected, in the same rough way |
| kb-full acceptance passes | ≥ 22 | W1 rehearsal with TD down: **22 passed, 4 skipped, 0 failed** (26/26 locally with live TD **and `TD_ACCEPT_LIVE=1`** — since 2026-07-17 P19's live-CRUD branch is explicit opt-in and runs in a throwaway sandbox container) | live tests may skip; offline coverage may not shrink |
| kb-full retrieval_user passes | ≥ 12 | 2026-07-17 wiring: 13 tests, minus `test_t1b_save_to_palette_flow`'s TD-binary self-skip on hosted runners | the W7 server round-trip suite can't silently skip-storm (an empty vector_db now skips the whole `test_user_store` module — the floor catches it) |
| kb-full chroma guard passes | ≥ 6 | W3 Census Lock, 2026-07-18: `tests/engine/test_chroma_guard.py` ran in **no lane at all** until the floor reconciliation exposed it. Its module-level `importorskip("chromadb")` means ci.yml's two lanes skip it at collection (chromadb is excluded by design from `requirements-light.txt`), and kb-full — the only full-deps job — did not run `tests/engine`. | the KF1 create-on-open guard, behind three historical `vector_db` losses, actually executes somewhere |
| hermetic agent-eval harness passes | ≥ 282, equal to the harness tests collected without `requires_toecollapse` | Ticket 67 (2026-12-23): 232 on both runners. 245 after the review follow-up. 249 with ticket 80's four. 252 with ticket 98's three. 262 with ticket 116's ten. 281 with ticket 136's nineteen. **282** with ticket 307's one: 287 tests in `eval/agent_eval/tests`, minus the five `requires_toecollapse` artifact-collapse tests that skip without TouchDesigner. Read from pytest's summary line | a lost test file or a skip-storm goes red. `tests/unit/test_ci_eval_steps.py` fails unless `EVAL_TESTS_FLOOR` in `ci.yml` equals the harness tests collected without `requires_toecollapse`, so a pull request that adds or removes a harness test changes the floor in the same pull request |

**A test file that runs nothing fails its lane.** A collection floor does not see a lost
file, so `hermetic` and `engine-kb` run with `--every-file-runs`: a test file of which no test
ran turns the lane red, and is named with the reason pytest gave. (`hermetic` leaves the files
that need the KB out on purpose; those do not count.) The files that cannot run there stand in
`tests/every_file_runs.py` with the reason; one that runs after all is named too, so that the
list stays true. `tests/unit/test_every_file_runs.py` fails when a test file lies in a folder
that no workflow runs, as `tests/retrieval_user` did until 2026-07-17, or is not called
`test_*.py`. None of this sees a test file that is deleted, or single tests that skip in a
file whose other tests run.

**A ticket that adds tests adds nothing to the two collection floors** (decided on 2026-12-24,
ticket 292). They stay as they are, for a lane that is nearly empty. Raising a pass floor when
tests are added is routine; **lowering any floor requires the same review as changing a
baseline** — say why in the PR, with receipts.

**Measure collection floors the way CI does.** A dev box with `chromadb`
installed collects **6 more** than either ci.yml lane, because
`tests/engine/test_chroma_guard.py` skips at collection wherever chromadb is
absent. A locally-measured floor therefore reds the lane it was meant to
protect — this is how W3's first floor bump was wrong.
Failures are always loud regardless of floors (pytest exit codes gate first).

## KB caching

Both KB lanes restore **exactly the fetched artifacts** (the release-zip
contents list from `scripts/vector_db_release.json`) via `actions/cache`,
keyed `kb-v1-${{ hashFiles('scripts/vector_db_release.json') }}` — the pinned
sha256 lives in that file, so publishing a new KB release rotates the key
automatically. Never cache the whole `KB/` directory: tracked KB files
(`palette_components.json`, `docked_dats.json`, `guide_stubs.json`, `manifest.json`) must come
from the checkout, or a stale cache could shadow a committed registry change.

On cache miss, `python scripts/fetch_vector_db.py` downloads the public
release asset and **sha256-verifies before extracting** (both the HTTPS path
and the `gh` fallback), then pin-checks the pickled artifacts and writes
`KB/kb_receipt.json`; on cache hit its idempotency probe skips the download.
**Trust note (closed by W2d):** cache-hit content IS re-verified — at **load
time**. Both runtime unpicklers (`retrieval_stack.py` bm25.pkl,
`enhanced_graph_query.py` gpickle) hash the exact bytes before `pickle.loads`
and require a match against `KB/kb_receipt.json` or the committed
`artifact_sha256` pins in `scripts/vector_db_release.json`
(`MCP/server_core/kb_integrity.py`). The receipt is deliberately **not** in
the cache path list: restored pickles verify against the committed pins, so a
poisoned cache entry is refused at load and the server degrades loudly
(dense-only / graph-off) instead of loading a pickle that doesn't match the
published one. Maintainer-built KBs are blessed by the `kb_build` receipts or
`scripts/receipt_kb.py`; `TD_BUILDER_TRUST_KB=1` is the documented (loud) bypass.

**Scope (honest threat model):** this closes the *poisoned-cache* residual —
a shared CI cache is a different trust domain than the git-committed pin. It is
defense-in-depth against transport / supply-chain corruption, **not** a defense
against a local adversary who can already write the runner's `KB/` (that
attacker can forge the receipt too). See the module docstring in
`MCP/server_core/kb_integrity.py` for the full framing.

The kb-full lane additionally caches `~/.cache/huggingface`: the MiniLM query
encoder downloads from HuggingFace on the first run only (the cross-encoder
reranker ships inside the KB at `KB/models/`). A HF outage only hurts a cold
cache — loud, healed on the next run.

## retrieval-pr (path-filtered)

Owner ruling 2026-07-18 (gate policy): **path-filtered, advisory first**. The
two fast suites that need the ML stack, `tests/retrieval_user` (floor 12) and
the KF1 chroma guard (floor 6), also run before merge, but only on PRs that
touch the retrieval/KB surface. That closes the up-to-24h gap between a merge
and the nightly kb-full run on the surface with the 40-defect W7 history. The
retrieval eval (~80 min) and acceptance stay nightly-only.

- **Own workflow file.** GitHub's `paths:` filter is per workflow; on ci.yml
  it would filter the three fast lanes too. Being a job of its own also means
  no earlier red step can suppress it (how kb-full's Lane R went unrun for 11
  days). It never joins `engine-kb`, whose light-deps install is the
  import-hygiene canary.
- **Path list** (in the workflow, with a reason per line): `MCP/server_core/**`,
  `MCP/server.py`, `paths.py`, `kb_build/**`, `KB/**` (tracked registry
  files), `scripts/fetch_vector_db.py`, `scripts/vector_db_release.json`,
  `tests/retrieval_user/**`, `tests/engine/test_chroma_guard.py`,
  `tests/unit/test_kb_index_saved_whole.py`,
  `tests/fixtures/user_components/**`, the `probe` fixture's files
  (`tests/conftest.py`, `tests/measure/_server.py`, `tests/measure/probe.py`),
  `pyproject.toml`, and the workflow file itself. If a regression on this
  surface ever ships through a PR the filter skipped, that is evidence the list
  is wrong (or that the job should run on every PR).
- **It counts since 2026-12-23.** The ruling asked for two passing runs on PRs
  that matched the filter. By then the job had passed 58 times and never failed
  (59 runs on 39 branches since 2026-12-16; a newer push cancelled one). Until
  then the run showed green whatever the tests did, so for older runs read the
  job's result, not the run's.
  `tests/unit/test_ci_failures_show.py` fails when any workflow hides a failure
  that way.
- **Not a required check.** Do not add it to branch protection's required
  checks while the filter is workflow-level: a PR that skips the workflow never
  reports the check, so a required check would wait forever.

## Ranking experiment (by hand)

**When to use it:** to try an idea for the search (another ranker, a weight, a cut, a reranker)
before anyone reads its code. Change the search on a branch, push it, start the job, read the
summary page of the run. Nothing runs on your own computer.

```bash
gh workflow run ranking-experiment.yml -f branch=<your branch> -f queries=labeled_queries
```

- **Three runs in one job:** `main`, the branch, `main` again, each `run_eval.py --backend enhanced
  --repeats 3` as in `kb-full`. All numbers come from one machine. The three run side by side: the
  eval pins itself to one processor thread and the runner has four, so none changes another's
  answers. The committed `eval/baseline.json` is neither read nor written: it was measured on
  another machine.
- **The noise** is the distance between the lowest and the highest value `main` gave in all trials
  of its two runs. The page shows it beside every difference. A difference that is not larger says
  nothing about the branch. In the two runs of 2026-12-26 `main` gave one value every time, a noise
  of 0, so there every difference came from the branch, however small. It still holds for these
  questions only: look at how many moved and which, and try `heldout_queries` before you believe
  it.
- **nDCG@10** has the same ideal on both sides, because both search the same knowledge base. The
  page shows the number of right answers in the first ten beside it.
- **Only the search is the branch's:** `MCP/server_core`, `Config` and `paths.py`. Questions,
  scorer, knowledge base and Python packages are those of the ref the job is started from, so start
  it from `main`. The page names what the branch changes beside the search and was not tried, and
  every file of the search that differs. A branch behind `main` shows files there that it never
  touched: merge `main` into it first.
- **A side that lost its reranker or its keyword index** still answers, with other numbers. The job
  looks before it measures: without them on `main` there is no result, on the branch the page says
  so. A reranker the branch fetches from HuggingFace is downloaded in that step.
- **How long it takes:** about 50 minutes for the 90 questions of `labeled_queries` (52 on
  2026-12-26, 4 of them set-up; 35 for a branch that re-scores less). It grows with the number of
  questions: by that measure `heldout_queries` (78) and `sweet16_queries` (76) take about 45
  minutes and `coverage_subset` (240) a little over two hours.
- **Not a gate, not a required check.** No pull request starts it, and a worse branch leaves it
  green. The token can only read.
- **Not offered:** the advisory questions (no workflow runs them, see `eval/README.md`) and the two
  largest coverage files (771 and 1,114 questions): about seven and ten hours, and a hosted job
  may take six.

The page is written by `eval/ranking_experiment.py`; `tests/unit/test_ranking_experiment.py` tests
it on files that `run_eval.py` writes, and reads the workflow for what it must never do.

## Agent-eval Lane R (kb-full)

The last test step of the nightly replays the blessed agent-eval traces and
compares them with `eval/agent_eval/baseline.json`. A hosted runner has no
TouchDesigner, so scenarios that build or expand a `.toe`/`.tox` are skipped
by name (the tool is looked up, never inferred from an error) and the rest —
today s09, s14 and s19–s21, five — are compared; fewer than five fails the step
(exit `4`, `--min-compared`), and s18, replayed too, has no pass rate in the
baseline, so it is not compared and cannot fail the run. A scenario counts as
compared only where a FAIL turns the run red: its baseline pass rate is 5/5 or
it is a gate scenario (s18 is not one, so a re-capture at 4/5 leaves the count
at five). The step has **no**
`continue-on-error`: until 2026-12 it died at a fixture build every night and
still showed green. Each non-zero exit becomes an `::error` annotation and a
red job: `1` regression or failed gate scenario, `2` a scenario errored, `3`
comparison refused (identity drift), `4` fewer scenarios compared than the
minimum, anything else (or `1` before the compare summary printed) a crash.
`tests/unit/test_ci_eval_steps.py` runs the step's own text with each code. The rest of the nightly is unaffected: every other
test step runs before it, it runs after an earlier red step (`!cancelled()`),
and the artifact upload is `if: always()`. The verdict, the delta table and any
identity warnings go to the step summary; `lane_r.out`/`lane_r.err` to the
`kb-full-run` artifact. Rehearsed locally with the TouchDesigner tools hidden
from the whole process: 6 counted as compared (s18 among them), 15 skipped, exit 0, about 13 minutes on a
loaded machine (the step took 2 minutes on the nightly while it was dying at
s10). No secrets.

## Fresh install (weekly)

Every KB lane above restores the KB from the actions cache, so the download a
new user depends on only ever ran when the release pin changed.
`fresh-install.yml` does the README quick start on a clean Windows runner with
**no caches at all** — venv, `pip install -e ".[dev]"`,
`scripts/fetch_vector_db.py`, `scripts/check_deps.py` — then the acceptance +
measure suite with kb-full's floor of 22. A guard step fails the run if any KB
artifact or HuggingFace model is already on disk; the fetch step fails if the
public HTTPS download did not happen and verify (`SHA256 verified`) or if it
needed the `gh` fallback. Weekly and by hand only (dispatch with `ref` set to a
release tag to prove that tag installs), never on pull requests: it downloads
the ~116 MB KB and the full ML stack. No secrets — the release asset is public.

It first ran on 2026-12-21, on the Monday schedule, and passed: the KB came over HTTPS and printed
`SHA256 verified`, and the acceptance + measure suite gave 49 passed, 5 skipped. It has not been
dispatched by hand, so no release tag has been installed this way yet.

## Retrieval-eval gate (kb-full)

`run_eval.py` has no pass/fail semantics of its own. **W2c fixed the
baseline-overwrite wart**: `--out` no longer defaults onto the committed
`eval/baseline.json` (writing it is now the explicit `--write-baseline` opt-in),
so the `--out`/`--stage-dir` redirect + `git status` guard below are now
belt-and-braces rather than load-bearing. The lane therefore:

1. runs `python eval/run_eval.py --backend enhanced --repeats 3` (median of 3
   subprocess trials) with `--out`/`--stage-dir` pointed at `$RUNNER_TEMP` —
   zero repo writes, enforced by a `git status --porcelain` guard step;
2. passes `--gt-types eval/ground_truth/operator_types.json` — the
   name-integrity gate **hard-requires** that file (`eval/predicates.py`
   `GroundTruth.__init__` reads it unconditionally) and its default path is
   the untracked main-tree corpus, absent on CI. See
   [`eval/ground_truth/README.md`](../eval/ground_truth/README.md) for
   provenance: the main-tree corpus stays authoritative; the committed file is
   a pinned snapshot (TD build `099.2025.33550`, the census build);
3. gates with `python scripts/ci_compare_eval.py eval/baseline.json
   <candidate>`: aggregate recall@5/MRR/nDCG@10 may drop ≤ **0.02**,
   per-category metrics ≤ **0.05** (one flipped query in an n=12 category
   moves recall by 0.083), name-integrity violation counts and negative-query
   abstention are **strict** (no worse than committed). Rationale and the
   knobs live at the top of that script; the committed baseline's
   median-of-3 band is degenerate (deterministic capture), so the tolerances
   are pure headroom for runner-vs-local float drift. A category the
   candidate has and the committed baseline lacks (ticket 210's
   `parameter_late`) is printed as `NEW` and not gated: the query count and
   the aggregate are then compared over the committed categories only, until
   a re-bless (`run_eval.py --write-baseline`) puts it into the baseline.
   **The floor of `build_instruction` is looser since ticket 324 (25 Dec
   2026):** seven build questions accept one more answer (the converter's own
   page), and the committed baseline was recorded with the old answers. Until
   the baseline is recorded anew at the publish of knowledge base 0.3.0, about
   three build questions could be lost with this step still green; scores of
   that category before and after are not comparable. See "Build questions:
   the accepted answers grew" in [`eval/README.md`](../eval/README.md).
   Categories that start with `advisory_` are never gated, and
   `eval/advisory_queries.jsonl` is never the file of this step.

## Build-gate disposition (owner-approved 2026-07-04): local pre-merge invariant

The three considered options were (a) publish the ground-truth corpus as a CI
artifact, (b) commit a minimal subset, (c) keep the full gate local.
**Decision: (c)** — because the gate is TD-bound, not corpus-bound:

> Track A shells out to TouchDesigner's own binaries per operator:
> [`eval/build_gate/track_a_offline.py:146-147`](../eval/build_gate/track_a_offline.py)
> runs `subprocess.run([str(toeexpand), str(tox_copy)], ...)`, and its
> docstring ([`:5-10`](../eval/build_gate/track_a_offline.py)) defines the
> round-trip as "collapse to a real `.tox`, expand it with TD's REAL
> `toeexpand`" — the collapse step needs TD's `toecollapse` the same way
> (`build_and_expand`, [`:114-156`](../eval/build_gate/track_a_offline.py)).

TouchDesigner cannot be installed on hosted runners and self-hosted runners
are banned pre-CLA, so **publishing the ~31 MB corpus buys zero CI capability**
while adding a Derivative-permission exposure and per-TD-pin re-publication
churn. Therefore:

- The full gate (`py -3.11 eval/build_gate/track_a_offline.py --all` +
  `build_gate.py`; thresholds token-exact ≥ 0.97 / offline pass ≥ 0.90 /
  live ≥ 0.95) **remains a local pre-merge invariant for builder-touching
  changes** — it is item 3 of the program's standing invariants.
- **Risks, stated:** it relies on merge discipline; there is no automated
  backstop between local runs. Mitigations: the `engine-kb` lane exercises
  the builders' KB-grounded paths on every PR (coarse but automatic), and the
  gate stays in the merge checklist of every wave brief.
- **Narrow rider:** `eval/ground_truth/operator_types.json` (60 KB) is
  committed **for the eval lane's name-integrity input, not for the build
  gate** — owner sign-off 2026-07-04; it is a strict subset of the already
  published release `operators.json`.
- **Revisit trigger:** CLA landing *plus* a TD-licensable headless runner
  story. Until both, the disposition stands.

## TD-dependence and CI (what skips where)

`paths.resolve_td_tool()` returns `None` when TouchDesigner is absent, and
the TD-bound tests carry explicit guards (`tests/engine/test_build_mode.py`
was written anticipating "a TD-free CI lane"). On hosted runners the 5
`skipif`-guarded tests (`test_external_tox_manifest.py` ×3,
`test_register_user_component.py` ×2) skip, plus in-test collapse assertions
in `test_build_mode.py`/`test_import_isolation.py` downgrade gracefully.
W1's local rehearsal ran with TD installed (143 passed, superset behavior).
**Bring-up correction (2026-07-04):** the original "P13/P14 are
collapse-tolerant by design" claim was **proven false by the first hosted
kb-full run** — a real `.tox` requires TD's `toecollapse` ("headless yes,
TD-free no"), and *TD-down is not TD-absent*: every prior machine had the
binaries on disk. P13/P14 are collapse-tolerant **as of the bring-up fix**:
on a machine where `resolve_td_tool("toecollapse")` is `None` they accept
ONLY the collapse-class error envelope ("did not produce output file"), and
P14 still runs its expand half against the pre-collapse `.dir` when present.
With the binary available, any error still fails loudly. The live-tool tests
(P10/P16–P19) *pass* on graceful degradation when TD is down — measured
locally: 22 passed / 4 skipped (the skips are `test_live_auth.py`, which
needs the live server).

## §Bring-up (post-push; owner/orchestrator — workflows only execute on origin)

1. Push `main` (workflows land) → the `push` run of **CI** must go green.
2. Open a **no-op PR** (whitespace/docs touch) → all three CI jobs green.
3. Open the **seeded PR** (see the W1 report's seeded-failure transcripts for
   the exact seeds: a builder break + a docs "18 tools" edit) → `hermetic`,
   `engine-kb` and `docs-lint` must all go **red**. Close without merging.
4. `gh workflow run kb-full.yml` on `main` → green. First run is the cold-
   cache run (KB download ~122 MB + MiniLM download); verify caches saved.
5. `gh workflow run kb-full.yml --ref <seeded-branch>` → **red** (dispatch on
   a non-default ref is this lane's seeded-failure vehicle).
6. Confirm the engine-kb run shows the measured TD-absent pattern
   (**135 passed / 8 skipped** after the builder-envelope bring-up fix
   `a5c1de5`; the pre-fix prediction of ~138/5 undercounted the in-test
   downgrades) and the kb-full acceptance floor holds at 22 (P13/P14 count
   as tolerant passes on TD-absent runners after the bring-up fix). If a
   runner-specific skip is discovered and judged legitimate, tune the floor
   **with receipts** in the tuning commit.

Until step 1 happens, everything above is proven only by local rehearsal
(same commands, same env shape); the Actions plumbing itself — cache
save/restore, runner images, the HF download — is the unproven remainder.

## Extension points (documented, deliberately not built)

- **Agent-eval Lane R** (work item 2c, `eval/agent_eval/`): **LANDED** — runs in
  `kb-full.yml` as a follow-on step (`--lane replay`), key-free and
  deterministic, blocking since 2026-12 (see [Lane R](#agent-eval-lane-r-kb-full)
  and `eval/agent_eval/README.md` "CI placement & promotion path"). Lane M
  (model-in-the-loop) stays out of CI by design (D-F). No `ANTHROPIC_API_KEY`
  secret is needed — Lane R uses no key, and Lane M runs on the maintainer
  machine on the subscription.
- **3b drift lint:** the non-negotiables section of
  `scripts/docs_lint_rules.json` ships with severity `off` entries naming
  today's duplicated MUST/NEVER rules; 3b single-sources them and flips
  severities — no lint-code change needed.
- **2c run_eval fix:** **LANDED** — `--out` no longer defaults onto the committed
  baseline (`--write-baseline` is the explicit opt-in); the kb-full redirect keeps
  working and is now belt-and-braces rather than load-bearing.
