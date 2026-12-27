# tests/ — acceptance + smoke gate

A small, fast gate to confirm a working install. This is **not** a benchmark suite (the
quality-measurement harness lives in the dev repo, not the release).

## Run it
```powershell
.\.venv\Scripts\python.exe -m pytest tests\acceptance tests\measure -q     # 54 checks
```

- **Offline checks** (server identity, tool inventory, KB search, `td_validate`/`td_convert`/
  `td_build_project`, `get_expert_prompt`, `expand_toe_file`) run against the **`td-builder`** server (18 tools).
- **Live checks** (identity / topology / capture / diagnostics / CRUD) run against the
  **`td-builder-live`** server (24 tools) and need TouchDesigner open (WebServer DAT on `:9981`).
  With TD down they still pass via the graceful "not running" path. The CRUD round-trip
  (P19) and the checkpoint (P20) additionally require `TD_ACCEPT_LIVE=1` — P19 mutates the
  open project (inside a throwaway sandbox container) and P20 writes a file beside it, so a
  reachable port alone is not treated as consent. To keep a run away from an open
  TouchDesigner altogether, set `TD_API_URL=http://127.0.0.1:9`.
- A pull request that adds or removes a live check updates
  [`docs/WHAT_IS_TESTED.md`](../docs/WHAT_IS_TESTED.md) in the same pull request. The docs lint
  fails when a live probe, or the webserver component's version on the branch, is not named there.
- The first KB-dependent test loads the knowledge base (about half a minute).

## A new test that stays fast
`tests\engine` and `tests\unit` hold thousands of tests and run for every pull request, so a
new test uses what they share. The first five are fixtures of `conftest.py`, which says more
about each.

| The test … | What to use |
|---|---|
| reads only the folder a build writes, not the packed file | `pytestmark = pytest.mark.usefixtures("no_packing")`. Where TouchDesigner is installed, each build ends by starting its packing program: half a second, on a busy computer two and more. GitHub has no TouchDesigner, so its times do not show this. The files a build links are written with the packed one, so they never appear there: a test about them asks for `can_pack`, and a build with `"standalone": false` is refused. |
| starts a program: the command line, git, a server | `@pytest.mark.ahead(job=…)` with the fixture `ahead`. The programs of one file start before its tests need them, four at a time. |
| checks code that waits | `clock(module)`: the waiting of that module takes no time. A test that has to wait itself waits for the event, never for a fixed time. |
| needs the offline server | `server`, loaded once for the run |
| asks the KB what the server would answer from it | `kg`, the server's own object with the whole KB, loaded once for the run. No test may change it. |
| looks up operators, their tokens or their parameters in the KB | `core.kb_operators.entries()`. It reads `KB/operators.json` once for the run; each reading of the whole file takes 0.2 s on GitHub and 1 to 3 s on a busy computer. |

Every file a build writes costs 0.3 ms on GitHub and about 5 ms on a computer whose virus
scanner looks at each new file, so a test with many cases builds small designs.
`--durations=20` names the slowest tests of a run. GitHub's machines differ by half and more:
two versions are compared on one machine, in turn.

## Layout
| File | Role |
|---|---|
| `acceptance/test_acceptance.py` | The main probes P01–P21 (offline + live). |
| `measure/test_smoke.py` | Server-loads + tool-inventory + 7-stage validate smoke. |
| `measure/_server.py`, `measure/probe.py` | In-process loaders for the two servers + the probe used by `conftest.py`. |
| `engine/` | Unit tests for the TD-file engine (builder, expand, quoting, validators, …). Not part of the quick gate above — run with `py -3.11 -m pytest tests\engine -q`. |
| `conftest.py` | `probe` (offline) + `live_probe` (live) fixtures; warms the KB before KB tests. |
| `design_tools.py` | One design, or many small ones joined into one, through `td_validate` and both builds as a caller sees them, without the packing program, and readers of the built files that share no code with the builder. |
| `every_file_runs.py` | The option `--every-file-runs`, which GitHub's lanes use: the run fails when a test file ran no test, and names it. The files that may are listed there with the reason. |
| `old_runs.py` | Deletes the temp folders of old runs, which pytest would delete one file after the other, four at a time. |
| `time_limit.py` | Ends a run in which a test hangs, with one thread for all tests (Windows). |
| `compiled_files.py` | Lets Python keep what it compiles in a shell of the Claude app too. |
