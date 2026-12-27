# Releasing

The list to follow from "`main` is ready" to "the beta is public and proven".
Do the steps in order. Each step says what must be true before it, what to run, and how to
see that it worked.

- **Stop when a check fails.** No later step is done until the check passes or the owner
  decides.
- **"Command to be confirmed"** marks a step this repository has no command for. Do not make
  one up. Ask, then write the answer into this page.
- Commands are written as the rest of the repository writes them: `py -3.11` on Windows.
  `<...>` stands for a value you fill in.
- **Who does the steps:** whoever cuts the release, a maintainer or an agent working for one.
  These are the owner's alone. They are asked for, never assumed:
  - the yes to the agent capture (step 12);
  - letting a drop of search quality through (check 5 of step 4);
  - a gate scenario below five of five, and any change of the gate set (step 13);
  - the sign-off of the reading of green and of what stands in for the manual live suites,
    for this release (step 16);
  - the tag and the release page (steps 16 and 18);
  - what follows a failed proof, and going back (step 17, "Rolling back").

## Never

- Never force-push, never move or reuse a pushed tag, never delete a published release or its
  file.
- A tag that fails a proof is left as it is, without a release page. The fix gets a new tag,
  whose name the owner chooses.

## Names and numbers

| What | Value |
|---|---|
| Server version | `0.3.0` |
| Knowledge base version | `0.3.0` |
| Knowledge base release tag | `kb-v0.3.0` |
| Knowledge base release file | `td_builder_kb_v0.3.0.zip` |
| Git tag of the beta | `v0.3.0-beta` |

The word "beta" stands in the git tag and on the release page. It stands in no version string
that code reads. Every such string is exactly `0.3.0`.

What the code does with them: `MCP/server_core/compat.py` compares the first two numbers of
the server version with the first two of the knowledge base version.

- They differ (`0.3.x` beside `0.2.x`): the server starts with the warning "KB/server version
  mismatch, running degraded" and the sentence of what to renew. `get_server_info` answers
  `"status": "incompatible"`, with that sentence in `compat.what_to_do`.
- A suffix does not count: `0.3.0-beta.1` reads as `0.3.0`. A string that is not three
  numbers (`v0.3.0`, `0.3`) gives `"status": "unknown"`.

## What the release needs

- A Windows computer with TouchDesigner installed. Its `toecollapse` and `toeexpand` are used by
  the builds, by the component build and by the agent capture.
- Python 3.11 and a checkout of this repository.
- The knowledge base build corpus, `New KB build/Resources/`. It is not in the repository
  (`kb_build/README.md`).
- The `claude` command line, logged in with a subscription (step 12).
- The right to publish a release and to push a tag on GitHub, and the `gh` command line to
  start a workflow by hand.

## Where the numbers live

These places change together. A place left behind is found by the check named beside it, or by
nothing where the last column says so.

**The knowledge base pin** (step 6):

