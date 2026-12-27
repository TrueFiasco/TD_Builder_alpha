"""The bridge contract: what the live client and the webserver component agree on.

The live client (``td_live_client.py``) talks over HTTP to the webserver component
inside TouchDesigner (``MCP/td-webserver``). Two things about that conversation are
written down here, once each.

**1. What an older component lacks** (``CAPABILITIES``). A project can hold a
webserver component older than this client. Each row is one thing such a component
does not do: the MCP API version that added it, what in a reply shows it, and the
sentence the client then says. The client never reads the version number to decide:
the rows marked ``stamped=False`` arrived while the version stamp stayed 1.4.1, so the
number cannot tell those components apart. Every check looks at the reply
(``present``). The client asks with ``has``, ``note_for`` and ``sentence``, at the
place where it reads that part of the reply: a row's check is the only test of its
field. A test fails for a row with a check that no call in the client names, and
for one whose check, turned round, changes no recorded answer.

A row is one of five kinds:

    says          the answer carries the row's sentence
    refuses       the call is refused with the row's sentence
    does_it_here  the client does the work itself (and may say so)
    leaves_out    that part of the answer is left out, without a word; the same
                  field can be absent on a current component for another reason
                  (Follow Agent off, not a GLSL operator), so nothing is said
    cannot_tell   no reply shows it; the row only records the README's promise

**2. What each live tool is** (``LiveTool`` and ``Arg``). One row per tool: its
name, description, arguments, risk class, the webserver operation and route it
calls, how long it waits, and the function that writes its answer. An ``Arg`` is one
argument: its schema, the name the webserver reads, and when it is sent. The rows
themselves are ``LIVE_TOOLS`` in ``td_live_client.py``, beside the functions they
point at; this module holds the types and what is derived from a row (the input
schema, the request, the wait, the risk file's content).

One runner in the client (``_run_tool``) does every tool's exchange from its row:
it asks ``refuse`` and ``ask_first``, builds the request from the arguments (``build_request``),
sends it, and hands a reply that says success to ``answer``. ``answer`` gets the
whole reply (``{"success": ..., "data": ...}``), the arguments and what was sent,
and returns the content blocks. A reply that says no becomes ``"<failed>: <the
reason>"``, or what ``refused`` returns. A tool that needs more than one request
(``capture_op_viewer``) keeps a hand-written ``exchange`` instead. The exchange is
handed its row and takes the route, the wait and the failure words from it. Its
requests are written out by hand: the first is the row's request plus the names in
``also_sends``, and a test holds every recorded request of the tool to the row.

**Adding an argument to a tool** is one ``Arg`` line in its row (for a tool with a
hand-written exchange, also a line in each request the exchange builds). If the webserver
route is one of the twelve in ``openapi.yaml``, declare the parameter there too and
rebuild the component (the schema is built into it);
``tests/unit/test_bridge_contract.py`` names the row if you forget.

**A name the client itself adds to a request**, made from the arguments and never
passed by a session (the menu hints of a write), is one entry in the row's ``makes``:
the name the webserver reads and the function that makes its value. Declare it in
``openapi.yaml`` like an argument.

**Adding a live tool** is one ``LiveTool`` row and its answer function in
``td_live_client.py``, the route in the webserver, and one line in
``MCP/live_tool_risk.json`` (the webserver reads that file inside TouchDesigner,
where this module cannot be imported; a test compares it with the rows).

**Adding something a new component does and an older one does not**: a row in
``CAPABILITIES`` with the version, and a sentence in the "older than" paragraph of
that version in ``MCP/td-webserver/README.md``. A test checks that every README
paragraph has a row and that each row's ``readme`` words stand in its paragraph. It
does not read the clauses: a clause added to a paragraph that already has a row
fails nothing, so its row is added by hand.

Checked by tests, not generated: ``MCP/live_tool_risk.json``, ``openapi.yaml``, the
webserver's ``*_ROUTES`` tables and the README's version paragraphs. They are files
the webserver or a person reads, so they stay plain files.

Every answer text is pinned by ``tests/unit/test_live_answers_recorded.py``: a
changed sentence here shows as a diff of ``tests/fixtures/live_answers/answers.json``.

Standard library only, and nothing from the client: the client is loaded by path
under several names in one test run, and loads this module by path once.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Mapping, Optional, Tuple, Union
from urllib.parse import quote

ALL_TOOLS = ("*",)
EDIT_TOOLS = ("create_td_node", "update_td_node_parameters", "delete_td_node", "wire_td_node",
              "exec_node_method", "execute_python_script")

KINDS = ("says", "refuses", "does_it_here", "leaves_out", "cannot_tell")


# =============================================================================
# 1. What an older component lacks
# =============================================================================

@dataclass(frozen=True)
class Capability:
    key: str
    since: str                      # the MCP API version that added it
    kind: str                       # one of KINDS
    tools: Tuple[str, ...]          # the tools whose answer depends on it
    shows: str                      # in words: what in a reply shows it is missing
    present: Optional[Callable] = None   # (reply, **context) -> bool; None: no reply shows it
    sentence: Optional[str] = None  # the words said when it is missing; {name} = context
    readme: Optional[str] = None    # words that stand in the README paragraph of ``since``
    stamped: bool = True            # False: arrived while the stamp stayed 1.4.1
    has_example: Any = None         # a reply (the part ``present`` reads) that has it
    lacks_example: Any = None       # the same without it
    context: Mapping = field(default_factory=dict)   # what the examples need beside the reply


def route_missing(error) -> bool:
    """A component older than a route answers it with "No route matched" (HTTP 200,
    success false)."""
    return isinstance(error, str) and "No route matched" in error


def _json_error(body) -> bool:
    """Whether an HTTP body is JSON that carries an error or a message."""
    if not body:
        return False
    try:
        parsed = json.loads(body)
    except ValueError:
        return False
    return isinstance(parsed, dict) and bool(parsed.get("error") or parsed.get("message"))


def _is_dict(key):
    return lambda reply, **_: isinstance(reply.get(key), dict)


def _has_key(key):
    return lambda reply, **_: key in reply


def _errors_are_whole(reply, **_) -> bool:
    """No compiler error ends in a colon, that is, announces lines that are not there."""
    return not any(str(entry).rstrip().endswith(":")
                   for entry in reply.get("compiler_errors") or [])


def _chop_numbers_say_of_what(reply, **_) -> bool:
    """A captured CHOP of more than 1,000 samples with minimum, maximum and average says
    which samples they are of, as a whole or for a channel."""
    samples, channels = reply.get("num_samples"), reply.get("channels")
    if not (isinstance(samples, (int, float)) and samples > 1000 and isinstance(channels, list)):
        return True
    numbers = [c for c in channels if isinstance(c, dict) and "min" in c]
    return (not numbers or "min_max_avg_of" in reply
            or any("min_max_avg_of" in c for c in numbers))


_FOLLOW_STATES = ("on", "off", "absent")

_ROWS = (
    # ---- 1.5.0 ---------------------------------------------------------------
    Capability(
        key="embedded_modules", since="1.5.0", kind="says", tools=ALL_TOOLS,
        shows="HTTP 404 whose body is not a JSON error: TouchDesigner's bare 404, where a "
              "current component whose modules did not load answers 503 with the reason",
        present=lambda body, status=None, **_: not (status == 404 and not _json_error(body)),
        sentence=("the webserver component is loaded but its Python modules were not found. "
                  "The `.tox` must sit beside its `modules` folder."),
        readme="no embedded copy and no 503 message",
        has_example='{"error": "Node not found"}', lacks_example="<html>Not Found</html>",
        context={"status": 404}),
    Capability(
        key="create_position_asked", since="1.5.0", stamped=False, kind="says",
        tools=("create_td_node",),
        shows="the created node has no nodeX/nodeY, and a position was asked for",
        present=lambda node, **_: node.get("nodeX") is not None and node.get("nodeY") is not None,
        sentence=("⚠️ Not placed: this webserver did not report a position, so it is an "
                  "older version that ignores nodeX/nodeY. Place the node (and its docked "
                  "helpers) with {how}."),
        has_example={"nodeX": 0, "nodeY": 0}, lacks_example={},
        context={"how": "place(op('/project1/noise1'), x, y) in execute_python_script"}),
    Capability(
        key="create_position", since="1.5.0", stamped=False, kind="says",
        tools=("create_td_node",),
        shows="the created node has no nodeX/nodeY, and no position was asked for",
        present=lambda node, **_: node.get("nodeX") is not None and node.get("nodeY") is not None,
        sentence=("Position not reported by this webserver. Place the node with "
                  "nodeX/nodeY in the creating call, or with {how}."),
        has_example={"nodeX": 0, "nodeY": 0}, lacks_example={"nodeX": 0},
        context={"how": "place(op('/project1/noise1'), x, y) in execute_python_script"}),
    Capability(
        key="class_detail_modes", since="1.5.0", stamped=False, kind="does_it_here",
        tools=("get_td_class_details",),
        shows='the class details have no "mode", and "own" or "chain" was asked for',
        present=_has_key("mode"),
        sentence=("Note: this is an older webserver; it ignores mode='{asked}' and sends "
                  "every member, inherited ones included, with no word of the class that "
                  "defines each. Listed by name only to keep the answer short. Update the "
                  "webserver component for the class's own members and its chain."),
        has_example={"name": "OP", "mode": "own"}, lacks_example={"name": "OP"},
        context={"asked": "own"}),
    Capability(
        key="save_increment", since="1.5.0", stamped=False, kind="refuses",
        tools=("save_td_project",),
        shows='mode="increment" was asked and the reply\'s "mode" is not "increment"',
        present=lambda reply, **_: reply.get("mode") == "increment",
        sentence=("⚠️ The project was NOT saved: this webserver does not support "
                  "mode=\"increment\" (it is older than this client) and made a "
                  "checkpoint copy of the last-saved file instead: `{path}`. "
                  "Unsaved work is only in TouchDesigner. Ask the user to save "
                  "(Ctrl+S), or update the webserver component."),
        has_example={"mode": "increment", "path": "show.13.toe"},
        lacks_example={"path": "Backup/show.12.toe"},
        context={"path": "Backup/show.12.toe"}),
    Capability(
        key="capture_original_size", since="1.5.0", stamped=False, kind="leaves_out",
        tools=("capture_top_output", "capture_op_viewer"),
        shows="the capture has no original_width/original_height (and was never scaled)",
        present=lambda img, **_: (img.get("original_width") is not None
                                  and img.get("original_height") is not None),
        has_example={"original_width": 1280, "original_height": 720}, lacks_example={}),
    Capability(
        key="two_phase_capture", since="1.5.0", stamped=False, kind="leaves_out",
        tools=("capture_op_viewer",),
        shows='the first reply has no "two_phase": it is the whole answer (as it is for a '
              "TOP, DAT or CHOP on a current component)",
        present=lambda reply, **_: bool(reply.get("two_phase")),
        has_example={"two_phase": True, "handle": "h1"}, lacks_example={"type": "image"}),
    Capability(
        key="restore_point", since="1.5.0", stamped=False, kind="leaves_out",
        tools=EDIT_TOOLS + ("get_td_info",),
        shows='no "restorePoint"',
        present=_is_dict("restorePoint"),
        has_example={"restorePoint": {"status": "ok"}}, lacks_example={}),
    Capability(
        key="glsl_receipt", since="1.5.0", stamped=False, kind="leaves_out",
        tools=("update_td_node_parameters",),
        shows='no "glslStatus" after an edit that touched a shader (also absent when '
              "the edit had nothing to do with GLSL)",
        present=_is_dict("glslStatus"),
        has_example={"glslStatus": {"is_glsl": True}}, lacks_example={}),
    Capability(
        key="glsl_sidecars", since="1.5.0", stamped=False, kind="leaves_out",
        tools=("create_td_node",),
        shows='no "glsl_sidecars" on a created GLSL operator (also absent for any other '
              "operator)",
        present=_is_dict("glsl_sidecars"),
        has_example={"glsl_sidecars": {"docked": []}}, lacks_example={}),
    Capability(
        key="node_counts", since="1.5.0", stamped=False, kind="does_it_here",
        tools=("get_td_nodes",),
        shows="no returnedCount/totalCount/truncated: the client counts the list it got",
        # A component sends both counts or neither. A reply with one of them has counts:
        # the client takes that one and counts the other from the list.
        present=lambda payload, **_: "returnedCount" in payload or "totalCount" in payload,
        has_example={"nodes": [], "returnedCount": 0, "totalCount": 0},
        lacks_example={"nodes": []}),
    # ---- 1.6.0 ---------------------------------------------------------------
    Capability(
        key="project_block", since="1.6.0", kind="says", tools=("get_td_info",),
        shows='"project" is not an object (the reply read is that value)',
        present=lambda project, **_: isinstance(project, dict),
        sentence=("not reported: this webserver component is older than this "
                  "client; swap in the current mcp_webserver_base.tox to see it"),
        readme="cannot give the open project and its save state",
        has_example={"name": "show.toe"}, lacks_example=None),
    Capability(
        key="read_back", since="1.6.0", kind="says", tools=("update_td_node_parameters",),
        shows='no "readBackChecked", and every parameter asked for was set',
        present=_has_key("readBackChecked"),
        sentence="(not read back: this webserver component is older than this client).",
        readme="read parameter values back",
        has_example={"updated": ["seed"], "readBackChecked": True},
        lacks_example={"updated": ["seed"]}),
    Capability(
        key="read_back_partial", since="1.6.0", kind="says",
        tools=("update_td_node_parameters", "create_td_node"),
        shows='no "readBackChecked", and some parameters were not set',
        present=_has_key("readBackChecked"),
        sentence="Not read back: this webserver component is older than this client.",
        readme="read parameter values back",
        has_example={"updated": ["seed"], "readBackChecked": True},
        lacks_example={"updated": ["seed"]}),
    Capability(
        key="create_parameter_report", since="1.6.0", kind="says", tools=("create_td_node",),
        shows='parameters were asked for and the created node\'s "parameters" is not an '
              "object (the reply read is that value)",
        present=lambda report, **_: isinstance(report, dict),
        sentence=("⚠️ The webserver component did not report on the parameters: it is "
                  "older than this client (MCP API before 1.6.0). They may or may not be "
                  "set; read them with get_td_node_parameters on {path}."),
        readme="read parameter values back",
        has_example={"set": ["seed"]}, lacks_example=None,
        context={"path": "/project1/noise1"}),
    Capability(
        key="interface_filter", since="1.6.0", kind="does_it_here", tools=("get_cook_errors",),
        shows='no "interface_left_out": the client leaves /ui and /sys out itself and '
              "counts them",
        present=lambda payload, **_: payload.get("interface_left_out") is not None,
        readme="leave TouchDesigner's own interface out of `get_cook_errors` past its limit",
        has_example={"errors": [], "interface_left_out": 0}, lacks_example={"errors": []}),
    Capability(
        key="layout_output_indexes", since="1.6.0", kind="says",
        tools=("capture_network_layout",),
        shows='no connection has "from_output" (the reply read is the list of connections)',
        present=lambda connections, **_: not connections or any(
            "from_output" in c for c in connections),
        sentence=("(This webserver component does not report output "
                  "indexes or wires that cross a COMP; swap it for the "
                  "current mcp_webserver_base.tox to see them.)"),
        readme="give output indexes and cross-COMP wires in the network layout",
        has_example=[{"from_path": "/a", "from_output": 0, "to_path": "/b", "to_input": 0}],
        lacks_example=[{"from_path": "/a", "to_path": "/b", "to_input": 0}]),
    Capability(
        key="matched_count", since="1.6.0", kind="leaves_out", tools=("get_cook_errors",),
        shows='no "matched_count": the heading does not say "of N"',
        present=lambda payload, **_: isinstance(payload.get("matched_count"), int),
        readme="leave TouchDesigner's own interface out of `get_cook_errors` past its limit",
        has_example={"errors": [], "matched_count": 0}, lacks_example={"errors": []}),
    Capability(
        key="engine_notes", since="1.6.0", kind="leaves_out",
        tools=("get_cook_errors", "get_error_summary"),
        shows='no "notes" (also empty when no Engine COMP is in scope)',
        present=_has_key("notes"),
        readme="report Engine COMP status",
        has_example={"notes": {"engine_comps": []}}, lacks_example={}),
    Capability(
        key="multi_line_errors", since="1.6.0", kind="cannot_tell",
        tools=("get_cook_errors",),
        shows="nothing: an older component sends each line of an error as its own error",
        readme="keep a multi-line error together"),
    # ---- 1.7.0 ---------------------------------------------------------------
    Capability(
        key="timeline", since="1.7.0", kind="leaves_out", tools=("get_td_info",),
        shows='no "timeline" (also withheld from a caller without the token)',
        present=_is_dict("timeline"),
        readme="the timeline in `get_td_info`",
        has_example={"timeline": {"frame": 1}}, lacks_example={}),
    Capability(
        key="node_inputs", since="1.7.0", kind="leaves_out",
        tools=("get_td_nodes", "wire_td_node"),
        shows='a node has no "inputs" list',
        present=lambda node, **_: isinstance(node.get("inputs"), list),
        readme="the wired inputs in `get_td_nodes`",
        has_example={"name": "level1", "inputs": []}, lacks_example={"name": "level1"}),
    Capability(
        key="summary_interface_count", since="1.7.0", kind="leaves_out",
        tools=("get_error_summary", "get_python_exceptions"),
        shows='no "interface_left_out": the interface is counted in, and nothing says so',
        present=_has_key("interface_left_out"),
        readme="counts TouchDesigner's own interface in `get_error_summary`",
        has_example={"total_count": 0, "interface_left_out": 0},
        lacks_example={"total_count": 0}),
    Capability(
        key="failed_callbacks", since="1.7.0", kind="cannot_tell",
        tools=("get_cook_errors", "get_error_summary", "get_python_exceptions",
               "get_td_node_errors"),
        shows="nothing: an older component does not list a failed Python callback",
        readme="does not report failed Python callbacks"),
    # ---- 1.8.0 ---------------------------------------------------------------
    Capability(
        key="local_only_lock", since="1.8.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing: an older component keeps its port open to the network",
        readme="ignores `TD_BUILDER_LIVE_LOCAL_ONLY`"),
    Capability(
        key="local_only_lock_at_start", since="1.8.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing: 1.8.0 code from disk under an older callbacks DAT refuses other "
              "machines' callers, but moves the port to 127.0.0.1 only when its first "
              "request arrives, and prints no line about it at start",
        readme="moves the port to `127.0.0.1` only when its first request arrives"),
    # ---- 1.9.0 ---------------------------------------------------------------
    Capability(
        key="undo_steps", since="1.9.0", kind="says", tools=EDIT_TOOLS,
        shows='the edit\'s answer has no "undo"',
        present=_has_key("undo"),
        sentence=("Not undoable: this webserver component is older than this client (MCP API "
                  "before 1.9.0), so Ctrl+Z in TouchDesigner does not take this edit back. Swap "
                  "in the current mcp_webserver_base.tox to make each edit one undo step."),
        readme="makes no undo steps",
        has_example={"undo": {"recorded": True}}, lacks_example={}),
    # ---- 1.10.0 --------------------------------------------------------------
    Capability(
        key="taken_name_refused", since="1.10.0", kind="says", tools=("create_td_node",),
        shows='the node got another name than the one asked for, and the reply has no '
              '"nameChecked"',
        present=lambda node, **_: bool(node.get("nameChecked")),
        sentence=("⚠️ Asked for the name `{asked}`; TouchDesigner named it `{got}`. This webserver "
                  "component is older than this client (MCP API before 1.10.0): it adds a number "
                  "to a taken name instead of refusing, so a node with that name may already have "
                  "been there (or a timed-out earlier call made it). Use `{got}` from now on."),
        readme="adds a number to a `create_td_node` name that is taken instead of refusing",
        has_example={"name": "noise2", "nameChecked": True}, lacks_example={"name": "noise2"},
        context={"asked": "noise1", "got": "noise2"}),
    Capability(
        key="increment_preference", since="1.10.0", kind="says", tools=("save_td_project",),
        shows='a numbered save\'s answer has no "increment_preference"',
        present=_has_key("increment_preference"),
        sentence=("⚠️ **Older webserver component** (MCP API before 1.10.0): it does not switch "
                  "off TouchDesigner's Increment Filename preference for the save, so the number "
                  "written may be one above the one asked. Swap in the current "
                  "mcp_webserver_base.tox."),
        readme="lets a numbered save write one number above the one asked",
        has_example={"mode": "increment", "increment_preference": {"switched_off": True}},
        lacks_example={"mode": "increment"}),
    Capability(
        key="missing_output_attributes", since="1.10.0", kind="leaves_out",
        tools=("create_td_node", "update_td_node_parameters"),
        shows='the GLSL receipt has no "missing_output_attributes" (also absent when no '
              "name is missing)",
        present=_is_dict("missing_output_attributes"),
        has_example={"missing_output_attributes": {"names": ["Colour"]}}, lacks_example={}),
    Capability(
        key="component_protected", since="1.10.0", kind="cannot_tell",
        tools=("update_td_node_parameters", "delete_td_node", "exec_node_method",
               "wire_td_node"),
        shows="nothing: an older component lets the node tools change or delete itself",
        readme="lets the node tools delete or change the component itself"),
    # ---- 1.11.0 --------------------------------------------------------------
    Capability(
        key="parameter_paging", since="1.11.0", kind="does_it_here",
        tools=("get_td_node_parameters",),
        shows='no "parameterCount": every parameter was sent, so the client filters and '
              "pages them itself",
        present=_has_key("parameterCount"),
        sentence=("This webserver component is older than this client (MCP API before 1.11.0): it "
                  "sent every parameter, so the filter and paging were applied here, and it does "
                  "not say what drives a bound or exported parameter (bindExpr, exportOP, "
                  "exportSource). Swap the component to see them."),
        readme="does not say what drives a bound or exported parameter and sends every "
               "parameter of a node",
        has_example={"properties": {}, "parameterCount": 0}, lacks_example={"properties": {}}),
    Capability(
        key="cook_age", since="1.11.0", kind="says", tools=("get_top_info",),
        shows="neither frames_since_cook nor cook_abs_frame",
        present=lambda info, **_: "frames_since_cook" in info or "cook_abs_frame" in info,
        sentence=("This webserver component is older than this client (MCP API before "
                  "1.11.0) and does not say when the operator last cooked: the cook time may "
                  "be old."),
        readme="gives no age for a cook time",
        has_example={"cook_time": 0.1, "frames_since_cook": 0}, lacks_example={"cook_time": 0.1}),
    Capability(
        key="create_read_back_count", since="1.11.0", kind="leaves_out",
        tools=("create_td_node",),
        shows='the parameter report of a create has no "readBackChecked": "N parameters '
              'set." without "read back as asked"',
        present=_has_key("readBackChecked"),
        has_example={"set": ["seed"], "readBackChecked": True}, lacks_example={"set": ["seed"]}),
    Capability(
        key="glsl_receipt_on_create", since="1.11.0", kind="leaves_out",
        tools=("create_td_node",),
        shows='no "glslStatus" after a create with parameters on a GLSL operator',
        present=_is_dict("glslStatus"),
        readme="sends no compile receipt after `create_td_node` with parameters on a GLSL op",
        has_example={"glslStatus": {"is_glsl": True}}, lacks_example={}),
    Capability(
        key="request_size_limit", since="1.11.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing: an older component acts on a body of any size (the client refuses "
              "to send one over the limit itself)",
        readme="acts on a request of any size"),
    # ---- 1.12.0 --------------------------------------------------------------
    Capability(
        key="wire_route", since="1.12.0", kind="refuses", tools=("wire_td_node",),
        shows='the error holds "No route matched" (the reply read is the whole envelope)',
        present=lambda envelope, **_: not route_missing(envelope.get("error")),
        sentence=("wire_td_node is not in this webserver component (MCP API older "
                  "than 1.12.0): nothing was wired. Swap in the current "
                  "mcp_webserver_base.tox, or make the wire with execute_python_script "
                  "(`op(dst).inputConnectors[i].connect(op(src).outputConnectors[o])`)."),
        readme="has no `wire_td_node` route",
        has_example={"success": False, "error": "Node not found"},
        lacks_example={"success": False, "error": "No route matched: POST /api/nodes/wire"}),
    Capability(
        key="node_sizes", since="1.12.0", kind="says", tools=("capture_network_layout",),
        shows='no node has "w" (the reply read is the list of nodes)',
        present=lambda nodes, **_: any("w" in n for n in nodes),
        sentence=("(This webserver component does not send node sizes, so overlapping "
                  "nodes are not checked; swap it for the current mcp_webserver_base.tox.)"),
        readme="sends no node sizes in the network layout",
        has_example=[{"name": "a", "x": 0, "y": 0, "w": 130, "h": 90}, {"name": "b"}],
        lacks_example=[{"name": "a", "x": 0, "y": 0}, {"name": "b"}]),
    Capability(
        key="node_filter", since="1.12.0", kind="refuses", tools=("get_td_nodes",),
        shows='op_type or family was asked for and the reply has no "filter" object',
        present=_is_dict("filter"),
        sentence=("This webserver component cannot filter by type or family (MCP API "
                  "older than 1.12.0): it listed every node instead, so nothing is "
                  "shown. Swap in the current mcp_webserver_base.tox, or filter with "
                  "pattern or a script (`[o.path for o in op(parent).findChildren("
                  "type=glslTOP)]`)."),
        readme="ignores the `op_type` and `family` filters of `get_td_nodes`",
        has_example={"nodes": [], "filter": {"family": "TOP"}}, lacks_example={"nodes": []}),
    # ---- 1.13.0 --------------------------------------------------------------
    Capability(
        key="cook_performance_route", since="1.13.0", kind="refuses",
        tools=("get_cook_performance",),
        shows='the error holds "No route matched" (the reply read is the whole envelope)',
        present=lambda envelope, **_: not route_missing(envelope.get("error")),
        sentence=("get_cook_performance is not in this webserver component (MCP API "
                  "older than 1.13.0). Swap in the current mcp_webserver_base.tox, or "
                  "read the times with execute_python_script (`o.cpuCookTime`, "
                  "`o.gpuCookTime`, `o.cookAbsFrame` for each `o` in "
                  "`op(path).findChildren()`; reading them does not cook)."),
        readme="has no `get_cook_performance` route",
        has_example={"success": False, "error": "Not a component"},
        lacks_example={"success": False, "error": "No route matched: GET /api/feedback/cook"}),
    Capability(
        key="pop_in_top_info", since="1.13.0", kind="says", tools=("get_top_info",),
        shows='the error starts with "Operator is not a TOP:" (the reply read is the whole '
              "envelope)",
        present=lambda envelope, **_: not (isinstance(envelope.get("error"), str)
                                           and envelope["error"].startswith(
                                               "Operator is not a TOP:")),
        sentence=("If it is a POP: this webserver component (MCP API older than 1.13.0) reads TOPs "
                  "only. Swap in the current mcp_webserver_base.tox, or read the POP with "
                  "execute_python_script: `p = op(path); p.numPoints(), p.bounds(), "
                  "[(a.name, str(a.type), a.size) for a in p.pointAttributes], "
                  "list(p.points('P', startIndex=0, count=5))` (start and count only as keywords: "
                  "given by position they are ignored and every point comes back; bounds(), not "
                  "computeBounds(), which answers zeros on a POP)."),
        readme="reads TOPs only in `get_top_info`",
        has_example={"success": False, "error": "Operator not found: /project1/x"},
        lacks_example={"success": False, "error": "Operator is not a TOP: /project1/grid1"}),
    Capability(
        key="follow_agent", since="1.13.0", kind="says", tools=("get_td_info",),
        shows='"followAgent" is not "on", "off" or "absent"',
        present=lambda info, **_: info.get("followAgent") in _FOLLOW_STATES,
        sentence=("not available: this webserver component is older than 1.13.0 "
                  "and cannot follow the agent"),
        readme="has no Follow Agent toggle",
        has_example={"followAgent": "off"}, lacks_example={}),
    Capability(
        key="follow_agent_toggle", since="1.13.0", kind="says", tools=("get_td_info",),
        shows='"followAgent" is "absent": 1.13.0 code from disk in a component dragged in '
              "before the toggle existed",
        present=lambda info, **_: info.get("followAgent") != "absent",
        sentence=("not available: this component has no Follow Agent toggle "
                  "(it runs 1.13.0 code from disk); drag in the current mcp_webserver_base.tox"),
        readme="has no toggle either",
        has_example={"followAgent": "off"}, lacks_example={"followAgent": "absent"}),
    Capability(
        key="follow_note", since="1.13.0", kind="leaves_out", tools=EDIT_TOOLS,
        shows='an edit\'s answer has no "follow" (also absent while Follow Agent is off)',
        present=_is_dict("follow"),
        has_example={"follow": {"moved": True}}, lacks_example={}),
    # ---- 1.13.1 --------------------------------------------------------------
    Capability(
        key="wire_refusal_details", since="1.13.1", kind="leaves_out", tools=("wire_td_node",),
        shows='a refused wire has no "inputs" and no "undo" beside its error (the reply read '
              "is the whole envelope)",
        present=lambda envelope, **_: "inputs" in envelope or "undo" in envelope,
        has_example={"success": False, "error": "no wire", "inputs": []},
        lacks_example={"success": False, "error": "no wire"}),
    # ---- 1.14.0 --------------------------------------------------------------
    Capability(
        key="kept_script_results", since="1.14.0", kind="says", tools=("get_mutation_status",),
        shows='script_id was given and the status has no "script"',
        present=_has_key("script"),
        sentence=("This webserver component keeps no script results (that needs MCP API "
                  "1.14.0 or newer; update the component in the project). Here is what it "
                  "does report:"),
        readme="keeps no script results",
        has_example={"last_mutation_seq": 1, "script": None},
        lacks_example={"last_mutation_seq": 1}),
    # ---- 1.15.0 --------------------------------------------------------------
    Capability(
        key="script_save_check", since="1.15.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: an older component checks a script's project.save(path) against "
              "the file named only",
        readme="checks a script's `project.save(path)` against the file named only"),
    Capability(
        key="illegal_name_refused", since="1.15.0", kind="cannot_tell",
        tools=("create_td_node",),
        shows="nothing: an older component passes on TouchDesigner's own error for a name "
              "a node cannot have",
        readme="`Illegal node name specified`"),
    Capability(
        key="system_exit_answered", since="1.15.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: an older component gives no answer to a script that raises SystemExit",
        readme="gives no answer to a script that raises `SystemExit`"),
    Capability(
        key="glsl_error_entries", since="1.15.0", kind="cannot_tell",
        tools=("get_glsl_status",),
        shows="nothing: an older component lists each line of an error of several lines "
              "as its own entry",
        readme="lists every line of an error of several lines as its own entry"),
    Capability(
        key="compile_failure_beside_a_failed_callback", since="1.15.0", kind="cannot_tell",
        tools=("get_cook_errors", "get_error_summary", "get_python_exceptions"),
        shows="nothing: an older component drops a GLSL compile-failure record on a "
              "callbacks DAT, or on the operator it is docked to, whose text holds the "
              "failed callback's exception line",
        readme="drops a compile-failure record that repeats a failed callback"),
    Capability(
        key="warning_of_a_gone_operator", since="1.15.0", kind="cannot_tell",
        tools=("get_td_node_errors",),
        shows="nothing: an older component tests a warning that names an operator which "
              "is gone, as a repeat of a failed callback, by the path of the node asked for",
        readme="by the path of the node asked for"),
    # ---- 1.16.0 --------------------------------------------------------------
    Capability(
        key="cooking_off_refused", since="1.16.0", kind="cannot_tell",
        tools=("update_td_node_parameters",),
        shows="nothing: an older component switches allowCooking off on a component "
              "that holds it, and its port closes",
        readme="switches `allowCooking` off on a component that holds it"),
    Capability(
        key="script_saves_in_order", since="1.16.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: an older component judges every project.save of a script with "
              "the Increment Filename preference as read before the script, each against "
              "the disk as it was then",
        readme="judges every `project.save` of a script with the Increment Filename "
               "preference as it was before the script"),
    Capability(
        key="script_save_none_refused", since="1.16.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: an older component lets a script's project.save(None) through",
        readme="lets `project.save(None)` through"),
    Capability(
        key="unread_result_answered", since="1.16.0", kind="cannot_tell",
        tools=("execute_python_script", "exec_node_method"),
        shows='nothing: an older component answers "Handler execution error" and records '
              "no edit when a script's result or a method's return value raises while it "
              "is read",
        readme="records no edit when a script's `result` or a method's return value "
               "cannot be read"),
    Capability(
        key="glsl_compiled", since="1.16.0", kind="does_it_here",
        tools=("get_glsl_status",),
        shows='a GLSL status has no "compiled", and says "ok" for an operator that has '
              "no error: the client reads the Info DAT text the status carries, and "
              "names a shader DAT that is not there",
        present=_has_key("compiled"),
        readme='calls a GLSL operator "ok" when nothing failed',
        has_example={"is_glsl": True, "ok": True, "compiled": True},
        lacks_example={"is_glsl": True, "ok": True}),
    Capability(
        key="glsl_receipt_compiled", since="1.16.0", kind="says",
        tools=("create_td_node", "update_td_node_parameters"),
        shows='the GLSL receipt after an edit has no "compiled", no compile failure, and '
              "names no shader DAT that is not there",
        present=_has_key("compiled"),
        sentence=("No GLSL compile error on `{node}`. This webserver component is older "
                  "than MCP API 1.16.0 and does not say whether the shader was compiled: "
                  "check with get_glsl_status."),
        readme="does not say in the receipt after an edit whether the shader was compiled",
        has_example={"is_glsl": True, "compiled": True},
        lacks_example={"is_glsl": True},
        context={"node": "/project1/glsl1"}),
    Capability(
        key="glsl_empty_dat", since="1.16.0", kind="leaves_out",
        tools=("get_glsl_status", "create_td_node", "update_td_node_parameters"),
        shows='a GLSL status or receipt has no "shader_pars", and no source of it is '
              'marked "empty": the client does not name an empty shader DAT and does '
              "not say that no parameter names a DAT. Such an operator reads as no "
              "compile result, or as the compile error TouchDesigner reports for it",
        present=_has_key("shader_pars"),
        readme="does not say that a shader DAT is empty, or which shader DAT parameters "
               "an operator has",
        has_example={"is_glsl": True, "shader_pars": ["computedat"]},
        lacks_example={"is_glsl": True}),
    Capability(
        key="menu_check", since="1.17.0", kind="says",
        tools=("update_td_node_parameters", "create_td_node"),
        shows='a write that set a text or a whole number is answered without "menuRule" '
              "(create_td_node: in its parameters report)",
        present=_has_key("menuRule"),
        sentence=("This webserver component is older than this client (MCP API before "
                  "1.17.0) and does not check menu values: a word a menu does not list "
                  "becomes the menu's first entry without an error (measured on "
                  "TouchDesigner 2025.33550; 78 menus keep any word)."),
        readme="does not check menu values",
        has_example={"updated": ["wavetype"], "menuRule": 1},
        lacks_example={"updated": ["wavetype"]}),
    Capability(
        key="menu_rule_current", since="1.17.0", kind="says",
        tools=("update_td_node_parameters", "create_td_node"),
        shows='"menuRule" is another number than the rule this client has '
              "(RULE_VERSION of MCP/engine/core/menu_rule.py), on a write that set a "
              "text or a whole number, or one refused whole",
        present=lambda reply, ours=None, **_: reply.get("menuRule") == ours,
        sentence=("This webserver component judges menu values by rule {theirs} and this "
                  "client has rule {ours}: update {older}, which has the older one."),
        readme="judges menu values by another rule",
        has_example={"menuRule": 1}, lacks_example={"menuRule": 0},
        context={"ours": 1, "theirs": 0, "older": "the component"}),
    Capability(
        key="script_save_folder", since="1.18.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: the reply of a script that was let through is the same",
        readme="reads a script's later relative `project.save` path only in the folder "
               "of the last save before it, also when that save may not have run"),
    Capability(
        key="glsl_stage_in_use", since="1.18.0", kind="does_it_here",
        tools=("get_glsl_status",),
        shows='a GLSL status has no "unused_shader_pars", and lists the shader DAT of a '
              "stage the operator's Mode does not run: the client reads which stage was "
              "compiled from the Info DAT text the status carries, and leaves the DATs "
              "of the other one out",
        present=_has_key("unused_shader_pars"),
        readme="counts the shader DAT of a stage a GLSL TOP does not run",
        has_example={"is_glsl": True, "shader_pars": ["pixeldat", "vertexdat"],
                     "unused_shader_pars": ["computedat"]},
        lacks_example={"is_glsl": True,
                       "shader_pars": ["pixeldat", "vertexdat", "computedat"]}),
    Capability(
        key="glsl_receipt_stage_in_use", since="1.18.0", kind="says",
        tools=("create_td_node", "update_td_node_parameters"),
        shows='the GLSL receipt after an edit has no "unused_shader_pars" and names a '
              "shader DAT that is not there or is empty, of an operator that has the "
              "DATs of a pixel stage and of a compute stage",
        present=_has_key("unused_shader_pars"),
        sentence=("This webserver component is older than MCP API 1.18.0 and reads the "
                  "shader DAT of every stage. A GLSL TOP runs its pixel stage or its "
                  "compute stage (parameter Mode) and does not use the DAT of the other: "
                  "if the DAT named here is of the stage that does not run, it is not "
                  "what is wrong. get_glsl_status tells which stage was compiled."),
        readme="names it as missing in the receipt after an edit",
        has_example={"is_glsl": True, "unused_shader_pars": ["computedat"]},
        lacks_example={"is_glsl": True}),
    # ---- 1.19.0 --------------------------------------------------------------
    Capability(
        key="glsl_comp_errors", since="1.19.0", kind="cannot_tell",
        tools=("get_cook_errors", "get_error_summary", "get_td_node_errors"),
        shows="nothing: an older component calls a GLSL COMP whose shader does not compile "
              "clean, as TouchDesigner does; get_glsl_status reads it. A current one reads "
              "the Info DATs until the reads have taken 50 ms, which is looked at before each "
              "read, so one long compile goes over it, and names the GLSL COMPs it left out. "
              "It begins with those it has read before; new ones and those that cook at every "
              "read take turns",
        readme="calls a GLSL COMP whose shader does not compile clean"),
    Capability(
        key="glsl_cooking_off", since="1.19.0", kind="cannot_tell",
        tools=("create_td_node", "get_glsl_status", "update_td_node_parameters"),
        shows="nothing: with cooking off on a GLSL operator or on a component above it an "
              "older component reads the Info DAT text of the last compile as the present "
              'result, so a shader broken since is "ok" (a current one names where cooking '
              'is off as "cooking_off" and gives no "ok")',
        readme="calls a GLSL operator whose cooking is off ok"),
    Capability(
        key="glsl_error_lines", since="1.19.0", kind="does_it_here",
        tools=("get_glsl_status",),
        shows='a "compiler_errors" entry ends in a colon: the lines that belong to it are '
              "missing, and the client takes them from the Info DAT text the status "
              "carries",
        present=_errors_are_whole,
        readme="leaves out the lines after a compiler error that ends in a colon",
        has_example={"compiler_errors": ["ERROR: Types must match:\nvertex stage: vec2 v"]},
        lacks_example={"compiler_errors": ["ERROR: Types must match:"]}),
    Capability(
        key="glsl_receipt_error_lines", since="1.19.0", kind="says",
        tools=("create_td_node", "update_td_node_parameters"),
        shows='the GLSL receipt after an edit has a "compiler_errors" entry that ends in a '
              "colon: a receipt carries no Info DAT text to take the lines from",
        present=_errors_are_whole,
        sentence=("This webserver component is older than MCP API 1.19.0 and leaves out the "
                  "lines after an error that ends in a colon: get_glsl_status shows them."),
        readme="leaves them out of the receipt after an edit",
        has_example={"compiler_errors": ["ERROR: Types must match:\nvertex stage: vec2 v"]},
        lacks_example={"compiler_errors": ["ERROR: Types must match:"]}),
    # ---- 1.20.0 --------------------------------------------------------------
    Capability(
        key="result_always_ends", since="1.20.0", kind="cannot_tell",
        tools=("execute_python_script", "exec_node_method", "get_td_node_parameters"),
        shows="nothing: with an object whose two parts hold a reference to it an older "
              'component never answers and TouchDesigner hangs, and with one such part it '
              'answers "Internal server error" though the script ran',
        readme="never comes back from a value that leads back to itself twice"),
    Capability(
        key="operators_in_a_result", since="1.20.0", kind="cannot_tell",
        tools=("execute_python_script", "exec_node_method"),
        shows="nothing the client says: an older component gives an operator inside a list "
              "with every one of its parameters, each evaluated for it",
        readme="evaluates every parameter of every operator in a list"),
    Capability(
        key="mode_writes_read_first", since="1.20.0", kind="cannot_tell",
        tools=("update_td_node_parameters", "create_td_node"),
        shows='nothing that says why: an older component takes {"mode": "expression", '
              '"expression": ...} for an empty expression, deletes the one that is there and '
              'counts the parameter as updated; its read-back shows a constant. The client '
              'refuses such an object before it sends anything, whatever the component',
        readme="deletes a parameter's expression when the new text comes under another key"),
    Capability(
        key="edit_names_one_node", since="1.20.0", kind="cannot_tell",
        tools=("create_td_node", "update_td_node_parameters", "delete_td_node", "wire_td_node",
               "exec_node_method"),
        shows="nothing the client says: an older component changes the first node a pattern "
              "matches and gives the path back as it was sent",
        readme="takes a path as a pattern: it changes the first node that matches"),
    Capability(
        key="left_viewers_removed", since="1.20.0", kind="cannot_tell",
        tools=("capture_op_viewer", "save_td_project"),
        shows="nothing: the viewer an older component leaves behind is a node in the project, "
              "and no answer names it",
        readme="viewer of a capture whose second request never came stays"),
    Capability(
        key="script_error_place", since="1.20.0", kind="cannot_tell",
        tools=("execute_python_script", "exec_node_method", "get_mutation_status"),
        shows="nothing the client says: an older component's error text is what Python says "
              "alone, without the kind of the error and the line",
        readme="has neither the kind of the error nor its line"),
    Capability(
        key="live_object_not_read", since="1.20.0", kind="cannot_tell",
        tools=("get_td_class_details",),
        shows="nothing the client says: an older component shows the values a live object "
              "holds, the text of the clipboard among them",
        readme="puts the text of the clipboard into the answer"),
    Capability(
        key="password_not_shown", since="1.20.0", kind="cannot_tell",
        tools=("get_td_node_parameters", "get_td_nodes"),
        shows="nothing: an older component shows the text of a password field",
        readme="a password field is shown like any other parameter"),
    # ---- 1.21.0 --------------------------------------------------------------
    Capability(
        key="script_saves_nested", since="1.21.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: the reply of a script that was let through is the same",
        readme="judges the deeper `project.save` calls of a function, a branch or a loop "
               "after all the others in it"),
    # ---- 1.22.0 --------------------------------------------------------------
    Capability(
        key="chop_numbers_of_all_samples", since="1.22.0", kind="says",
        tools=("capture_op_viewer",),
        shows='a CHOP of more than 1,000 samples has "min", "max" and "avg" and nowhere '
              '"min_max_avg_of"',
        present=_chop_numbers_say_of_what,
        sentence=("This webserver component is older than MCP API 1.22.0: min, max and avg "
                  "are those of each channel's first 1,000 samples, not of all."),
        readme="gives the minimum, maximum and average of a channel's first 1,000 samples as "
               "those of the channel",
        has_example={"num_samples": 5000, "min_max_avg_of": "all 5,000 samples",
                     "channels": [{"min": 0.0, "max": 1.0, "avg": 0.5}]},
        lacks_example={"num_samples": 5000, "channels": [{"min": 0.0, "max": 0.0, "avg": 0.0}]}),
    Capability(
        key="table_columns_limited", since="1.22.0", kind="cannot_tell",
        tools=("capture_op_viewer",),
        shows="nothing the client says: an older component sends every column of a table",
        readme="sends every column of a captured table"),
    Capability(
        key="edits_not_in_a_checkpoint", since="1.22.0", kind="cannot_tell",
        tools=("save_td_project",),
        shows="nothing the client says: the answer to a checkpoint has no "
              '"edits_not_in_copy"; the tool text says that a checkpoint holds the last save',
        readme="does not say which edits a checkpoint misses"),
    Capability(
        key="restore_copy_tried_again", since="1.22.0", kind="cannot_tell",
        tools=("get_td_info", "get_mutation_status"),
        shows="nothing: an older component tries the copy before the first edit once, and "
              "removes no old one",
        readme="tries its restore copy once and never removes an old one"),
    Capability(
        key="folder_checked_before_a_save", since="1.22.0", kind="cannot_tell",
        tools=("save_td_project",),
        shows="nothing: an older component hands the save to TouchDesigner, whatever the "
              "rights of the folder",
        readme="lets TouchDesigner find out that a folder cannot be written"),
    Capability(
        key="open_project_in_an_edit", since="1.22.0", kind="cannot_tell",
        tools=("create_td_node", "update_td_node_parameters", "delete_td_node", "wire_td_node",
               "exec_node_method", "execute_python_script"),
        shows='nothing the client says: an edit\'s answer has no "openProject", so the client '
              "cannot see that another project was opened",
        readme="does not name the open project in an edit's answer"),
    Capability(
        key="bridge_nodes_closed_to_methods", since="1.22.0", kind="cannot_tell",
        tools=("exec_node_method",),
        shows="nothing: `clear` on the component's own callbacks DAT cuts the connection "
              "before an answer comes",
        readme="lets a method like `clear` through on its own nodes"),
    Capability(
        key="method_arguments_checked", since="1.22.0", kind="cannot_tell",
        tools=("exec_node_method",),
        shows="nothing: an older component calls the method with each letter of the text",
        readme="takes `args` given as a text letter by letter"),
    Capability(
        key="half_done_edits_recorded", since="1.22.0", kind="cannot_tell",
        tools=("create_td_node", "wire_td_node", "get_mutation_status"),
        shows="nothing the client says: the error of an older component names no node, and "
              "get_mutation_status does not show the edit",
        readme="does not name or record a node that was made before something failed"),
    Capability(
        key="token_file_encodings", since="1.22.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing that says why: with a token file in UTF-16 or with a byte order mark an "
              "older component refuses the right token like a wrong one",
        readme="refuses every call when the token file is saved as UTF-16 or with a byte order "
               "mark"),
    Capability(
        key="script_saves_folder_limit", since="1.22.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: an older component answers the same, only later, after it has asked the "
              "disk in every folder on TouchDesigner's main thread",
        readme="reads a relative `project.save` path in every folder the project can be in, "
               "however many"),
    # ---- 1.23.0 --------------------------------------------------------------
    Capability(
        key="empty_token_file_filled_once", since="1.23.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing that says why: after two starts at once on an empty token file one of the "
              "two older components refuses the token in the file like a wrong one",
        readme="replaces an empty token file without looking again"),
    # ---- 1.24.0 --------------------------------------------------------------
    Capability(
        key="stored_values_looked_at", since="1.24.0", kind="cannot_tell",
        tools=("save_td_project", "execute_python_script"),
        shows="nothing before the save: with a stored value that cannot be saved an older "
              "component opens TouchDesigner's dialog, and the call gets no answer",
        readme="does not look at the stored values before a save"),
    # ---- 1.25.0 --------------------------------------------------------------
    # An answer without ``noticed`` is that of an older component, or of a new one that has
    # nothing to say.
    Capability(
        key="shader_state_after_a_script", since="1.25.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows='nothing: "noticed" with "shaders" is missing also when no shader was changed',
        readme="gives no compile state of a shader that a script changed"),
    Capability(
        key="ended_expression_said", since="1.25.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows='nothing: "endedExpressions" is missing also when none ended',
        readme="when a plain value ended an expression"),
    Capability(
        key="connect_without_a_wire_said", since="1.25.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows='nothing: "noWire" is missing also when every wire was made',
        readme="when a script's `connect()` made no wire"),
    Capability(
        key="dead_reference_said", since="1.25.0", kind="cannot_tell",
        tools=("execute_python_script", "create_td_node", "update_td_node_parameters",
               "delete_td_node", "exec_node_method"),
        shows='nothing: "deadReferences" is missing also when every reference finds something',
        readme="when a reference that TouchDesigner does not warn about finds nothing"),
    Capability(
        key="cooking_off_said", since="1.25.0", kind="cannot_tell",
        tools=("execute_python_script", "get_td_node_errors", "get_cook_errors",
               "get_error_summary"),
        shows='nothing: "cookingOff" and "cooking_off" are missing also when all can cook',
        readme="that cooking is off where a script or an error read goes"),
    Capability(
        key="loaded_from_a_file_said", since="1.25.0", kind="cannot_tell",
        tools=("execute_python_script", "create_td_node", "update_td_node_parameters",
               "delete_td_node", "wire_td_node", "exec_node_method"),
        shows='nothing: "loadedFromFile" is missing also when no component is',
        readme="that a component is loaded from a file at the next start"),
    Capability(
        key="save_answers_a_system_exit", since="1.25.0", kind="cannot_tell",
        tools=("save_td_project", "execute_python_script"),
        shows="nothing that says why: the save ends without a JSON answer",
        readme="gave no answer to a save while a stored value raises `SystemExit`"),
    # ---- 1.26.0 --------------------------------------------------------------
    Capability(
        key="closing_over_unsaved_work", since="1.26.0", kind="refuses",
        tools=("execute_python_script",),
        shows='get_td_info, asked before such a script is sent, has no "looksBeforeClosing": '
              "after the script TouchDesigner is gone, and nothing could be said",
        present=_has_key("looksBeforeClosing"),
        sentence=("The script was NOT sent: it closes or replaces the project, and this "
                  "webserver component is older than this client (MCP API before 1.26.0). It would "
                  "do so at once, over unsaved work too, and not say what is lost; at a "
                  "project.load(...) TouchDesigner can ask in a window, and no call is answered "
                  "until someone clicks it. Save first "
                  "with save_td_project(mode=\"increment\"), or ask the user whether anything is "
                  "unsaved; then repeat the call with unsaved_work_is_lost=true. The current "
                  "mcp_webserver_base.tox looks for unsaved work itself."),
        readme="closes or replaces a project with unsaved work without a word",
        has_example={"mcpApiVersion": "1.26.0", "looksBeforeClosing": True},
        lacks_example={"mcpApiVersion": "1.25.0"}),
    Capability(
        key="unsaved_changes_told_apart", since="1.26.0", kind="cannot_tell",
        tools=("get_td_info", "save_td_project"),
        shows='nothing: "modified" is true of an untouched project as of a changed one',
        readme='It says "Unsaved changes: yes" of a project nobody has touched'),
    Capability(
        key="sleep_under_other_names", since="1.26.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: the script waits, and TouchDesigner stands still",
        readme="`time.sleep()` only under that name"),
    Capability(
        key="read_only_mode_in_the_tox", since="1.26.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="no version: a 403 that calls the operation unclassified",
        readme="refuses every request, reads too"),
    Capability(
        key="read_only_help_loads_nothing", since="1.26.0", kind="cannot_tell",
        tools=("get_td_module_help",),
        shows="nothing: the help of a module it loaded looks like that of a loaded one",
        readme="still loads a module, and so runs it, to show its help"),
    Capability(
        key="no_names_without_the_token", since="1.26.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing: the client sends the token",
        readme="A caller without the token gets the names of"),
    # ---- 1.27.0 --------------------------------------------------------------
    Capability(
        key="load_waits_for_a_save", since="1.27.0", kind="refuses",
        tools=("execute_python_script",),
        shows='get_td_info, asked before such a script is sent, has no "loadWaitsForASave"',
        present=_has_key("loadWaitsForASave"),
        sentence=("The script was NOT sent: it loads a project with unsaved_work_is_lost=true, and "
                  "this webserver component is older than this client (MCP API before 1.27.0). It "
                  "would run it over unsaved work too, and then TouchDesigner asks in a window of "
                  "its own: no call is answered until someone clicks it. Save first with "
                  "save_td_project(mode=\"increment\"), then repeat the call without "
                  "unsaved_work_is_lost."),
        readme="lets `project.load(...)` through over unsaved work",
        has_example={"mcpApiVersion": "1.27.0", "loadWaitsForASave": True},
        lacks_example={"mcpApiVersion": "1.26.0", "looksBeforeClosing": True}),
    Capability(
        key="local_address_parameter", since="1.27.0", kind="cannot_tell", tools=ALL_TOOLS,
        shows="nothing: no answer says which address the server listens on",
        readme="has no **Local Address** parameter of its own"),
    # ---- 1.28.0 --------------------------------------------------------------
    Capability(
        key="docked_places", since="1.28.0", kind="says", tools=("create_td_node",),
        shows='the node was placed, its type docks DATs that an older component puts '
              'elsewhere, and the reply has no "dockedPlaces"',
        present=_has_key("dockedPlaces"),
        sentence=("⚠️ Its docked DATs stand where an older webserver component puts them (MCP "
                  "API before 1.28.0): the one to edit can stand behind the others, with "
                  "nothing to see under the operator, and on a GLSL COMP or an Engine COMP the "
                  "first one lies on the operator. Swap in the current mcp_webserver_base.tox."),
        readme="puts docked DATs in the order TouchDesigner lists them",
        has_example={"placed": True, "dockedPlaces": []}, lacks_example={"placed": True}),
    Capability(
        key="docked_places_in_scripts", since="1.28.0", kind="cannot_tell",
        tools=("execute_python_script",),
        shows="nothing: a script's place() says nothing about the docked DATs",
        readme="So does its `place()` in a script"),
)

CAPABILITIES: Mapping[str, Capability] = MappingProxyType({row.key: row for row in _ROWS})
assert len(CAPABILITIES) == len(_ROWS), "two capability rows share a key"


def has(key: str, reply, **context) -> bool:
    """Whether the reply shows that the component has this capability."""
    row = CAPABILITIES[key]
    if row.present is None:
        raise ValueError(f"no reply shows whether a component has {key!r}")
    return bool(row.present(reply, **context))


def sentence(key: str, **context) -> str:
    """The row's sentence, whatever the reply."""
    return CAPABILITIES[key].sentence.format(**context)


