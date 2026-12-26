# MCP/td-webserver/ — TouchDesigner-side WebServer asset

This is the component you import **into TouchDesigner** so the live-TD MCP
tools (`get_td_nodes`, `create_td_node`, `capture_op_viewer`,
`execute_python_script`, …) can talk to a running TD instance.

## Files
- `mcp_webserver_base.tox` — the component (import this into your project). It is
  **standalone**: it carries a copy of everything in `modules/`, so the single
  `.tox` works wherever you put it, with nothing beside it.
- `modules/` — the webserver code, as readable files. This is the source; the
  copy inside the `.tox` is generated from it.
- `import_modules.py` — the bootstrap embedded in the `.tox` (finds and loads
  the modules).
- `webserver_callbacks.py` — the WebServer DAT's callbacks, embedded in the
  `.tox` (it asks its own bootstrap for the controller).
- `build_standalone_tox.py` — regenerates the `.tox` from `modules/`.
- `modules/mcp_webserver_script.py` — the callbacks file of `.tox` builds before
  the standalone one; the standalone `.tox` neither embeds nor imports it.

## Use
1. Open TouchDesigner (2025+).
2. Drag `mcp_webserver_base.tox` into your project (top level is fine). Copying
   just that one file into a project folder is fine too.
3. Its WebServer DAT listens on port 9981; the MCP server reaches it at
   `http://127.0.0.1:9981` (override via the `TD_API_URL` env var on the MCP
   server). By default the port is open on every network interface, guarded by
   the token. To answer this machine only, set `TD_BUILDER_LIVE_LOCAL_ONLY=1` in
   TouchDesigner's environment and restart it (see `MCP/COMM_LAYER.md`). To listen on
   one address of this machine, type it into the component's **Local Address** (since MCP
   API 1.27.0; empty means all). The textport line
   `[MCP] HTTP server started on port 9981: …` says which it is.
4. The live MCP server (`../live_server.py`, registered as `td-builder-live`)
   talks to it; with TD not running the live tools return a clear
   "TouchDesigner not running" message, and the offline server (`../server.py`)
   is unaffected either way.

Every request except the health check (`GET /api/td/server/td`) needs the shared
token; see `MCP/COMM_LAYER.md`.

## Where the code comes from

At start-up the component uses the first of these that exists:

1. a `modules` folder beside the component's External `.tox` file (this repo or
   an install tree — edit the files, restart TouchDesigner, done);
2. the folder named by the `TD_BUILDER_WEBSERVER_MODULES` environment variable
   (the `modules` folder itself, or the folder holding it) — use this to run a
   copy of the `.tox` saved elsewhere against the code in your repo;
3. the copy embedded in the `.tox`.

The textport says which one loaded, e.g.
`[MCP] webserver modules loaded from the copy embedded in the .tox (built from MCP API 1.5.0 @ 1a2b3c4)`.
If nothing loads (a broken module, or an old `.tox` with no embedded copy), every
route answers **503** with a sentence naming each place it looked and the error —
not TouchDesigner's bare 404.

Since MCP API 1.22.0 only the `.py` and `.yaml` files of a `modules` folder are read, and
no hidden one: a `.DS_Store`, a `Thumbs.db` or an editor's backup in it stopped the
component before. A module file that is not UTF-8 text is named with its full path. The
copy in the `.tox` does not step in for a folder that is there and broken: edits in that
folder would then be without effect, and nobody would see why.

## Updating

Which of the two you need depends on where the component in your project gets
its code (the textport line above says which):

- **Restart TouchDesigner** after updating the files, when the component loads
  from a `modules` folder on disk (rule 1 or 2): it reads that code at start-up.
  This updates the webserver code only; the bootstrap and callbacks DATs inside
  the component stay as they were.
- **Drag the new `mcp_webserver_base.tox` in by hand** (delete the old component
  first, keep the same `Port`) when the component runs its embedded copy (rule 3,
  e.g. a `.tox` copied into a project folder), and whenever `import_modules.py`
  or `webserver_callbacks.py` changed. Components shipped before MCP API 1.5.0
  have no embedded copy and no 503 message: drag the new one in once.
- **Reload it in the open project**, with neither a restart nor a drag, when the
  component has an External `.tox`: see "Reloading the component in an open
  project" below. This updates the code and the DATs inside the component.