| Place | What changes | What notices a miss |
|---|---|---|
| `scripts/vector_db_release.json` | `tag`, `asset`, `sha256`, `size_mb`, both `artifact_sha256` pins, and `contents` (add `operators.base.json.xz`, `param_lane/` and the two search models by name; step 5 makes this edit first and names them) | `fetch_vector_db.py` refuses a wrong hash, a wrong size and a zip that lacks a listed file. `tests/unit/test_kb_build_base_registry.py` fails when a release after `kb-v0.2.2` does not list `operators.base.json.xz`. `tests/unit/test_compat.py` (`test_the_numbers_this_repository_ships_belong_together`) fails when its `tag` and `asset` are not those of `KB/manifest.json`, or its release does not fit the server version |
| `KB/manifest.json` (tracked) | `version` to `0.3.0`, `release.tag`, `release.asset`, and the counts, `generated` and `td_build` of the built manifest | For a knowledge base built on the computer, the server reads `version` from this file. For a fetched one it reads the release named in the download's receipt (`KB/kb_receipt.json`), so a manifest that is ahead of the files is noticed. `get_server_info` shows it as `kb_version`. A build with `--version` (step 3) writes `name`, `version` and `release`; a build without it writes none of the three, and they are set by hand. The test of the row above compares them |
| `.github/workflows/ci.yml`, `kb-full.yml`, `retrieval-pr.yml` | Add `KB/operators.base.json.xz` and `KB/param_lane` to the three cache path lists. `KB/models` is in them already | Nothing fails. Without them a restored cache is an incomplete copy and each run downloads the knowledge base again |
| `scripts/docs_lint_rules.json`, section `operator_counts`, and the pages its `claim_files` name | The numbers of knowledge base entries and of operators covered, when the build changed them | `python scripts/docs_lint.py` |
| `README.md`, `KB/README.md`, `docs/KB_CONTENTS.md`, `docs/CI.md` | The file name, its size, the chunk and entry counts | Nothing |
| `docs/WHAT_IS_TESTED.md` | Which TouchDesigner build the published knowledge base follows, and the date at the top | Nothing (the page's own rule, "When this page changes") |
| `docs/KNOWN_ISSUES.md` | Rows that name knowledge base 0.2.2 | Nothing |
| `eval/baseline.json` | Recorded again (step 8) | The nightly `KB-full` run |
| `eval/agent_eval/baseline.json` | `identity.kb_manifest_version` and `identity.kb_sha` (step 9) | The nightly `KB-full` run refuses to compare (exit 3) |

**The server version** (step 6, the same pull request):

| Place | What changes | What notices a miss |
|---|---|---|
| `MCP/server_core/mcp_server.py` | `SERVER_VERSION = "0.3.0"` | `tests/acceptance/test_acceptance.py`, `test_p01_server_identity` |
| `pyproject.toml` | `version = "0.3.0"` | `tests/unit/test_compat.py`, the same test: it equals `SERVER_VERSION` |
| `tests/acceptance/test_acceptance.py` | The version in `test_p01_server_identity`, and the docstring of `test_p01c_server_compat` | The test itself |
| `README.md` | The title line | Nothing |
| `docs/SETUP/claude-code.md`, `claude-desktop.md`, `cursor.md`, `chatgpt-desktop.md` | The version `get_server_info` should answer. `claude-code.md` also holds the record of an earlier run with its version: a record stays as it is | Nothing |
| `docs/KNOWN_ISSUES.md`, `docs/WHAT_IS_TESTED.md` | The first lines, which say which release the page is for | Nothing |
| `CHANGELOG.md` | The `## Unreleased` section becomes `## 0.3.0`, shortened for a reader (ticket 322): what a user notices first, in a few lines each, then the detailed entries, cut where they only repeat. What is cut stays in the file's git history | The four tests of `tests/unit/test_changelog_current.py` read `## Unreleased` and fail when it is gone. In the same pull request they change to read the newest numbered section, `## 0.3.0`, so that a later `## Unreleased` above it does not move them. What they look for (each MCP API number since 1.11.0, the December live tools) stays in the shortened section |
| `eval/agent_eval/baseline.json` | `identity.server_version` | Only a warning. The capture of step 12 stamps it |

`KB/manifest.json` `version` and `SERVER_VERSION` merge in one pull request. Between two
merges `main` would hold a server and a knowledge base whose compared numbers differ: it would
run degraded, and `test_p01c_server_compat` would fail in the nightly `KB-full`
run and in `fresh-install`.

To find a place this table misses, search the tree for `0.2.1`, `0.2.2`, `kb-v`,
`server_version` and `SERVER_VERSION`. Tests, changelog entries and code comments that say what
was measured with knowledge base 0.2.2 are records and stay.

## Part 1: before anything is published

### 1. `main` is ready

- **Before:** every change meant for the beta is merged. `CHANGELOG.md` names each of them
  under `## Unreleased`.
- **Do:** read the last `CI` run on the head of `main` (`.github/workflows/ci.yml`: the jobs
  `docs-lint`, `hermetic` on both runners, `engine-kb`), and the last nightly `KB-full` run.
- **Worked when:** both are green. If the last step of `KB-full`, "Agent-eval Lane R", reads
  "REFUSED" (exit 3), a yardstick moved since the baseline's identity was last refreshed.
  That is no regression, but nothing was compared: do the refresh of step 9 first.

### 2. The bridge component matches its modules

`MCP/td-webserver/` holds the built `mcp_webserver_base.tox`, the modules it is built from
(`modules/`, `import_modules.py`, `webserver_callbacks.py`) and
`mcp_webserver_base.hashes.json`, written by the build.

- **Before:** step 1.
- **Do:**

  ```
  py -3.11 -m pytest tests/unit/test_webserver_standalone_boot.py tests/unit/test_live_tool_risk.py tests/unit/test_bridge_contract.py tests/unit/test_changelog_current.py -q
  ```

  ```
  python scripts/docs_lint.py
  ```

- **Worked when:** all pass. What each one proves:
  - `test_committed_tox_embeds_the_files_on_disk`: the hash of the committed `.tox` is the one
    in `mcp_webserver_base.hashes.json`, and every file the `.tox` embeds has the hash of the
    file on disk. So the `.tox` was built from the modules of this commit.
  - `test_the_committed_tox_carries_this_list`: the same for `MCP/live_tool_risk.json`.
  - `test_generated_tox_collapses`: a fresh build packs and unpacks with TouchDesigner's tools.
    It is skipped where they are not installed, so run it on the release computer.
  - `test_no_row_is_newer_than_the_component`: nothing the live client expects
    (`MCP/live_client/bridge_contract.py`, each row's `since`) is newer than
    `MCP_API_VERSION` in `MCP/td-webserver/modules/utils/version.py`.
  - `test_the_current_mcp_api_version_is_in_the_changelog`, and the docs lint rule
    `live-coverage-named`: that version is named in `CHANGELOG.md` and in
    `docs/WHAT_IS_TESTED.md`.
- **Read by eye:** `built_from` in `mcp_webserver_base.hashes.json` reads
  `MCP API <number> @ <commit>`. The number is `MCP_API_VERSION`. No test compares the two.
- **If a test names a stale `.tox`:** commit the module changes first, then run

  ```
  py -3.11 MCP/td-webserver/build_standalone_tox.py
  ```

  and commit the `.tox` together with `mcp_webserver_base.hashes.json`
  (`MCP/td-webserver/README.md`, "Regenerating the `.tox`"). That goes through a pull
  request, and step 1 starts again.

These tests run in `CI` on every pull request, so they hold at the tag when `CI` is green at
the tag. The tag changes no file.

## Part 2: the knowledge base is published before the tag

### 3. Build the knowledge base

- **Before:** steps 1 and 2. The build runs from the main tree on `main`, with the corpus in
  place and the TouchDesigner build the census names installed. The build checks all of this
  itself and refuses before it writes (`kb_build/README.md`).
- **Note the commit it runs from** (`git rev-parse HEAD` in the main tree). The knowledge base
  does not record it, and check 1 of step 4 asks for it. A knowledge base built before `main`
  was ready serves only when nothing the build reads changed on `main` after that commit.
  `git diff --name-only <that commit> origin/main` lists what changed. A changed file of
  `kb_build/` other than its `README.md`, or one the build reads (under `Agents/expertise/`,
  `eval/ground_truth/`, `KB/` or `MCP/`), means the build runs again.
- **Do:**

  ```
  py -3.11 kb_build/build_kb.py --sections all --version 0.3.0
  ```

  `--version` makes the built manifest name its version and release (tag and file name) as
  `KB/manifest.json` needs them. A build without it writes none of them, and step 6 sets them
  by hand.

- **Worked when:** the exit code is 0 and no line reads `NOT COMPLETE`. The last lines read
  `[staged] <folder>`. That folder is the built knowledge base: `<built KB>` below. No line
  reads `REFUSED`, `[bm25] SKIPPED` or `[models] SKIPPED` (the build goes on after the last
  two, and the knowledge base is then incomplete). `[staged]` alone is no proof: a failed
  search-file step still prints it, then `[build] NOT COMPLETE`, and exits 1. `<built KB>`
  holds `param_lane/` and the two search models as `model.onnx` files (step 5 names them).
  When Chroma did not save the whole vector index, or did not keep its search setting
  (`ef_search` 1000), the build stops with an error before `[staged]`.

### 4. Gate checks on the built folder

- **Before:** step 3. Nothing is uploaded yet.
- **Do, each one required:**

  1. **The retrieval stack is whole.** In `<built KB>/manifest.json`, `retrieval_stack.bm25_index`
     and `retrieval_stack.reranker` are both set, and `vectordb_count` equals `chunk_count`.
     The commit the build ran from (step 3) holds pull request 422, and with it 419: the build
     saves the whole vector index, and the index looks at 1,000 chunks for each question
     (`ef_search`). This exits 0:

     ```
     git merge-base --is-ancestor c91149f0 <that commit>
     ```

     A knowledge base built before them may hold an index saved only in part, and searches
     with Chroma's own setting, 100, which leaves out near chunks. It is built again.
  2. **The starting registry is in it.** `<built KB>/operators.base.json.xz` exists
     (`kb_build/README.md`, "What a publish must keep").
  3. **No value of the computer it was built on, anywhere in it.** TouchDesigner fills some
     menus from the machine: network addresses, installed fonts, attached devices, serial
     ports. None of their values, and no default taken from them, may be in the knowledge
     base: not in the registries (`operators.json`, the one inside `operators.base.json.xz`),
     not in the chunk texts of `vector_db/`, `lexical_index/bm25.pkl`, the graph
     (`knowledge_graph_enhanced.gpickle`), `docked_contents.json`, `sources.lock.json`, nor in
     any other file of the folder or the zip (`param_lane/` among them).
     The rule's home is `kb_build/machine_menus.py`. The build applies it itself
     (`corrections.apply`, `base_registry.keep`), and `tests/unit/test_kb_machine_menus.py`
     guards the tracked files of the checkout. Neither reads a built folder. This does:

     ```
     py -3.11 kb_build/scan_this_computer.py <built KB> --measured <measurement file>
     ```

     - It reads this computer's values when it runs and holds none itself, so it runs on the
       Windows computer that built the knowledge base. It also applies the rule of
       `machine_menus.py` to every parameter record of the built JSON files.
     - `--measured` names a file that `scripts/measure_td_parameters.py` wrote for the
       TouchDesigner build, and may be given more than once. Those files hold the values the
       computer had when it was measured (an address changes, a device is unplugged). They are
       kept outside the repository. **For the release it is required:** `--measured` once for
       every measurement file the build used. Without it the scan still runs, but it does not
       look for the values this computer had when TouchDesigner was measured, and its last line
       says so: a run whose last line says "Without --measured" does not count.
     - It needs the TouchDesigner build of the census installed: it looks a word it found up in
       TouchDesigner's own help. Without it the exit code is 2.
     - It takes four to five minutes on a full knowledge base.
     - It prints counts by kind and by file, never a value.
     - **Passes when** it exits 0. Exit 1: something was found, and nothing is released.
       Exit 2: it could not look (a file missing or unreadable, or this computer's values not
       readable). Every error gives 2, an unforeseen one too, and only the error's type is
       printed. That is no pass either.

     It runs once more on the zip, as the last look before the upload (step 5).
  4. **The pickled files have their receipt.**

     ```
     py -3.11 scripts/receipt_kb.py --kb <built KB> --check
     ```

     Both lines read `OK`.
  5. **Search is not worse than the committed baseline.**

     ```
     py -3.11 eval/run_eval.py --backend enhanced --repeats 3 --kb <built KB> --gt-types eval/ground_truth/operator_types.json --out <temp folder>/candidate.json --stage-dir <temp folder>/stage
     ```

     ```
     python scripts/ci_compare_eval.py eval/baseline.json <temp folder>/candidate.json
     ```

     The second command exits 0. Its limits are in `docs/CI.md`, "Retrieval-eval gate". A drop
     past a limit is not settled by recording the floors again in step 8: lowering a floor
     needs the review `docs/CI.md` asks for ("Floors"), with the numbers in the pull request.
     Such a drop stops the release until the owner has accepted that named drop in writing.

     **The two search weights.** `OP_PARAM_BOOST` and `CONCEPT_DEMOTE`
     (`MCP/server_core/search/retrieval_stack.py`) ship at 3, and stay at 3 unless this trial
     confirms 5. The owner takes 5 only if it is confirmed on this build's own gate run. Run
     the gate, and the held-out questions, as shipped and with `RS_OP_PARAM_BOOST=5` and
     `RS_CONCEPT_DEMOTE=5`. No rebuild is needed: the weights are search code only. These are
     trial runs: never with `--write-baseline`. In PowerShell, after the two commands above:

     ```powershell
     py -3.11 eval/run_eval.py --backend enhanced --repeats 3 --kb <built KB> --gt-types eval/ground_truth/operator_types.json --queries eval/heldout_queries.jsonl --out <temp folder>/heldout.json --stage-dir <temp folder>/stage-heldout
     $env:RS_OP_PARAM_BOOST = "5"; $env:RS_CONCEPT_DEMOTE = "5"
     py -3.11 eval/run_eval.py --backend enhanced --repeats 3 --kb <built KB> --gt-types eval/ground_truth/operator_types.json --out <temp folder>/at5.json --stage-dir <temp folder>/stage-at5 --compare <temp folder>/candidate.json
     py -3.11 eval/run_eval.py --backend enhanced --repeats 3 --kb <built KB> --gt-types eval/ground_truth/operator_types.json --queries eval/heldout_queries.jsonl --out <temp folder>/heldout-at5.json --stage-dir <temp folder>/stage-heldout-at5 --compare <temp folder>/heldout.json
     Remove-Item Env:RS_OP_PARAM_BOOST, Env:RS_CONCEPT_DEMOTE
     python scripts/ci_compare_eval.py eval/baseline.json <temp folder>/at5.json
     ```

     5 is confirmed when the last command exits 0 and no `DELTA` line of the two runs at 5 is
     below zero. Then the pull request that raises the constants merges, and check 5 is
     repeated on that commit, before step 5 starts its branch. If a line falls, the weights stay
     at 3, and the owner is told which line.
  6. **The build gate.** The offline track, the live track in a running TouchDesigner and the
     merge, as `eval/build_gate/README.md` lists them under "Run". The verdict in
     `BUILD_GATE.md` passes its three thresholds (token-exact 0.97, offline 0.90, live 0.95).
     The builder it tests reads `KB/operators.json` of the checkout. How to run it on
     `<built KB>` before the upload: **command to be confirmed.** Until that is known, run it
     in step 7, after the fetch, and before the pull request merges.

- **Worked when:** all six hold, or the owner has accepted the named drop in check 5 in
  writing.

### 5. Make the release file and upload it

- **Before:** step 4, with check 5 repeated after a raise of the two search weights.
- **What the code fixes:**
  - The zip holds, at its top level, each entry of `contents` in
    `scripts/vector_db_release.json`, and nothing else. So that list gets this knowledge
    base's new entries first (item 1). A file that the list names both by its folder and by
    its own name is in the zip once.
  - So it holds no file that `KB/` tracks in git (`manifest.json`, `README.md`,
    `docked_dats.json`, `guide_stubs.json`, `palette_components.json`, `wiki_supplemental/`).
    The fetch moves every top-level name of the zip into `KB/`, so such a file would replace
    the one of the checkout.
  - The download address is
    `https://github.com/TrueFiasco/TD_Builder_alpha/releases/download/kb-v0.3.0/td_builder_kb_v0.3.0.zip`,
    public, without a login.
- **Do:**
  1. Make the branch of step 6, a new branch from `main`, and begin it with one edit: add to
     `contents` in `scripts/vector_db_release.json` the entries this knowledge base brings:
     `operators.base.json.xz`, `param_lane/`, and the two search models by name,
     `models/all-MiniLM-L6-v2/model.onnx` and `models/ms-marco-MiniLM-L-6-v2/model.onnx`. By
     name, the fetch checks that each file is there: `models/` alone only proves the folder.
     The zip is made from that list, and refuses when `<built KB>` lacks an entry: a built
     folder without one of them is a failed build (step 3).
  2. Make the zip, in the checkout's folder, in PowerShell. It writes nothing when an entry is
     missing from `<built KB>`, and it does not overwrite a zip that exists:

     ```powershell
     @'
     import json, sys, zipfile
     from pathlib import Path
     kb, out = Path(sys.argv[1]), sys.argv[2]
     names = json.loads(Path("scripts/vector_db_release.json").read_text(encoding="utf-8"))["contents"]
     missing = [name for name in names if not (kb / name.rstrip("/")).exists()]
     if missing:
         sys.exit(f"not in the built folder: {missing}")
     files = {}
     for name in names:
         top = kb / name.rstrip("/")
         for f in [top] if top.is_file() else sorted(p for p in top.rglob("*") if p.is_file()):
             files.setdefault(f.relative_to(kb).as_posix(), f)
     with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as z:
         for inside, f in files.items():
             z.write(f, inside)
     print("written:", out, len(files), "files")
     '@ | py -3.11 - "<built KB>" td_builder_kb_v0.3.0.zip
     ```

  3. The last look before the upload: check 3 of step 4 on the zip.

     ```
     py -3.11 kb_build/scan_this_computer.py td_builder_kb_v0.3.0.zip --measured <measurement file>
     ```

     It exits 0.
  4. Read three values for step 6:
     - the sha256 of the zip (PowerShell: `Get-FileHash td_builder_kb_v0.3.0.zip -Algorithm SHA256`);
     - its size in MiB, two decimals;
     - the two pins:

       ```
       py -3.11 scripts/receipt_kb.py --kb <built KB> --print-pins
       ```

  5. Upload it as the file of a new public release. It is not marked as the latest release:
     without `--latest=false` it can take that mark from `v0.2.1`.

     ```
     gh release create kb-v0.3.0 td_builder_kb_v0.3.0.zip --target main --latest=false --title "TD Builder knowledge base 0.3.0" --notes-file <notes file>
     ```

     The notes say what the file is: the knowledge base of TD Builder 0.3.0, the
     TouchDesigner build it follows (`td_build` in `<built KB>/manifest.json`), and its
     sha256. It is fetched by `scripts/fetch_vector_db.py`, not downloaded by hand.
- **Worked when:** the address above downloads the file in a browser that is not logged in,
  and the downloaded file has the same sha256.
- **Never** replace or delete a release file once its pin is merged. Never delete the files
  of the releases `kb-v0.2.2` and `v0.2.0`: rolling back depends on them.

### 6. One pull request: the pin, the manifest and the version

- **Before:** step 5.
- **Do:** on the branch step 5 began, change every other place of both tables in "Where the
  numbers live". Steps 7 to 9 add to the same pull request.
- **Worked when:** `python scripts/docs_lint.py` exits 0, and a search of the tree for `0.2.1`
  and `kb-v0.2.2` finds only records.

### 7. Fetch on the branch and run the lanes that read the knowledge base

- **Before:** step 6. Close every program that runs a TD Builder server from this checkout.
- **Do:**

  ```
  python scripts/fetch_vector_db.py
  ```

  A `KB/` that holds a knowledge base built on this computer is left alone: the script says
  so and names `--replace`. The files it replaces move to `KB/previous-<date>/`.

  ```
  python scripts/check_deps.py
  ```

  ```
  py -3.11 -m pytest tests/engine tests/unit -q --every-file-runs
  ```

  ```
  py -3.11 -m pytest tests/engine/test_chroma_guard.py -q
  ```

  ```
  py -3.11 -m pytest tests/acceptance tests/measure -q
  ```

  ```
  py -3.11 -m pytest tests/retrieval_user -q
  ```

  If check 6 of step 4 (the build gate) has not run on this knowledge base yet, it runs now.

- **Worked when:**
  - the fetch prints `SHA256 verified: <the sha256 of step 5>`;
  - `check_deps.py` is all green;
  - no test fails, and the last three runs pass at least 6, 22 and 12 tests (the floors of
    `kb-full.yml`);
  - `get_server_info` answers `version` `0.3.0`, `kb_version` `0.3.0` and
    `compat.status` `compatible` (`test_p01_server_identity` and `test_p01c_server_compat`
    check this);
  - on the pull request, `CI` and `retrieval-pr` are green.

### 8. Record the retrieval floors again

The search gate compares each nightly run with `eval/baseline.json`. A knowledge base that
grew moves those numbers, so they are recorded again with the published knowledge base.

- **Before:** step 7 (the published knowledge base is in `KB/`), and check 5 of step 4
  passed, or the owner accepted its named drop in writing (step 4).
- **Do:**

  ```
  py -3.11 eval/run_eval.py --backend enhanced --repeats 3 --gt-types eval/ground_truth/operator_types.json --expect-kb-version 0.3.0 --stage-dir <temp folder> --write-baseline
  ```

  This is the nightly's command (`kb-full.yml`, `docs/CI.md` "Retrieval-eval gate"), with
  `--expect-kb-version 0.3.0` added and `--write-baseline` in place of `--out`.
- **Worked when:**
  - `git diff eval/baseline.json` shows `identity.kb_manifest_version` `0.3.0` and a new
    `identity.kb_sha`;
  - a second run with `--out <temp folder>/candidate.json` in place of `--write-baseline`,
    then `python scripts/ci_compare_eval.py eval/baseline.json <temp folder>/candidate.json`,
    exits 0;
  - the pull request says which numbers moved and why.
- **Not moved by a publish:** the pass floors in the workflows (6, 22, 12) and the collection
  floors in `ci.yml`. They count tests, not search results.
- `eval/tool_baseline.json` (`py -3.11 eval/tool_coverage.py`) also describes the knowledge
  base. No lane compares against it. Whether a publish records it again, and whether it
  regenerates the coverage set (`py -3.11 eval/gen_coverage.py --seed 0`): to be confirmed.

### 9. Refresh the identity of the nightly agent baseline

The last step of the nightly `KB-full` run replays the blessed traces and compares with
`eval/agent_eval/baseline.json`. It compares identities first: the knowledge base's version
and hash, the names of the offline tools, the names of the live tools, the scenario set, the
component store. When one differs it refuses (exit 3) and compares nothing. The publish moves
`kb_manifest_version` and `kb_sha`. A refresh without a model run exists for this.

- **Before:** step 7, on a computer with TouchDesigner's file tools.
- **Do:**

  ```
  py -3.11 eval/agent_eval/run_agent_eval.py --lane replay --compare eval/agent_eval/baseline.json --allow-identity-drift
  ```

  It prints each field that differs as `prior=... current=...`, then
  `NON-COMPARABLE (identity drift overridden)`, then the comparison.
- **Go on only when** the line reads `regressions 0`, the exit code is 0, and the fields that
  differ are the ones the publish moved. A changed list of offline tools, or a changed scenario
  set, is not refreshed: it needs blessed traces and a capture
  (`eval/agent_eval/README.md`, "Versioning & identity").
- **Then, by hand** (no command): in `eval/agent_eval/baseline.json`, set each differing field
  of `identity` to its `current` value, with `engine_code_hash` and `git_sha` of the commit the
  replay ran on. Add a note `_provenance.identity_refresh_<date>` with `changed_fields`,
  `evidence` (the replay's counts), `what` and `why`, as the notes of the earlier refreshes
  (`git show 8d1d4ec7:eval/agent_eval/baseline.json`). Change no
  scenario record, pass rate or trace.
- **Worked when:**

  ```
  py -3.11 eval/agent_eval/run_agent_eval.py --lane replay --compare eval/agent_eval/baseline.json --min-compared 6
  ```

  exits 0 without `--allow-identity-drift`.

### 10. Merge, and watch one nightly

- **Before:** steps 6 to 9 are in the pull request and its checks are green.
- **Do:** the pull request is merged. Then start the nightly by hand, or wait for it:

  ```
  gh workflow run kb-full.yml
  ```

- **Worked when:** the run is green in every step. The step "Fetch KB on cache miss" prints
  `SHA256 verified` (the pin changed, so the cache key changed). The Lane R summary reads
  "compared, no regressions".

## Part 3: the full agent capture

### 11. Freeze `main`

- **Before:** step 10. The pin and the version are merged.
- **Do:** nothing merges into `main` from now until step 14 is merged. Check out the head of
  `main` in a clean tree and fetch the knowledge base:

  ```
  git status --porcelain
  ```

  ```
  python scripts/fetch_vector_db.py
  ```

- **Worked when:** the first command prints nothing. The second prints
  `KB/ already populated - nothing to do.` or `SHA256 verified`.
- **Also true before the capture:**
  - TouchDesigner's file tools are installed. Without them a scenario that needs a generated
    `.tox` is skipped, and a skipped gate scenario is not 5 of 5.
  - `claude` is logged in with a subscription. The capture never runs with an API key: a trial
    gets only the environment names on a fixed list (`TRIAL_ENV_KEPT` in
    `run_agent_eval.py`), and `ANTHROPIC_API_KEY` is not on it.
  - The model is the one pinned as `model_id` in `eval/agent_eval/config.json`. Do not pass
    `--model`.
  - The harness sets no effort level. It passes the model and nothing about effort.
  - The checkout holds no `.env` that sets a server setting: the harness captures no baseline
    beside one, and stops before the first trial.
  - No `CLAUDE.md`, `AGENTS.md`, `.claude/CLAUDE.md`, `.claude/rules` or
    `.claude/settings.json` lies in a folder above `eval/agent_eval/runs/`, up to the root of
    the drive. With one there, every trial is booked ERROR.
    `py -3.11 eval/agent_eval/preflight.py` checks, without a model, what a trial would see.
  - Note the committed gate set now. The capture overwrites the file that holds it:

    ```
    git show HEAD:eval/agent_eval/baseline.json
    ```

    The gate set is the list `gate_set` of that file.

### 12. Run the capture

- **Before:** step 11, and:
  - **The owner has been told** the model id (`claude-sonnet-4-6`), the effort (none is set:
    the command line's own default) and the expected share of the weekly limit, **and has said
    yes to this run.**
  - Nothing else runs on the computer for the 3 to 5 hours of the run: no other test run and
    no other agent session.
  - `TD_EVAL_LIVE` is not set. The live scenarios are not in the gate set (step 13).
  - `claude --version` is noted. The command line's version is part of the baseline's
    identity: it must not update itself during the run.
- **Do:**

  ```
  py -3.11 eval/agent_eval/run_agent_eval.py --lane model --capture-baseline --n 5 --spend-cap 50
  ```

  `--spend-cap 50` is needed. The default cap is `sweep_spend_cap_usd` in
  `eval/agent_eval/config.json`, 25. A full capture can cost more, counted at API price
  (the 0.3.0 capture cost 18.12 dollars; the estimate before it was 28 to 32). A sweep that
  reaches the cap stops itself early: every later trial is booked ERROR, the last scenarios
  among them, and the exit code is 2.
- **Worked when:** the summary prints a spend line without `ABORTED`,
  `eval/agent_eval/runs/<run id>/verdicts.json` exists, and `claude --version` reads as it did
  before the run. That is a finished run, not yet a green one.

### 13. Read the result

**Green means, for 0.3.0:** every scenario of the committed gate set (the list noted in
step 11, eleven scenarios today) has five trials and all five are PASS. Read
`scenarios.<id>.trials` in `verdicts.json`. This reading is the rule of this release: the owner
signs it off before the tag (step 16).

Steps 11 to 13 name the gate set and the pass rates as they stood before the 0.3.0 capture
(`git show 8d1d4ec7:eval/agent_eval/baseline.json`): eleven scenarios, `s11` at 0 of 5. The
file that capture wrote has fifteen in its gate set, `s11` among them.

- A gate scenario at 4 of 5 stops the release and goes to the owner. So does one with an
  ERROR or a SKIP among its five: that is not five passes.
- Nothing is demoted automatically. A scenario leaves the gate set only by the owner's
  decision, recorded in the changelog of `eval/agent_eval/README.md`.
- Scenarios outside the committed gate set do not decide. They are reported.

**What the harness does today, where it differs.** Read the trials, not the exit code.

| The harness | What it means here |
|---|---|
| **Exit 0** when no scenario whose file says `"gate": true` has more FAIL than PASS among its scored trials. | Exit 0 is not green. A gate scenario at 4 of 5, or at 3 of 5, still exits 0. |
| **Exit 1** when a scenario whose file says `"gate": true` has more FAIL than PASS. | The flag in the file is not the gate set. Sixteen scenario files carry the flag; eleven scenarios are in the committed gate set. The other five (`s02`, `s04`, `s06`, `s07`, `s11`) can turn the exit code red while every scenario of the gate set is 5 of 5. `s11` stands at 0 of 5 in the committed baseline, so expect exit 1 whenever it runs. |
| **Exit 2** when a scenario scored nothing but ERROR, or the spend cap stopped the sweep. | The run is not a capture. Find the cause, restore the file (below) and run step 12 again. |
| The summary labels a scenario `(gate)` from the flag in its file. | Same as above: check each id against the list of step 11. |
| `--capture-baseline` **rewrites `eval/agent_eval/baseline.json`** at the end of every run, also a stopped one. It works out `gate_set` again from this run alone: a scenario below 5 of 5, or with an ERROR among its five, is moved to `aspirational_set`. A flagged scenario at 5 of 5 joins `gate_set`. | This is an automatic demotion. The file the capture wrote is a proposal. Do not commit it when a scenario of the committed gate set is missing from its `gate_set`. |
| A full capture does not carry `_provenance` forward. | Write a new note before the file is committed (step 14). |
| The live scenarios (`s15` to `s17`) are skipped unless `TD_EVAL_LIVE=1` is set and TouchDesigner answers. `s11` is skipped without a local TouchDesigner that provides `bloom.tox`. | None of the four is in the gate set. |

To put the committed file back after a run that is not kept:

```
git checkout -- eval/agent_eval/baseline.json
```

### 14. Commit the captured baseline

- **Before:** step 13 is green.
- **Do:** compare the new `gate_set` with the list of step 11:

  ```
  git diff eval/agent_eval/baseline.json
  ```

  Add a `_provenance` note: the date, the commit the capture ran on, the run id, the spend.
  Open a pull request with `eval/agent_eval/baseline.json`, and with a changelog line in
  `eval/agent_eval/README.md`.
  If the capture recorded `s18` at 5 of 5, the nightly compares six scenarios, not five:
  `LANE_R_MIN_COMPARED` in `kb-full.yml` changes in the same pull request.
  `eval/agent_eval/tests/test_nightly_replay.py` fails while the two numbers differ.
- **Worked when:** every scenario of the committed gate set is in the new `gate_set`; the
  pull request's `CI` is green; after the merge, `gh workflow run kb-full.yml` ends with the
  Lane R summary "compared, no regressions".
- Between the commit the capture ran on and the tag, only this pull request and records
  (step 15) merge. No code, no knowledge base, no guidance.

## Part 4: the proofs and the tag

The release rule of `eval/agent_eval/README.md` (point 3) names two manual live suites beside
the capture: ladder phases 3 to 5 and Penrose P10 to P12. They are not in this repository and
cannot be run as written. **For 0.3.0** these stand in for them: the live lists (step 15), the
install from nothing (step 17), and the owner's own testing. The owner signs off this
replacement before the tag (step 16). The suites come back into the release rule when they are
in the repository.

### 15. Proof (a): the live lists

- **Before:** step 14 is merged. TouchDesigner is open on the release computer.
- **Do:**
  1. Put the component of the release commit into the project
     (`MCP/td-webserver/README.md`, "Updating"). A `modules` folder beside the `.tox`, or one
     named by `TD_BUILDER_WEBSERVER_MODULES`, wins over the copy inside the `.tox`. To prove
     the copy inside, the one a user gets who carries the `.tox` elsewhere, load a copy of
     `mcp_webserver_base.tox` from a folder with no `modules` beside it, with that variable
     not set.
  2. Call `get_td_info`. Its "MCP API" is the version that runs. The textport line
     `[MCP] webserver modules loaded from ...` says which copy runs and what it was built from.
  3. Run the acceptance probes against the running TouchDesigner. Set `TD_ACCEPT_LIVE=1`
     first: two probes change the open project inside a throwaway container and write a file
     beside it (`tests/README.md`).

     ```
     py -3.11 -m pytest tests\acceptance tests\measure -q
     ```

  4. Run the live lists, and read every answer. The release owner keeps them; they are not in
     the repository. They are those of the component versions this release brings (MCP API
     1.25.0 to 1.28.0). For each change their `CHANGELOG.md` entries name, a list gives the
     call to make and the answer that shows it works. They run in a second, empty
     TouchDesigner, never in a project with work in it.
  5. Record what ran in `docs/WHAT_IS_TESTED.md`, under "TouchDesigner builds", with the
     TouchDesigner build, the MCP API number and the date. Change the date at the top. This
     goes through a pull request.
- **Worked when:** "MCP API" equals `MCP_API_VERSION` of the release commit; the textport
  line names the copy embedded in the `.tox` and that same number; no probe fails; each line
  of the live lists was run and its answer read, and the page says so.

### 16. Tag

- **Before:** steps 1 to 15. `CI` is green on the head of `main`. Nothing but step 14 and
  records merged since the capture.
- **Do:**
  1. **The owner signs off, in writing,** the reading of green of step 13 and what stands in
     for the manual live suites (Part 4), for this release. Without it there is no tag.
  2. Tag the head of `main` you checked, and push the tag. The tag is the owner's.

     ```
     git fetch origin
     ```

     ```
     git rev-parse origin/main
     ```

     That is `<commit>`.

     ```
     git tag -a v0.3.0-beta <commit> -m "TD Builder 0.3.0 beta"
     ```

     ```
     git push origin v0.3.0-beta
     ```

- **Worked when:** `git ls-remote --tags origin v0.3.0-beta` prints two lines, and the one
  ending in `^{}` names `<commit>`. At the tag, `scripts/vector_db_release.json` names
  `kb-v0.3.0` and `SERVER_VERSION` is `0.3.0`.

### 17. Proof (b): install from nothing, on the tag

- **Before:** step 16. The release page is not published yet.
- **Do, the part a workflow covers:**

  ```
  gh workflow run fresh-install.yml -f ref=v0.3.0-beta
  ```

  `fresh-install.yml` does steps 1 to 4 of the README quick start on a clean Windows runner
  with no cache: the venv, `pip install -e ".[dev]"`, `scripts/fetch_vector_db.py`,
  `scripts/check_deps.py`. Then it runs the acceptance and measure tests. It fails when a
  knowledge base file or a model cache is on the runner before the install, when the fetch
  does not print `SHA256 verified`, when the public download needed the `gh` fallback, and
  when fewer than 22 tests pass.

  **It does not cover:** the commands as typed (it runs them in bash with `python -m venv`,
  not in PowerShell with `py -3.11` and `Activate.ps1`); step 5 of the quick start, the
  client; any model; a build that packs a file (the runner has no TouchDesigner, and the two
  build probes accept the packing error there); anything live.
- **Do, by hand, on a computer and user account that never held this project:**
  1. Check out the tag into a new folder:

     ```
     git clone --branch v0.3.0-beta https://github.com/TrueFiasco/TD_Builder_alpha.git
     ```

  2. Follow "Quick start" of the README at the tag, steps 1 to 5, exactly as typed, in
     PowerShell. Use the setup page of one client for step 5. Type nothing the page does not
     say. Where the page is wrong or leaves something out, that is a finding: write it down.
  3. In the client, call `get_server_info`.
  4. Ask the client for one small project, built offline with `td_build_project`. Open the
     file in TouchDesigner 2025.33550, the build the knowledge base follows (`td_build` in
     `KB/manifest.json`).
  5. Drag `MCP/td-webserver/mcp_webserver_base.tox` of that checkout into the project. Call
     `get_td_info`. Make one live edit: create an operator or set a parameter.
  6. Save with the save tool, `save_td_project` with `mode` `increment`: it saves the unsaved
     work to the next numbered file, and the project moves to it. (Its default, `checkpoint`,
     only copies the file saved last.)
  7. Make one more live edit, then ask the client to quit TouchDesigner with a script
     (`project.quit()`). The call is held back, and its answer says what is unsaved. Save
     again as in item 6 and ask for the quit again: now it runs at once.
- **Worked when:** the workflow run is green; nothing had to be typed that the pages do not
  say; `get_server_info` answers `version` `0.3.0` and `compat.status` `compatible`; the built
  file opens in TouchDesigner 2025.33550 with the operators asked for, and no window stops it
  opening; `get_td_info` shows the "MCP API" of the tag; the edit is visible in TouchDesigner;
  the save tool wrote the next numbered file; the quit over unsaved work was held back, and
  after the save it ran.
- **If it fails:** stop. The release page is not published, and the tag stays as it is
  ("Never"). The fix merges like any change and gets a new tag, whose name the owner chooses.
  The list runs again from the first step the fix touches; a change of code, knowledge base or
  guidance needs a new capture (Part 3).

### 18. Publish the release page

- **Before:** step 17.
- **Do:** make the GitHub release for the tag `v0.3.0-beta`, marked as a pre-release, with
  "beta" in its title. The release page is the owner's. It needs no file: the knowledge base
  is the file of `kb-v0.3.0`. `--verify-tag` stops it when the tag is not on GitHub, so it
  never makes a tag of its own:

  ```
  gh release create v0.3.0-beta --verify-tag --prerelease --title "TD Builder 0.3.0 beta" --notes-file <notes file>
  ```

  The notes file says:
  1. **What it is.** Two MCP servers, offline and live, the knowledge base, no API key
     (the first part of the README). Server `0.3.0`, knowledge base `0.3.0`, the TouchDesigner
     build the knowledge base follows (`td_build` in `KB/manifest.json`), the component's MCP
     API number.
  2. **How to install or update.** The quick start of the README at the tag. For an update:
     run `python scripts\fetch_vector_db.py` again with the AI app closed, and swap the
     component in the project (README, "Updating the TouchDesigner component").
  3. **What the beta does not do.** Take it from `docs/KNOWN_ISSUES.md` at the tag: each row
     whose status is not "Works", "Fixed" or "Closed", in one line, and a link to the page.
     Today that covers at least: no automatic run of the expert prompts one after the other;
     the live port open to the network by default, over plain HTTP, with a token; a script
     that opens a dialog blocks TouchDesigner; parameter names checked at the top level only;
     six component types built empty; `td_validate` cannot read inside an unregistered
     `external_tox` file; `find_similar_networks` empty for about one example in five. The
     page at the tag decides, not this sentence.
  4. **What was never tested.** Link `docs/WHAT_IS_TESTED.md` at the tag, and name its short
     list: which operating systems, TouchDesigner builds and clients have a recorded run.
  5. **Where to report a problem.** The repository's GitHub issues. A report can carry the
     bundle `py -3.11 scripts/export_feedback.py` writes (`Config/SETTINGS.md`): it is local,
     redacted, and to be read before it is attached.
  6. **How to go back.** The section below, in two lines.
- **Worked when:** the release page is public, marked pre-release, and a browser that is not
  logged in reads it. Its links open pages at the tag, not on `main`.

**The beta is public and proven when** steps 1 to 18 are done, the captured baseline and the
record of step 15 are on `main`, the green `fresh-install` run on the tag is linked from the
pull request or the page that closes the release, and the installed copy on the release
computer, the one its clients run, is the tagged one:

```
git -C <installed copy> describe --tags --exact-match
```

prints `v0.3.0-beta`.

## Rolling back

The previous tag and the previous pinned knowledge base still install. That holds as long as
no release file is deleted or replaced (step 5). Two older files are in use:
`td_builder_kb_v0.2.0.zip` on the release `v0.2.0`, which the tag `v0.2.1` pins, and
`td_builder_kb_v0.2.2.zip` on the release `kb-v0.2.2`, which `main` pinned before step 6.

- **A user goes back to the previous tag** in a new folder, with the quick start of the README
  at that tag:

  ```
  git clone --branch v0.2.1 https://github.com/TrueFiasco/TD_Builder_alpha.git
  ```

  Each tag pins its own knowledge base in `scripts/vector_db_release.json`, so its fetch brings
  the one that fits. In TouchDesigner, the component of that checkout replaces the newer one.

  Going back inside the folder of the beta needs one more step. The fetch script of `v0.2.1`
  skips a `KB/` that already holds a knowledge base, whichever it is. So after
  `git checkout v0.2.1`, close the AI app and move the fetched files out of `KB/` (the entries
  of `contents` in `scripts/vector_db_release.json`, and `kb_receipt.json`). Then run
  `pip install -e ".[dev]"` and `python scripts\fetch_vector_db.py`.
- **`main` goes back** by reverting the pull request of step 6 whole: the pin, the manifest and
  the version together. A `0.3.0` server beside the `0.2.2` knowledge base runs degraded, so
  neither goes back alone. The baselines of steps 8 and 9 are in it and go back with it.
  Step 14 is a pull request of its own on the same `eval/agent_eval/baseline.json`: revert it
  first, then the one of step 6. On such a
  `main`, `python scripts\fetch_vector_db.py` replaces a fetched `0.3.0` knowledge base with
  the pinned one and moves the old files to `KB/previous-<date>/`.
- **To see that the previous tag installs:**

  ```
  gh workflow run fresh-install.yml -f ref=v0.2.1
  ```

  No tag has been installed by this workflow before (`docs/CI.md`, "Fresh install"), and the
  workflow is newer than that tag. A red run is read step by step. It does not by itself mean
  the tag is broken.
- **The release page:** a published release is not deleted, and its tag stays ("Never").
  Whether the beta is withdrawn is the owner's decision. If it is, its page says so at the top
  and names the tag of the fix:

  ```
  gh release edit v0.3.0-beta --notes-file <notes file>
  ```

## Related pages

- [`docs/CI.md`](CI.md): the lanes, the floors, the nightly's exit codes.
- [`eval/agent_eval/README.md`](../eval/agent_eval/README.md): the agent eval, its release rule,
  identities and re-baselining.
- [`kb_build/README.md`](../kb_build/README.md): the knowledge base build.
- [`MCP/td-webserver/README.md`](../MCP/td-webserver/README.md): the bridge component.
- [`docs/KNOWN_ISSUES.md`](KNOWN_ISSUES.md) and [`docs/WHAT_IS_TESTED.md`](WHAT_IS_TESTED.md):
  the source of the release page's limits.