def note_for(key: str, reply, **context) -> Optional[str]:
    """The row's sentence when the reply shows the capability is missing, else None."""
    if has(key, reply, **context):
        return None
    return sentence(key, **context)


def version_tuple(version: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


# =============================================================================
# 2. What each live tool is
# =============================================================================

RISKS = ("READ_ONLY", "WRITE_CHECKPOINT", "DESTRUCTIVE")

MISSING = object()      # an argument without a default
SKIP = object()         # to_wire: leave this argument out of the request
SAME = object()         # wire: the webserver reads the argument's own name


class Refusal(str):
    """A sentence to answer with instead of sending the request."""


@dataclass(frozen=True)
class Arg:
    """One argument of a live tool: what a session passes and what is sent.

    ``send`` says when it goes into the request:

        always   every time: ``arguments[name]``, or the default when one is declared
                 and the argument is absent
        or       every time: the default when the argument is absent or falsy
        given    only when it is not None
        truthy   only when it is truthy

    ``to_wire(value, arguments)`` then checks or changes the value: it returns the
    value to send, ``SKIP`` to leave it out, or a ``Refusal``.
    """
    name: str
    schema: Mapping
    required: bool = False
    wire: Any = SAME                 # the name the webserver reads; None: never sent
    send: str = "given"
    default: Any = MISSING
    to_wire: Optional[Callable] = None
    in_path: bool = False            # goes into the route ({wire} there), not the query

    @property
    def wire_name(self) -> Optional[str]:
        return self.name if self.wire is SAME else self.wire


@dataclass(frozen=True)
class LiveTool:
    """One live tool, declared once."""
    name: str
    description: str
    risk: str                        # one of RISKS
    operation: str                   # the webserver's operation id (the key in live_tool_risk.json)
    method: str                      # GET | POST | PATCH | DELETE
    route: str
    args: Tuple[Arg, ...] = ()
    answer: Optional[Callable] = None        # (reply, arguments, sent) -> content blocks
    read_timeout: Union[float, Callable] = 20.0   # seconds; or (sent) -> seconds
    failed: str = "Failed"           # the words before TouchDesigner's reason
    # used by few tools:
    refuse: Optional[Callable] = None        # (arguments) -> why nothing is sent, or None
    # async (arguments) -> the same, where TouchDesigner has to be asked something first
    ask_first: Optional[Callable] = None
    refused: Optional[Callable] = None       # (reply, arguments) -> the whole failure text, or None
    data_optional: bool = False      # a reply that says success and holds no data is an answer too
    script: bool = False             # a timeout says the script may still be running
    keeps_result: bool = False       # goes out with a script id the result is kept under
    error_check: Optional[Callable] = None   # (arguments) -> (scope, renames_or_deletes)
    aliases: Mapping = field(default_factory=dict)   # other spellings taken for an argument
    hints: Mapping = field(default_factory=dict)     # what to say for a wrong argument name
    wire_order: Tuple[str, ...] = ()  # wire names that go first, where the order differs
    exchange: Optional[Callable] = None      # (row, arguments) -> content blocks: a
    #                                          hand-written exchange (more than one request)
    also_sends: Tuple[str, ...] = ()  # names such an exchange adds to what the arguments give
    # {name the webserver reads: (arguments, sent) -> its value, or SKIP}: names the
    # client makes itself from the arguments, added after them in this order
    makes: Mapping = field(default_factory=dict)

    def __post_init__(self):
        assert self.risk in RISKS, f"{self.name}: unknown risk class {self.risk!r}"
        assert self.method in ("GET", "POST", "PATCH", "DELETE"), self.name
        assert self.answer is not None or self.exchange is not None, (
            f"{self.name}: a tool needs an answer function or an exchange")
        assert self.exchange is not None or not self.also_sends, (
            f"{self.name}: only a hand-written exchange adds names of its own")
        for arg in self.args:
            assert arg.send in ("always", "or", "given", "truthy"), (self.name, arg.name)


def input_schema(tool: LiveTool) -> dict:
    """The tool's JSON input schema, from its arguments."""
    return {
        "type": "object",
        "properties": {arg.name: arg.schema for arg in tool.args},
        "required": [arg.name for arg in tool.args if arg.required],
    }


def sends_body(tool: LiveTool) -> bool:
    return tool.method in ("POST", "PATCH")


def build_request(tool: LiveTool, arguments: Mapping):
    """``(route, sent)`` for a call, or a ``Refusal``. ``sent`` is the query for a GET
    or DELETE and the JSON body for a POST or PATCH, in the order it is sent."""
    sent, in_path = {}, {}
    for arg in tool.args:
        if arg.wire_name is None:
            continue
        if arg.send == "always":
            value = arguments[arg.name] if arg.default is MISSING else arguments.get(
                arg.name, arg.default)
            if value is arg.default and isinstance(value, (list, dict)):
                value = type(value)(value)      # never hand out the row's own default
        elif arg.send == "or":
            value = arguments.get(arg.name) or arg.default
        else:
            value = arguments.get(arg.name)
            if value is None or (arg.send == "truthy" and not value):
                continue
        if arg.to_wire is not None:
            value = arg.to_wire(value, arguments)
            if isinstance(value, Refusal):
                return value
            if value is SKIP:
                continue
        (in_path if arg.in_path else sent)[arg.wire_name] = value
    for name, make in tool.makes.items():
        value = make(arguments, sent)
        if value is not SKIP:
            sent[name] = value
    if tool.wire_order:
        first = {k: sent[k] for k in tool.wire_order if k in sent}
        sent = {**first, **{k: v for k, v in sent.items() if k not in first}}
    route = tool.route
    for name, value in in_path.items():
        # Quoted, so it stays one part of the address: as it is, a "?" would start the
        # arguments and a "/" another address.
        route = route.replace("{" + name + "}", quote(str(value), safe=""))
    return route, sent


def read_timeout(tool: LiveTool, sent: Mapping) -> float:
    return tool.read_timeout(sent) if callable(tool.read_timeout) else tool.read_timeout


def wire_names(tool: LiveTool) -> Tuple[str, ...]:
    """Every name the tool can put into a query or a body."""
    return tuple(arg.wire_name for arg in tool.args
                 if arg.wire_name and not arg.in_path) + tuple(tool.makes) + tool.also_sends


def risk_operations(tools) -> dict:
    """What ``MCP/live_tool_risk.json`` must hold under "operations"."""
    return {tool.operation: {"class": tool.risk, "client_tool": tool.name} for tool in tools}
