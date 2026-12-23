# What is tested, and what is not

Last updated 2026-12-23, for `main` after v0.2.1 (checked on `a2be8f60`).

This page says what TD Builder has been run on and what it has never been run on, so you can
decide how far to rely on it. Every line comes from the test suite, the CI lanes in
[`.github/workflows/`](../.github/workflows/) or a dated written record, and names its source.
"No record" means none of those holds a run. Known faults are a different list:
[KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## In short

- **Everything that needs TouchDesigner has been run on Windows only**, on the maintainer's
  machine. The CI runners (Windows and Linux) have no TouchDesigner. Nothing has been run on macOS.
- **Python 3.11 only.**
- **The published knowledge base (0.2.2) follows TouchDesigner 2025.33070.** The operator census,
  the builder's input limits and the corrections for the next KB build follow 2025.33550, and most
  live checks since 2026-12-18 ran there. One built `.tox` has been opened in 2025.33550; no
  acceptance probe or agent eval has run there.
- **Claude Code is the only client with recorded runs of the tools**, and the scored ones use the
  offline server only. No scored run of the live tools exists from any client.

## Operating systems

| System | What has run there | What has never run there |
|---|---|---|
| Windows, GitHub `windows-latest` runner | Every pull request and push: the hermetic lane (engine and unit tests without the knowledge base, then the agent eval's harness tests) and the engine-kb lane (the engine and unit tests with it). Nightly: the chroma guard, the acceptance and smoke gate, the retrieval tests and eval, the agent eval's scorer tests and its replay lane. Weekly: a fresh install from nothing (run once so far, see below). Pull requests that touch search: the retrieval-pr lane. | TouchDesigner. A hosted runner cannot have it, so every test that needs it skips there. |
| Windows, the maintainer's machine | Everything that needs TouchDesigner (the build gate, the live acceptance probes, the live checks of the webserver component, the census and parameter measurements, the component parser against the palette TouchDesigner ships), and the agent eval's model lane. | — |
| Linux, GitHub `ubuntu-latest` runner | Every pull request and push: the docs lint, the skill lint and the hermetic lane (engine and unit tests without the knowledge base, then the agent eval's harness tests). | The servers with the knowledge base, the acceptance gate, a fresh install, anything with TouchDesigner. |
| macOS | Nothing. | No CI lane runs on macOS and no run is recorded. The macOS paths in the setup pages have never been run. |

**What has run so far** (GitHub's run history, read on 2026-12-23):

- Every job of the four workflows has run at least once.
- The weekly fresh install has run once: on 2026-12-21, on its Monday schedule. It passed: the
  knowledge base came over HTTPS and was verified, and the acceptance suite gave 49 passed,
  5 skipped. It has never been run by hand, so no release tag has been installed this way.
- The nightly replay lane runs, but it has compared nothing since 2026-12-20. It refuses to
  compare because the list of live tools changed after its baseline was stamped; the last
  comparison ran on 2026-12-19. The rest of the nightly passed on those nights.

Sources: `.github/workflows/ci.yml`, `kb-full.yml`, `fresh-install.yml`, `retrieval-pr.yml`;
`gh run list` for each workflow and the logs of the fresh-install run of 2026-12-21 and the nightly
runs of 2026-12-19 to 2026-12-22; [docs/CI.md](CI.md) ("Build-gate disposition", "TD-dependence and
CI"); [eval/agent_eval/README.md](../eval/agent_eval/README.md) (the model lane runs on the
maintainer's machine only).

## Python

| Version | Status |
|---|---|
| 3.11 | Every CI lane pins it. Recommended. |
| 3.10, 3.12, 3.13 | Allowed by `pyproject.toml` (`>=3.10,<3.14`). No lane runs them and no run is recorded. |
| 3.14 and later | Not supported (ChromaDB has no wheel); `pyproject.toml` refuses it. |

Sources: the `python-version` of every workflow; `pyproject.toml`; [PREREQUISITES.md](../PREREQUISITES.md).

## TouchDesigner builds

| Build | What has been run | What has not |
|---|---|---|
| 2025.32460 | The knowledge base of v0.2.0 was indexed from it. | Not used since: the knowledge base now follows 2025.33070. |
| 2025.32820 | Release 0.2.1 was certified against it, with a census of 647 operators. The build gate's live ground truth was captured on it, and the palette registry (277 components) was harvested from it. | — |
| 2025.33070 (the published knowledge base, 0.2.2, follows it) | Census of 650 operators. Parameter names were measured on it, and the input counts of all 650 operators read from it. The live tools were reworked after the upgrade to it (webserver MCP API 1.7.0). Built custom parameters and POP point lists were loaded in it and read back. The webserver's listen address was measured on it: every interface by default, this machine only with the local-only lock. On 2026-12-18: four guidance facts (pull request 104), each edit as one undo step (106, MCP API 1.9.0) and where a GLSL compile failure shows (107). | No record of a full build-gate run on this build; the gate still compares against the 2025.32820 ground truth. |
| 2025.33550 (the census, the builder's input limits and the next KB build follow it) | From 2026-12-18 to 2026-12-20: the webserver component (MCP API 1.8.0) answered an info call, 13 scripts and the operator census (655 operators, committed with pull request 113); every parameter of every creatable operator was measured and compared with 2025.33070, and the corrections of the next KB build are made from that measurement (113); old names of renamed parameters, and 28 menu words the measurement no longer lists, were tried (113); one `.tox` built offline with the five new operators, a wire and three menu values was opened in it with no error (113); the parameter advice and the GLSL templates of the expertise files were checked and compiled (114, 117); guidance facts on instancing, POPs, materials, timers, extensions and the Lister were checked (recorded in 119); the numbered save was measured (122, also on 2025.33070). Each new webserver component, MCP API 1.11.0 to 1.15.0, ran as a second copy on its own port beside the installed one, its edits inside a scratch component deleted afterwards (pull requests 125, 126, 127, 129, 131, 140); pull request 129 also ran the new live client against the installed 1.13.0 component. On 2026-12-23 the 1.15.0 and the installed 1.14.0 component answered the five error tools with the same bytes on one scratch network holding a shader that does not compile, a failed callback, a warning and a plain error (140). Also on 2026-12-23, for the live client rewritten as one table (pull request 151): all 24 live tools were called through the client of `main` and through the new client against one 1.15.0 component on its own port (29 calls each, edits in a scratch component deleted afterwards). Both clients sent the same requests, and each, given the other's raw replies, gave the other's answer byte for byte. The new client then made 21 calls (18 tools) against the installed 1.14.0 component: no "older component" sentence appeared, and `main`'s client gives the same answers from those replies. | No other built file opened in it, no acceptance probe, no agent eval. The published knowledge base lacks its 5 new operators and 40 new parameters until the next KB build. The Follow Agent toggle (pull request 127) was not checked with the owner watching, as its ticket asked. |
| Any other build, and builds before 2025 | Nothing recorded. | [PREREQUISITES.md](../PREREQUISITES.md) asks for 2025 or later. |

Sources: [CHANGELOG.md](../CHANGELOG.md) (the 0.2.1 section; "The knowledge base is rebuilt"; "Live
tools after the TouchDesigner 2025.33070 upgrade"; the custom-parameter and POP-point entries);
[eval/build_gate/README.md](../eval/build_gate/README.md); [KNOWN_ISSUES.md](KNOWN_ISSUES.md)
(palette components, live-server auth); `kb_build/corrections_data/`; `MCP/engine/core/op_inputs.json`;
`KB/manifest.json` (`td_build`); `eval/ground_truth/td_census.json`; for 2025.33550 on 2026-12-18,
the maintainer's written comparison with 2025.33070 (kept outside this repository); the descriptions
of pull requests 104, 106, 107, 113, 114, 117, 119, 122, 125, 126, 127, 129 and 131.

## Clients

| Client | What has been run | What has not |
|---|---|---|
| Claude Code, command line | The agent eval's model lane: `claude -p` with the offline server, model `claude-sonnet-4-6`. Baseline captures in July 2026 on CLI 2.1.81 (the last, recorded 2026-07-18: 30 trials, all passed; gate set of 11 scenarios). One pass over the 17 offline scenarios on CLI 2.1.283 on 2026-12-17, all passed. One trial of the skill arm on s01, CLI 2.1.283, 2026-12-18: passed, and the model loaded `td-builder-howto` from the trial's own folder. Delivery of the servers' always-on rules was observed in Claude Code (command line, the copy bundled with the desktop app, cowork). The commands of [the Claude Code setup page](SETUP/claude-code.md): the server commands on 2026-12-18, the skill-install commands on 2026-12-23. | The live eval scenarios (s15–s17) have never been captured, so there is no scored run of the live tools. Pull request 105 (merged 2026-12-19) found that the 2026-12-17 trials also received the maintainer's own Claude Code memory notes, so that pass measured the model plus those notes; the July captures did not. Trials since that pull request run with the notes switched off. One skill-arm trial is a first data point, not a measurement. |
| Claude Desktop | Only how the servers' rules and tool descriptions reach the model was observed: the rules are not shown, and tool descriptions are deferred and cut short until a tool is loaded. | No recorded build and no recorded use of the live tools. |
| Cursor | Nothing recorded. The note on how rules arrive assumes they do not; that was not observed. | No recorded run of the setup page or of any tool. |
| ChatGPT Desktop | Nothing recorded. The note on how rules arrive cites the client's documentation, not a run. | No recorded run of the setup page or of any tool. |
| Other MCP clients (for example Cline, Continue) | Nothing recorded. | — |

Sources: [eval/agent_eval/README.md](../eval/agent_eval/README.md) (the changelog at its end);
[eval/agent_eval/AB_GUIDANCE.md](../eval/agent_eval/AB_GUIDANCE.md) ("A first smoke trial");
`eval/agent_eval/baseline.json` (`identity`, `gate_set`, `model_lane_check`);
[docs/NON_NEGOTIABLES.md](NON_NEGOTIABLES.md) ("How this reaches the model");
[MCP/COMM_LAYER.md](../MCP/COMM_LAYER.md) (the clients it names); pull request 105's description.

## Kinds of project

| Kind | What has been run | What has not |
|---|---|---|
| One operator at a time, built offline | The build gate builds each operator offline, collapses and expands it with TouchDesigner's own tools and compares it with a live capture. The README reports 636 of 636 operator tokens exact. | It runs in no CI lane: it is a local check before merging a builder change. |
| Small networks built offline by an agent | 11 build scenarios: a CHOP chain with an expression, TOP feedback, SOP displacement, instancing, a palette component (audioAnalysis), a GLSL TOP and a GLSL POP shader, a CHOP Execute callback, an external `.tox` reference, one design as both `.tox` and `.toe`, and a scene of 12 or more operators in three families. Plus three scenarios that register a user's component and find it again. Scored from the files on disk and a separate run of the validator. | The eval does not open the built files in TouchDesigner. On the CI runner the nightly replay skips every scenario that builds a file (no TouchDesigner tools there): only s09, s14 and s19–s21 are compared (s18 is replayed, but has no pass rate in the baseline, so it cannot fail the run). |
| Built files opened in TouchDesigner | Custom parameters and POP point lists, built and read back in 2025.33070. Wires into and out of palette components survive loading. A `.tox` with the five operators new in 2025.33550 opened there with the right types, wire and values (pull request 113). | A component that is only partly wired from outside "is not yet confirmed in TD". |
| Live edits in an open project | The acceptance probes P10 and P16–P21: class docs, identity, topology, capture, diagnostics, mutation status, a create-edit-delete round trip inside a throwaway container (P19) and a save checkpoint (P20). P19 and P20 run only with `TD_ACCEPT_LIVE=1`; with TouchDesigner closed the others pass on the "not running" answer. The release checklist names two manual live suites (ladder phases 3–5, Penrose P10–P12). From 2026-12-18 the changes to the webserver component's behaviour were checked by hand before merging, in a scratch component of a test project, and each pull request's description records the steps and results (pull requests 106, 122, 125, 126, 127, 129, 131, 140, 151). The quality pass of pull request 128 changed the component's code without a live check. | Never against a running TouchDesigner in CI. The three live eval scenarios have never been captured. The steps and results of the manual suites are not in this repository. |
| Existing files read offline | The acceptance probes for `expand_toe_file`; scenario s11 reads Derivative's `bloom.tox` (0 of 5 at its baseline, a known gap). | — |
| Network setups | With the local-only lock on, a call to the machine's own network address was refused (pull request 102). | No recorded run with the client on one machine and TouchDesigner on another. |
| A project playing a show | — | No record of live tools used while a project plays a show (the build rules say not to). |

Sources: [eval/build_gate/README.md](../eval/build_gate/README.md); [docs/CI.md](CI.md)
("Build-gate disposition", "Agent-eval Lane R"); [README.md](../README.md) ("Measured, not
promised"); `eval/agent_eval/scenarios/`; [tests/README.md](../tests/README.md) and
`tests/acceptance/test_acceptance.py`; [KNOWN_ISSUES.md](KNOWN_ISSUES.md) (palette components, wires
into components); [CHANGELOG.md](../CHANGELOG.md) ("How to build is chosen by the job"); the
descriptions of pull requests 102, 106, 113, 122, 125, 126, 127, 128, 129, 131, 140 and 151.

## When this page changes

A pull request updates this page, in the same pull request, when it:

- adds, removes or changes a check that runs against a running TouchDesigner or TouchDesigner's
  file tools (a live acceptance probe, a live eval scenario, a build-gate track), or changes which
  of them run in CI;
- adds or removes a CI lane, a runner operating system or a Python version;
- records a run on a TouchDesigner build, operating system or client this page does not list, or
  moves the knowledge base to another TouchDesigner build.

It also changes the date at the top. A run reported only in a pull request's own text, without an
update here, leaves this page wrong.

The docs lint (`scripts/docs_lint.py`, rule `live-coverage-named`) fails a pull request when a live
acceptance probe (a test in `tests/acceptance/test_acceptance.py` that takes `live_probe`) or a live
eval scenario (one that requires `td_live_running`) is not named on this page, and when this section
or the pointers to it in [docs/CI.md](CI.md) and [tests/README.md](../tests/README.md) are gone. It
cannot tell whether a recorded run is described here: that part rests on the author.