`get_td_info` shows the version running ("MCP API"). A component older than 1.6.0
works with the current client but cannot give the open project and its save state,
read parameter values back, leave TouchDesigner's own interface out of
`get_cook_errors` past its limit, keep a multi-line error together, report Engine
COMP status, or give output indexes and cross-COMP wires in the network layout;
the client says so in one line where it matters. Swap the component to get them.
A component older than 1.7.0 does not report failed Python callbacks, the timeline
in `get_td_info` or the wired inputs in `get_td_nodes`, and counts TouchDesigner's
own interface in `get_error_summary`; those parts are simply left out.
A component older than 1.8.0 ignores `TD_BUILDER_LIVE_LOCAL_ONLY`: its port stays
open to the network and nothing says so. One that runs 1.8.0 code from disk but
still has its older callbacks DAT refuses other machines' callers, but moves the
port to `127.0.0.1` only when its first request arrives and prints no line about
it at start; drag the new `.tox` in.
A component older than 1.9.0 makes no undo steps (see "Undo" below): Ctrl+Z in
TouchDesigner does not take back what the agent did, and the client says so after
each edit.
A component older than 1.10.0 lets a numbered save write one number above the one
asked (see "Saving to the next numbered file"), adds a
number to a `create_td_node` name that is taken instead of refusing, and lets the
node tools delete or change the component itself; the client says so where it can
tell (after a save, after a renamed create).
A component older than 1.11.0 acts on a request of any size (the client still
refuses to send one over the limit; see "Request size limit"), does not say what
drives a bound or exported parameter and sends every parameter of a node (the
client filters and pages them itself and says so), gives no age for a cook time,
and sends no compile receipt after `create_td_node` with parameters on a GLSL op.
A component older than 1.12.0 has no `wire_td_node` route (the client says so and
gives the script line), sends no node sizes in the network layout (overlapping
nodes are not checked; the client says so), and ignores the `op_type` and
`family` filters of `get_td_nodes` (the client refuses to show its unfiltered
list as a filtered one).
A component older than 1.13.0 has no `get_cook_performance` route (the client
says so and gives the script line), reads TOPs only in `get_top_info` (on a POP
the client gives the script that reads it) and has no Follow Agent toggle
(`get_td_info` says it cannot follow). One that runs 1.13.0 code from disk but
was dragged in before has no toggle either (`get_td_info`: "no Follow Agent
toggle"): drag the new `.tox` in to get it.
A component older than 1.14.0 keeps no script results: a script that outlived the
client's wait cannot be collected with `get_mutation_status(script_id=…)`, and the
client says so in one line.
A component older than 1.15.0 checks a script's `project.save(path)` against the
file named only (not the next number, which TouchDesigner writes while its
Increment Filename preference is on, and not the `path=` form), passes on
TouchDesigner's own `Illegal node name specified` for a `create_td_node` name a
node cannot have, gives no answer to a script that raises `SystemExit`, lists
every line of an error of several lines as its own entry in `get_glsl_status`,
drops a compile-failure record that repeats a failed callback from
`get_cook_errors`, `get_error_summary` and `get_python_exceptions`, and tests a
warning that names an operator which is gone by the path of the node asked for
in `get_td_node_errors` (see "One reader for errors").
Nothing in the client says so: swap the component.
A component older than 1.16.0 switches `allowCooking` off on a component that holds
it when `update_td_node_parameters` asks, and its port then closes (see "The node
tools leave this component alone"); judges every `project.save` of a script with
the Increment Filename preference as it was before the script, and against the
files that were on disk then, so it refuses a script that switches the preference
off for its own save and passes one that switches it on, or that saves the same
new file twice; lets `project.save(None)` through; and answers "Handler execution
error" and records no edit when a script's `result` or a method's return value
cannot be read. Nothing in the client says so: swap the component.
It also calls a GLSL operator "ok" when nothing failed, whether or not a shader
was compiled, and does not say in the receipt after an edit whether the shader was
compiled (see "A GLSL operator without a shader"). For `get_glsl_status` the
client reads the Info DAT text of the status itself and names a shader DAT that
is not there, as for a current component; after an edit it says `No GLSL compile
error on <node>. This webserver component is older than MCP API 1.16.0 and does
not say whether the shader was compiled: check with get_glsl_status.` It also
does not say that a shader DAT is empty, or which shader DAT parameters an
operator has: an operator with an empty shader DAT, or with none named, reads as
NO COMPILE RESULT, or as GLSL COMPILE FAILED where TouchDesigner reports a
compile error for it (a GLSL POP, and a GLSL TOP after a later cook), and a GLSL
Select POP reads as NO COMPILE RESULT. The client says nothing about that.

A component older than 1.17.0 does not check menu values (see "Menu values"):
`update_td_node_parameters` and `create_td_node` write a value for a menu as it
comes, and TouchDesigner makes a word the menu does not list its first entry.
Where such a component wrote a text or a whole number the client says `This
webserver component is older than this client (MCP API before 1.17.0) and does not
check menu values: a word a menu does not list becomes the menu's first entry
without an error (measured on TouchDesigner 2025.33550; 78 menus keep any word).`
`{"raw": value}` reaches it as the plain value, which it writes as it always did,
and it has no `set_menu` for scripts. A component from 1.17.0 on says which rule it
judges by; one that judges menu values by another rule than the client has (the
engine's `RULE_VERSION`) is named in the answer, with which of the two to update.

A component older than 1.18.0 reads a script's later relative `project.save` path
only in the folder of the last save before it, also when that save may not have
run (see "The folder a relative path is read in"): a save in a `try` body or a
handler moves that folder for good, so a script whose relative save can land on a
file that is there is let through. That is 1.16.0 and 1.17.0; a component older
than 1.16.0 reads every relative path in the folder the project was in before the
script. Nothing in the client says so: swap the component.
It also counts the shader DAT of a stage a GLSL TOP does not run (see "The stage in
use"): a GLSL TOP or GLSL Multi TOP in pixel mode whose compute DAT is gone or
empty is not OK for it, though its shader compiled, and neither is one in compute
mode without its pixel DAT. For `get_glsl_status` the client reads which stage was
compiled from the Info DAT text of the status and leaves the DATs of the other
stage out, as a current component does; an Info DAT text that names no stage, or
both, leaves nothing out. Such a component also names it as missing in the receipt
after an edit, which carries no Info DAT text. There the client adds `This
webserver component is older than MCP API 1.18.0 and reads the shader DAT of
every stage. A GLSL TOP runs its pixel stage or its compute stage (parameter Mode)
and does not use the DAT of the other: if the DAT named here is of the stage that
does not run, it is not what is wrong. get_glsl_status tells which stage was
compiled.`

A component older than 1.19.0 leaves out the lines after a compiler error that ends
in a colon: for a varying with another type in each stage of a GLSL MAT it sends
`Types must match:` and neither the varying nor its types. For `get_glsl_status`
the client takes those lines from the Info DAT text of the status. Such a component
also leaves them out of the receipt after an edit, which carries no Info DAT text.
There the client adds `This webserver component is older than MCP API 1.19.0 and
leaves out the lines after an error that ends in a colon: get_glsl_status shows
them.`
It also calls a GLSL COMP whose shader does not compile clean in
`get_td_node_errors`, `get_cook_errors` and `get_error_summary` (see "One reader for
errors"). Nothing in those answers shows it, so nothing is said there:
`get_glsl_status` on the GLSL COMP names the error with any component.
And it calls a GLSL operator whose cooking is off ok when the last compile was, also
after its shader was broken since. Nothing in the answer shows that either.

A component older than 1.20.0 never comes back from a value that leads back to itself
twice (see "How much of a result is read"): a script whose last line is an extension
with two helper objects that hold a reference to it hangs TouchDesigner. It also reads
a generator without an end for ever, and evaluates every parameter of every operator in
a list that a script or a method returns. An edit deletes a parameter's expression when
the new text comes under another key than `expr`; the live client refuses such an edit
itself, an older client sends it (see "Expressions, binds and constants"). An edit also
takes a path as a pattern: it changes the first node that matches (see "The node an edit
names"). The viewer of a capture whose second request never came stays in the project
and is saved with it. A failed script's error has neither the kind of the error nor its
line (see "A script that fails"). `get_td_class_details("ui")` puts the text of the
clipboard into the answer, and a password field is shown like any other parameter (see
"Values that are not shown"). Nothing in the client says so: swap the component, and
until then end a script with a text, a number or a list of names.

A component older than 1.21.0 judges the deeper `project.save` calls of a function, a
branch or a loop after all the others in it, and counts every `with` body as run to its
end, also one under `contextlib.suppress` (see "`project.save()` in a script"). So it
lets some scripts through whose save can land on a file that is there, and refuses a
safe save in the `else` arm of an `if`. Nothing in the client says so: swap the
component.

A component older than 1.22.0 gives the minimum, maximum and average of a channel's first
1,000 samples as those of the channel (the client says so after such a capture), and sends
every column of a captured table. It does not say which edits a checkpoint misses, tries its
restore copy once and never removes an old one, and lets TouchDesigner find out that a folder
cannot be written. It does not name the open project in an edit's answer, so the client cannot
tell that another one was opened. It lets a method like `clear` through on its own nodes, which
cuts the connection, and takes `args` given as a text letter by letter. It does not name or
record a node that was made before something failed, nor record a wire that changed in an edit
that failed. It reads a relative `project.save` path in every folder the project can be in,
however many (see "`project.save()` in a script"): each save that may not have run and goes into
a subfolder of its own doubles them, so a script with twenty such saves can stop TouchDesigner
for minutes before it runs. Until the component is swapped, give such saves their full path. It
refuses every call when the token file is saved as UTF-16 or with a byte order mark, and writes
a new token over a file it cannot read for a moment at start (see `MCP/COMM_LAYER.md`). Except
for the capture nothing in the client says so: swap the component.

A component older than 1.23.0 replaces an empty token file without looking again. When two
TouchDesigners start at the same moment on such a file, each can end with a token of its own,
and the one whose token is not in the file refuses every call until it is restarted. A token
that somebody saves into the empty file at that moment is lost too. Nothing in the client says
so. Without a token file the two use one token since 1.22.0.

A component older than 1.24.0 does not look at the stored values before a save. One that cannot
be saved opens a dialog in TouchDesigner, for `save_td_project(mode="increment")` and for a
`project.save` in a script alike, and no call is answered until someone clicks it. Nothing in
the client says so.

A component older than 1.26.0 closes or replaces a project with unsaved work without a word when a
script calls `project.quit(force=True)` or `project.load(...)`. So the client asks the component
before it sends such a script (`looksBeforeClosing` in the answer of `/api/td/server/td`), and
does not send it to an older one unless the call has `unsaved_work_is_lost: true`. It says "Unsaved changes: yes" of a project nobody has touched. It refuses
`time.sleep()` only under that name and as a bare `sleep()`. With `TD_BUILDER_LIVE_READONLY=1` one
that runs from the `.tox` alone refuses every request, reads too, and one with its modules on disk
still loads a module, and so runs it, to show its help. A caller without the token gets the names of
the user's folder and of the project from it (the path of the restore copy, the reason of a failed
start, the hint of a 401).

A component older than 1.25.0 gives no compile state of a shader that a script changed. It does
not say when a plain value ended an expression, when a script's `connect()` made no wire, when a
reference that TouchDesigner does not warn about finds nothing, that cooking is off where a
script or an error read goes, or that a component is loaded from a file at the next start (see
"What an edit did that TouchDesigner does not say"). An answer without these sentences looks the
same from a new component that has nothing to say, so the client cannot tell. 1.24.0 also gave
no answer to a save while a stored value raises `SystemExit` when it is saved, and stopped its
look at an operator at a value whose class has no readable name; and it let a value through that
can be pickled and not copied.

A component older than 1.27.0 has no **Local Address** parameter of its own: the address its
server listens on stands on the Web Server DAT inside it. If you had set one there, type it into
the new component's Local Address when you swap or reload it. 1.26.0
lets `project.load(...)` through over unsaved work when the call has `unsaved_work_is_lost: true`;
TouchDesigner then asks in a window, and no call is answered until someone clicks it. The client does
not send it such a call (`loadWaitsForASave` in the answer of `/api/td/server/td`).

A component older than 1.28.0 puts docked DATs in the order TouchDesigner lists them, 120 below
their operator and 160 apart whatever their size, when `create_td_node` is given a
position. So does its `place()` in a script. See "Where the docked DATs of an operator go". The
client says so for the operators it matters for, when the answer has no `dockedPlaces`.

What is said above is in rows in `MCP/live_client/bridge_contract.py`: the version, what
in a reply shows the gap, and the sentence the client says (or that it says nothing).
`tests/unit/test_bridge_contract.py` checks two things about this section: a version
paragraph with no row of that version fails, and so does a row whose words no longer
stand in its paragraph. It does not read the clauses: a clause added to a paragraph
that already has a row fails nothing, so add its row by hand.

## Reloading the component in an open project

For a component whose `External .tox` parameter (Common page) names the
`mcp_webserver_base.tox` that was updated on disk. If it names no file, set it first
or drag the new `.tox` in instead. `Enable External .tox` can stay off, as the build
writes it: that switch is for loading the file when the project opens, and
Re-Init Network loads it either way. The test project was brought to MCP API 1.13.1,
1.14.0, 1.15.0, 1.19.0 and 1.20.0 this way on 2025.33550 (the last on 2026-12-24), with
the switch off in the files saved before the last four.

1. Read the version that runs now: `get_td_info` ("MCP API"). Switch **Reload Custom
   Parameters** off on the component (Common page) if it is on, so that Port, Active,
   Follow Agent and Local Address stay as they are set (see "What a reload does to the switches" below):

   ```python
   op('/mcp_webserver_base').par.reloadcustom = False
   ```

2. Pulse **Re-Init Network** on the component (Common page), or type in the
   textport:

   ```python
   op('/mcp_webserver_base').par.reinitnet.pulse()
   ```

   TouchDesigner loads the component again from its `.tox`: the DATs inside it are
   replaced and its bootstrap runs again, which imports the webserver code afresh
   from the place "Where the code comes from" names. The component answers again
   on the same port within seconds. TouchDesigner is not restarted.

   From `execute_python_script` the pulse has to wait until the script's own
   request has been answered, or that answer is lost:

   ```python
   run("op('/mcp_webserver_base').par.reinitnet.pulse()", delayFrames=45)
   ```

3. Check that the version changed, in a separate call: `get_td_info` again. It
   gives `MCP_API_VERSION` of the code that loaded (`modules/utils/version.py`),
   and the textport line `[MCP] webserver modules loaded from …` says from where.
   To check the DATs too: `mcp_webserver_base.hashes.json` holds, under `files`,
   the sha256 of every file the `.tox` embeds, line ends folded to LF. The
   component's own `import_modules` and `mcp_webserver_script` DATs hold
   `import_modules.py` and `webserver_callbacks.py`; every other entry is a text
   DAT in the component's `embedded` base, named by its path with `/` and `.`
   written as `_`. The `manifest` DAT there is not in the file. At 1.20.0 all 35
   entries matched their 35 DATs.
4. Compare the component's own parameters with what they were before (see below).
5. The reload is in memory only. To keep it in the project file, save the project
   (`save_td_project(mode="increment")`).

A reload is a fresh start of the component: its count of this session's edits, its
restore point record and the kept script results are gone, as after a restart of
TouchDesigner. A second component loaded beside this one keeps running its own
code (see "Two components in one TouchDesigner").

**What a reload does to the switches:**

| Switch | Where it is kept | After a reload |
|---|---|---|
| **Port**, **Active**, **Follow Agent**, **Local Address** | the component's parameters | with **Reload Custom Parameters** off: as they were set. With it on: the file's values, which are 9981, on, off and empty |
| **Local-only lock** (`TD_BUILDER_LIVE_LOCAL_ONLY`), **read-only** (`TD_BUILDER_LIVE_READONLY`), undo steps, request limit, token | TouchDesigner's environment | as before: read on every call, and the reload does not write them. The lock's address comes from an expression in the file, so it is there when the server starts |

The `.tox` is built with Reload Custom Parameters off since MCP API 1.20.0. A component
that is in a project already keeps its own setting of the option, which is on when it came
from an older `.tox`: the new file does not change it, so switch it off once (step 1). After
that, and in a project the new `.tox` was dragged into, nothing has to be done. A parameter
that only the new file has arrives either way.

Measured on 2025.33550: the bridge component's reload to 1.19.0 with the option on switched
Follow Agent off (2026-12-23); its reload to 1.20.0, with the option switched off right
before, left Port, Active and Follow Agent as they were set (2026-12-24). Everything else
about the option was read on two small components with a toggle and a number of their own
(2026-12-24). The table's last row is read from the code, not measured. Write the
component's parameters down before a reload, and compare them after it.

## Request size limit

Since MCP API 1.11.0 the component refuses a request whose body is over 8 MiB
(8,388,608 bytes) with HTTP 413 and an answer naming the size and the limit,
before the body is parsed or anything is routed: no script runs. The token is
checked first: since 1.26.0 a request without it gets 401 whatever its size, and
its body is not looked at. The largest request the tools sent in 22,675 recorded live calls was a
7,663-byte `execute_python_script`. `TD_BUILDER_LIVE_MAX_REQUEST_BYTES` in
TouchDesigner's environment changes the limit (read on every request). The live
client reads the same variable and does not send a larger body, so it also
protects a component older than 1.11.0. The code is `modules/utils/request_limit.py`.

Since MCP API 1.22.0 a body that is not JSON (cut off, or no JSON at all) is refused as
that, and so is JSON that is not an object. Before, it counted as an empty body and the
answer was "Missing required parameter: nodePath".

What the Web Server DAT does before the component sees a request (measured on
2025.33550): its own threads read the whole request, then the callback runs on
TouchDesigner's main thread, one request at a time, in arrival order, several in
one frame when they are waiting. The two parameters 2025.33550 added set how many
requests it holds at once: Max Threads (`maxthreads`, default 16) plus Max Queued
Requests (`maxqueued`, default 100). With 1 and 2, three of 30 requests sent at
once were answered and the other 27 connections were closed with no HTTP answer;
with 16 and 2, 18 were. Neither makes the handlers run side by side. The
component leaves both at their defaults. The limit cannot stop the DAT reading a
huge body; it stops TouchDesigner's main thread from parsing and acting on it.

The connection is plain HTTP. (The Web Server DAT's minimum TLS version is left at
TouchDesigner's default, TLS 1.2, since MCP API 1.12.0; it was built at TLS 1.0.
It matters only if the server is switched to HTTPS.) On a network you do not control, switch on the
local-only lock (`TD_BUILDER_LIVE_LOCAL_ONLY=1`) and reach TouchDesigner from
another machine through an SSH tunnel or a VPN. The token does not change by
itself; `MCP/COMM_LAYER.md` says how to change it by hand.

## Read-only mode

With `TD_BUILDER_LIVE_READONLY=1` in TouchDesigner's environment the component answers only the
requests that change nothing (`READ_ONLY` in `MCP/live_tool_risk.json`; the table is in
`docs/TOOL_RISK_ANNOTATIONS.md`). Every other one gets HTTP 403: the edits, `execute_python_script`
and `save_td_project`. It is read on every request, and it is a second lock beside the token, for a
machine that is only watched.

Since MCP API 1.26.0 (ticket 196):

- The `.tox` carries the list. Before, the list was only a file of the repository, so the component
  on its own refused every request. `TD_LIVE_TOOL_RISK_FILE` still names a list of your own, which
  wins. When there is none, or it cannot be read, everything is refused, and the textport at the
  start and each 403 say so and name that variable.
- `get_td_module_help` answers for a module that is loaded, and for what stands in one or in a class
  of it. It loads nothing, because loading a module runs it, and it asks no live object
  (`td.mod.text1` would run a DAT). Classes of TouchDesigner are answered as before.

What still happens in the mode: a capture can make an operator cook and puts a viewer into the
component for a moment, and a look at a shader can put an Info DAT there for a moment.

## What a caller without the token is told

Since MCP API 1.26.0 (ticket 200) versions, and nothing with a name of yours in it:

- The open route (`GET /api/td/server/td`) gives the versions, the system, the state of Follow Agent
  and the restore copy's status, without its path. When it fails, the reason is on the textport only.
- The 401 says `~/.td_builder/api_token`, or "the file TD_API_TOKEN_FILE names".
- After a failed start there is no token check, so the reason, which names folders, goes only to a
  program on this computer, and since 1.27.0 only while the server listens on this computer's own
  address. On another address such a program gets the reason and the repair without the folders.
  Others read "see the textport", and with the local-only lock on a 403 that does not say that the
  start failed.
- A refused request is one line on the textport, also when its path or method has a line break in it.

With the token every answer is what it was.

## Starting parameters on create

Since MCP API 1.11.0 `create_td_node` takes `parameters` (name: value, the values
`update_td_node_parameters` takes; `properties` is another spelling). They are
written in the same call and undo step and read back the same way: the answer
counts them, names a value TouchDesigner holds differently, and on a GLSL op
carries the compile receipt. A name the node lacks is listed as not set with the
reason; the node stays, and the call is marked failed. The create step took and
reported parameters before (1.6.0 on); what is new is the tool argument, the
count and the receipt.

## Values that are not shown

Since MCP API 1.20.0:

- `get_td_class_details` about a live object (`ui`, `app`, `project`, `licenses`, an
  operator) lists its members with their types and descriptions and does not read them.
  An older component read every one and showed the texts and numbers, the text of the
  clipboard among them. Values are shown for a class (`OPType`, `minInputs`), an enum
  (`ParMode`) and a module of constants (`tdu`), as before. A script reads the one value
  that is needed (`result = project.cookRate`). `get_td_module_help` about a member that
  is a text (`td.ui.clipboard`) gives the help of `str`, not the text.
- `get_td_node_parameters` lists a password field (a custom text parameter whose
  `password` is on) as `<a password, not shown>`; its expression is shown. These words
  are refused as a value, so parameters that were read can be sent back without losing the
  password.

## Expressions, binds and constants

`update_td_node_parameters`, and `create_td_node` with `parameters`, take for each
parameter a plain value or one of these objects:

- `{"mode": "expression", "expr": "<text>"}`
- `{"mode": "bind", "bindExpr": "<text>"}` (`expr` is another spelling)
- `{"mode": "constant", "val": <value>}` (`value` is another spelling)
- `{"mode": "export"}`: the mode alone; the source of an export is set in an Export DAT
- `{"raw": <value>}`: the value as it is, for a menu (see "Menu values") or for a custom
  parameter that holds a Python object

Since MCP API 1.20.0 the object is read whole before the parameter is touched. One that is
none of these is not written: the parameter is listed as not set, the reason shows the right
form, and its mode, text and value stay as they were. That goes for a text under another key
(`"expression"`, `"value"`, `"bind"`), a mode without its text, a text without its mode, and
a constant that is missing, null or itself an object. An older component took a missing text
for an empty one. TouchDesigner deletes the expression when it is given an empty text
(measured on 2025.33550: the text is gone and the mode is constant), and the answer
counted the parameter as updated; only the read-back in it showed the constant. An empty
text under its own key (`"expr": ""`) is written as before, and the answer says what the
parameter holds then. The live client refuses the same objects before it sends anything,
whatever the version of the component, and then the whole call is not run.

When TouchDesigner refuses a write, the parameter gets back the mode and the text it had;
an older component left it in the new mode. What `_expressions` gives (see "Reading
parameters") can be sent back as it is: `eval_error`, `exportOP` and `exportSource` are not
looked at.

## The node an edit names

`create_td_node` (its parent), `update_td_node_parameters`, `delete_td_node`,
`wire_td_node` (both ends) and `exec_node_method` change one node each, named by its path.
TouchDesigner's `op()` takes patterns and gives the first match. Since MCP API 1.20.0 a path
with a character of a pattern (`* ? ^ [ ] @ "`) or a space in it is refused before anything
is changed, whatever it matches, and the answer names up to ten nodes it matches. An older
component changed the first match and answered for the pattern; after a delete it said that
the delete had failed when the pattern still found another node.

Every spelling TouchDesigner finds works as before: `/project1//noise1`,
`/project1/./noise1` and `/project1/level1/../noise1` are `/project1/noise1`. A path that
ends in a slash, or has none at the start, finds nothing (read on 2025.33550). The answer,
the edit record and the undo step hold the node's own path, after a rename the new one. The
reading tools take patterns as before.

## Menu values

Since MCP API 1.17.0 `update_td_node_parameters` and `create_td_node` with
`parameters` judge a value for a menu before they write it. The rule is the one
the offline build uses: `modules/utils/menu_rule.py` is a copy of
`MCP/engine/core/menu_rule.py` (a unit test fails when the two differ), and the
list is TouchDesigner's own at that moment (`par.menuNames`, `par.menuLabels`).

- **A listed word** is written.
- **A value whose word is certain** is written as that word, and the answer says
  so (`wavetype: 'Sine' written as 'sin' (the label of that word).`): a word in
  another case, a whole label, the same letters and digits as one entry, a
  position no other entry carries as a number, and an old word of the menu when
  the client's hints name it.
- **Anything else is not written.** The parameter is listed as not set, with the
  menu's words and labels, the running build and the likely word. The other
  parameters of the call are written, and the call counts as failed (partly done).
  A value refused is judged once more after the other parameters are written,
  because a list can follow one of them.

Written as before, unjudged: a parameter that is no menu, a text menu (style
`StrMenu`), a menu without entries, a menu whose words are all numbers, a
parameter TouchDesigner fills from the machine (the ten names of
`menu_rule.MACHINE_NAMES`), every mode but constant (an expression, a bind, an
export), true and false, and `{"raw": value}`, which writes `value` as it is.

Measured on TouchDesigner 2025.33550 (ticket 93): set by script, a word a menu
does not list becomes the menu's first entry and nothing is raised (1,833 of
1,833 menus where it can be seen); 78 menus on 47 operators keep any word.
TouchDesigner's own list does not tell those 78 apart, and it does not know a
menu's old words. So the client sends **hints** with a write: the rows of a small
table made from the installed KB (`menu_index.live_hints`), cut down to the
parameters being written. The body field is `menuHints`, `{operator: {"old":
{parameter: {old word: current word}}, "machine": [parameter], "any":
[parameter]}}`, the operator named by its label and family in lower-case letters
and digits (`moviefileintop`); `menuRaw` lists the names written as `{"raw":
value}`. Without hints (no KB, a KB whose records carry no marks, another client)
the component judges by TouchDesigner's list and the machine names alone: an old
word is then refused, and a menu that keeps any word is held to its list.

Measured with this component on 2025.33550 (23 December 2026): a menu's own
default that its list lacks is a value the rule accepts, and TouchDesigner then
holds what a new operator holds (Remap TOP `interp`; GLSL TOP `glslversion`, where
that is not the first entry), so the answer says the value reads back differently.
On the Movie File Out TOP the list of `videopixelformat` follows `videocodec`
inside one script: that is the case the second judgement of a refused value is
for. A parameter of style `Menu` can have no list at all (`menuNames` is None); it
is written as before. A component's own custom menu keeps no word its list lacks,
whether the list is typed in or comes from a table (`menuSource`): set by script,
nothing is raised and the next call reads the first entry. So it is judged like
any other menu.

The live server reads the KB for this once per process, at the first write that
carries a text or a number: 2 to 3 s and a peak of about 340 MB that is released
(measured at full machine load, 23 December 2026); the table it keeps is about
3 kilobytes with the KB build for 2025.33550 (53 operators) and empty with KB
0.2.2.

The answer of both tools carries `menuRule` (the number of the component's rule),
`menuChecked` (how many written values the rule judged) and `menuRepaired`
(`{name: {"asked", "written", "by"}}`); on `create_td_node` they sit in its
`parameters` report. The read-back compares with the word written.

A script gets the same rule as `set_menu(op_or_path, name, value)`: it writes the
word and returns it, and raises `ValueError` with the refusal's words where the
tool would refuse. It has no hints.

Not known live: a menu the machine fills whose name is neither on the list of ten
nor marked in the KB is held to what the machine offers at that moment, and six
hidden `lookup` menus that keep any word are not in the KB, so no hint names them
(`{"raw": value}` is the way through for both). With a switch of the rule set to
False (`REFUSE_NUMBER`, `REFUSE_WORD`) a value that would be refused is written as
given, and the live answer does not say so.

## Reading parameters

Since MCP API 1.11.0 `get_td_node_parameters` (route `GET /api/nodes/detail`):

- `_expressions` gives what drives a parameter not set by hand: `expr` for an
  expression, `bindExpr` for a bind, `exportOP` and `exportSource` for an export
  (`{"type": "Channel", "name": ...}` for a CHOP export, `{"type": "Cell", "row",
  "col"}` for a DAT export). Measured on 2025.33550.
- `pattern` keeps matching names: TouchDesigner's own match (`node.pars()`),
  case-sensitive, several patterns separated by spaces or commas.
- `offset` and `limit` page the list. The answer adds `parameterCount`,
  `returnedCount`, `offset`, `truncated` and, while more follow, `nextOffset`.
- The client cuts an answer over its budget (`TD_ANSWER_MAX_BYTES`, 24 KB)
  between whole parameters, never inside one, shortens a single value over 2,000
  characters with a label, and says the offset of the next ones in a second text
  block; the first block stays plain JSON.

## Cook time age

A cook time is only the cost now if the operator cooked recently. Measured on
2025.33550: an operator nothing views or uses stops cooking and keeps its last
`cookTime` (a Noise TOP showed its 50 ms first cook 624 frames later); one that
never cooked has `cookAbsFrame` -1 and `cookTime` 0. Reading `cookTime` or
`gpuMemory` does not make it cook; reading a TOP's `width`, `height`, `aspect` or
`pixelFormat` does, when it needs a cook, and `get_top_info` reads them. Since MCP
API 1.11.0 `get_top_info` takes the age first: `cook_abs_frame`,
`frames_since_cook` (None when it never cooked), `cooked_recently` (this frame or
the one before) as they were before the call, `cooked_by_this_call` (its own read
made the TOP cook: `cook_time` is then that one cook) and `cook_rate`. The client
says "last cooked N frames ago" and warns when the number is not the operator's
cost in the running project.

## Wiring one input

Since MCP API 1.12.0 `wire_td_node` (route `POST /api/nodes/wire`) connects or
disconnects one input of a node, as one undo step named
`TD Builder: wire_td_node <source>[<output>] -> <node>[<input>]`.

- `connect` (the default): output `output_index` of `source_path` into input
  `input_index` of `node_path`. Both ends go through connectors, so a component
  as the source works (TouchDesigner refuses the component itself as the
  argument of `connect()`), and so does a component's own input. A wire already
  on that input is replaced; the answer names it. `source_path` may be the name
  of a node beside `node_path`.
- `disconnect`: removes the wire into `input_index`. An input with no wire
  changes nothing and makes no step.
- Refused, nothing changed: a node or source that does not exist, an index the
  node lacks (the answer gives how many it has), a node into itself, anything in
  this component, and a wire TouchDesigner will not make (the answer names both
  families).
- The answer lists the node's inputs as read back after the change.
- An edit that fails and has changed the input all the same (TouchDesigner set the wire and
  then raised, or the old wire is gone): the answer says "The input CHANGED" with what it
  held before and holds now, and since MCP API 1.22.0 `get_mutation_status` shows the edit
  with the outcome `error` and counts the project as edited. A disconnect that raises is
  answered the same way.

Several wires at once stay a job for one `execute_python_script`.

## Listing nodes by type or family

Since MCP API 1.12.0 `get_td_nodes` takes `op_type` (TouchDesigner's own type
name, any case: `glslTOP`) and `family` (`TOP`, `CHOP`, `SOP`, `DAT`, `MAT`,
`COMP`, `POP`), alone or with `pattern`. They filter the same nodes as before:
the direct children, or with a pattern the whole tree below. They are checked
against TouchDesigner's `families`: an unknown family is refused with the list,
an unknown type with the nearest names and the types under the parent. A
filtered answer adds `filter` and `leftOut` (matched but cut by `limit`); an
answer without a filter is unchanged.

## The temporary viewer of a capture

`capture_op_viewer` shows a POP, SOP, MAT or COMP through an Op Viewer TOP it makes beside
the operator (`temp_opviewer_capture_<name>`). That takes two requests, because the viewer
needs a frame before it has a picture: the first makes the viewer, the second reads the
picture and removes it. Since MCP API 1.20.0 the component remembers the viewers it made
(`modules/utils/temp_viewers.py`):

- The second request works on one of them and on nothing else.
- A viewer nobody came back for (the client was closed, the wait ran out) is removed by the
  next `capture_op_viewer`, of whatever operator, once it was not used for a minute. A
  younger one is left alone, because another capture may be going on.
- `save_td_project(mode="increment")` removes them all before it writes the file. A capture
  that was going on is told to start again.

An older component left such a viewer in the project until the same operator was captured
again. After a reload of the component or a restart the list is empty; a viewer from before
is removed at the next capture of the same operator, by its name.

## Upper limits of a capture

Since MCP API 1.22.0 what one capture can ask for has a limit. The client's tool texts name
them, client and component refuse a larger number, and nothing is captured then:

| What | Limit |
|---|---|
| `resolution` of `capture_op_viewer` and `capture_top_output` | 4096 |
| `depth` of `capture_network_layout` | 10 levels |
| rows and columns shown of a DAT table | 100 and 50 |
| characters shown of a DAT's text | 5,000 |

A DAT over its limit is not refused: the answer shows the start, gives the whole size in
`cut`, and the client says how much is left out. `resolution="original"` gives a TOP in its
own size, also above 4096.

## The numbers of a CHOP

`capture_op_viewer` gives each channel's minimum, maximum and average. Since MCP API 1.22.0
they are those of all its samples, read at once with `Channel.numpyArray()`; before, only
the first 1,000 were read and nothing said so. `min_max_avg_of` says what the numbers cover.
Where that read fails the first 1,000 samples are read one by one, and the channel says
"the first 1,000 of 5,000 samples".

## Overlapping nodes in the layout capture

Since MCP API 1.12.0 `capture_network_layout` sends each node's tile
(`w`, `h`: `nodeWidth`, `nodeHeight`), the operator it is docked to
(`docked_to`) and its container (`parent`). The live client groups the tiles per
container with `overlap_groups()` from `MCP/engine/core/node_layout.py`, the code
`td_validate` and the build use, and lists the groups under "Overlapping nodes";
docked DATs are marked. Touching edges do not count. With no overlap nothing is
added. The component holds no copy of that code. Where a docked DAT is part of an overlap, the
answer says how far to the right the next operator has to stand, read from the tiles. Done once
and in the order given, the steps leave the row clear and in the order it had: an operator
between two others moves too, those further right make room first, and a row of more than six
gets one distance for all of it. With overlaps in several containers each has its own steps.

## Cook performance

Since MCP API 1.13.0 `get_cook_performance` (route
`GET /api/feedback/cook/performance`, read-only) ranks the operators under `path`
(the whole tree; from `/`, TouchDesigner's own `/ui` and `/sys` are skipped
whole) by their own cook time: `cpuCookTime` + `gpuCookTime` (`sort`: `total`,
`cpu` or `gpu`). A component's children are rows of their own; nothing counts
twice. Each row gives CPU and GPU ms, each as a share of the frame (1000 / cook
rate ms), and the cook age of "Cook time age" above. `limit` (20, at most 100)
and `offset` page the list; the answer counts what was read, what has a cook
time, what was left out, what never cooked and what has not cooked recently.
`family` keeps one family. The scan stops after 1 s and says so.

- The frame totals count only operators that cooked this frame or the one
  before, or that TouchDesigner flags `cookedThisFrame`/`cookedPreviousFrame`:
  after a slow frame `absTime.frame` jumps (an operator cooking every frame read
  "2 frames ago"). An old number is shown, marked, and left out of the totals.
- The components directly under `path` are listed with the sum of what cooked
  recently inside each, to read a large project one branch at a time. Not
  TouchDesigner's `childrenCPUCookTime`: measured on 2025.33550 it held a total
  542 frames old while the children cooked every frame.
- The webserver component serving the request is left out and counted: its
  callbacks DAT cooks while it serves a request, this one included (115 ms
  "this frame" once).
- One frame's numbers: right after a change a recompile can show as one slow
  cook (a Blur TOP read 619 ms once, then 0.05 ms CPU and 0.8 ms GPU).

Reading the cook times does not cook anything; the route opens no undo step
and does not move the edit counter.

## POP values in `get_top_info`

Since MCP API 1.13.0 `get_top_info` on a POP answers with what it holds: the
point, primitive and vertex counts, `bounds()`, each attribute class (point,
vertex, primitive) with each attribute's name, type (`FLOAT32`, `UINT32`, ...),
components and whether it is an array, and a sample of values: `sample_count`
per attribute (5, at most 20) from `sample_start`; a value over 16 numbers is
cut and named; at most 24 attributes per class are sampled. A TOP answer is
unchanged; another family is refused, naming it. No new tool (ticket 41):
`get_top_info` is the read-only tool that says what an operator's output holds
without an image, and it already gives the cook age; `capture_op_viewer` renders a
viewer over two requests and sends an image, and `get_td_node_parameters` is about
parameters, not output.

Measured on 2025.33550: `points(name, 5, 3)` with start and count given by
position ignores them and returns every point, so the component passes only
`startIndex=` and `count=`; `computeBounds()` answers zeros on a POP. Reading the
POP cooks it when it needs to, so the values follow a change made just before:
in one script that set a Grid POP's `sizex` from 1 to 3, the reader gave the new
values while a POP to CHOP still gave the old. The cook age is taken before the
read (`cooked_by_this_call`). A custom attribute a GLSL POP creates (`Heat` on
its Create Attributes page) is listed and sampled like any other.

## Follow Agent

Since MCP API 1.13.0 the component has a **Follow Agent** toggle (`Followagent`),
off when it is dragged in. It is read on every edit (`utils/follow.py`), so it
changes without a restart; `get_td_info` says `on`, `off` or that the component
has no toggle.

- **Off:** nothing about the network editor is read or changed: no pane, view,
  selection or node colour, and the edit's answer has no `follow`.
- **On:** after `create_td_node`, `update_td_node_parameters`, `wire_td_node`,
  `exec_node_method` and `execute_python_script`, the network editor already
  open (the current pane when it is one, else the first) shows the node: its
  owner is set to the node's network, and its `x`/`y` to the node's centre. The
  zoom is not set; a network the editor enters shows at the zoom TouchDesigner
  keeps for it. Not `home(zoom=False, op=node)`: measured, it halved the zoom on
  every call. When the owner changes, TouchDesigner puts back that network's
  stored view on the next frame, so the centre is set again one frame later
  (`run(..., delayFrames=1)`).
- After a script, once, at the end: the operator it created last (not a docked
  helper), else the one `place()` moved last; a script that only reads moves
  nothing. A delete is not followed.
- No pane is ever opened, nothing is selected or made current, no colour is set.
  It runs after the agent's undo step has closed: no undo entry, and the edit
  counter counts only the edit. The answer names where the editor moved.

## Undo

Since MCP API 1.9.0 each edit the component serves is one undo step: create,
update and delete through the node tools, `exec_node_method`, and one whole
`execute_python_script` call. TouchDesigner's Edit > Undo names it
`TD Builder: <tool> <target>` (`TD Builder: create_td_node /project1/noise1`; a
script is named by its first line of code), and Ctrl+Z takes it back. Read-only
requests open no step. The code is `modules/utils/undo.py`.

- A script that fails part way: what ran before the error is the step, and the
  error answer says so.
- A script that opens its own undo block folds into the agent's step: one Ctrl+Z
  takes the whole script back. A block the script leaves open is closed with it.
- A step whose only change is one delete shows as TouchDesigner's own "Delete
  Node".
- A request that changes nothing undoable (a script that only reads) leaves no
  step. Each edit's answer carries `undo`: `{step, recorded}`, and `why` when it
  is not a step.
- `get_mutation_status` counts the agent's edits; it does not see an undo the
  artist makes. Undo steps are gone when TouchDesigner closes; the restore point
  and `save_td_project` are for that.
- `TD_BUILDER_LIVE_UNDO=0` in TouchDesigner's environment switches the steps off
  (read on every edit).

Measured on TouchDesigner 2025.33070: creating 100 nodes in one step costs no
measurable time over creating them with no step, and one Ctrl+Z removes all of
them.

## The open project in an edit's answer

Since MCP API 1.22.0 every edit's answer holds `openProject`, the file that is open
(`<folder>/<name>`). The client remembers the last one it was told (by an edit, `get_td_info`
or `save_td_project`) and says so when an edit went into another project: "Another project is
open than at the last call". Before, an artist who opened a second project got the edits meant
for the first, and no answer showed it. The next numbered file in the same folder is the same
project. The client looks after the edit, not before it: it does not hold an edit back.

## Checkpoints and restore copies

`save_td_project()` copies the last saved file; it does not save the open project. Since MCP
API 1.22.0 the answer says which work is not in the copy: "3 edits made with these tools since
that save are not in it" (`edits_not_in_copy`), or that the open project has unsaved work. The
edits are counted from the last change of the file on disk, so a save by hand starts a new count.
Before 1.26.0 the second sentence came with every checkpoint without edits, and `get_td_info` said
"Unsaved changes: yes" of a project nobody had touched; the rule is
under "A script that closes or replaces the project".

The copy made by itself before the first edit of a session goes to
`~/.td_builder/restore_points`. Since MCP API 1.22.0:

- One that failed is tried again at the next edit; before, a file that was held for a moment
  left the whole session without one. After a slow failure the next try waits 20 times as long
  as it took, so the edits stay quick. `get_mutation_status` gives in `at_seq` the edit the
  copy was made at.
- After a new copy, those older than 30 days are removed. Only files with the name this
  component gives them are (`<project>.<16 hex digits>.toe`, and the `.tmp` of one cut short);
  a checkpoint that was asked for stays.

A program that runs this component's code outside TouchDesigner, with a stand-in for `td`, does
all this for real: its first edit or script copies a file into that folder and removes the old
copies there. So it sets `TD_RESTORE_DIR` to a temporary folder before it calls anything. The
tests under `tests/` get that from `tests/conftest.py`; a program started by hand does not.

## Saving to the next numbered file

`save_td_project(mode="increment")` saves the open project to `<name>.<N>.toe`,
N above every number on disk, and the project moves there. Two things
TouchDesigner does on such a save (measured on 2025.33550 and 2025.33070):

- **Increment Filename preference** (`ui.preferences['general.inc']`; 2 by
  default here): at 1 or 2 `project.save(path)` writes the asked number plus one.
  Since MCP API 1.10.0 the component sets it to 0 for the save and puts the value it read back
  afterwards, also when the save fails; no dialog is involved. If it cannot be
  put back, the answer says so and gives the value to set by hand.
- **`<name>.toe`**: TouchDesigner rewrites it with every numbered save (creates
  it if it was not there), whatever the preference, so it then holds the new
  save. The component does not undo this (owner's decision); the answer says
  "also rewritten" (or "created") by TouchDesigner.

The file really written is still read back from the project, and the answer
names it if it is not the one asked. A component older than 1.10.0 leaves the
preference on, so the number can be one higher than asked; the client says so
after each save.

Since MCP API 1.22.0 a folder in which no file can be made is found out before the save, by
making and removing a small file there. What TouchDesigner itself does with such a save, an
error or a dialog that stops every later request, is not measured.

**A stored value that cannot be saved.** An operator's storage is saved in the file. TouchDesigner
opens a dialog when a value in it cannot be: a lock, a thread, an open file, a function made in
place, or an object that holds one of these. Since MCP API 1.24.0 the stored values are looked
at before each save, by `save_td_project(mode="increment")` and by every `project.save(...)` of
a script. When one cannot be saved nothing is, and the answer names the operator, the key and the
type of the value, and gives a line that takes it out: `op('/project1/logger').storage.pop('held')`.
Not `unstore`, which takes patterns: with the key `cache*` it would take `cache_a` along.

- The test is Python's `pickle`, tried on each value once. The bytes are thrown away. Read on
  2025.33550: it takes operators, parameters, `tdu.Dependency`, the `DependDict` of a
  `StorageManager`, vectors and matrices, numpy arrays, and instances of a class in a DAT. It
  refuses locks, events, threads, sockets, open files, generators, lambdas, modules, an instance
  of a class made in a script, and whatever holds one of these. That TouchDesigner's own saving
  draws the line at the same place is not tried: a wrong guess opens the dialog.
- TouchDesigner copies the storage before it saves it; its dialog names `deepcopy`. For its own
  kinds of values `copy.deepcopy` drew the same line as `pickle`. It differs for a class whose
  `__getattr__` raises something else than an `AttributeError`, such as
  `def __getattr__(self, name): return self[name]` in a kind of dictionary: that can be pickled
  and not copied. Since MCP API 1.25.0 such a value is refused too. One whose own `__deepcopy__`
  raises is not found out.
- A startup value (`storeStartupValue`) is, by TouchDesigner's help, saved in place of the
  stored one. Nothing on an operator tells whether an entry has one, so such an entry is refused
  too. Then the user can save the project from the menu.
- An operator that was deleted since is no hindrance: `pickle` takes a stored reference to it. A
  stored parameter of such an operator it refuses (both read on 2025.33550), so the save is
  refused until that entry is taken out. It points to nothing any more.
- Of Python's words about a value only its own are given, which hold names of types and
  functions. An error a class raises itself can hold a part of the value, so of that one the
  answer has the type alone.
- In a script the look comes at the moment of the save, so a script may take the value out
  and save right after. A save that is refused raises a `ValueError` in the script; what the
  script did before that line is done.
- It is one of the checks before a save and stops with them after 2 seconds, also between the
  values of one operator and in the middle of a large one. One value whose class takes long to
  describe itself is waited for. What was not reached by then is not refused, and neither is an
  operator that cannot be read: `save_td_project` says so in its warnings (with
  `checks_complete` false), a script's save in the error output of the script.
- Not looked at: a save called through another name, a component saved to a `.tox`, and a save
  the user makes from the menu.

A preference that reads as nothing or as a word (not a number) is left alone
since MCP API 1.15.0: it is not switched off for the save and not written back.

**`project.save()` in a script** (`execute_python_script`) is a different path:
the script's own save runs with the preference as it is. The script tool refuses
a `project.save()` with no path, and one whose path, given as a plain text
(first argument or `path=`), would land on a file that exists; both can open
TouchDesigner's overwrite dialog, which stops every later request until someone
clicks it. Since MCP API 1.15.0 "would land on" follows the preference: while it
is on (or cannot be read) the next number up is checked too, so
`project.save('show.3.toe')` is refused when `show.4.toe` exists, and an
unnumbered `show.toe` when `show.1.toe` exists. The refusal names
`save_td_project(mode="increment")`. It is a deterrent, not a sandbox: a path
that is computed, or a save called through another name, is not seen.

Since MCP API 1.16.0 the guard reads the script's saves in the order the script
runs them (before that it read the preference once, before the script, and judged
each save against the disk as it was then):

- **The preference the script sets.** A plain
  `ui.preferences['general.inc'] = 0` (a number written out) at the top level of
  the script, or of a `try` or `with` body there, is the value for the saves after
  it (after a body that may have stopped early, see below, no value is known). So a script that switches the preference off, saves `show.3.toe` and puts
  the value back is allowed beside an existing `show.4.toe`: that save writes
  exactly the name asked. A script that sets it to 1 and then saves is judged with
  1, whatever the preference was before; the refusal then says "the script sets it
  to 1 before this save".
- **A change the guard cannot follow** (in a branch, a loop or a function, a value
  that is not a number written out, a key that is not written out,
  `resetToDefaults()`): from there on the preference counts as on, so the next
  number is checked too, and the refusal names no value. A save inside a function
  is judged the same way when the script changes the preference anywhere.
- **The same new file twice.** The files the other saves of the script write
  count as there: `project.save('snap.1.toe')` twice is refused, two saves to two
  free names are not. What a save writes is what was measured (ticket 15): with
  the preference off the name asked; with it on, a numbered name writes the next
  number and not its own, so `snap.2.toe` and then `snap.1.toe` is allowed (it
  writes `snap.3.toe`, then `snap.2.toe`), and `snap.1.toe` and then `snap.2.toe`
  is refused (the second names the file the first wrote). A numbered save writes
  `<base>.toe` too, either way.
- **The folder a relative path is read in.** A save moves the project to the
  folder of its file, so a relative path after a save to another folder is read
  from that folder, when that save has run by then (measured on 2025.33550 with
  two saves in one script, in a separate TouchDesigner). After a save that may not
  have run the project is in one of two folders, the one it was in or the one of
  that save. Since MCP API 1.18.0 the path is read in each, and a file that is there
  in either refuses the save. The refusal then names the file: `project.save('b.toe') can land on <file>, which already
  exists: an earlier project.save in this script moves the project to another
  folder only if it runs, and a relative path is read in the folder the project
  is in by then.` A `finally` is read after however much of its `try` body ran.
  What such a relative save writes counts as "may write" in each folder. (1.16.0
  and 1.17.0 kept one folder, that of the last save they had read: a save in a
  `try` body or a handler moved it for good, and one in a branch, a loop or a
  function did not count.)
- **At most 32 folders.** The guard runs before the script, on TouchDesigner's main
  thread, and asks the disk in each of those folders. Since MCP API 1.22.0, when the
  project can be in more than 32, a relative path is refused without asking, and the
  refusal says to give the full path: that is read in one place, however many saves
  there are. Before, saves that may not have run and go into a subfolder of their own
  each doubled the folders: ten of them asked the disk 1,023 times, twice that with the
  preference on. A script without a save is read once and left alone.
- **Which saves have run.** Since MCP API 1.21.0 the same rule holds at every depth:
  the statements of one block run one after the other, so a save has run by the time
  the next one in its block does. A block that may not run, or not to its end, leaves
  open whether its saves have run for what comes after it: a branch, a loop, a class
  body, a `try` body with a handler, a handler, an `else`, and a `with` body, except
  under a context manager that is known to let errors through. The arms of an `if` or
  a `match`, and the handlers of a `try`, each start where the project was before the
  statement (for a handler: where the `try` body can have left it), and are not
  compared with each other. (Before 1.21.0 the deeper saves of a function, a branch or
  a loop were judged last, no two saves in one of them were compared, and an `else`
  arm was read as if the other arm had run.)
- **`with`.** The body has run to its end when the manager is made by `open`,
  `zipfile.ZipFile`, a lock, semaphore or condition of `threading`, a temporary file or
  folder of `tempfile`, or `nullcontext`, `closing`, `redirect_stdout` or
  `redirect_stderr` of `contextlib`: in the `with` itself, or in the one assignment of
  its name in the script (`lock = threading.Lock()`, then `with lock:`). Any other
  manager may swallow the error that stopped the body, as `contextlib.suppress` does;
  so may a `lock` the script did not make itself.
- **A function** runs when it is called, not where it is written: a relative path in
  it is read in every folder a save of the script moves the project to.
- **"Writes" and "may write".** For a save that has run, the refusal says `an earlier
  project.save in this script writes` the file. A save that may not have run, or ran
  under a preference that is not known, may have written nothing or another name: the
  refusal says `another project.save in this script may write` it.
- **A chain of hundreds of `elif` or `case` arms that save** is refused with that
  reason: the guard reads each arm inside the one before it and stops at Python's
  recursion limit. (1.21.0 ended in an internal error there, before the script ran.)
- **`project.save(None)`** and `path=None` are refused as a save with no path.
  That TouchDesigner takes `None` as no path is **not measured**: if it does, the
  measurement is the save this guard exists to stop.

Still not seen: a save in a loop that runs twice; a function that is called again; a
function that is called after a save that stands below it in the script, when that call
moves the project's folder, or lands on the `<base>.toe` that save rewrote; a path that
is computed; and a save called through another name.

## Collecting a script that outlived the wait

Since MCP API 1.14.0 the component keeps the result, printed output and error of
the last 8 scripts that ran (not those refused before running), each under the id
the client sends with the script (`script_id` in the body of `POST
/api/td/server/exec`; one is made when none comes). `GET
/api/td/server/mutation_status` always names the newest (`last_script`, without
its output) and lists `kept_script_ids`; with `?script_id=<id>` or `last` it adds
`script`, the kept record. A field over 32,000 characters (8,000 for errors and
stderr) keeps its start and end, and `cut` says how long it was. The client's
timeout message names the id, so a script that finished after the client stopped
waiting is collected instead of run again. The records live in memory and go when
the component reloads.

## What a live edit's answer says about errors

The live client reads the errors and warnings before and after each edit (one request more
on each side, and no change to this component). The answer always says what it found:

| The answer says | When |
|---|---|
| `Error check: nothing new in /project1/comp.` | no error or warning came with the edit |
| `Error check: 1 new problem in ... since this edit:` and the list | something broke |
| `Still there from before (as of the last cook): ...` | it was there before the edit and still is: a fix that changed nothing. An operator that has not cooked since keeps its old error |
| `Gone since this edit: ...` | it was there before the edit and is not any more |
| `Not known to be repaired until the callback runs again: ...` | the failure of a DAT's callback is not reported any more. TouchDesigner drops it whenever the DAT's text is written, also when the same broken text is, and reports the next failure when the callback runs. Let it run, then read the errors |
| `Moved or deleted with its operator: ...` | the operator is not at its path any more, and it may be at a place the check did not read. If it moved, look there: the problem may have gone along. After `delete_td_node` it is called gone |
| `Of the old problems, 2 were not looked up, 60 not compared one by one, 299 not told from one that moved.` | they are not in the list any more and nothing is known about them: see the limits below. Where the room is short: `361 old problems are left out.` |
| `2 GLSL COMPs were not checked (...)` | their shaders were not read, so nothing is claimed about them |
| `The timeline is paused at frame 120, ...` or `stands still ...` | only when it is so. "Stands still" needs the same frame number four times, the last two after a wait |
| `op('/project1/a/b') does not exist.` | a script failed on `None`; the paths written as `op('...')` on the line that failed, and on the lines that called it, were looked up, ten at most. A component before 1.20.0 names no line: then those of the whole script |

Old problems and missing paths are named three at a time and the rest counted, errors
before warnings; everything beside the list of new problems stays within 400 characters. Where
the other sentences leave no room for those on callbacks and on moved or deleted operators,
these problems are only counted ("5 not named").

A problem is called gone only when the read after the edit looked at that place and the operator
has no new problem: the next error of the same shader is no repair. A problem that moved with a
renamed operator is not gone either: it is in the list of new ones, at its new path. The two are
compared without the names that changed, wherever they stand in the text, so a failed shader and
a failed callback are known again as well. When the operator moved to another component, a relative
path may have other steps too: `../noise1` and `noise1` are the same then. Where several old
problems fit a new one equally well, nobody can tell which of them moved: the new one stands
for one of them, and the others are counted as "not told from one that moved".

The comparison takes every pair of an old and a new problem with the same text: 20,000 pairs in
all, the rarest texts first. Old problems beyond that are counted as "not compared one by one":
they may have moved or be gone.

A problem can also have moved to a place that was not read: out of the one component the check
covers, into a top-level component a cut list leaves out, or, for a shader, to a GLSL COMP left
unread after the edit. In these cases it is called gone only when its operator is still at its
path. When it is not, the answer says "Moved or deleted with its operator". That takes one small
read for each component around such operators, and only when a problem went away: ten at most,
those with the most problems. The problems in the others are counted as "not looked up", and so are
those for which TouchDesigner gave no answer. `get_td_nodes` on the component shows whether the
operator is there. Not noticed: an operator that left while another one took its path. The path
has no error any more, so its problem is called gone.

The timeline needs a component of 1.7.0 or newer; the rest works with every component.
`TD_LIVE_ERROR_CHECK=0` in the live server's environment switches all of it off.

## What an edit did that TouchDesigner does not say

Since MCP API 1.25.0 (ticket 227) the answer to an edit has `noticed` when there is something to
say, and not otherwise. The live client makes sentences of it, 400 characters at most: fewer
names first, then whole kinds left out and counted.

| In `noticed` | Said by | When |
|---|---|---|
| `shaders`, `shadersNotRead` | a script | for every GLSL operator whose shader the script changed: `compiled`, `failed`, `missing`, `cooking_off`, `not_run` (its `mode` runs another DAT), `no_result` or `no_info_dat` |
| `endedExpressions` | a script | a parameter followed an expression, a bind or an export before, and holds a plain value now. Not when the script set the mode or the expression itself, and not for an expression a new operator starts with (the `rate` of a CHOP) |
| `noWire` | a script | a `connect()` ran without an error and made no wire. Not seen in 2025.33550: between a CHOP and a TOP, and with a component in place of its output, `connect()` raises |
| `deadReferences` | a script, `create_td_node`, `update_td_node_parameters`, and whatever deletes or renames | a reference finds no operator, and TouchDesigner gives no warning for it |
| `cookingOff` | a script | cooking is off on a component the script worked in or asked for an operator of, unless the script switched it itself |
| `loadedFromFile` | the edit tools, and a script for the changes named below | the edit was inside a component that is loaded from a file (`externaltox`) when the project starts, so it is gone then unless the file is saved too. The client says it once for each component in a session |

`get_td_node_errors` has the same `cookingOff`, with a note; `get_cook_errors` and
`get_error_summary` have it as `cooking_off` in their `notes`. It names the component the asked
operator is in, or those below it.

- **How a script is watched.** Its assignments, its `op(...)` and its calls of `create`, `copy`,
  `copyOPs`, `destroy`, `connect`, `write` and `clear` go through `utils/script_watch.py`, which
  does what the script says and looks before and after. Each part runs once and in its order, an
  error is the script's own, and what the script leaves behind (`run(...)`) runs without it.
- **What it does not see:** every other change, so nothing in `noticed` speaks of it, by a script
  or by `exec_node_method`: `setInputs`, `loadTox`, `store`, `appendRow` and the other calls that
  change a table, `t[0, 0] = ...`, `appendCustomPage`. Nor a changed DAT that a shader only
  includes, without a `main` of its own; operators reached through `children`, `findChildren` or
  `ops` that are only read; an item assigned through a name (`p = n.par; p['tx'] = 5`); and what a
  callback or a `run(...)` does later. A script that fails gets its error alone. After 1,000
  changes the rest of the script runs unwatched, and the answer says so. Of the operators a script
  only asks for, the first 1,000 count for `cookingOff`.
- **Inputs of a Composite and a Switch TOP** (read in 2025.33550): there is one empty input after the
  last wire and no other, so `inputConnectors[1]` of an empty one is an `IndexError`. The same
  operator on two inputs is two wires. When a wire is taken off, the gap closes.
- **`noWire` counts** the wires between the two operators at all inputs, before and after the call: a
  wire that landed at another input would not be called missing, and one that stood there before does
  not hide that this call made none.
- **A shader** is cooked by force and read as `get_glsl_status` reads it, at most ten in one answer
  and no further one after a second. The others are named as not read. No Info DAT is made: an
  operator without one is `no_info_dat`. The check after the edit names a new compile failure of a
  GLSL TOP too, but not the compiler's lines: `get_glsl_status` gives them, and the answer says so.
- **The references** are the ones that say nothing although their operator is in use, read on
  2025.33550: Render TOP `geometry` and `lights`, Geometry COMP `material`, Feedback TOP `top`,
  Composite TOP `tops`, CHOP Execute DAT `chop`, DAT Execute DAT `dat`, Panel Execute DAT `panels`,
  Parameter Execute DAT `op`. For the others TouchDesigner's own warning is in the check after the
  edit. After a deletion or a renaming those of the whole project are read, before and after, and
  only new ones are named. Where the walk takes more than 5 ms it is given up and nothing is said.
- **Not said:** that nobody asks for an operator, so that it does not cook. That is so of nearly
  everything that was just built.

## A script that closes or replaces the project

`project.quit(force=True)` throws unsaved work away without asking; over unsaved work
`project.load(...)` asks in a window. Since MCP API 1.26.0 (ticket 195) `execute_python_script`
looks first; the rule is in `utils/unsaved_work.py`. The live client sends such a script to an older
component only with the statement below, and says why it did not.

- **With unsaved work the script is not run.** The answer gives the number of edits made with these
  tools since the project was last saved or opened, the last eight of them, the components that are
  new in TouchDesigner's list of changed ones, and up to five of the newest names in its Undo menu
  that are not the bridge's own.
- **A quit with `unsaved_work_is_lost: true` runs.** Only `true` counts, and only for that request.
- **A load waits for a save, whatever the request says** (ticket 326, MCP API 1.27.0). TouchDesigner
  opens its window "Confirm.." after the answer, and `project.load` has no argument that leaves it
  out. The way on is `save_td_project(mode="increment")` and then the load; where TouchDesigner's
  Undo is off, a `project.save(...)` and the load in one script. A load that runs has `loading: true`
  in its answer: TouchDesigner closes and starts again with the file after it. When the script fails
  after its load, the text of the error says so.
- **With nothing unsaved it runs at once:** after `save_td_project(mode="increment")`, or after a
  `project.save(...)` in a script, when nothing was changed since. A save counts when it says that it
  saved and the project's file is a new one: `project.save` gives False when it wrote no file.
- **What the script itself changes counts too.** While it runs, TouchDesigner shows nothing of it:
  its Undo step is still open. So its text is asked (`utils/script_reads.py`): an assignment to
  anything but the script's own names, and every call that is not known to only read, is a possible
  change. A script that has one and closes the project without a save in between is not run.
- **What is unsaved is a comparison.** `project.modified`, which TouchDesigner's help does not
  mention, has names in it in a project nobody touched, and a save leaves them there (92 names, read
  in 2025.33550). So the component keeps that list and the Undo menu as they were right after a save
  it made or saw a script make; what came since is unsaved. After a save by hand, and before the
  first save, it is not known what was changed by hand: the script is held back, and the answer
  says that it is not known. The same holds after a script that left nothing in the Undo menu and
  has a possible change in its text. A script that only reads is no unsaved work. Since 1.27.0 a
  script of more than 1,000 lines is not read and counts as one that changes something.
- **A plain `project.quit()` is run as `project.quit(force=True)`.** With the preference "Prompt to
  Save on Exit" it can open a dialog, and a dialog opened by a script blocks every later request. By
  then it was looked whether anything would be lost.
- **The second look is at the moment of the call,** for a project that the text does not show
  (`for p in [project]: p.quit(force=True)`) and for a script with a `project.save(...)` in it: what
  it did since a save that worked is not saved. A script stopped there has done what stands above that
  line, and the answer says so.
- **Not seen, and so taken for "nothing unsaved":** any change made outside these tools that leaves no
  step in the Undo menu and adds no component to TouchDesigner's list. Read in 2025.33550 for a text
  and an operator that the project makes by itself (a callback, an extension, a delayed script):
  TouchDesigner does not count them as unsaved either, so a load runs at once, no window opens, and
  the change is gone. A quit asks the same look. **Save right before a load or a quit when the project
  changes itself.** Not read: a control on a panel, and a change by hand that leaves no Undo step. Also
  not seen is one step undone and another of the same name made.
- **Not held back:** a closing or a load that the script's text does not show as one:
  `getattr(project, 'quit')`, `type(project).load(...)`, `operator.methodcaller('load', ...)`, a text
  handed to `exec`, `eval` or `run()`, and a callback or an extension that closes the project itself.
  Such a load can open TouchDesigner's window, and the answer does not mention the load.

## A script that fails

Since MCP API 1.20.0 the first line of the answer holds what Python says, the kind of the
error and its place:

```
Script execution failed: 'speed' (KeyError at line 2 in read(): `return d['speed']`, called at line 4: `x = read({})`)
```

- For an error inside a function of the script it names the line inside and the line that
  called it; on a longer way also the line of the script where it started.
- For an error in a module of the project it names the module as Python does, a Text DAT by
  its path: `KeyError at line 4 in read() of /project1/speeds, called at line 2: ...`.
- Python's own library and the component's helpers (`place`, `set_menu`) are left out: the
  line that called them is the one to repair.
- `raise SystemExit` is answered with its line too. A syntax error reads as before; Python
  puts the line into its text.

What Python says stands at the front, because the live client looks for a name that is not
defined there and adds how to import it. An older component gave that text alone: `'speed'`
for a `KeyError`, nothing at all for a bare `assert`, and never a line.

Since MCP API 1.22.0 `exec_node_method` refuses `args` that are not a list and `kwargs` that
are not an object. A text was taken letter by letter before: `"abc"` called the method with
three arguments.

A method called with `exec_node_method` that raises is answered with its name and the kind
of the error (`/project1/noise1.cook() raised TypeError: ...`). "Handler argument mismatch"
now means only that: a request whose arguments do not fit. Before, every `TypeError` read
like that, also one from deep inside a call.

## A result that cannot be read

A script's `result`, and the return value of a method called with
`exec_node_method`, is read after the script or method has run. Reading can raise:
a generator with a fault in it raises when it is walked. Since MCP API 1.16.0 that
is an answer and not a lost call: the edit is recorded and the printed output kept
as for any script that ran, `result` is null and `resultError` gives the reason
(`ZeroDivisionError: integer division or modulo by zero`); the kept record has the
outcome `ok` and the reason under `error`. The client says that the script (or
method) ran, that what it changed is in the project, and not to run it again for
the result. Before 1.16.0 the caller got "Handler execution error", the session
was not marked as changed and nothing was kept, though the script's edits had
landed.

## How much of a result is read

A script's `result`, a method's return value and the value of one parameter are read on
TouchDesigner's main thread. Since MCP API 1.20.0 that always ends (`ValueReader` in
`modules/utils/serialization.py`):

- **A Python object is shown by its attributes, once.** Where it comes again the answer
  names the place that shows it: an extension with a helper that holds a reference to it
  reads `{"player": {"ext": "<MainExt, already shown at the top>"}}`. An older component
  walked into it again and again. With one such helper the answer was "Internal server
  error" for a script that had run; with two TouchDesigner never came back.
- **There is a limit:** 100,000 values, 1,000,000 characters of text and 50 levels of
  lists and objects inside each other. A list that was cut ends with how many items are
  missing, a dict or a generator with the entry `<not read>`, and a long text keeps its
  start and its end. A generator without an end is read up to the limit.
- **An operator inside a list, a dict or an object** comes as `path`, `name` and
  `opType`. An older component evaluated every parameter of every one:
  `findChildren()` as the last line of a script cooked its way through the project. One
  operator alone still comes with its parameters.
- **A module, a class, a function, an exception and an enum member**
  (`ParMode.EXPRESSION`) are given by their text. A module alone (`op('text1').module`
  as the last line) gives the names it defines.

Numbers, texts, lists and dicts come out as before. A custom parameter that holds an
object nobody can read says so (`<Odd, could not be read (ValueError: ...)>`) and leaves
the other parameters of the node readable.

## One reader for errors

Since MCP API 1.15.0 one function, `collect` in `modules/utils/td_errors.py`, reads
what TouchDesigner reports at or under an operator: `errors()`, `warnings()`, GLSL
compile failures (TouchDesigner reports them as a warning), the Info CHOP docked to
an Engine COMP, and failed Python callbacks (`scriptErrors()`). Every finding has
the same fields (`kind`, `path`, `named`, `found`, `name`, `op_type`, `message`,
`docked_to`), an error of several lines is one finding, and findings in `/ui` and
`/sys` are handed back apart unless the caller asks for them. `get_td_node_errors`,
`get_cook_errors`, `get_error_summary`, `get_python_exceptions` and
`get_glsl_status` are views over it; their answers are as before, except that
`get_glsl_status` now gives an error of several lines as one entry. Its search for
the operators a shader file feeds leaves `/ui` and `/sys` out by the same rule; on
TouchDesigner 2025.33550 `op('/').findChildren()` left them out already, so that
search scans the same operators as before.

Since MCP API 1.19.0 it also reads the Info DAT docked to a GLSL COMP. On
TouchDesigner 2025.33550 a GLSL COMP whose shader does not compile has no error, no
warning and no script error; only that Info DAT holds the compiler's lines. The
three error tools now list it first, as a GLSL compile failure with those lines (ten
at most), and it counts as an error in `get_error_summary`. No Info DAT is made for it.
An Info DAT holds results only for the stages that were compiled, so the DAT of a
stage that does not run is not judged. The GLSL COMPs come from the same walk over
the components that finds the Engine COMPs. `get_python_exceptions` drops every
shader finding, so it does not read for one.

Reading an Info DAT's text can compile the shader: when something changed since the
last cook, TouchDesigner cooks the GLSL COMP for the read. So the text is always
right. Nothing tells beforehand whether a read will cook. Measured on 2025.33550 (23
December 2026, the machine under full load): 0.005 ms and no cook when nothing had
changed; 24 ms and 537 ms, once each, for the first read after a changed shader. A
scan therefore begins no further read once its reads have taken 50 ms. The limit is
looked at before each read, so one long compile goes over it. The GLSL COMPs a scan
has read before come first: most of them have not changed, so a failure that was
listed once stays listed while new shaders compile. New ones, and those that cooked
at their last two reads (their inputs move, for example), come after them, the
longest waiting first, so every call gets further. The GLSL COMPs that were not
checked are named, each with the reason:

| Reason | What it means |
|---|---|
| `left for the next call` | the compiles before it took 50 ms; asking again goes further, since a shader that is compiled is read at once |
| `cooking is switched off on <path>` | on the GLSL COMP or a component above it: the Info DAT keeps the text of the last compile, so it is not read |
| `no compile result to read` | no Info DAT is docked to it, or the text of its Info DAT holds no compile result |

They are in `glslNotChecked` of `get_td_node_errors` and `glsl_not_checked` in the
notes of the other two, with the advice to call `get_glsl_status`. The error check
after a live edit reads through `get_td_node_errors`: a GLSL COMP that is not checked
is no new problem there. Those that the read after the edit left for the next call are
named in a line of their own, since the edit may have broken them. A failure that only
the read after the edit reached is reported with `(not checked before the edit, so it
may be older)`.

With cooking off, on a GLSL COMP or on a component above it, its Info DAT still said
"Compiled Successfully" after the shader was broken and still held the error after it
was repaired; `cook(force=True)` changed neither. With cooking on again the next read
was right (measured on 2025.33550, 23 December 2026). So since 1.19.0
`get_glsl_status` and the receipt after an edit name the place in `cooking_off` and give
no `ok` and no `compiled` there. The client says NOT COMPILED, COOKING IS OFF, and
gives the errors of the last compile as perhaps those of an older shader.

What a scan costs, measured in the same run, three times each: 28 to 37 ms for the
errors, warnings and script errors from `/`, and 0.9 to 1.0 ms without TouchDesigner's
own interface. The walk over all components took 0.5 ms; it was made before 1.19.0 as
well. Finding and reading the Info DATs of four unchanged GLSL COMPs added 0.02 to
0.05 ms.

What each GLSL operator reports about a broken shader once it has cooked (same run;
the readings are in `tests/fixtures/glsl_errors_measured/`):

| Operator | Broken | `errors()` | `warnings()` |
|---|---|---|---|
| GLSL TOP (pixel or compute mode), GLSL Multi TOP | syntax error | none | `The GLSL Shader has compile errors (Use Info DAT to see details).` |
| GLSL POP, GLSL Advanced POP | syntax error | `Compile failed` | none |
| GLSL Copy POP | syntax error in the point shader | `Point Shader Compile failed` | none |
| GLSL MAT | syntax error in the vertex or pixel shader, or the link fails | `The GLSL Shader has compile errors (Use Info DAT to see details).` | none |
| GLSL COMP | syntax error in the pixel shader, or the link fails | **none** | **none** |
| GLSL COMP | pixel DAT deleted or emptied | `Pixel Shader cannot be empty.` | none; for a deleted one, the path that leads nowhere |
| GLSL TOP in pixel mode | syntax error in the compute DAT, which does not run | none | none |

`errors()` and `warnings()` do not cook. Right after an edit they still say what the
last cook found, while the Info DAT's text is already the new one.

Two more answers differ from 1.14.0, both on input that is unlikely on a real
network (found by the code review of 2026-12-23 on 1,500 stand-in networks, not
seen live):

- `get_cook_errors`, `get_error_summary` and `get_python_exceptions` leave out an
  error or warning that only repeats a failed callback (same callbacks DAT, or the
  operator it is docked to, and the callback's exception line in its text). 1.14.0
  left out a record of any kind there; since 1.15.0 a GLSL compile-failure record
  is kept, and the counts go up with it.
- `get_td_node_errors`: a warning that names an operator which no longer exists is
  tested as such a repeat by the path it names. 1.14.0 tested it by the path of
  the node asked for, so the warning can now be shown where it was left out, or
  left out where it was shown.

## Creating a node with a name that is taken

Since MCP API 1.10.0 `create_td_node` with a `node_name` that a child of the
parent already has (any type, a docked helper included) creates nothing: the
answer names the node there, its type, path and docked helpers, and says to use
it or choose another name. A retry after a timeout is therefore told that the
first attempt made the node, instead of making a second one. Scripts are not
affected: `create()` in a script still adds a number. A component older than
1.10.0 adds the number (`noise1` -> `noise2`); the client says so.

A `node_name` a node cannot have (`noise 1`, `noise-1`, `noise.1`: any name
`tdu.legalName` changes) is refused by TouchDesigner itself: measured on
2025.33550, `create()` raises `Illegal node name specified` and makes nothing; it
does not clean the name. Since MCP API 1.15.0 the tool refuses such a name before
TouchDesigner is asked and gives the legal form (`noise_1`), and names the node
that already carries it when there is one. `noise/1` is refused by TouchDesigner
too, though `tdu.legalName` leaves it alone; that answer is still TouchDesigner's.

## Where the docked DATs of an operator go

Since MCP API 1.28.0 `create_td_node` with a position, and `place(host, x, y)` in a script, lay
the docked DATs out as an offline build does (ticket 337): in one row, the first straight under
the operator. First comes the shader that runs (a GLSL TOP in Mode Compute: its compute DAT), then the
other DATs TouchDesigner shows, then the hidden ones; within each a text before a table and an
Info DAT last. The order does not depend on `op.docked`, which a built file and an
operator made live give differently, and a DAT that is not there leaves no gap. Each DAT goes 30
below the operator and 30 beside the one before it: 120 down and 160 across for a DAT of
130 x 90, 160 and 190 for the DATs of a component made in TouchDesigner, which are 160 x 130
(read in 2025.33550). Before, 120 and 160 were used for those too, and the first DAT of a GLSL
COMP or an Engine COMP lay 10 units over its operator.

The answer has `dockedPlaces`: each docked DAT with its place and size read back and whether it
is shown. The rule stands in `modules/utils/docked.py`, a copy of the one in
`MCP/engine/core/node_layout.py`; `tests/unit/test_docked_dats_one_rule.py` holds the two
together. Without a position nothing is moved: the DATs stay where TouchDesigner put them.

## A node that was made before something failed

Since MCP API 1.22.0 a `create_td_node` that fails after TouchDesigner made the node (its
position raises, or it cannot be read back) says "/project1/noise1 (noiseTOP) was created, but
what came after it raised ...", with its position and the parameters set and not set by then,
and not to create it again. `get_mutation_status` shows the edit with the outcome `error`, and
the project counts as edited. Before, the answer held the error alone, without the path, and
nothing was recorded. A position outside -2147483648 to 2147483647 is refused before anything
is made: measured on 2025.33550, `nodeX = 3000000000` raises `OverflowError`.

## The node tools leave this component alone

Since MCP API 1.10.0 the node tools refuse to change the component serving the
request (`td.parent()` in a request) or anything inside it: `delete_td_node` on
it, inside it, or on a component that contains it; `update_td_node_parameters`
on it or inside it; `create_td_node` inside it; `exec_node_method` `destroy` or
`changeType` on those. Deleting or editing it cut the live connection, which
looked like TouchDesigner hanging. The answer says why and that nothing changed;
reading it still works. A script can still do it, and the skill says not to:
change the component by hand. A component older than 1.10.0 does what it is
told.

Since MCP API 1.22.0 `exec_node_method` also refuses the methods that change what a DAT holds
(`clear`, `write`, `load`, `appendRow`, `deleteCol` and the like) and those that do what the
other node tools refuse there (`create`, `copyOPs`, `loadTox`, `setInputs`, `resetPars`):
`clear` on the component's own callbacks DAT cut the connection as `destroy` did. The list is
`_BRIDGE_UNSAFE_METHODS` in `modules/mcp/services/api_service.py`; it is not a sandbox.

Since MCP API 1.16.0 `update_td_node_parameters` also refuses to switch
`allowCooking` off on a component that holds this one: with the default install
that is `/`, and every component above it when it sits deeper (owner's ruling of
23 December 2026). The whole call is refused, the other parameters in it included,
and the answer says to send it again without `allowCooking`. Measured on
2025.33550 on a second component on port 9982: with cooking off on the component
above it, the edit was answered, the port closed and the next call said that
nothing listens; no tool can switch cooking on again from there, and once a person
did, the component answered at once as a fresh start (its count of edits at 0, its
restore point record `not_run`, its kept script results gone). Switching cooking
on, any other parameter of such a component, and cooking off on a component that
does not hold this one are not refused. A value counts as "off" when it is false
(`false`, `0`, null) or one of the words `0`, `false`, `off`, `no`. A script can
still do it. `exec_node_method` cannot call `changeType` on any component (the
type cannot be sent as JSON), so that half of the question needed no rule:
measured on 2025.33550 on a plain component and on the one that held a second
bridge, TouchDesigner answers `Invalid operator type` and changes nothing.

## GLSL POP output attributes

A GLSL POP whose `outputattrs` names an attribute its output does not have (not
in the input, not created by the op) compiles with no error and no warning
(measured on 2025.33550 with `P Cd` on a Grid POP). Since MCP API 1.10.0 the
compile-status receipt after an edit of a GLSL POP lists such names
(`missing_output_attributes`: the names, the attribute class, what the output
has), and the client turns it into a note. Wildcard names count as missing when
they match nothing. The check is in the live receipt only, not in `td_validate`
(owner's answer). This receipt is imported at request time, so an older
component beside a newer one gets it too (see below).

## A GLSL operator without a shader

`get_glsl_status` said "GLSL COMPILE OK" whenever nothing had failed. A GLSL POP
whose Compute Shader DAT is not there has no error and no compile error, only a
warning about the path, and its Info DAT holds no compile result at all (measured
on 2025.33550; three stored builds of an evaluation round were called OK that
way, `reports/ticket80-eval-follow-ups.md`, section 5). Since MCP API 1.16.0 a
status carries `compiled`: the Info DAT says "Compiled Successfully" and names
no failure. `ok` needs it. What the tool answers for one operator:

- **GLSL COMPILE OK** only when the Info DAT says "Compiled Successfully", every
  shader DAT that a parameter names is there and holds text, and the operator
  has no error.
- **MISSING SHADER** when a parameter names a DAT that does not exist
  (`"dat": null` in `shader_sources`, as before), or one that holds no text
  (`"empty": true`, new), or when the operator has shader DAT parameters and
  none names a DAT. The answer names the parameter and the DAT, and says whether
  the Info DAT reports a compile for another stage. A DAT that is not there or
  is empty comes first also when TouchDesigner reports a compile error for the
  operator; the answer then says so and lists the compiler errors below.
- **NO COMPILE RESULT** when the shader DATs are there and hold text, and the
  Info DAT says neither "Compiled Successfully" nor an error. The answer shows
  what the Info DAT holds.
- **NO SHADER TO CHECK** when the operator has none of the shader DAT parameters
  this check reads (`shader_pars` is empty: a GLSL Select POP) and its Info DAT
  holds no compile result. It is neither a pass nor a fault.
- **GLSL COMPILE FAILED** when the compiler reports an error and every shader
  DAT a parameter names is there and holds text. "Compiled, but the op has
  errors" as before; it is now said only with "Compiled Successfully" in the
  Info DAT.

With `file_path` the headline is "ALL SHADERS COMPILE OK" only when every
operator checked is OK; one that has no shader or no compile result makes it
"NOT EVERY SHADER WAS COMPILED". The receipt after an edit says "GLSL compile
OK" only with `compiled`; otherwise it names the missing or empty DAT (with the
compiler errors, when there are any), or says that there is no compile result.
For an operator without shader DAT parameters and without a compile result it
says nothing.

What these answers rest on, measured on TouchDesigner 2025.33550 (23 December
2026) on operators made with `create()`; each line of the Info DAT is written
between `/`, blank lines left out:

| Operator | State | Operator's own errors | Info DAT |
|---|---|---|---|
| GLSL TOP, GLSL Multi TOP | compiled | none | `Vertex Shader Compile Results:` / `Compiled Successfully` / `=============` / `Pixel Shader Compile Results:` / `Compiled Successfully` |
| GLSL TOP | compiled, compute mode | none | `=============` / `Compute Shader Compile Results:` / `Compiled Successfully` |
| GLSL TOP, GLSL Multi TOP | pixel mode, compute DAT destroyed (GLSL TOP: or emptied) | none, no warning | as compiled |
| GLSL TOP | compute mode, pixel DAT destroyed | none, no warning | as compiled in compute mode |
| GLSL TOP, GLSL Multi TOP | pixel DAT destroyed or emptied | "A pixel shader must be specified."; destroyed, also a warning about the path | first `Shader Compiling...`; after a later cook `Vertex Shader Compile Results:` / `Compiled Successfully` / `ERROR: At least both a Vertex and a Pixel shader must be provided.` |
| GLSL TOP | `pixeldat` cleared | "A pixel shader must be specified." | `Shader Compiling...`, still so two status calls later |
| GLSL POP, GLSL Advanced POP, GLSL Copy POP | compiled | none | `=============` / `Compute Shader Compile Results:` / `Compiled Successfully` / `==========` |
| GLSL POP | compute DAT destroyed | none; a warning about the path | `==========` |
| GLSL POP | compute DAT emptied | "Compile failed" | `=============` / `Compute Shader Compile Results:` / `Compiled Successfully` / `ERROR: Linking compute stage: Missing entry point: Each stage requires one entry point` / `==========` |
| GLSL POP | `computedat` cleared | none | `==========` |
| GLSL POP | no input | "No input POP" | `==========` |
| GLSL MAT | compiled | none | `Vertex Shader Compile Results:` / `Compiled Successfully` / `=============` / `Pixel Shader Compile Results:` / `Compiled Successfully` / `=============` / `Linked Successfully` |
| GLSL MAT | both stages compile, the link fails | "The GLSL Shader has compile errors" | `Vertex Shader Compile Results:` / `Compiled Successfully` / `=============` / `Pixel Shader Compile Results:` / `Compiled Successfully` / `=============` / `Shader Link Results:` / `ERROR: Linking vertex and fragment stages: …` |
| GLSL COMP | compiled | none | `Vertex Shader Compile Results:` / `Compiled Successfully` / `=============` / `Pixel Shader Compile Results:` / `Compiled Successfully` |
| GLSL COMP | syntax error in its pixel shader | **none, and no warning**: only the Info DAT says so | `Vertex Shader Compile Results:` / `Compiled Successfully` / `=============` / `Pixel Shader Compile Results:` / `ERROR: …` |
| GLSL MAT | pixel DAT destroyed or emptied, or `pdat` cleared | "Both a vertex and a pixel shader must be specified."; destroyed, also a warning about the path | empty |
| GLSL Select POP | as created | none | it has no Info DAT docked and no shader DAT parameter |

A shader that holds only a comment is a compile error ("Missing entry point"),
not an empty DAT. An entry of `compiler_errors` is one line with `ERROR:` or
`Compile Failed` and, since MCP API 1.19.0, the indented lines right after it: a
GLSL MAT whose stages declare one varying with two types has `Types must match:`
and below it one line per stage with the varying and its type. A blank line, or
one that is not indented, ends the entry. A healthy operator without a docked Info
DAT reads the same:
the check makes an Info DAT for the read and removes it. What moves a GLSL TOP
from `Shader Compiling...` to the error was not determined: it stood through two
forced cooks on one operator and gave way at the first on another. So the same
operator reads MISSING SHADER without a compile error at one moment and with
one at the next. The replies are kept in
`tests/fixtures/glsl_status_measured/replies_2025_33550.json`.

The parameters read are `pixeldat`, `vertexdat`, `computedat` (GLSL TOP, GLSL
Multi TOP, GLSL POP, GLSL Advanced POP, GLSL COMP), `pdat`, `vdat`, `gdat` (GLSL
MAT) and `ptcomputedat`, `vertcomputedat`, `primcomputedat` (GLSL Copy POP). The
last four joined the list in 1.16.0, so a text edit of a DAT one of them names
now gets the compile receipt too, and `create_td_node` lists those set on a new
operator among its wired shader DATs. `shader_pars` lists the ones an operator has.

### The stage in use

A GLSL TOP and a GLSL Multi TOP have the DATs of two kinds of stage: a pixel DAT
with a vertex DAT, and a compute DAT. They run one kind, by their Mode parameter
(`mode`: `vertexpixel` or `compute`, the menu's words on 2025.33550). A file
built by `td_build_project` carries a stub in both DATs; in an edited network
the DAT of the stage that does not run is often deleted. Since MCP API 1.18.0
the status reads only the DATs of the stage in use: in `vertexpixel` mode
`computedat` is left out, in `compute` mode `pixeldat` and `vertexdat` (and the
older names `pdat` and `vdat`, which a GLSL TOP answers to as well). What is left
out is in neither `shader_sources` nor `shader_pars`; `unused_shader_pars` names
it, and is empty for every other operator. So a GLSL TOP in pixel mode whose
compute DAT was deleted reads GLSL COMPILE OK when its shader compiled and GLSL
COMPILE FAILED when it did not, with the pixel DAT as the source to edit (1.16.0
and 1.17.0: MISSING SHADER naming the compute DAT, both times). The DAT of the
stage in use still counts: gone or empty, it is a missing shader. An operator
without a Mode parameter, or with a Mode this check does not know, has nothing
left out. The `file_path` form still finds an operator through the DAT of either
stage.

When the shader asked about by `file_path`, or just edited, is one the operator does
not run, the client says so: NOT COMPILED, with the Mode that would run it, and then
what the operator does run. It takes this from `unused_shader_pars`. For a component
older than 1.18.0 it reads the stage from the Info DAT text of the status; a text that
names no stage, and a receipt after an edit, which carries none, say nothing of it.
The receipt after an edit checks one operator. When that one does not run the shader,
another that does is not looked for: ask `get_glsl_status` about it, or by `file_path`
for a shader in a file.

## Two components in one TouchDesigner

Loading never depends on what is already in memory: the component reads its
code (from disk or from the `.tox`) and imports all of it through its own
loader, setting aside anything cached under the same names (`mcp`, `utils`,
`bootstrap_mcp`), then puts Python's import path back as it was. A module that
is not a webserver's — your own `utils`, a pip-installed MCP SDK (also called
`mcp`) — gets its name back afterwards. Each component serves the controller its
own bootstrap loaded. Give each one its own `Port`.

- **The new one loads:** the module names now belong to the new code. An older
  component already running keeps serving its own (old) code, except two helpers
  it imports by name at request time: the GLSL compile receipt after a change,
  and the list of a GLSL operator's docked DATs on create. Those come from the
  new code; both are guarded, so a mismatch only drops that extra information.
- **The new one fails to load:** nothing in memory changes, the older component
  keeps working exactly as before, and the new one answers 503 with the reason.

To be able to go back after trying a new component beside an old one, paste
this into the textport before dragging the new `.tox` in:

```python
# 1. BEFORE dragging in the new .tox: snapshot the webserver modules in memory.
import sys; sys._tdb_ws_snapshot = ({k: m for k, m in sys.modules.items() if k.split('.')[0] in ('bootstrap_mcp', 'mcp', 'utils')}, list(sys.path), list(sys.meta_path))
```

and to go back, delete the new component, then paste:

```python
# 2. UNDO, after deleting the new component: put the old modules back.
import sys; _m, _p, _mp = sys._tdb_ws_snapshot; [sys.modules.pop(k) for k in [k for k in sys.modules if k.split('.')[0] in ('bootstrap_mcp', 'mcp', 'utils')]]; sys.modules.update(_m); sys.path[:] = _p; sys.meta_path[:] = _mp
```

## Regenerating the `.tox`

After changing `modules/` or `import_modules.py`, and at least once per release:

```
py -3.11 MCP/td-webserver/build_standalone_tox.py
```

TouchDesigner does not need to be open (`toecollapse`, which ships with it, does
the packing). It also writes `mcp_webserver_base.hashes.json`; commit it with the
`.tox`. A unit test fails, naming the command above, while the committed `.tox`
no longer matches `modules/`, `import_modules.py` or `webserver_callbacks.py`.
The stamp names the commit it was built from, so commit the source changes
first, then build, then commit the `.tox`. Then load the new `.tox` once in
TouchDesigner to check it. A repo or install tree runs the code on disk either
way (rule 1 above); only copies of the `.tox` carried elsewhere run the embedded
copy.

## Before you save a show file: remove the component

The component runs Python sent to it over HTTP. It is a development tool; a show
machine should not carry it. Before saving a project you are going to ship,
delete the component (select it and press Delete), or paste this into the
textport to remove every copy anywhere in the project:

```python
[c.destroy() for c in root.findChildren(type=COMP) if c.op('mpc_webserver') and c.op('import_modules')]
```

To check a project is clean (prints `[]` when it is):

```python
print([c.path for c in root.findChildren(type=COMP) if c.op('mpc_webserver') and c.op('import_modules')])
```

Last verified end-to-end against TD 099.2025.33070 with MCP API 1.5.0 (embedded copy).
MCP API 1.13.0 (tickets 40, 41, 50) was checked on 2025.33550 as a second component
on port 9982, loaded from a `.tox` built from this code. MCP API 1.13.1 (tickets 58
and 62: details of a failed edit reach the client, the edit record uses the tool
names) was checked the same way on 2025.33550 on 2026-12-20, and the live client of
1.13.1 against the 1.13.0 component on port 9981.
