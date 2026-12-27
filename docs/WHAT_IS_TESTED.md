# What is tested, and what is not

Last updated 2026-12-27, for release 0.3.0.

This page says what TD Builder has been run on and what it has never been run on, so you can
decide how far to rely on it. Every line comes from the test suite, the CI lanes in
[`.github/workflows/`](../.github/workflows/) or a dated written record, and names its source.
"No record" means none of those holds a run. Known faults are a different list:
[KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## In short

- **Everything that needs TouchDesigner has been run on Windows only**, on the maintainer's
  machine. The CI runners (Windows and Linux) have no TouchDesigner. Nothing has been run on macOS.
- **Python 3.11 only.**
- **The published knowledge base (0.3.0) follows TouchDesigner 2025.33550**, as the operator census
  and the builder's input limits do, and most live checks since 2026-12-18 ran there. Built files opened in 2025.33550: one `.tox`, three
  `.toe` files, the components of the starting-value measurement, the ten `.tox` files that proved
  the builder writes those starting values, the files of the build-number measurement, those of
  tickets 102 and 156 (read with cooking off and on), and the 23 stored GLSL builds of the second
  skills A/B round. The acceptance probes and the live lists of this release ran there on
  2026-12-27; no agent eval scenario has. In 2025.33070 a file that names 2025.33550 opens only
  after a dialog; every built file names 2025.31760, and a built `.toe` that names it opened there
  with none.
- **Claude Code is the only client with recorded runs of the tools**, and the scored ones use the
  offline server only. No scored run of the live tools exists from any client.

## Operating systems

| System | What has run there | What has never run there |
|---|---|---|
| Windows, GitHub `windows-latest` runner | Every pull request and push: the hermetic lane (engine and unit tests without the knowledge base, then the agent eval's harness tests) and the engine-kb lane (the engine and unit tests with it). Nightly: the chroma guard, the acceptance and smoke gate, the retrieval tests and eval, the agent eval's scorer tests and its replay lane. Weekly: a fresh install from nothing (run once so far, see below). Pull requests that touch search: the retrieval-pr lane. | TouchDesigner. A hosted runner cannot have it, so every test that needs it skips there. |
| Windows, the maintainer's machine | Everything that needs TouchDesigner (the build gate, the live acceptance probes, the live checks of the webserver component, the census and parameter measurements, the component parser against the palette TouchDesigner ships), and the agent eval's model lane, including the 48 trials of the second skills A/B round (see "Clients"). A second build into a folder that OneDrive syncs, with OneDrive running (ticket 71). | The three live eval scenarios (s15–s17): never captured, so no scored run of the live tools. No record of a fresh install from nothing there (only the weekly CI job has run one). The build gate still compares against the 2025.32820 ground truth, also when it runs with 2025.33550. No client on another machine (see "Network setups"). |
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

Each lane also has a floor, the fewest tests it must collect or pass. In the two test lanes of
every pull request the floor sees only a lane that is nearly empty; there a test file that ran no
test fails the lane too, and is named. The floors, how to measure them and this check are in
[docs/CI.md](CI.md) ("Floors").

Sources: `.github/workflows/ci.yml`, `kb-full.yml`, `fresh-install.yml`, `retrieval-pr.yml`;
`gh run list` for each workflow and the logs of the fresh-install run of 2026-12-21 and the nightly
runs of 2026-12-19 to 2026-12-22; [docs/CI.md](CI.md) ("Floors", "Build-gate disposition",
"TD-dependence and CI"); [eval/agent_eval/README.md](../eval/agent_eval/README.md) (the model lane
runs on the maintainer's machine only); [eval/build_gate/README.md](../eval/build_gate/README.md)
(the ground truth); `eval/agent_eval/baseline.json` (no entry for s15–s17); the session note
`sync-and-live-checks-70-71-72.md` of 2026-12-23 (ticket 71, kept outside this repository) and
pull request 133.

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
| 2025.32460 | The knowledge base of v0.2.0 was indexed from it. | Not used since: the knowledge base now follows 2025.33550. |
| 2025.32820 | Release 0.2.1 was certified against it, with a census of 647 operators. The build gate's live ground truth was captured on it, and the palette registry (277 components) was harvested from it. | It is no longer installed on the maintainer's machine (pull request 144), and no run after release 0.2.1 is recorded on it: none of the webserver components from MCP API 1.7.0 on and none of the builder's changes since. |
| 2025.33070 (knowledge base 0.2.2 followed it) | Census of 650 operators. Parameter names were measured on it, and the input counts of all 650 operators read from it. The live tools were reworked after the upgrade to it (webserver MCP API 1.7.0). Built custom parameters and POP point lists were loaded in it and read back. The webserver's listen address was measured on it: every interface by default, this machine only with the local-only lock. On 2026-12-18: four guidance facts (pull request 104), each edit as one undo step (106, MCP API 1.9.0) and where a GLSL compile failure shows (107). The numbered save was measured on it too (122). On 2026-12-23 the component parser read its palette (see "Existing files read offline"). Also on 2026-12-23, the build number a built file names (ticket 100, pull request 198): built `.toe` files, each opened in a 2025.33070 process of its own whose Execute DAT read the operators and quit. One that names 2025.33070 and one that names 2025.31760 (the number every built file names; here with ticket 100's 12 parameters written) opened with no dialog. The 33070-numbered `.toe`, renumbered 2025.33550, opened only after a "File load version conflict" dialog, which held the load until the owner pressed OK, and then read like the 33070-numbered one. A script's `loadTox()` of a `.tox` that names 2025.33550 stopped on the same dialog, and nothing after it ran. In the 31760-numbered file the seven parameters that exist in 2025.33070 read as written; the five that are new in 2025.33550 each put a "Skipping unrecognized parameter" warning on their node. | No record of a full build-gate run on this build; the gate still compares against the 2025.32820 ground truth. No record of a webserver component from MCP API 1.11.0 on running in it. |
| 2025.33550 (the published knowledge base, 0.3.0, the census and the builder's input limits follow it) | The census, the parameter measurements, most live checks since 2026-12-18 and the built files opened in it: listed by date below this table. | No agent eval scenario has run in it; the stored A/B builds were loaded by hand after their trials. MCP API 1.16.0, 1.17.0 and 1.18.0 ran only as second copies beside the installed 1.15.0 one (pull requests 165, 200 and 222); 1.19.0, 1.20.0, 1.22.0, 1.24.0 and 1.25.0 also ran in the open project. 1.21.0 and 1.23.0 never ran by themselves; what they changed ran as part of 1.22.0 and 1.24.0. 1.26.0 and 1.27.0 ran in empty projects on 2026-12-26, and 1.28.0, the component of this release, beside 1.27.0 there; on 2026-12-27 1.28.0 ran by itself in two empty projects, with the lists of 1.25.0 to 1.28.0. No live list has run in a project with work in it. The measurements of tickets 92 and 93 left out the 65 device and window operators, and the proof of ticket 101 did not load 48 network, device, audio and SDK operators (58 written values; pull request 192). The Follow Agent toggle (pull request 127) was not checked with the owner watching, as its ticket asked. |
| Any other build, and builds before 2025 | Nothing recorded. | [PREREQUISITES.md](../PREREQUISITES.md) asks for 2025 or later. |

**On 2025.33550, by date.**

- From 2026-12-18 to 2026-12-20:
  - The webserver component (MCP API 1.8.0) answered an info call, 13 scripts and the operator
    census (655 operators, committed with pull request 113).
  - Every parameter of every creatable operator was measured and compared with 2025.33070; the
    corrections of knowledge base 0.3.0 are made from that measurement (113). Old names of renamed
    parameters, and 28 menu words the measurement no longer lists, were tried (113).
  - One `.tox` built offline with the five new operators, a wire and three menu values was opened
    in it with no error (113).
  - The parameter advice and the GLSL templates of the expertise files were checked and compiled
    (114, 117). Guidance facts on instancing, POPs, materials, timers, extensions and the Lister
    were checked (recorded in 119; written as KB notes and recipes in 137 and 141). The numbered
    save was measured (122).
  - Each new webserver component, MCP API 1.11.0 to 1.14.0, ran as a second copy on a port of its
    own beside the installed one, its edits inside a scratch component deleted afterwards (pull
    requests 125, 126, 127, 129, 131); pull request 129 also ran the new live client against the
    installed 1.13.0 component.
- On 2026-12-23:
  - MCP API 1.15.0 (pull request 140), as a second copy in the same way: it and the installed
    1.14.0 component answered the five error tools with the same bytes on one scratch network
    holding a shader that does not compile, a failed callback, a warning and a plain error.
  - The live client rewritten as one table (pull request 151): all 24 live tools were called
    through the client of `main` and through the new client against one 1.15.0 component on a port
    of its own (29 calls each, edits in a scratch component deleted afterwards). Both clients sent
    the same requests, and each, given the other's raw replies, gave the other's answer byte for
    byte. The new client then made 21 calls to 18 of the 24 tools against the installed 1.14.0
    component: no "older component" sentence appeared, and `main`'s client gives the same answers
    from those replies.
  - The hint for a name a script does not define (ticket 70, pull request 132) came back through the
    live client from the installed 1.14.0 component; the client from before gave the same answers
    for the other failures tried. TouchDesigner's own `bin` folder holds a Python with `numpy` and
    `cv2`, and `ffmpeg` (seen on 2025.33070 too).
  - Three `.toe` files built offline (ticket 72, pull request 134) were each opened in a
    TouchDesigner 2025.33550 process of their own, where an Execute DAT wrote what it read at
    frame 90. The default build, alone in an empty folder, and the build with
    `"standalone": false` beside its `shaders/` folder both compiled their vertex and pixel shader
    with no error or warning and drew the colour the shader writes. The control, the linked build
    without its folder, showed the compile error. Pull request 134's own text says this run was
    still owed; it ran after the merge.
  - A DAT that holds its text and is linked to a file with sync on (ticket 336), read in 2025.33550
    for Text, Table and Execute DATs, callbacks, a Ramp's table and the shaders of a GLSL TOP, POP and
    MAT. File there: it wins over the text inside, also when it is older or empty, in a `.toe` and in a
    `.tox`. File missing: the text inside runs and every shader compiles, with no error and no window,
    and the DAT warns "File not found for sync"; the first edit writes the file. A `.tox` looks beside
    the open `.toe`. Then a `.toe` and a `.tox` as ticket 336 builds them were opened, with and without
    their files: all 11 linked texts ran, no error, no window, and edits made on disk while the project
    was closed were taken. A folder copied in after the opening was followed by some of the DATs only
    (1 of 8 to 9 of 11), until the project was saved and opened again. Not read: `"standalone": false`
    and `"sync": false`, a `.tox` dragged in or named in External .tox.
  - The 23 stored s06 and s07 builds of the second skills A/B round were loaded: 6 of the 19 booked
    PASS do not compile (pull request 159).
  - The value an operator starts with (ticket 92): every visible built-in parameter of 590
    operators (20,493 parameters), read on an operator made by script and on one a built file
    loaded with the parameter left out, against the declared default. By script, 203 parameters
    start elsewhere; in a built file, 29. The 199 values knowledge base 0.3.0 carries are generated
    into `kb_build/corrections_data/starting-values-2025.33550.json` (pull request 175).
  - What a menu does with a word it does not list (ticket 93): one made-up word set by script on
    5,357 menus of the same 590 operators. 72 menus on 41 operators kept it; they are in
    `kb_build/corrections_data/menus-that-keep-any-word-2025.33550.json` (pull request 170).
  - GLSL POP facts (ticket 94, pull request 166), in a scratch container deleted afterwards, each
    by a shader that fails and one that compiles: the position `P` is a `vec3`; there is no
    `TDTime` and no `TDNumPts()`; a `local_size` line with another size fails; selecting an
    attribute under Output Attributes does not create it; a GLSL TOP pixel shader declares its own
    `fragColor`. The template audit of pull request 114 ran again: the 14 GLSL TOP texts of
    `td_glsl.yaml`, the two GLSL MATs and the three GLSL POP blocks of the expert's text all
    compiled.
  - MCP API 1.16.0 (pull request 165) ran as a second copy on a port of its own beside the
    installed 1.15.0, in a scratch host: the refusal to switch cooking off on a component that
    holds the bridge, the save guard reading a script in order (with a script whose first line
    raises, so nothing in it ran), a result that cannot be read answered as such, and the GLSL check
    on 29 GLSL operators. Nothing was saved and the scratch components were deleted; the second
    component took a restore point, a copy of the saved project file, on its first edit.
  - MCP API 1.17.0 (ticket 108, pull request 200) ran as a second copy on a port of its own beside
    the installed 1.15.0, in a scratch host, on 13 operators in a scratch container (no device,
    window or network operator). Through the two edit tools: a menu value refused with the menu's
    words and not written; a label, another case, a position and a word that lacks its trailing
    tab written as the menu's word; an old word refused without hints and written as the current
    word with the hints of KB build three; a value marked raw written unchecked; a machine-filled
    menu and, with its hint, a menu that keeps any word written as before; the same on create;
    `set_menu` in a script. Three writes through the installed 1.15.0 showed the client's sentence
    for an older component. Measured beside it: written by script, the own default of a menu whose
    list lacks it gives what a new operator holds (Remap TOP `interp`; GLSL TOP `glslversion`,
    where that is not the first entry), and on a Movie File Out TOP that never recorded one menu's
    list follows another parameter inside the same script. Nothing was saved and the scratch
    components were deleted.
  - MCP API 1.18.0 (ticket 135, pull request 222) ran as a second copy on a port of its own beside
    the installed 1.15.0, in a scratch host. The GLSL status, on nine operators: a GLSL TOP in each
    mode and a GLSL Multi TOP whose DAT of the other stage was deleted or emptied, a GLSL COMP
    healthy and with a syntax error, a GLSL MAT that links and two whose link fails; three of the
    TOPs through the installed 1.15.0 too. The save guard on the open project's folder, with two
    scripts whose first line raises, so nothing in them ran: one refused, one let through.
    `changeType` through `exec_node_method` on two scratch components: refused by TouchDesigner. A
    component's own custom menu (ticket 159) goes to its first entry when a script sets a word it
    does not list. Nothing was saved and the scratch components were deleted. In a second
    TouchDesigner, on a small test project of its own: a relative `project.save` after a save to
    another folder in the same script lands in that other folder.
  - MCP API 1.19.0 (ticket 165, pull request 239) ran twice as a second copy on a port of its own
    beside the installed 1.15.0, 44 calls, in scratch components that were deleted. The three error
    tools list a GLSL COMP with a syntax error with the compiler's lines, and a varying of two types
    in a GLSL MAT comes with both types. With eight GLSL COMPs of 400 statements, a scan stops at
    its limit and names what it left out. The first run found two faults: a known failure was
    pushed out of the list, and a broken shader was OK while cooking was off. Both were gone in the
    second run. It was then loaded into the open project by Re-Init Network: 34 of 34 embedded files
    matched the merged commit, no errors on the component, and the project was saved. The reload
    switched the component's Follow Agent off; it was set again before the save.
  - MCP API 1.20.0 (tickets 189 to 193, 197 and 218, pull request 273) ran as a second copy on a
    port of its own beside the installed 1.19.0, 104 calls, in scratch components that were
    deleted; nothing was saved, and the open project read the same before and after. The script
    result that hung TouchDesigner (an extension with two helpers that point back to it) answers in
    0.14 s, and a counter without an end stops at 100,000 values after about a second. A parameter
    comes as its value; its page and its mode, the project, a connector, a vector, a DAT's module
    and a TOP's pixels each as one short text. An expression sent under the wrong key, and a text a
    number parameter refuses, leave the expression in place. A pattern is refused by all five
    editing tools, and both nodes it matched are still there. The viewer of a capture nobody came
    back for is removed by a capture a minute later, and a younger one is left alone. Ten failing
    scripts name the kind of error and the line, also for an error in a DAT's module, in an
    extension's method and in Python's own library; a method that raises is named with the kind.
    `project` and `ui` are listed without one value, and a password field of a custom page and of a
    Web Server DAT is not shown. An ordinary round (create, wire, set, read, capture, delete) works
    as before.
    - The run corrected two things that only the stand-ins had: TouchDesigner finds no node for a
      path with a slash at the end, or without one at the start.
    - A reload, tried on two small components: with Reload Custom Parameters on, their own
      parameters go back to the file's values; with it off they stay, and a parameter only the new
      file has still arrives. A component that has the option on keeps it on, whatever the new file
      says, until it is switched off in the project.
    - On 2026-12-24 it was loaded into the open project by Re-Init Network, with the option switched
      off right before: 35 of 35 embedded files matched the merged commit, all 24 tools answered,
      Port, Active and Follow Agent stayed as they were set, and the project was saved.
    - Not run: the numbered save that removes left viewers.
    - Read by script the day before (ticket 202): an empty expression text raises nothing, deletes
      the expression and makes the parameter constant; a number parameter refuses an object and a
      missing value, a text parameter takes either and then holds the text of the object, or none.
  - A shader the operator does not run (ticket 183, pull request 256) ran live on 24 December 2026 on
    2025.33550, with the component 1.19.0, in a scratch component that was deleted: a GLSL TOP in
    pixel mode and in compute mode, asked by the file its compute DAT reads and after an edit of
    that DAT. In pixel mode both answers say that this shader was not compiled and name the Mode
    that runs it; in compute mode both give the compiler's error.
  - MCP API 1.22.0 (the component's half of tickets 194 and 198, the rest of 199 and 201, and 221;
    pull request 275) ran on 24 December 2026 as a second copy on a second port, before it was
    loaded into the open project the same day by Re-Init Network. 1.21.0 (ticket 184, pull request
    272) never ran by itself; its save guard is in 1.22.0 and ran there.
    - The save guard, twelve calls, every script with an error as its first line so that nothing
      could be saved: six scripts were refused with the reason that belongs to them (one of them
      by the limit of 32 folders), and four that must go through did, 300 lines without a save
      among them. In a call of its own a script over the limit was refused in 0.06 seconds.
    - Ten calls in a scratch component that was deleted: the minimum, maximum and average of a CHOP
      of 5,000 samples were those of all samples; a table of 120 rows and 60 columns came back as
      100 by 50, and the answer said so; an edit's answer named the node; `clear` on the
      component's own callbacks DAT was refused and the next call was answered; the checkpoint
      counted the two edits it did not hold; the restore copy was made before the first edit, and
      copies older than 30 days were removed.
    - A node half made, with an error forced in the second copy's own code: the answer named the
      node, said not to create it again and gave its position, and the next node was made whole.
    - In the open project: 35 of 35 embedded files matched the merged commit, all 24 tools
      answered, the reload changed no parameter of the component, and the project was saved.
    - Not run: the token file with a second TouchDesigner (ticket 198), the note about another
      open project, a wire left by an edit that failed, a method whose arguments are a text, a
      body that is not JSON, and a save into a folder that cannot be written. The tests use
      stand-ins for TouchDesigner's objects.
  - MCP API 1.23.0 (ticket 198, two starts at once on an empty token file) ran as part of 1.24.0 on
    2026-12-24, with made-up files only: a missing file is made, an empty one is filled in place,
    and one that another start holds is left alone until it is free. Not run: two TouchDesigners
    that start together. Two and five separate Python processes that started its token code at
    the same moment, on Windows, ended with one token each time.
  - MCP API 1.24.0 (ticket 230, a stored value that cannot be saved is found before the save) ran
    on 2026-12-24 in 2025.33550, first beside the old component and then in its place. With a lock
    in storage the look refused and named it, the advised line took out that value alone, and
    `save_td_project(mode="increment")` and a script's `project.save` saved as before. No save was
    tried while the lock was there. What the look rests on was read the same day: which of 39
    kinds of values Python's `pickle` takes. Not tried: whether TouchDesigner's own saving
    refuses the same ones, because that opens the dialog, and what it does with a startup value.
    Of an operator that was deleted since, `pickle` takes a stored reference and refuses a stored
    parameter. TouchDesigner copies a value before it saves it: for 15 of its own kinds
    `copy.deepcopy` and `pickle` agreed.
  - MCP API 1.25.0 (ticket 227, what an edit did that TouchDesigner does not say) ran in
    TouchDesigner 2025.33550 on 2026-12-24. Each sentence came when it was true and stayed away
    when it was not: an ended expression, a reference that finds nothing (written, and after a
    deletion), cooking that is off, an edit inside a component loaded from a file, and a GLSL TOP
    that compiles, fails, or does not run the changed DAT. A script repaired an expression that
    raises in each of four ways. Watching 100 assignments took 0.8 to 3.4 ms more, without the
    report after them. `connect()` raises between a CHOP and a TOP, and on input 1 of an empty
    Composite or Switch TOP, which has one input; so `noWire` had no case there and is tried with
    a stand-in only. A value that can be pickled and not copied was refused before the save; that
    such a one opens the dialog is not tried. Not run: GLSL MATs that the next script deletes, and
    a GLSL TOP made and given its text in one script (the second ran on 2026-12-27, below). Read
    too: an expression that raises is not named by the check after the edit while nothing cooks its
    operator.
  - MCP API 1.28.0 (ticket 337: where docked DATs are placed) ran in TouchDesigner 2025.33550 on
    2026-12-26, beside 1.27.0 in an empty project. The ten operators with two or more docked DATs
    stood as the rule says, made live and loaded from a built file; with the distance the advice
    names nothing overlapped; `place()` gave a DAT the same place in the row on a built operator
    and on one made live; and Mode Compute, a pixel DAT of the design's own and
    `create_td_node` without a place were read. With 1.27.0 the client made all ten and said its sentence at
    the eight that component places differently. Not read: whether the shaders compile after
    placing (the operators hardly cooked), undo, operators made live after a save and reopen,
    1.28.0 in the place of 1.27.0, and the advice for long and mixed rows in its present words,
    which tests follow word by word with stand-ins (the last two were read on 2026-12-27, below).
  - MCP API 1.27.0 (tickets 218 and 321: the address the bridge listens on) was rebuilt offline and
    ran in an empty project on 2026-12-26. Not read when it was built: that the expression on the
    Web Server DAT's Local Address counts before its server starts, that an address typed into the component's Local
    Address moves the server at once, and what the mode of a parameter with an expression is called
    there. That a load over unsaved work is held back (ticket 326) is tried with a stand-in
    only. The client's look at who is on the port ran against the test's own port in Windows 11,
    under one account; a program under another account was a stand-in. On 2026-12-27 all of it but
    the other account was read (below).
  - MCP API 1.26.0 (tickets 195, 196 and 200: closing a project over unsaved work, read-only mode,
    answers without the token) was rebuilt offline. Read in
    TouchDesigner 2025.33550 on 2026-12-24: `project.modified` has 92 names in an untouched project, a numbered
    save leaves all of them, and a new operator adds its own; `project.quit()` right after a save
    opens no window and its answer still arrives; so does the answer to `project.quit(force=True)`
    with unsaved edits. Not read: whether a changed parameter adds a name to the list, what a save
    does to the Undo menu, whether the plain `quit()` asks when something is unsaved,
    and which changes by hand leave neither an Undo step nor a name in the list (a control on a
    panel, a callback, a text typed into a DAT). Read with 1.26.0 in a second TouchDesigner the same
    day: `project.load(...)` right after a save opens no window, ends the process and starts a new
    one; over two unsaved edits with `unsaved_work_is_lost=true` the window "Confirm.." opened 0.15 s
    after the call, and the answer had said success (repaired in 1.27.0, ticket 326).
    That `project.save` gives False when it wrote no file is what TouchDesigner's help says; tried
    with a stand-in only.
  - A parameter whose saved mode says constant (ticket 124, pull request 182): four components,
    three from the palette and a changed copy of one, were loaded into a scratch container with
    cooking off, only read, and deleted. TouchDesigner gives the constant, whatever text is saved
    beside it. Ten calls: nine were planned, and the read was sent once more after an error of its
    own that changed nothing.
  - What a built file starts with (ticket 101, the comment of 2026-12-23 on pull request 192): ten
    `.tox` files, built offline by that pull request with the staged third KB build's 199 starting
    values and nothing set in any design, were loaded by script into a scratch component with
    cooking off, beside the same operators made by script (installed component, MCP API 1.15.0).
    87 of the 135 operators those values are for were loaded and 4,847 parameters compared: all 124
    written starting values equal the made operator's, and no built operator showed a warning. The
    48 operators that reach a device, the network, another process or an outside SDK, and the audio
    operators, were not loaded. The scratch component was deleted and nothing was saved.
  - What TouchDesigner adds to a built file once it may cook (ticket 102, the description of pull
    request 221, which was closed without merging): eleven operators in `.tox` files built offline
    by `main`, beside the same ones made by script, every parameter compared, in a scratch container
    (16 calls, installed MCP API 1.15.0). With cooking off, a loaded Line, Point or Primitive POP
    holds no point and a loaded Layer Mix TOP no layer, where one made by script has them at once.
    As soon as cooking was allowed, with no cook forced, all eleven equalled the made ones, and
    after a forced cook they still did, their points included: a built file does not lack these
    blocks. The two custom parameters of a Script CHOP's callbacks (`Valuea`, `Valueb`) were on
    both sides once cooking was allowed; before that, on one side only. An Annotate COMP whose
    design sets the `clone` expression of a made one gets its inside and 31 custom parameters, but
    `pageindex` stays 0 and errors remain inside, so the builder leaves `clone` out. The container
    was deleted and nothing was saved.
  - A parameter named in another letter case in a built file (ticket 156, the description of pull
    request 237; the same calls), on a SOP to POP: with the line `Polygons` alone it reads `ignore`, as if the line were not there; with
    `polygons` it reads the value written; with both it reads the one under `polygons`. So
    TouchDesigner did not read this built-in parameter under another letter case; no other
    operator was tried.
  - What a point holds that is given no value (ticket 163, the table in the description of pull
    request 259), on operators made by script in scratch containers, removed afterwards (eight
    calls shared with another ticket, cooking on, and seven on 24 December). On a Line POP a
    point takes the attribute's own value, `attr0value0` to `attr0value3`, which start at 0, 0,
    0, 1, for `color`, `tex`, `n`, `pointscale` and `linewidth` too; a colour is multiplied by
    its alpha (0.2, 0.3, 0.4, 0.5 gives 0.1, 0.15, 0.2, 0.5), also with `premultcolor` off (1,
    0.6, 0.4, 0.5 gives 0.5, 0.3, 0.2, 0.5). That switch works on the geometry: on, the colour in
    the point data is the point's value times alpha once more; off, it is the value. The fourth
    component of a custom attribute starts at 1 (0, 0, 0, 1). A point that is there already keeps
    what it has. A Point and a Primitive POP give the five names fixed values (a colour 1, 1, 1,
    1). Every other field of a point and of a Layer Mix TOP's layer read as the builder writes
    it. Derivative's release notes list the Line POP's behaviour as a fix of 2025.33550; the
    sample files installed with 2025.33070 hold the fixed colour also where the attribute's value
    is set. Six Line POPs built by pull request 259, in a `.tox` loaded on 2026-12-24, read the same: a
    colour (0.8, 0.4, 0.2, 0.25) gives the points 0.2, 0.1, 0.05, 0.25; with `premultcolor` on the
    geometry holds 0.05, 0.025, 0.0125, 0.25, with it off the point's value. A colour with no value
    gives 0, 0, 0, 1, a colour given on the points and a `pointscale` of 3 arrive, and the fourth
    component of a custom attribute is 1. Not read: a value that is an expression.
  - The build number a built file names (ticket 100, pull request 198): `.tox` files that differ
    only in the build their `.build` file names (2025.31760, the number every built file names,
    2025.33070 and 2025.33550) were loaded one at a time into a scratch container with cooking off,
    read and deleted, and a `.toe` that names 2025.33550 was opened in a second 2025.33550 process.
    TouchDesigner fills a parameter a file leaves out the way the named build did: under 2025.31760,
    12 parameters on 8 operators start elsewhere than the declared default, and no other parameter
    of the 16 operators tried differs between the three numbers. Texture Map POP
    `outsidenearfaru/v/w` are set to 0 after loading under the older number, whatever the file
    says. The runs in 2025.33070 are in its row above.
  - The expertise files' sentences that said "checked live" or "verified live" without a
    record (ticket 132, pull request 218), in a scratch container deleted afterwards (16 calls, installed MCP API
    1.15.0): the whole GLSL-003 and GLSL-005 good examples of `td_glsl.yaml` and the GLSL
    expert's GLSL TOP examples compiled; `active` and `input` as names fail as reserved words;
    `uTDOutputInfo.res` read back from a pixel as (1/w, 1/h, w, h); a GLSL POP reads a TOP through
    `TDIn_Tex()`; a Samplers-page sampler declared again in the source fails, a Vectors-page `vec3`
    declared again compiled; every name `td_parameters.yaml` calls wrong is absent from a new
    operator (`resolution` is only a parameter group); `points()` with two positional numbers
    returned every point of a Grid POP, with `startIndex` and `count` the five asked for; a new
    Camera COMP stands at `tz` 5, and at `tz` -5 a render of a sphere at the origin was empty.
    Not compiled on 2025.33070.
  - The small GLSL TOP shader of the how-to skill's `glsl.md` (ticket 155, pull request 226), in a
    scratch container deleted afterwards (nine calls, installed MCP API 1.15.0): compiled with no
    error or warning; its uniform set on the Vectors page arrives; its disc is round, so
    `uTDOutputInfo.res.zw` is the size in pixels. A remark beside its last code line was reworded
    after the compile, its code was not. Its alpha first read as red, which is the reader:
    `TOP.sample()` gives red again as its fourth value, by pixel and by `u`/`v`, and
    `numpyArray()` holds the real alpha. One pixel each of a TOP that holds (0.1, 0.2, 0.3, 0.4),
    from a shader with and without `TDOutputSwizzle()` and from a Constant TOP:

    | Operator | Pixel format | `sample()` | `numpyArray()` |
    |---|---|---|---|
    | GLSL TOP, with and without the call | `rgba32float` | 0.1, 0.2, 0.3, 0.1 | 0.1, 0.2, 0.3, 0.4 |
    | GLSL TOP, with and without the call | As created (8 bit) | 0.098, 0.2, 0.298, 0.098 | 0.098, 0.2, 0.298, 0.4 |
    | GLSL TOP, with the call | `a32float` | 0, 0, 0, 0 | 0, 0, 0, 0.4 |
    | GLSL TOP, without the call | `a32float` | 0, 0, 0, 0 | 0, 0, 0, 0.1 |
    | Constant TOP, premultiply off | `rgba32float` | 0.1, 0.2, 0.3, 0.1 | 0.1, 0.2, 0.3, 0.4 |

    So the call changes nothing in the two RGBA formats read, and an alpha-only format needs it.
    Neither was read on 2025.33070.
- On 2026-12-24 (in scratch components that were deleted; nothing was saved, except that the
  project was saved with MCP API 1.20.0 in it, see above):
  - 37 `.tox` files built offline were loaded, and read in a later call: operators, wires, input
    numbers, parameters with their mode, texts, colours, points and channels. They were built by
    `main` of that night with pull requests that have been merged since. What each design is
    about read as the design gives it, except for the two losses and the Geometry COMP's flags named
    below. Beside the entries that follow, this covers: `table_data` in a wrapped design (ticket
    151), the root in front of a wire's name (153), names in another letter case (156), wires
    written in two places (157), values as objects under `params` (166), a design's own helper DAT
    before and after its operator (167), wires into conversion operators, components with two In and
    two Out ops and helper DATs (168, 170, 171), components of one name on two levels (173), a file
    built from the command line (185) and palette components below the top level (203).
  - Two losses, with "valid" and SUCCESS from the tools of that day. A wire from one level up
    (`"from": "../n"` inside a component) is dropped: the operator has no input and the error "Not
    enough sources specified". A size without its switch (`"resolution": [64, 32]` and no
    `outputresolution`) is lost when the operator has a wired input: a Level TOP after a 16 x 16
    picture stayed 16 x 16. With `"outputresolution": "custom"` it was 64 x 32; so was an operator
    with no input, without the switch.
  - A link to a design's own helper DAT (ticket 172, pull request 266). Set by its label, it leads to
    the design's DAT: `pixelshader` on a GLSL TOP, at the top level and one level down, and
    `callbacksdat` on a Script CHOP; the design's shader and code run. `outputattributes` on a GLSL
    POP and `attributescope` on a SOP to CHOP hold the design's value too. In another letter case
    (`Callbacks` on a List COMP, `PixelDat` on a GLSL TOP) the link leads to the design's DAT on both
    levels. No other label was loaded.
  - `attribscope` on a SOP to CHOP counts only with the operator's switch `custom` on, made by hand and
    built alike. With `N` and `custom` off, the channels are `tx`, `ty`, `tz` with the position; with
    `custom` on, `n0`, `n1`, `n2` with the normal come beside them, and stand alone with `position`
    off. `renamescope` `nx ny nz` gives them those names. Built and loaded: `custom` on, `position`
    off and `attribscope` `P` with `tx ty tz`, `P N` with six names and `P uv` with `u v w` (from a
    Texture SOP) give those channels; without `renamescope` they are `p0 p1 p2 n0 n1 n2`; with
    `position` on as well the position comes twice (`tx1 ty1 tz1`). `P uv` with `u v` only is an error
    and gives no channel. One name too many, and `Cd`, were not loaded.
  - What a uniform holds that no page assigns (ticket 302, from the reading for ticket 268): four
    GLSL TOPs of a built `.tox`, each writing one number of its three uniforms into a pixel, read
    twice. In three of them the unassigned uniforms were 0; in the fourth, two were 0.5 and 1, the
    same both times. Every one compiled successfully, and `warnings()` named each such uniform as
    not assigned. What decides the value is not known. Not read there: a uniform assigned on the
    wrong page (Constants instead of Vectors), and a GLSL POP. On a GLSL MAT an unassigned colour
    was not 0 either (ticket 44).
  - Wires from a DAT that carries its link's name (ticket 204, pull request 278): beside a
    `pixel_shader` text, `"pixeldat": "shade"` on a GLSL TOP gives a DAT `shade` with that text and no
    `g_pixel`. The shader compiles and draws its colour, and a wire from `shade` arrives, at the top
    level and one level down. The wires of the `"parent"` form (pull request 285) were not loaded.
  - One wire written twice (ticket 205, pull request 278): `project1/c/out1` in the list and `c/out1`
    in an operator's `inputs`, into a palette component with one input and one with two, is one wire
    on the In op, with no error or warning.
  - Project names (ticket 209, pull requests 274 and 281): `My Show.tox`, `Bühne.tox`, `Jo's.tox` and
    `日本.tox` load whole, with their wires and colours, as the components `My_Show`, `B_hne`, `Jo_s`
    and `__`. An expression listed apart reaches its operator by the file's name (`My Show/n1`) and by
    the component's (`B_hne/n1`). A `.toe` with such a name was not opened.
  - A word a component's own menu lacks (`{"raw": "zz"}`, ticket 105): the file holds it, TouchDesigner
    shows the menu's first entry, and the component carries the warning "Unexpected menu entry".
  - The flags of an operator (ticket 212):
    - A Geometry COMP built from a design that gives it no flags came up with both flags off. The
      Render TOP that names it drew nothing, every value 0, with no error or warning. With both
      flags on its sphere was drawn; with render off and display left on, nothing again.
    - Made by script, a Geometry COMP starts with both on; a Camera, Light, Environment Light, Null
      and Blend COMP with display only; a Base, Container and Ambient Light COMP with neither, and
      so do a Sphere SOP and a Sphere POP made inside a Geometry COMP. Twelve flags were then
      read on one new operator of 494 of the KB's types, with cooking off: 19 component types
      start with one on beside `expose`, and one other type, the Model SOP, with `lock`. The types
      that reach a device, a window or the network and the Notch TOP were not made.
    - Files built by pull request 299: a scene whose design gives its Geometry COMP no flags is
      drawn (814 of 64 x 64 pixels; none with its `render` switched off), and those 19 types, and
      three that start with none, have the same flags as ones made beside them.
    - A palette component and a component with an `externaltox` take the flags their own file holds:
      those a design gives them had no effect (tried: render off, and render, display and pickable
      off, on a palette component; viewer, display and bypass on with an `externaltox`).
    - Not tried: `lock` beside an `externaltox`, and a flag the design switches off that the loaded
      file has on.
  - What becomes of a parameter line that no parameter can take (ticket 247): 67 operators in
    three built `.tox` files, loaded and read back. The name of a row that stands for several
    parameters sets none of them (19 rows on 14 types); a row of one parameter takes the value
    (7 rows on five POP types). TouchDesigner makes no block from a line for the
    number of blocks of a sequence: `expr` of an Expression CHOP with `3` or an expression gave
    the parameter that number and left one block, also after it had cooked (an Object Merge
    SOP's `merge` with `0.5` the same). No other sequence was read. A switch goes on with `2`,
    off with `-1`, `0.2`, `0.5`, `0.9` and an empty text, and stays as on a new operator with
    `yes`, `no` or another word. A number is 0 with a text (`loud`, `on`, `1,5`, `50%`, `0x10`,
    `about 3`, an empty one) and 60 with `60 frames`. A text with a backslash before a quote mark
    ends there, an expression that begins with a quote mark ends at the next one
    (`"clip"+str(7)` was `clip`), and the line after either is lost. TouchDesigner names a name
    or a word it cannot use while it loads the file: an Error DAT made before the load holds it
    (with `clamp` off, all of them), and the warning on the operator is gone after its first
    cook. It says nothing of a number on a switch, a text in a number and a sequence's number.
    The build says each of these in its warnings (`MCP/engine/core/parm_lines.py`), and its tests
    hold what the sentences say TouchDesigner does. Not read on 2025.33070.
  - Which operator a text in a parameter finds (ticket 219): 25 texts set on a Geometry COMP's
    `material` and on a Select TOP's `top`, beside each other and one level down, each read back
    with `par.eval()`. A name is looked up in the network the operator stands in, `../` goes one
    network up from there and `./` is the operator itself, for a component as for a TOP: `../mat1`
    on a Geometry COMP beside `mat1` finds nothing, `mat1` finds it. `op('...')` in an expression
    followed the same rule in the seven texts tried. A text that finds nothing gave no error and no
    warning; the object drew in the default grey. Each row is a test of
    `MCP/engine/core/op_paths.py`. Not read on 2025.33070.
  - What the builds of ticket 97 write (pull request 258): one `.tox` of 38 operators and the
    file it loads, read twice, 25 of 25 readings as the design says, with no error or warning.
    - Tables of 300 rows, of 256 rows and of 300 columns, and cells of 255, 256, 257 and 1,000
      letters, of 128 letters with two bytes each, with a line end and with a tab: every cell.
    - Operators that name a `"parent"` are inside it with their wires, also through its In and Out
      ops, and the picture arrives behind it. Operators of one name in two components each have
      their own wire.
    - A DAT's name in a text field is the link to it: the shader of a GLSL TOP, the keys of a Ramp
      TOP, the script of a Script DAT and of a Timer CHOP. A `containers` entry with
      `external_tox` holds its file.
    - One reading is of a form that is refused since: two components nobody describes, made for
      the path of a `"parent"`.
    - Made by script beside it: one component holds an `a` and an `A`, in either order, and `op()`
      finds each. What TouchDesigner writes when it saves such a pair was not read.
    - Not read: a `.toe`, 2025.33070, and rows on a DAT that is no Table DAT. A Text DAT, read
      before, shows the table file as nothing; the others are refused by inference.
  - What the live client's texts say about TouchDesigner's Python, and how operators behave
    (ticket 223; component 1.20.0, one container, deleted afterwards). Read: `findChildren` with
    `depth` and `maxDepth`; `Par.page` of `pageindex` on seven operator types; the errors of
    `td.ParMode`, of `connect()` given a component, of `.module` on a Script CHOP and of
    `json.dumps` of an operator; an assignment over an expression; a Feedback TOP with its wire from
    the start of the chain, from the end and with none, and which reader keeps a loop awake; a
    Texture 3D TOP of eight slices, copied, saved and locked; the values in a Panel Execute DAT's
    callback; a module of a file-synced DAT after its file changed; which reads make a Script CHOP
    cook again; and 60 pictures through a Movie File Out TOP. Mostly one set-up each. Not tried:
    Movie File Out with Realtime off. The other errors of the client's table were not made again
    for this: their texts are what earlier scripts got. `source code not available` is Python's own
    error, and a test makes it; that `PaneType` stands alone is TouchDesigner's help (the Pane
    class). Not read on 2025.33070.
  - A component's extension from a built `.tox` (ticket 246): nine components, read twice. From
    the plain text `op('./MyExt').module.MyExt(me)`, or `me.mod.MyExt.MyExt(me)`, the extension is
    there and answers through `ext.MyExt` and as a promoted member, at the top and inside a
    component. `ext1object` works beside `ext0object` and alone, with no line for the number of
    blocks, and the older names `extension1`, `extension2` and `promoteextension1` are still read.
    The same text in expression mode, as every build wrote it before, gives no extension:
    `errors()` and `warnings()` are empty, `scriptErrors()` holds a `SyntaxError`. An expression
    that gives the text (`op('./code').text`) works. Not read on 2025.33070, nor from a `.toe`.
  - Where a failed callback is reported, and what a write to its DAT does (tickets 289 and 297;
    scratch components, deleted afterwards). Read on a Parameter Execute, a CHOP Execute, a DAT
    Execute and an Execute DAT, the last with `onFrameStart` and with `onStart`: the traceback is in `scriptErrors()` of the DAT. It is gone in the same call as any write to the
    text (the repair, another fault, the same broken text), stays when nothing is written, and is
    back when the callback fails again; a counter in the callback showed when it ran. A syntax
    error, tried on the last three, is reported only when the callback should run, and then also in
    `errors()` of the DAT Execute and the Execute DAT. When a script pulsed `startpulse` of the
    Execute DAT, `onStart` ran, its traceback was in that script's Stderr (the syntax error too)
    and the DAT reported no failure; with the syntax error it said only
    `Cannot find function named: onStart`. A failed `onCook` of a Script CHOP and a Script DAT is
    in `errors()` of the operator, and a write to the text leaves it there until the next cook
    (the write: Script CHOP only); of a Script TOP that a script cooked it was only in that
    script's Stderr. Not read: the start of a whole project, and 2025.33070.
- On 2026-12-27, for release 0.3.0 (step 15 of [RELEASING.md](RELEASING.md)), on 2025.33550 with the
  component of the release, MCP API 1.28.0, and the release's own live client and builder. All of it
  ran in empty projects made for it, which hold the component and what a line makes there.
  - `get_td_info` says "MCP API 1.28.0", the number of the commit. The textport names the copy
    embedded in the `.tox` and the same number: at the own start of both projects, and after loading
    a copy of the `.tox` from a folder with no `modules` beside it.
  - The acceptance probes and the answer-size tests with `TD_ACCEPT_LIVE=1`: 53 of 54 passed and none
    failed. P17 skipped, because an empty project has no `/project1/out1`; with an Out TOP of that
    name there it passed.
  - The live lists of MCP API 1.25.0, 1.26.0, 1.27.0 and 1.28.0 and the one of ticket 318: every
    line but those named at the end was run and its answer read. Each answer is what the list says,
    but one, named under 1.26.0.
    - 1.25.0 (ticket 227): each sentence of an edit's answer came where it was true and stayed away
      where it was not: shaders that compile, fail or are not run, references that find nothing,
      expressions that ended or lost their operator. A GLSL TOP made and given its text in one
      script is named as compiled. The sentence for a wire that is not made had no case again: in
      each wiring tried that cannot be made TouchDesigner raises an error itself, or `wire_td_node`
      says that there is no such input.
    - 1.26.0 (tickets 195, 196, 200): a script that ends the project over unsaved work was held
      back and named the edits; it ran after a save, and with the statement that the work may be
      lost. With read-only mode on in the component alone the six editing tools tried were refused,
      and the reading tools answered. A call without the token got the version and no name of a
      project, a folder or a user; the others tried were refused. Not as listed: a script's
      `project.save` into a folder that does not exist was expected to write nothing. TouchDesigner
      made the folder and wrote the project there, the edits in it, and the close after it ran.
    - 1.27.0 (tickets 218, 321, 326): the Local Address parameter counts at once and stays after a
      save and a new start. With the local-only lock on, the bridge listened on this computer's own
      address at a start, after a reload and with another address typed in; where a script set
      another one on the Web Server DAT itself, it went back by itself or every request was refused
      until it was back. A script that loads another project over unsaved work waited for a save,
      with the statement too. A change the project makes by itself is not seen by this look, as
      `get_td_info` says: the load ran, and the change was gone. A script of 20,000 lines was not
      read for what it changes, and ran. The client said why when TouchDesigner was closed, busy
      for 30 seconds or had its cooking switched off, and a new client that its call was not sent
      in the last two. It also worked with components 1.24.0, 1.25.0 and 1.26.0, and did not send
      a close or a load to 1.25.0, or a load with the statement to 1.26.0, but said why.
    - Ticket 318: with two TouchDesigners on one port `get_td_info` names the project that answers;
      after that one closed it gives the other one, and a new Port counts without a save.
    - 1.28.0 (ticket 337): the docked DATs of the ten operators with two or more stand as the rule
      says, made live and built. The advice for a pair, three in a row, eight in a row and rows
      mixed with a Null TOP, followed once with `place()`, left nothing on top of each other and the
      order as it was. With component 1.27.0 the client says its sentence at the eight operators
      placed differently there.
  - The list of 1.28.0 has no line for two changes of the build, so a small `.tox` was built, checked
    and loaded for them. Its shader DATs held their text and were linked to their files, and an edit
    on disk arrived (ticket 336). The DAT of the shader stage that does not run was missing, and with
    `"keep_helpers": true` it was there (ticket 337).
  - Not run: a close in the same script after a save that fails (1.26.0), because the save above did
    not fail; the deletion of GLSL MATs in the script after their edit (1.25.0), because deleting the
    shader DAT of a GLSL MAT has crashed TouchDesigner; changes a person makes with mouse and
    keyboard, which a callback of the project stood in for, Ctrl+S, and the preference that asks
    before TouchDesigner closes (1.26.0); a TouchDesigner started as administrator, and an older
    TouchDesigner without the Local Address parameter, which is not on this computer (1.27.0).

Sources: [CHANGELOG.md](../CHANGELOG.md) (the 0.2.1 section);
[the changelog before it was shortened](https://github.com/TrueFiasco/TD_Builder_alpha/blob/ebfe198f61eb3f821c0c97bc11886724069f605d/CHANGELOG.md)
("The knowledge base is rebuilt"; "Live tools after the TouchDesigner 2025.33070 upgrade"; the
custom-parameter and POP-point entries);
[eval/build_gate/README.md](../eval/build_gate/README.md); [KNOWN_ISSUES.md](KNOWN_ISSUES.md)
(palette components, live-server auth); `kb_build/corrections_data/`; `MCP/engine/core/op_inputs.json`;
`KB/manifest.json` (`td_build`); `eval/ground_truth/td_census.json`;
[reports/ticket80-eval-follow-ups.md](../reports/ticket80-eval-follow-ups.md) (section 5, the
compile test); the descriptions of pull requests 104, 106, 107, 113, 114, 117, 119, 122, 125,
126, 127, 129, 131, 132, 134, 137, 140, 141, 144, 151, 159, 165, 166, 170, 175, 182, 198
(its "Measurements" section), 218 (ticket 132's table), 221 (ticket 102; closed, not merged),
226 ("Compiled in TouchDesigner"), 237 (ticket 156), 259 (ticket 163) and 299 (ticket 212), and the comment on pull request 192 that records ticket 101's live
proof; [KNOWN_ISSUES.md](KNOWN_ISSUES.md) ("A built file names an older build", "Texture Map POP
`outsidenearfaru/v/w` from a built file"). Kept
outside this repository: for 2025.33550 on 2026-12-18, the maintainer's written comparison with
2025.33070; ticket 92's report `report-declared-vs-starting-2025.33550.md`; the session notes of
2026-12-23 `sync-and-live-checks-70-71-72.md` (tickets 70 and 72) and `ticket124-live-read.md`
(the ten calls), and of 2026-12-24 `ticket247-to-load` (ticket 247), `live-wires-24-dec.md`,
`live-acceptance-24-dec.md` and `live-acceptance-round-2.md` (the 37 built files),
`live-flags-24-dec.md` and `t212-starting-flags` (ticket 212), `ticket189-197-live-results.md` and
`swap-1-20-0.md` (MCP API 1.20.0), `live-names-in-parameters-24-dec.md` (ticket 219),
`live-readings-223-225-227.md` (ticket 223) and `t246-live-check.md` with its answer (ticket 246),
`range20-live-answer.md` (ticket 289) and `t297-live-check.md` with its answer (ticket 297).

For 2026-12-27: `release-030-step15.md`, with the five live lists it goes through
(`ticket227-live-after-swap.md`, `ticket195-196-200-live-after-swap.md`, `ticket321-live-list.md`,
`ticket318-live-list.md` and `ticket337-live-list.md`).

For the unassigned uniforms (ticket 302): `ticket268-live` with its answers.

For MCP API 1.22.0: `swap-1-22-0.md` with its two lists, `ticket184-live-list.md` and
`ticket198-199-201-live-list.md`.

## Clients

| Client | What has been run | What has not |
|---|---|---|
| Claude Code, command line | The agent eval's model lane: `claude -p` with the offline server, model `claude-sonnet-4-6`. Baseline captures in July 2026 on CLI 2.1.81 (the last, recorded 2026-07-18: 30 trials, all passed; gate set of 11 scenarios). The release capture for 0.3.0, 2026-12-27, on CLI 2.1.354, commit `8d1d4ec7` and knowledge base 0.3.0: five trials of each of the 18 offline scenarios, 88 of 90 passed (s02 and s13 at 4 of 5), gate set of 15 scenarios; it is the committed baseline. One pass over the 17 offline scenarios on CLI 2.1.283 on 2026-12-17, all passed. One trial of the skill arm on s01, CLI 2.1.283, 2026-12-18: passed, and the model loaded `td-builder-howto` from the trial's own folder. The second skills A/B round, 2026-12-23: 48 trials, four ways of giving the guidance (none, pasted text, the skill, the skill and the experts) on four scenarios (s02, s04, s06, s07), three each, on CLI 2.1.354 and commit `76b8721c`. Passed 9 of 12, 9 of 12, 10 of 12 and 7 of 11; the twelfth trial of the last arm ended in ERROR because the server did not start in time. Round 1, on 2026-12-18 with one trial per arm and scenario, is given beside it in the same report. Twelve more trials of the skill with the experts on the same four scenarios, 2026-12-23, CLI 2.1.354, on the files of commit `074285d3` (the skill as a core with eight files beside it): 11 of 12 passed, and every trial read the files its task calls for before it built. Delivery of the servers' always-on rules was observed in Claude Code (command line, the copy bundled with the desktop app, cowork). The commands of [the Claude Code setup page](SETUP/claude-code.md): the server commands on 2026-12-18, the skill-install commands on 2026-12-23. | The live eval scenarios (s15–s17) have never been captured, so there is no scored run of the live tools. Pull request 105 (merged 2026-12-19) found that the 2026-12-17 trials also received the maintainer's own Claude Code memory notes, so that pass measured the model plus those notes; the July captures did not. Trials since that pull request run with the notes switched off, and since pull requests 138 and 157 a trial started from the desktop app keeps only the environment variables the runner names. The A/B rounds are comparisons, not baseline captures, and a PASS there does not show that a shader compiles (6 of 19 did not, pull request 159). No trial has called for five of the skill's eight side files (`live.md`, `layout.md`, `python.md`, `ui.md`, `errors-and-symptoms.md`), so whether a model opens them when it needs them is not known. |
| Claude Desktop | Only how the servers' rules and tool descriptions reach the model was observed: the rules are not shown, and tool descriptions are deferred and cut short until a tool is loaded. | No recorded build and no recorded use of the live tools. |
| Cursor | Nothing recorded. The note on how rules arrive assumes they do not; that was not observed. | No recorded run of the setup page or of any tool. |
| ChatGPT Desktop | Nothing recorded. The note on how rules arrive cites the client's documentation, not a run. | No recorded run of the setup page or of any tool. |
| Other MCP clients (for example Cline, Continue) | Nothing recorded. | — |

Sources: [eval/agent_eval/README.md](../eval/agent_eval/README.md) (the changelog at its end);
[eval/agent_eval/AB_GUIDANCE.md](../eval/agent_eval/AB_GUIDANCE.md) ("A first smoke trial", and
what a trial inherits); `eval/agent_eval/baseline.json` (`identity`, `gate_set`, `_provenance`; the note `model_lane_check` on the 2026-12-17 pass is in that file at commit `8d1d4ec7`);
[reports/ticket31-ab-round-2.md](../reports/ticket31-ab-round-2.md) (the 48 trials);
[reports/ticket123-skill-file-uptake.md](../reports/ticket123-skill-file-uptake.md) (the twelve after them);
[docs/NON_NEGOTIABLES.md](NON_NEGOTIABLES.md) ("How this reaches the model");
[MCP/COMM_LAYER.md](../MCP/COMM_LAYER.md) (the clients it names); the descriptions of pull
requests 105, 138, 157 and 159.

## Kinds of project

| Kind | What has been run | What has not |
|---|---|---|
| One operator at a time, built offline | The build gate builds each operator offline, collapses and expands it with TouchDesigner's own tools and compares it with a live capture. Last full run on record: 2026-12-26, for release 0.3.0 (knowledge base 0.3.0, the tools of 2025.33550), against the capture from 2025.32820: 636 of 636 operator tokens exact, 667 of 674 entries passed with their parameters, and the other 7 are names TouchDesigner retired, which a build refuses. The same day the live track made 671 entries in TouchDesigner 2025.33550 or found them retired: 641 of the 652 it judged passed. The other 11 lack a parameter that newer builds no longer have. For 19 of the 641 the capture holds no type to compare, and three operators that open a port or a browser (Web Server DAT, WebRTC DAT, Web Render TOP) were left out. | It runs in no CI lane: it is a local check before merging a builder change. |
| Small networks built offline by an agent | 11 build scenarios: a CHOP chain with an expression, TOP feedback, SOP displacement, instancing, a palette component (audioAnalysis), a GLSL TOP and a GLSL POP shader, a CHOP Execute callback, an external `.tox` reference, one design as both `.tox` and `.toe`, and a scene of 12 or more operators in three families. Plus three scenarios that register a user's component and find it again. Scored from the files on disk and a separate run of the validator. The second skills A/B round ran four of them (s02, s04, s06, s07) twelve times each, and the twelve trials after it ran the same four three times each. | The eval does not open the built files in TouchDesigner; the 23 GLSL builds of the A/B round and the six of the twelve trials after it were loaded by hand afterwards. On the CI runner the nightly replay skips every scenario that builds a file (no TouchDesigner tools there): only s09, s14 and s18–s21 are compared. |
| Built files opened in TouchDesigner | Custom parameters and POP point lists, built and read back in 2025.33070. Wires into and out of palette components survive loading. In 2025.33550: a `.tox` with the five operators new there, opened with the right types, wire and values (pull request 113); three `.toe` files of ticket 72, with embedded and with linked shaders; components built with no parameters set, whose 590 operators were read back for ticket 92; ten `.tox` files whose 87 operators started like the same operators made by script, on all 124 starting values written (ticket 101, pull request 192); `.tox` files whose eleven operators equalled the made ones on every parameter once cooking was allowed (ticket 102, pull request 221); `.tox` files under three build numbers and a `.toe` that names 2025.33550 (ticket 100, pull request 198); the 23 stored GLSL builds of the A/B round (pull request 159) and the six of the twelve trials after it, whose shaders all compile (ticket 149). In 2025.33070: `.toe` files that name 2025.31760, 2025.33070 and 2025.33550, each in a process of its own, and a script's `loadTox()` of a `.tox` that names 2025.33550, which stopped on the dialog (ticket 100). | A component that is only partly wired from outside "is not yet confirmed in TD". The `.toe` files of ticket 72 were opened in 2025.33550 only. No built `.toe` that names 2025.31760 with ticket 100's seven parameters written has been opened in 2025.33550 (ticket 142 carries it). |
| Live edits in an open project | The acceptance probes P10 and P16–P21: class docs, identity, topology, capture, diagnostics, mutation status, a create-edit-delete round trip inside a throwaway container (P19) and a save checkpoint (P20). P19 and P20 run only with `TD_ACCEPT_LIVE=1`; with TouchDesigner closed the others pass on the "not running" answer. All seven ran and passed against 2025.33550 with MCP API 1.28.0 on 2026-12-27. The release checklist names two manual live suites (ladder phases 3–5, Penrose P10–P12). From 2026-12-18 the changes to the webserver component's behaviour were checked by hand before merging, in a scratch component of a test project, and each pull request's description records the steps and results (pull requests 106, 122, 125, 126, 127, 129, 131, 140, 151, 165). The quality pass of pull request 128 changed the component's code without a live check. | Never against a running TouchDesigner in CI. The three live eval scenarios have never been captured. The steps and results of the manual suites are not in this repository. |
| Existing files read offline | The acceptance probes for `expand_toe_file`; scenario s11 reads Derivative's `bloom.tox` (5 of 5 in the 0.3.0 capture; 0 of 5 in July 2026). The component parser on the palette TouchDesigner ships: `tests/engine/test_real_palette_parse.py` reads the palette of the installed TouchDesigner (pull request 144), and four changes to the parser compared its old and new answers on both palettes (pull requests 152, 155, 162 and 182; in 182, every record: 281 components and 9,596 parameter records of 2025.33070, 280 and 9,598 of 2025.33550). | No CI lane: a hosted runner has neither TouchDesigner's file tools nor its palette, so these tests skip there. No eval scenario reads a file other than `bloom.tox` (s11). |
| Network setups | With the local-only lock on, a call to the machine's own network address was refused (pull request 102). | No recorded run with the client on one machine and TouchDesigner on another. |
| A project playing a show | — | No record of live tools used while a project plays a show (the build rules say not to). |

Sources: [eval/build_gate/README.md](../eval/build_gate/README.md); [docs/CI.md](CI.md)
("Build-gate disposition", "Agent-eval Lane R", "TD-dependence and CI"); [README.md](../README.md)
("Measured, not promised"); `eval/agent_eval/scenarios/`; [tests/README.md](../tests/README.md) and
`tests/acceptance/test_acceptance.py`; [KNOWN_ISSUES.md](KNOWN_ISSUES.md) (palette components, wires
into components); [CHANGELOG.md](../CHANGELOG.md) ("How to build is chosen by the job");
[reports/ticket31-ab-round-2.md](../reports/ticket31-ab-round-2.md); the descriptions of pull
requests 102, 106, 113, 122, 125, 126, 127, 128, 129, 131, 140, 144, 151, 152, 155, 159, 162, 165
and 182; for tickets 72, 92, 100, 101, 102 and 156, the records named under "TouchDesigner builds".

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
eval scenario (one that requires `td_live_running`) is not named on this page, when the webserver
component's version on the branch (`MCP_API_VERSION` in `MCP/td-webserver/modules/utils/version.py`)
is not named here as "MCP API" and that number, and when this section or the pointers to it in
[docs/CI.md](CI.md) and [tests/README.md](../tests/README.md) are gone. It cannot tell whether a
recorded run is described here: that part rests on the author.
