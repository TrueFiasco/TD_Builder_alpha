# What is tested, and what is not

Last updated 2026-12-18, for `main` after v0.2.1.

This page says what TD Builder has been run on and what it has never been run on, so you can
decide how far to rely on it. Every line comes from the test suite, the CI lanes in
[`.github/workflows/`](../.github/workflows/) or a dated written record, and names its source.
"No record" means none of those holds a run. Known faults are a different list:
[KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## In short

- **Everything that needs TouchDesigner has been run on Windows only**, on the maintainer's
  machine. The CI runners (Windows and Linux) have no TouchDesigner. Nothing has been run on macOS.
- **Python 3.11 only.**
- **TouchDesigner 2025.33070** is the build the knowledge base follows and where the recent live
  checks ran. On 2025.33550 only a few checks have been run, on one day.
- **Claude Code is the only client with recorded runs of the tools**, and the scored ones use the
  offline server only. No scored run of the live tools exists from any client.

## Operating systems

| System | What has run there | What has never run there |
|---|---|---|
| Windows, GitHub `windows-latest` runner | Every pull request and push: the hermetic lane (engine and unit tests without the knowledge base) and the engine-kb lane (the same tests with it). Nightly: the acceptance and smoke gate, the retrieval tests and eval, and the agent eval's replay lane. Weekly: a fresh install from nothing. Pull requests that touch search: the retrieval-pr lane (advisory). | TouchDesigner. A hosted runner cannot have it, so every test that needs it skips there. |
| Windows, the maintainer's machine | Everything that needs TouchDesigner (the build gate, the live acceptance probes, the live checks of the webserver component, the census and parameter measurements), and the agent eval's model lane. | — |
| Linux, GitHub `ubuntu-latest` runner | Every pull request and push: the docs lint and the hermetic lane (engine and unit tests without the knowledge base). | The servers with the knowledge base, the acceptance gate, a fresh install, anything with TouchDesigner. |
| macOS | Nothing. | No CI lane runs on macOS and no run is recorded. The macOS paths in the setup pages have never been run. |

Sources: `.github/workflows/ci.yml`, `kb-full.yml`, `fresh-install.yml`, `retrieval-pr.yml`;
[docs/CI.md](CI.md) ("Build-gate disposition", "TD-dependence and CI");
[eval/agent_eval/README.md](../eval/agent_eval/README.md) (the model lane runs on the maintainer's
machine only).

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
| 2025.33070 (the knowledge base follows it) | Census of 650 operators. Parameter names were measured on it, and the input counts of all 650 operators read from it. The live tools were reworked after the upgrade to it (webserver MCP API 1.7.0). Built custom parameters and POP point lists were loaded in it and read back. The webserver's listen address was measured on it: every interface by default, this machine only with the local-only lock. | No record of a full build-gate run on this build; the gate still compares against the 2025.32820 ground truth. |
| 2025.33550 | On 2026-12-18 only: the webserver component (MCP API 1.8.0) answered an info call, 13 scripts and the operator census; every parameter of every creatable operator was measured and compared with 2025.33070; old names of renamed parameters were tried. | Nothing else: no built file opened in it, no acceptance probe, no agent eval. The knowledge base lacks its 5 new operators and 40 new parameters. |
| Any other build, and builds before 2025 | Nothing recorded. | [PREREQUISITES.md](../PREREQUISITES.md) asks for 2025 or later. |

Sources: [CHANGELOG.md](../CHANGELOG.md) (the 0.2.1 section; "The knowledge base is rebuilt"; "Live
tools after the TouchDesigner 2025.33070 upgrade"; the custom-parameter and POP-point entries);
[eval/build_gate/README.md](../eval/build_gate/README.md); [KNOWN_ISSUES.md](KNOWN_ISSUES.md)
(palette components, live-server auth); `kb_build/corrections_data/`; `MCP/engine/core/op_inputs.json`;
for 2025.33550, the maintainer's written comparison with 2025.33070 of 2026-12-18 (kept outside this
repository).

## Clients

| Client | What has been run | What has not |
|---|---|---|
| Claude Code, command line | The agent eval's model lane: `claude -p` with the offline server, model `claude-sonnet-4-6`. Baseline captures in July 2026 on CLI 2.1.81 (the last, recorded 2026-07-18: 30 trials, all passed; gate set of 11 scenarios). One pass over the 17 offline scenarios on CLI 2.1.283 on 2026-12-17, all passed. Delivery of the servers' always-on rules was observed in Claude Code (command line, the copy bundled with the desktop app, cowork). The commands of [the Claude Code setup page](SETUP/claude-code.md), on 2026-12-18. | The live eval scenarios (s15–s17) have never been captured, so there is no scored run of the live tools. Pull request 105 (open) found that the 2026-12-17 trials also received the maintainer's own Claude Code memory notes, so that pass measured the model plus those notes; the July captures did not. |
| Claude Desktop | Only how the servers' rules and tool descriptions reach the model was observed: the rules are not shown, and tool descriptions are deferred and cut short until a tool is loaded. | No recorded build and no recorded use of the live tools. |
| Cursor | Nothing recorded. The note on how rules arrive assumes they do not; that was not observed. | No recorded run of the setup page or of any tool. |
| ChatGPT Desktop | Nothing recorded. The note on how rules arrive cites the client's documentation, not a run. | No recorded run of the setup page or of any tool. |
| Other MCP clients (for example Cline, Continue) | Nothing recorded. | — |

Sources: [eval/agent_eval/README.md](../eval/agent_eval/README.md) (the changelog at its end);
`eval/agent_eval/baseline.json` (`identity`, `gate_set`, `model_lane_check`);
[docs/NON_NEGOTIABLES.md](NON_NEGOTIABLES.md) ("How this reaches the model");
[MCP/COMM_LAYER.md](../MCP/COMM_LAYER.md) (the clients it names); pull request 105's description.

## Kinds of project

| Kind | What has been run | What has not |
|---|---|---|
| One operator at a time, built offline | The build gate builds each operator offline, collapses and expands it with TouchDesigner's own tools and compares it with a live capture. The README reports 636 of 636 operator tokens exact. | It runs in no CI lane: it is a local check before merging a builder change. |
| Small networks built offline by an agent | 11 build scenarios: a CHOP chain with an expression, TOP feedback, SOP displacement, instancing, a palette component (audioAnalysis), a GLSL TOP and a GLSL POP shader, a CHOP Execute callback, an external `.tox` reference, one design as both `.tox` and `.toe`, and a scene of 12 or more operators in three families. Plus three scenarios that register a user's component and find it again. Scored from the files on disk and a separate run of the validator. | The eval does not open the built files in TouchDesigner. On the CI runner the nightly replay skips every scenario that builds a file (no TouchDesigner tools there): only s09, s14 and s19–s21 are compared (s18 is replayed, but has no pass rate in the baseline, so it cannot fail the run). |
| Built files opened in TouchDesigner | Custom parameters and POP point lists, built and read back in 2025.33070. Wires into and out of palette components survive loading. | A component that is only partly wired from outside "is not yet confirmed in TD". |
| Live edits in an open project | The acceptance probes P10 and P16–P21: class docs, identity, topology, capture, diagnostics, mutation status, a create-edit-delete round trip inside a throwaway container (P19) and a save checkpoint (P20). P19 and P20 run only with `TD_ACCEPT_LIVE=1`; with TouchDesigner closed the others pass on the "not running" answer. The release checklist names two manual live suites (ladder phases 3–5, Penrose P10–P12). | Never against a running TouchDesigner in CI. The three live eval scenarios have never been captured. The steps and results of the manual suites are not in this repository. |
| Existing files read offline | The acceptance probes for `expand_toe_file`; scenario s11 reads Derivative's `bloom.tox` (0 of 5 at its baseline, a known gap). | — |
| Network setups | With the local-only lock on, a call to the machine's own network address was refused (pull request 102). | No recorded run with the client on one machine and TouchDesigner on another. |
| A project playing a show | — | No record of live tools used while a project plays a show (the build rules say not to). |

Sources: [eval/build_gate/README.md](../eval/build_gate/README.md); [docs/CI.md](CI.md)
("Build-gate disposition", "Agent-eval Lane R"); [README.md](../README.md) ("Measured, not
promised"); `eval/agent_eval/scenarios/`; [tests/README.md](../tests/README.md) and
`tests/acceptance/test_acceptance.py`; [KNOWN_ISSUES.md](KNOWN_ISSUES.md) (palette components, wires
into components); [CHANGELOG.md](../CHANGELOG.md) ("How to build is chosen by the job"); pull request
102's description.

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
