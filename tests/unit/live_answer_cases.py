"""The cases of the recorded live answers: one tool call and what TouchDesigner
answers, as data. Not a test module; ``test_live_answers_recorded.py`` runs them.

Replies are written the short way and turned into HTTP by the harness:

    D(data)        HTTP 200, {"success": true, "data": data}
    E("reason")    HTTP 200, {"success": false, "error": "reason"}
    J(envelope)    HTTP 200, that JSON as it is
    H(status, …)   another status, with a text or JSON body
    X("ReadTimeout")  the transport raises that httpx error

A case for an older webserver component names the capability row it lacks
(``lacks``) and the case whose reply has it (``twin``); ``test_bridge_contract.py``
reads those to check each row end to end: its sentence, and that the answer of one
of the two changes when the row's check is turned round. Every row with a check has
such a pair. Most leave out the row's own part of the reply and nothing else, so the
pair differs by that row alone.

The replies hold the fields the client reads. They are made up: no path, name
or value here comes from a real project. The one exception is marked "Measured":
replies a real TouchDesigner sent about operators in a scratch container made for
the test, kept as they came in ``tests/fixtures/glsl_status_measured/``.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

CASES: list = []
_IDS: set = set()


def D(data, **extra):
    reply = {"data": data}
    if extra:
        reply["extra"] = extra
    return reply


def E(error, **extra):
    reply = {"error": error}
    if extra:
        reply["extra"] = extra
    return reply


def J(envelope):
    return {"json": envelope}


def H(status, text="", json=None):
    return {"status": status, "json": json} if json is not None else {"status": status, "text": text}


def X(name, message=""):
    return {"raise": name, "message": message}


def case(case_id, tool, arguments, *replies, lacks=None, twin=None, context=None, **settings):
    assert case_id not in _IDS, f"two cases named {case_id}"
    _IDS.add(case_id)
    entry = {"id": case_id, "tool": tool, "arguments": copy.deepcopy(arguments),
             "replies": copy.deepcopy(list(replies))}
    if settings:
        entry["set"] = copy.deepcopy(settings)
    if lacks:
        entry["lacks"] = lacks
        entry["twin"] = twin
        entry["context"] = context or {}
    CASES.append(entry)


def without(d: dict, *keys) -> dict:
    return {k: copy.deepcopy(v) for k, v in d.items() if k not in keys}


def plus(d: dict, **more) -> dict:
    out = copy.deepcopy(d)
    out.update(copy.deepcopy(more))
    return out


SMALL = 1500          # an answer limit small enough to make a short answer too long
LONG = "x" * 5000

# What an edit's answer carries beside its own fields on a current component
# (Follow Agent off, so no "follow").
EDIT = {"restorePoint": {"status": "ok"}, "undo": {"recorded": True, "step": "TD Builder edit"}}


def _engine_rule():
    """The engine's menu rule, loaded by path: a refusal in a reply below is the
    message the webserver component's copy of it makes."""
    import importlib.util
    path = Path(__file__).resolve().parents[2] / "MCP" / "engine" / "core" / "menu_rule.py"
    spec = importlib.util.spec_from_file_location("live_answer_cases_menu_rule", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MENU_RULE = _engine_rule()
# What the answer of a parameter write carries about menu values on a current
# component (MCP API 1.17.0) when the rule judged none of them.
MENU = {"menuRule": MENU_RULE.RULE_VERSION, "menuChecked": 0, "menuRepaired": {}}

# The component judges a value for a menu before it writes it. A refusal below is the
# message the rule itself makes for that menu and value; the menus are made up.
_WAVETYPE = {"type": "menu", "menuNames": ["sin", "normal", "tri", "ramp"],
             "menuLabels": ["Sine", "Gaussian", "Triangle", "Ramp"]}
_ANTIALIAS = {"type": "menu", "menuNames": ["aa1", "aa2", "aa4", "aa8"],
              "menuLabels": ["1x (Off)", "2x", "4x", "8x"]}
_LFO = "/project1/lfo1"


def _refusal(menu, value, node, operator, param) -> str:
    return MENU_RULE.refusal_message(MENU_RULE.judge(menu, value), menu, value, node=node,
                                     operator=operator, param=param, build="2025.33550")


def _repaired(menu, value) -> dict:
    verdict = MENU_RULE.judge(menu, value)
    return {"asked": value, "written": verdict.word, "by": MENU_RULE.repair_reason(verdict, value)}


_NO_WORD = _refusal(_WAVETYPE, "cpr", "lfo1", "LFO CHOP", "wavetype")
_NO_POSITION = _refusal(_ANTIALIAS, 4, "render1", "Render TOP", "antialias")
FOLLOW_MOVED = {"moved": True, "pane": "pane1", "node": "/project1/noise1"}

IMAGE = "aGVsbG8gd29ybGQ="


# =============================================================================
# capture_top_output
# =============================================================================
TOP_IMAGE = {"image_base64": IMAGE, "format": "jpeg", "width": 1280, "height": 720,
             "operator_path": "/project1/noise1", "original_width": 1280,
             "original_height": 720, "scaled": False, "requested_resolution": "original"}

case("capture_top.original", "capture_top_output", {"operator_path": "/project1/noise1"},
     D(TOP_IMAGE))
case("capture_top.scaled", "capture_top_output",
     {"operator_path": "/project1/noise1", "resolution": 640},
     D(plus(TOP_IMAGE, width=640, height=360, scaled=True, requested_resolution="640")))
case("capture_top.not_smaller", "capture_top_output",
     {"operator_path": "/project1/noise1", "resolution": 4096},
     D(plus(TOP_IMAGE, requested_resolution="4096")))
case("capture_top.png_quality", "capture_top_output",
     {"operator_path": "/project1/noise1", "format": "png", "quality": 0.5,
      "resolution": "512"},
     D(plus(TOP_IMAGE, format="png", width=512, height=288, scaled=True,
            requested_resolution="512")))
case("capture_top.resolution_original_word", "capture_top_output",
     {"operator_path": "/project1/noise1", "resolution": "original"}, D(TOP_IMAGE))
case("capture_top.resolution_none", "capture_top_output",
     {"operator_path": "/project1/noise1", "resolution": None, "format": None},
     D(TOP_IMAGE))
case("capture_top.resolution_digits_text", "capture_top_output",
     {"operator_path": "/project1/noise1", "resolution": "0640"},
     D(plus(TOP_IMAGE, width=640, height=360, scaled=True, requested_resolution="640")))
for _name, _bad in (("wxh", "640x400"), ("zero", 0), ("bool", True), ("negative", -5),
                    ("fraction", 1.5), ("list", [640])):
    case(f"capture_top.refused_resolution_{_name}", "capture_top_output",
         {"operator_path": "/project1/noise1", "resolution": _bad})
case("capture_top.older_no_original_size", "capture_top_output",
     {"operator_path": "/project1/noise1"},
     D(without(TOP_IMAGE, "original_width", "original_height", "scaled",
               "requested_resolution")),
     lacks="capture_original_size", twin="capture_top.original")


# =============================================================================
# get_top_info
# =============================================================================
TOP_INFO = {"operator_path": "/project1/noise1", "family": "TOP", "width": 1280, "height": 720,
            "aspect": 1.7777777, "pixel_format": "rgba8fixed", "gpu_memory": 3686400,
            "cook_time": 0.1234, "frames_since_cook": 0, "cook_abs_frame": 1000,
            "cook_rate": 60.0, "cooked_by_this_call": False, "cooked_recently": True}

case("top_info.this_frame", "get_top_info", {"operator_path": "/project1/noise1"}, D(TOP_INFO))
case("top_info.frame_before", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, frames_since_cook=1)))
case("top_info.stale", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, frames_since_cook=300, cooked_recently=False)))
case("top_info.stale_no_rate", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, frames_since_cook=300, cooked_recently=False, cook_rate=None)))
case("top_info.never_cooked", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, frames_since_cook=None, cooked_recently=False, cook_time=None)))
case("top_info.cooked_by_call_recent", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, cooked_by_this_call=True, frames_since_cook=1)))
case("top_info.cooked_by_call_stale", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, cooked_by_this_call=True, frames_since_cook=500, cooked_recently=False)))
case("top_info.cooked_by_call_never", "get_top_info", {"operator_path": "/project1/noise1"},
     D(plus(TOP_INFO, cooked_by_this_call=True, frames_since_cook=None, cooked_recently=False)))
case("top_info.older_no_cook_age", "get_top_info", {"operator_path": "/project1/noise1"},
     D(without(TOP_INFO, "frames_since_cook", "cook_abs_frame", "cook_rate",
               "cooked_by_this_call", "cooked_recently", "family")),
     lacks="cook_age", twin="top_info.this_frame")
case("top_info.samples_sent", "get_top_info",
     {"operator_path": "/project1/noise1", "sample_count": 3, "sample_start": 10}, D(TOP_INFO))
case("top_info.sample_zero_sent", "get_top_info",
     {"operator_path": "/project1/noise1", "sample_count": 0, "sample_start": None}, D(TOP_INFO))

POP_INFO = {
    "operator_path": "/project1/grid1", "family": "POP", "type": "gridPOP",
    "num_points": 10000, "num_prims": 9801, "num_verts": 39204,
    "bounds": {"min": [-0.5, -0.5, 0], "max": [0.5, 0.5, 0], "size": [1, 1, 0],
               "center": [0, 0, 0]},
    "cook_time": 0.5, "frames_since_cook": 2, "cook_abs_frame": 998, "cook_rate": 60.0,
    "cooked_by_this_call": False, "cooked_recently": True,
    "point_attributes": [{"name": "P", "type": "float", "size": 3, "is_array": False},
                         {"name": "Color", "type": "float", "size": 4, "is_array": False},
                         {"name": "ids", "type": "int", "size": 1, "is_array": True}],
    "vert_attributes": [{"name": "uv", "type": "float", "size": 2, "is_array": False}],
    "prim_attributes": [],
    "sample": {"start": 0, "count": 2,
               "points": {"P": [[-0.5, -0.5, 0], [-0.4, -0.5, 0]], "Color": [], "ids": "n/a"},
               "verts": {"uv": [[0, 0], [0.1, 0]]}, "prims": {}},
}
case("top_info.pop", "get_top_info", {"operator_path": "/project1/grid1"}, D(POP_INFO))
case("top_info.pop_capped", "get_top_info",
     {"operator_path": "/project1/grid1", "sample_count": 2, "sample_start": 4},
     D(plus(POP_INFO, bounds=None, num_prims=None, cooked_by_this_call=True,
            cooked_recently=False, frames_since_cook=None,
            sample={"start": 4, "count": 2, "capped": True, "cut_values": ["ids"],
                    "attributes_not_sampled": ["Color"],
                    "points": {"P": [[1, 2, 3]]}, "verts": {}, "prims": {}})))
case("top_info.older_pop_refused", "get_top_info", {"operator_path": "/project1/grid1"},
     E("Operator is not a TOP: /project1/grid1 (type: gridPOP)"),
     lacks="pop_in_top_info", twin="top_info.pop")
case("top_info.failed_other", "get_top_info", {"operator_path": "/project1/nothing"},
     E("Operator not found: /project1/nothing"))


# =============================================================================
# get_cook_performance
# =============================================================================
COOK_PERF = {
    "path": "/project1", "cook_rate": 60.0, "budget_ms": 16.6667,
    "recent_cpu_ms": 4.2, "recent_cpu_share": 25.2, "recent_gpu_ms": 1.0, "recent_gpu_share": 6.0,
    "scanned": 120, "measured": 80, "stale": 30, "never_cooked": 10,
    "interface_left_out": False, "complete": True,
    "rows": [
        {"rank": 1, "path": "/project1/glsl1", "type": "glslTOP", "cpu_ms": 2.5, "gpu_ms": 0.9,
         "cpu_share": 15.0, "gpu_share": 5.4, "frames_since_cook": 0, "cooked_recently": True},
        {"rank": 2, "path": "/project1/noise1", "type": "noiseTOP", "cpu_ms": 1.0, "gpu_ms": 0.1,
         "cpu_share": 6.0, "gpu_share": 0.6, "frames_since_cook": 1, "cooked_recently": True},
        {"rank": 3, "path": "/project1/old1", "type": "levelTOP", "cpu_ms": 0.7, "gpu_ms": 0,
         "cpu_share": None, "gpu_share": None, "frames_since_cook": 900,
         "cooked_recently": False},
        {"rank": 4, "path": "/project1/null1", "type": "nullTOP", "cpu_ms": 0.0, "gpu_ms": 0.0,
         "cpu_share": 0.0, "gpu_share": 0.0, "frames_since_cook": None,
         "cooked_recently": False},
    ],
    "left_out": 76, "next_offset": 4,
    "branches": [{"path": "/project1/comp", "cpu_ms": 3.0, "gpu_ms": 0.5, "cpu_share": 18.0,
                  "gpu_share": 3.0}],
    "branches_left_out": 2,
}
case("cook_perf.ranked", "get_cook_performance", {"path": "/project1"}, D(COOK_PERF))
case("cook_perf.project_defaults", "get_cook_performance", {},
     D(plus(COOK_PERF, path="/", interface_left_out=True, bridge_left_out=31,
            bridge="/project1/mcp_webserver_base", complete=False, left_out=0, branches=[],
            stale=0, never_cooked=0)))
case("cook_perf.empty_path_is_project", "get_cook_performance", {"path": ""},
     D({"path": "/", "cook_rate": None, "budget_ms": None, "rows": []}))
case("cook_perf.paged_filtered", "get_cook_performance",
     {"path": "/project1", "limit": 2, "offset": 4, "sort": "gpu", "family": "TOP"},
     D(plus(COOK_PERF, filter={"family": "TOP"})))
case("cook_perf.offset_zero_sent", "get_cook_performance",
     {"path": "/project1", "limit": None, "offset": 0}, D(COOK_PERF))
case("cook_perf.success_without_data", "get_cook_performance", {"path": "/project1"},
     J({"success": True}))
case("cook_perf.older_no_route", "get_cook_performance", {"path": "/project1"},
     E("No route matched: GET /api/feedback/cook/performance"),
     lacks="cook_performance_route", twin="cook_perf.ranked")
case("cook_perf.failed_other", "get_cook_performance", {"path": "/nothing"},
     E("Not a component: /nothing"))


# =============================================================================
# get_cook_errors
# =============================================================================
COOK_ERRORS = {
    "errors": [
        {"source": "/project1/glsl1", "severity": "error", "frame": 1200,
         "message": "Compile failed\n0(12) : error C1008: undefined variable \"uTime\""},
        {"source": "/project1/script1", "severity": "warning", "frame": None,
         "message": "Cook dependency loop"},
        {"source": "/project1/dead", "severity": "fatal", "message": "gone"},
        {"source": "/project1/info1", "severity": "info", "message": "note"},
        {"source": "/project1/odd", "severity": "other", "message": None},
    ],
    "matched_count": 9, "interface_left_out": 2,
    "notes": {"engine_comps": ["/project1/engine1"], "engine_note": "Their inside is not read."},
}
case("cook_errors.listed", "get_cook_errors", {}, D(COOK_ERRORS))
case("cook_errors.none", "get_cook_errors", {},
     D({"errors": [], "matched_count": 0, "interface_left_out": 0, "notes": {}}))
case("cook_errors.filters_sent", "get_cook_errors",
     {"source_filter": "/project1/glsl1", "severity_filter": "error", "limit": 5,
      "include_interface": True},
     D(plus(COOK_ERRORS, matched_count=5, interface_left_out=0)))
case("cook_errors.falsy_filters_not_sent", "get_cook_errors",
     {"source_filter": "", "severity_filter": None, "limit": 0, "include_interface": False},
     D(COOK_ERRORS))
case("cook_errors.many_engines", "get_cook_errors", {},
     D(plus(COOK_ERRORS, notes={"engine_comps": [f"/project1/engine{i}" for i in range(7)]})))
_OLD_COOK_ERRORS = {"errors": COOK_ERRORS["errors"] + [
    {"source": "/ui/dialogs/mainmenu", "severity": "warning", "message": "interface"},
    {"source": "/sys", "severity": "error", "message": "interface root"},
    {"source": "/system/not_interface", "severity": "error", "message": "a project path"}]}
case("cook_errors.older_filters_here", "get_cook_errors", {}, D(_OLD_COOK_ERRORS),
     lacks="interface_filter", twin="cook_errors.listed")
case("cook_errors.older_interface_asked", "get_cook_errors", {"include_interface": True},
     D(_OLD_COOK_ERRORS))
case("cook_errors.older_no_matched_count", "get_cook_errors", {},
     D(without(COOK_ERRORS, "matched_count")),
     lacks="matched_count", twin="cook_errors.listed")
case("cook_errors.older_no_engine_notes", "get_cook_errors", {},
     D(without(COOK_ERRORS, "notes")),
     lacks="engine_notes", twin="cook_errors.listed")
# Ticket 165: GLSL COMPs whose Info DAT is not there or holds no compile result.
_GLSL_NOTES = {
    "glsl_not_checked": [{"path": "/project1/glsl1", "why": "no compile result to read"}],
    "glsl_note": ("TouchDesigner reports no error for a GLSL COMP whose shader does not "
                  "compile, so each of these may be broken: call get_glsl_status on it.")}
_GLSL_NOTES_LIMIT = {
    "glsl_not_checked": _GLSL_NOTES["glsl_not_checked"]
    + [{"path": "/project1/glsl2", "why": "cooking is switched off on /project1"}]
    + [{"path": f"/project1/glsl{n}", "why": "left for the next call"} for n in range(3, 8)],
    "glsl_note": _GLSL_NOTES["glsl_note"]
    + (" Those left for the next call were not read because the compiles before them took "
       "50 ms: asking again goes further, since a shader that is compiled is read at once."
       " Where cooking is switched off, switch it on first: until then the compile result is "
       "that of an older shader.")}
case("cook_errors.glsl_not_checked", "get_cook_errors", {},
     D({"errors": [], "matched_count": 0, "interface_left_out": 0, "notes": _GLSL_NOTES}))
case("cook_errors.cut", "get_cook_errors", {},
     D(plus(COOK_ERRORS, errors=[{"source": f"/project1/op{i}", "severity": "error",
                                  "message": "m" * 200} for i in range(20)])),
     answer_max_bytes=SMALL)


# =============================================================================
# get_error_summary
# =============================================================================
SUMMARY = {"summary": {"error": {"count": 2}, "warning": {"count": 1}, "info": {"count": 4},
                       "fatal": {"count": 1}},
           "total_count": 8, "interface_left_out": 5,
           "notes": {"engine_comps": ["/project1/engine1"], "engine_note": "Not read inside."}}
case("summary.counted", "get_error_summary", {}, D(SUMMARY))
case("summary.nothing", "get_error_summary", {"include_interface": True},
     D({"summary": {}, "total_count": 0, "interface_left_out": 0, "notes": {}}))
case("summary.glsl_not_checked", "get_error_summary", {},
     D(plus(SUMMARY, notes=plus(SUMMARY["notes"], **_GLSL_NOTES_LIMIT))))
case("summary.older", "get_error_summary", {},
     D(without(SUMMARY, "interface_left_out", "notes")),
     lacks="summary_interface_count", twin="summary.counted")


# =============================================================================
# capture_network_layout
# =============================================================================
LAYOUT = {
    "comp_path": "/project1", "node_count": 4, "connection_count": 4,
    "nodes": [
        {"name": "noise1", "family": "TOP", "type": "noiseTOP", "x": 0, "y": 0, "w": 130,
         "h": 90, "path": "/project1/noise1", "parent": "/project1", "docked_to": None},
        {"name": "level1", "family": "TOP", "type": "levelTOP", "x": 200, "y": 0, "w": 130,
         "h": 90, "path": "/project1/level1", "parent": "/project1", "docked_to": None},
        {"name": "comp1", "family": "COMP", "type": "baseCOMP", "x": 400, "y": 0, "w": 130,
         "h": 90, "path": "/project1/comp1", "parent": "/project1", "docked_to": None},
        {"name": "out1", "family": "TOP", "type": "outTOP", "x": 600, "y": 0, "w": 130,
         "h": 90, "path": "/project1/out1", "parent": "/project1", "docked_to": None},
    ],
    "connections": [
        {"from_path": "/project1/noise1", "from_output": 0, "to_path": "/project1/level1",
         "to_input": 0},
        {"from_path": "/project1/level1", "from_output": 1, "to_path": "/project1/comp1",
         "to_input": 0, "kind": "comp"},
        {"from_path": "/other/src", "from_output": 0, "to_path": "/project1/level1",
         "to_input": 1, "cross_comp": "into", "via": "/project1/in1"},
        {"from_path": "/project1/out1", "from_output": 0, "to_path": "/other/dst",
         "to_input": 0, "cross_comp": "out_of"},
    ],
}
case("layout.current", "capture_network_layout", {"comp_path": "/project1"}, D(LAYOUT))
case("layout.depth_sent", "capture_network_layout", {"comp_path": "/project1", "depth": 3},
     D(plus(LAYOUT, connections=[{"from_path": "/a", "from_output": 0, "to_path": "/b",
                                  "to_input": 0, "cross_comp": "other"}])))
case("layout.no_connections_one_node", "capture_network_layout", {"comp_path": "/project1"},
     D({"comp_path": "/project1", "node_count": 1, "connection_count": 0,
        "nodes": LAYOUT["nodes"][:1], "connections": []}))
_OVERLAP_NODES = [
    plus(LAYOUT["nodes"][0]),
    plus(LAYOUT["nodes"][1], x=10, y=10),
    {"name": "glsl1", "family": "TOP", "type": "glslTOP", "x": 1000, "y": 0, "w": 130, "h": 90,
     "path": "/project1/glsl1", "parent": "/project1", "docked_to": None},
    {"name": "glsl1_pixel", "family": "DAT", "type": "textDAT", "x": 1000, "y": -10, "w": 130,
     "h": 90, "path": "/project1/glsl1_pixel", "parent": "/project1", "docked_to": "glsl1"},
]
case("layout.overlapping", "capture_network_layout", {"comp_path": "/project1"},
     D(plus(LAYOUT, nodes=_OVERLAP_NODES[:2], node_count=2, connections=[])))
case("layout.overlapping_docked", "capture_network_layout", {"comp_path": "/project1"},
     D(plus(LAYOUT, nodes=_OVERLAP_NODES, node_count=4, connections=[])))
_MANY_NODES = [plus(LAYOUT["nodes"][0], name=f"noise{i}", path=f"/project1/noise{i}", x=i * 200)
               for i in range(60)]
for _name, _asked in (("layout.long_cut", {}), ("layout.long_cut_deep", {"depth": 3})):
    case(_name, "capture_network_layout", {"comp_path": "/project1", **_asked},
         D(plus(LAYOUT, nodes=_MANY_NODES, node_count=60)), answer_max_bytes=SMALL)
case("layout.older_no_output_indexes", "capture_network_layout", {"comp_path": "/project1"},
     D(plus(LAYOUT, connections=[{"from_path": "/project1/noise1",
                                  "to_path": "/project1/level1", "to_input": 0}])),
     lacks="layout_output_indexes", twin="layout.current")
case("layout.older_no_sizes", "capture_network_layout", {"comp_path": "/project1"},
     D(plus(LAYOUT, nodes=[without(n, "w", "h", "docked_to", "parent")
                           for n in LAYOUT["nodes"]])),
     lacks="node_sizes", twin="layout.current")


# =============================================================================
# get_python_exceptions
# =============================================================================
EXCEPTIONS = {
    "exceptions": [
        {"type": "TypeError", "source": "/project1/script1_callbacks", "frame": 120,
         "severity": "error", "message": "Traceback (most recent call last):\n  line 3\nTypeError: x"},
        {"type": None, "source": "/project1/error1", "frame": None, "severity": "warning",
         "message": "python: something"},
    ],
    "total_count": 2, "interface_left_out": 3,
}
case("exceptions.listed", "get_python_exceptions", {}, D(EXCEPTIONS))
case("exceptions.none_with_interface_count", "get_python_exceptions", {"limit": 10},
     D({"exceptions": [], "total_count": 0, "interface_left_out": 4}))
case("exceptions.none", "get_python_exceptions", {"include_interface": True, "limit": None},
     D({"exceptions": [], "total_count": 0, "interface_left_out": 0}))
case("exceptions.long_cut", "get_python_exceptions", {},
     D(plus(EXCEPTIONS, exceptions=EXCEPTIONS["exceptions"] * 10, total_count=33)),
     answer_max_bytes=SMALL)
case("exceptions.older", "get_python_exceptions", {}, D(without(EXCEPTIONS, "interface_left_out")))


# =============================================================================
# capture_op_viewer
# =============================================================================
VIEW_TOP = {"type": "image", "family": "TOP", "operator_path": "/project1/noise1",
            "width": 1280, "height": 720, "image_base64": IMAGE, "format": "jpeg",
            "original_width": 1280, "original_height": 720, "scaled": False,
            "requested_resolution": None}
VIEW_PRIME = {"two_phase": True, "handle": "h-17", "primed_bytes": 2048,
              "operator_path": "/project1/geo1"}
VIEW_POP = {"type": "image", "family": "POP", "operator_path": "/project1/geo1", "width": 512,
            "height": 512, "image_base64": IMAGE, "format": "jpeg", "two_phase": True,
            "pulls": 2, "pull_sizes": [2048, 9000], "num_points": 5000,
            "bounds": {"min": [-1, -1, -1], "max": [1, 1, 1]}}
WARMING = {"type": "op_viewer_warming"}

case("viewer.top_direct", "capture_op_viewer", {"operator_path": "/project1/noise1"}, D(VIEW_TOP))
case("viewer.top_scaled", "capture_op_viewer",
     {"operator_path": "/project1/noise1", "resolution": 256, "format": "png", "quality": 1.0},
     D(plus(VIEW_TOP, width=256, height=144, scaled=True, requested_resolution=256,
            format="png")))
case("viewer.dat_text", "capture_op_viewer", {"operator_path": "/project1/text1"},
     D({"type": "text", "operator_path": "/project1/text1", "rows": 2, "cols": 1,
        "content": "first line\nsecond line"}))
case("viewer.sop_geometry", "capture_op_viewer", {"operator_path": "/project1/sphere1"},
     D({"type": "geometry_info", "operator_path": "/project1/sphere1", "num_points": 100,
        "num_prims": 180, "num_vertices": 540}))
case("viewer.sop_geometry_note", "capture_op_viewer", {"operator_path": "/project1/sphere1"},
     D({"type": "geometry_info", "operator_path": "/project1/sphere1", "num_points": 1,
        "num_prims": 1, "num_vertices": 1, "note": "Render it to see it."}))
case("viewer.chop_other", "capture_op_viewer", {"operator_path": "/project1/noise_chop"},
     D({"type": "channel_data", "operator_path": "/project1/noise_chop",
        "channels": {"chan1": [0.1, 0.2]}}))
# A component older than 1.22.0 read the first 1,000 samples and did not say so.
_LONG_CHOP = {"type": "chop_data", "family": "CHOP", "operator_path": "/project1/wave1",
              "chop_type": "waveCHOP", "num_channels": 1, "num_samples": 5000, "sample_rate": 60.0,
              "channels": [{"name": "chan1", "index": 0, "current_value": 1.0,
                            "min": 0.0, "max": 0.0, "avg": 0.0}]}
case("viewer.chop_older_long", "capture_op_viewer", {"operator_path": "/project1/wave1"},
     D(_LONG_CHOP), lacks="chop_numbers_of_all_samples", twin="viewer.chop_all_samples")
for _id, _chop in {
        "older_short": plus(_LONG_CHOP, num_samples=1000),
        "older_no_numbers": plus(_LONG_CHOP, channels=[{"name": "chan0", "error": "not cooked"}]),
        "all_samples": plus(_LONG_CHOP, min_max_avg_of="all 5,000 samples"),
        "first_samples": plus(_LONG_CHOP, channels=[plus(
            _LONG_CHOP["channels"][0], min_max_avg_of="the first 1,000 of 5,000 samples")])}.items():
    case(f"viewer.chop_{_id}", "capture_op_viewer", {"operator_path": "/project1/wave1"}, D(_chop))
case("viewer.two_phase", "capture_op_viewer", {"operator_path": "/project1/geo1"},
     D(VIEW_PRIME), D(VIEW_POP))
case("viewer.two_phase_warming", "capture_op_viewer",
     {"operator_path": "/project1/geo1", "format": "png", "quality": 0.3, "resolution": 800},
     D(VIEW_PRIME), D(WARMING), D(WARMING), D(without(VIEW_POP, "bounds", "num_points")))
case("viewer.two_phase_never_converges", "capture_op_viewer",
     {"operator_path": "/project1/geo1"},
     D(VIEW_PRIME), D(WARMING), D(WARMING), D(WARMING), D(WARMING), D(WARMING))
case("viewer.two_phase_last_try_answers", "capture_op_viewer",
     {"operator_path": "/project1/geo1"},
     D(without(VIEW_PRIME, "operator_path")), D(WARMING), D(WARMING), D(WARMING), D(WARMING),
     D(plus(VIEW_POP, bounds="not a dict")))
case("viewer.two_phase_no_primed_bytes", "capture_op_viewer",
     {"operator_path": "/project1/geo1"},
     D(without(VIEW_PRIME, "primed_bytes")), D(VIEW_POP))
case("viewer.pull_refused", "capture_op_viewer", {"operator_path": "/project1/geo1"},
     D(VIEW_PRIME), E("Viewer handle expired"))
case("viewer.pull_status", "capture_op_viewer", {"operator_path": "/project1/geo1"},
     D(VIEW_PRIME), H(500, "viewer crashed"))
case("viewer.pull_timeout", "capture_op_viewer", {"operator_path": "/project1/geo1"},
     D(VIEW_PRIME), X("ReadTimeout"))
case("viewer.older_top_no_original_size", "capture_op_viewer",
     {"operator_path": "/project1/noise1"},
     D(without(VIEW_TOP, "original_width", "original_height", "scaled",
               "requested_resolution")))
# An older component answers the viewer of a POP in its first reply: no second request.
case("viewer.older_one_reply", "capture_op_viewer", {"operator_path": "/project1/geo1"},
     D(without(VIEW_POP, "two_phase", "pulls", "pull_sizes")),
     lacks="two_phase_capture", twin="viewer.two_phase")


# =============================================================================
# get_glsl_status
# =============================================================================
GLSL_OK = {"node_path": "/project1/glsl1", "op_type": "glslTOP", "is_glsl": True, "ok": True,
           "compiled": True, "compile_failed": False, "compiler_errors": [], "errors": [],
           "warnings": []}
GLSL_FAILED = {
    "node_path": "/project1/glsl1", "op_type": "glslTOP", "is_glsl": True, "ok": False,
    "compile_failed": True,
    "compiler_errors": ["ERROR: 0:12: 'uTime' : undeclared identifier\nERROR: 0:12: '' : compilation terminated"],
    "errors": ["Compile Failed"], "warnings": ["Uniform uUnused is not used"],
    "shader_sources": [{"dat": "/project1/glsl1_pixel", "file": "shaders/pixel.glsl"},
                       {"dat_name": "glsl1_vertex"}, {}],
}
case("glsl.ok", "get_glsl_status", {"node_path": "/project1/glsl1"}, D(GLSL_OK))
case("glsl.failed", "get_glsl_status", {"node_path": "/project1/glsl1"}, D(GLSL_FAILED))
case("glsl.op_errors_only", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_OK, ok=False, errors=["Not enough inputs"],
            shader_sources=GLSL_FAILED["shader_sources"])))
case("glsl.many_lines", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_FAILED, compiler_errors=[f"ERROR: 0:{i}: line" for i in range(25)],
            warnings=[], errors=[])))
case("glsl.not_glsl", "get_glsl_status", {"node_path": "/project1/noise1"},
     D({"node_path": "/project1/noise1", "op_type": "noiseTOP", "is_glsl": False,
        "errors": ["x"], "warnings": []}))
case("glsl.not_glsl_bare", "get_glsl_status", {"node_path": "/project1/noise1"},
     D({"is_glsl": False}))
_FILE = "shaders/pixel.glsl"
case("glsl.file_all_ok", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": True, "compile_failed": False,
        "checked_ops": ["/project1/glsl1", "/project1/glsl2"],
        "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [GLSL_OK, plus(GLSL_OK, node_path="/project1/glsl2")]}))
# Ticket 165: with cooking off the Info DAT keeps the text of the last compile, so the
# component gives no "ok" and no "compiled" and names where cooking is off.
GLSL_COOKING_OFF = plus(GLSL_OK, ok=False, compiled=False, cooking_off="/project1")
case("glsl.cooking_off", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(GLSL_COOKING_OFF))
case("glsl.cooking_off_failed", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_COOKING_OFF, compile_failed=True, cooking_off="/project1/glsl1",
            compiler_errors=["ERROR: 0:3: 'x' : undeclared identifier"])))
case("glsl.file_cooking_off", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": False, "compile_failed": False,
        "checked_ops": ["/project1/glsl1"], "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [GLSL_COOKING_OFF]}))
case("glsl.file_failed", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": False, "compile_failed": True,
        "checked_ops": ["/project1/glsl1"], "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [GLSL_FAILED]}))
case("glsl.file_op_errors", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": False, "compile_failed": False,
        "checked_ops": ["/project1/glsl1"], "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [plus(GLSL_OK, ok=False, errors=["Not enough inputs"])]}))
case("glsl.file_older_no_verdict", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": False, "statuses": []}))
# Ticket 79: OK only when the Info DAT says the shader compiled. The measured reply
# (2025.33550, ticket 80): a GLSL POP whose Compute Shader DAT is not there has no
# error and no compile error, one warning, and an Info DAT with no compile result.
_NO_SHADER_WARNING = "Warning: Invalid path for node glsl1_compute (/project1/glsl1)"
GLSL_NO_SHADER = {
    "node_path": "/project1/glsl1", "op_type": "glslPOP", "is_glsl": True, "ok": False,
    "compiled": False, "compile_failed": False, "compiler_errors": [], "errors": [],
    "warnings": [_NO_SHADER_WARNING], "compiler_log": "",
    "shader_sources": [{"par": "computedat", "dat": None, "dat_name": "glsl1_compute",
                        "file": ""}],
    "shader_pars": ["computedat"], "unused_shader_pars": [],
}
_TOP_PARS = ["pixeldat", "vertexdat", "computedat"]
# What a GLSL status carries since MCP API 1.16.0 ("compiled", "shader_pars") and since
# 1.18.0 ("unused_shader_pars"): a reply from a component older than 1.16.0 has none.
_SINCE_1_16 = ("compiled", "shader_pars", "unused_shader_pars")
_PIXEL = {"par": "pixeldat", "dat": "/project1/glsl1_pixel", "dat_name": "glsl1_pixel",
          "file": "shaders/pixel.glsl"}
_COMPILED_LOG = ("Vertex Shader Compile Results:\nCompiled Successfully\n\n"
                 "Pixel Shader Compile Results:\nCompiled Successfully\n")
case("glsl.no_shader_dat_missing", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(GLSL_NO_SHADER))
case("glsl.no_shader_dat_empty", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_NO_SHADER, op_type="glslTOP", warnings=[], shader_pars=_TOP_PARS,
            shader_sources=[plus(_PIXEL, empty=True),
                            {"par": "computedat", "dat": "/project1/glsl1_compute",
                             "dat_name": "glsl1_compute", "file": "", "empty": True}])))
case("glsl.no_shader_none_set", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_NO_SHADER, warnings=[], shader_sources=[])))
case("glsl.no_shader_none_of_several_set", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_NO_SHADER, op_type="glslTOP", warnings=[], shader_sources=[],
            shader_pars=_TOP_PARS)))
# A GLSL Select POP: it has no shader DAT parameter at all.
case("glsl.no_shader_to_check", "get_glsl_status", {"node_path": "/project1/glslselect1"},
     D(plus(GLSL_NO_SHADER, node_path="/project1/glslselect1", op_type="glslselectPOP",
            warnings=[], shader_sources=[], shader_pars=[])))
case("glsl.no_compile_result", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_NO_SHADER, op_type="glslTOP", warnings=[], shader_sources=[_PIXEL],
            shader_pars=_TOP_PARS,
            compiler_log="Vertex Shader Compile Results:\n\nPixel Shader Compile Results:\n")))
case("glsl.no_compile_result_long_log", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_NO_SHADER, op_type="glslTOP", warnings=[], shader_sources=[_PIXEL],
            shader_pars=_TOP_PARS,
            compiler_log="\n".join(f"line {i}" for i in range(12)))))
case("glsl.compiled_but_a_dat_missing", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_NO_SHADER, op_type="glslMAT", compiled=True, compiler_log=_COMPILED_LOG,
            warnings=[], errors=["Invalid path for node glsl1_pixel"],
            shader_pars=["pdat", "vdat", "gdat"],
            shader_sources=[{"par": "vdat", "dat": "/project1/glsl1_vertex",
                             "dat_name": "glsl1_vertex", "file": ""},
                            {"par": "pdat", "dat": None, "dat_name": "glsl1_pixel",
                             "file": ""}])))
# A component older than 1.16.0 sends no "compiled": the client reads the Info DAT
# text the reply carries. The second reply is what 1.15.0 gives for the measured
# case: "ok" true.
case("glsl.older_ok_read_from_the_log", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(without(GLSL_OK, "compiled"), compiler_log=_COMPILED_LOG, shader_sources=[_PIXEL])),
     lacks="glsl_compiled", twin="glsl.ok")
case("glsl.older_no_shader_said_ok", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(without(GLSL_NO_SHADER, *_SINCE_1_16), ok=True)))
case("glsl.older_no_compile_result_said_ok", "get_glsl_status",
     {"node_path": "/project1/glsl1"},
     D(plus(without(GLSL_NO_SHADER, *_SINCE_1_16), ok=True, warnings=[],
            shader_sources=[_PIXEL])))
# No source and no "shader_pars": an older component read five parameter names, so the
# client does not say that no parameter names a DAT.
case("glsl.older_no_source_said_ok", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(without(GLSL_NO_SHADER, *_SINCE_1_16), ok=True, warnings=[],
            shader_sources=[])),
     lacks="glsl_empty_dat", twin="glsl.no_shader_none_set")
# Ticket 135: a GLSL TOP in pixel mode whose compute DAT was deleted. A component since
# MCP API 1.18.0 reads only the DATs of the stage in use and names the parameters it
# left out. An older one lists every DAT a parameter names: the client reads which
# stage was compiled from the Info DAT text.
_COMPUTE_GONE = {"par": "computedat", "dat": None, "dat_name": "glsl1_compute", "file": ""}
_PIXEL_ERROR_LOG = ("Vertex Shader Compile Results:\n\nCompiled Successfully\n\n=============\n"
                    "Pixel Shader Compile Results:\nERROR: /project1/glsl1_pixel:7: 'x' : "
                    "undeclared identifier\nERROR: 1 compilation errors.  No code generated.\n")
_PIXEL_ERRORS = ["ERROR: /project1/glsl1_pixel:7: 'x' : undeclared identifier",
                 "ERROR: 1 compilation errors.  No code generated."]
GLSL_STAGE = plus(GLSL_OK, compiler_log=_COMPILED_LOG, shader_sources=[_PIXEL],
                  shader_pars=["pixeldat", "vertexdat"], unused_shader_pars=["computedat"])
GLSL_STAGE_OLDER = plus(GLSL_OK, ok=False, compiler_log=_COMPILED_LOG,
                        shader_sources=[_PIXEL, _COMPUTE_GONE], shader_pars=_TOP_PARS)
case("glsl.stage_in_use", "get_glsl_status", {"node_path": "/project1/glsl1"}, D(GLSL_STAGE))
case("glsl.older_stage_not_in_use", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(GLSL_STAGE_OLDER), lacks="glsl_stage_in_use", twin="glsl.stage_in_use")
# The second half of finding 47: a compile error in the pixel shader, the compute DAT gone.
case("glsl.stage_in_use_failed", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_STAGE, ok=False, compiled=False, compile_failed=True,
            compiler_log=_PIXEL_ERROR_LOG, compiler_errors=_PIXEL_ERRORS)))
case("glsl.older_stage_not_in_use_failed", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_STAGE_OLDER, compiled=False, compile_failed=True,
            compiler_log=_PIXEL_ERROR_LOG, compiler_errors=_PIXEL_ERRORS)))
# The DAT of the stage in use is gone: a missing shader, from either component.
case("glsl.stage_in_use_dat_missing", "get_glsl_status", {"node_path": "/project1/glsl1"},
     D(plus(GLSL_STAGE, ok=False, compiled=False, compiler_log="Shader Compiling...",
            errors=["Error: A pixel shader must be specified. (/project1/glsl1)"],
            shader_sources=[plus(_PIXEL, dat=None, dat_name="glsl1_pixel", file="")])))
# An Info DAT text that names no stage says nothing about which one runs.
case("glsl.older_stage_not_named_by_the_log", "get_glsl_status",
     {"node_path": "/project1/glsl1"},
     D(plus(GLSL_STAGE_OLDER, compiled=False, compiler_log="Shader Compiling...")))
case("glsl.file_older_stage_not_in_use", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": False, "compiled": True, "compile_failed": False,
        "checked_ops": ["/project1/glsl1"], "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [GLSL_STAGE_OLDER]}))
# Ticket 183: the file asked about is the compute shader; the first TOP is in pixel mode
# and does not run it, the second is in compute mode and does.
_COMPUTE = {"par": "computedat", "dat": "/project1/glsl1_compute", "dat_name": "glsl1_compute",
            "file": "shaders/c.glsl"}
_COMPUTE_RUNS = plus(GLSL_OK, node_path="/project1/glsl2", shader_sources=[_COMPUTE],
                     shader_pars=["computedat"], unused_shader_pars=["pixeldat", "vertexdat"])
for _name, _statuses in (("only_idle", [GLSL_STAGE]), ("idle_and_run", [GLSL_STAGE, _COMPUTE_RUNS])):
    case(f"glsl.file_{_name}", "get_glsl_status", {"file_path": "shaders/c.glsl"},
         D({"file_path": "shaders/c.glsl", "ok": True, "compiled": True, "compile_failed": False,
            "checked_ops": [s["node_path"] for s in _statuses],
            "matched_dats": ["/project1/glsl1_compute"], "statuses": _statuses}))
case("glsl.file_not_compiled", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": False, "compiled": False, "compile_failed": False,
        "checked_ops": ["/project1/glsl1", "/project1/glsl2"],
        "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [plus(GLSL_OK, compiler_log=_COMPILED_LOG),
                     plus(GLSL_NO_SHADER, node_path="/project1/glsl2", op_type="glslTOP",
                          warnings=[], shader_sources=[plus(_PIXEL, empty=True)])]}))
case("glsl.file_older_no_shader_said_ok", "get_glsl_status", {"file_path": _FILE},
     D({"file_path": _FILE, "ok": True, "compile_failed": False,
        "checked_ops": ["/project1/glsl1"], "matched_dats": ["/project1/glsl1_pixel"],
        "statuses": [plus(without(GLSL_NO_SHADER, *_SINCE_1_16), ok=True)]}))
# ---- Measured on TouchDesigner 2025.33550, 23 December 2026 (ticket 79) --------------
# Not made up: what the component sent about GLSL operators of each family, compiled,
# with a shader DAT destroyed, with its text emptied, with the parameter cleared.
_MEASURED = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "glsl_status_measured"
     / "replies_2025_33550.json").read_text(encoding="utf-8"))
for _name, _reply in _MEASURED["mcp_api_1_16_0"].items():
    case(f"glsl.measured_{_name}", "get_glsl_status",
         {"node_path": _reply["node_path"]}, D(_reply))
for _name, _reply in _MEASURED["mcp_api_1_16_0_file_path"].items():
    case(f"glsl.measured_file_{_name}", "get_glsl_status",
         {"file_path": _reply["file_path"]}, D(_reply))
# Ticket 135's live run: the DAT of the stage that does not run destroyed or emptied, a
# GLSL COMP, and a GLSL MAT whose stages compile and whose link fails.
for _name, _reply in _MEASURED["mcp_api_1_18_0"].items():
    case(f"glsl.measured_1_18_{_name}", "get_glsl_status",
         {"node_path": _reply["node_path"]}, D(_reply))
# The same operators as the installed MCP API 1.15.0 component answered about them.
# Ticket 165: a varying with another type in each stage. A component since MCP API 1.19.0
# keeps the lines after the error that name it; an older one sends the first line, and
# the client takes the others from the Info DAT text beside it.
GLSL_LINES_OLDER = _MEASURED["mcp_api_1_18_0"]["mat_link_types_differ"]
GLSL_LINES = plus(GLSL_LINES_OLDER, compiler_errors=[
    GLSL_LINES_OLDER["compiler_errors"][0]
    + '\nvertex stage: " vec2 vTdb"\nfragment stage: " vec4 vTdb"'])
case("glsl.error_lines", "get_glsl_status", {"node_path": GLSL_LINES["node_path"]},
     D(GLSL_LINES))
case("glsl.older_error_lines", "get_glsl_status", {"node_path": GLSL_LINES["node_path"]},
     D(GLSL_LINES_OLDER), lacks="glsl_error_lines", twin="glsl.error_lines")
for _name, _reply in _MEASURED["mcp_api_1_15_0"].items():
    case(f"glsl.measured_older_{_name}", "get_glsl_status",
         {"node_path": _reply["node_path"]}, D(_reply))
case("glsl.both_arguments", "get_glsl_status",
     {"node_path": "/project1/glsl1", "file_path": _FILE}, D(GLSL_OK))
case("glsl.neither_argument", "get_glsl_status", {})
case("glsl.empty_arguments", "get_glsl_status", {"node_path": "", "file_path": None})


# =============================================================================
# get_td_info
# =============================================================================
TD_INFO = {
    "server": "TouchDesigner", "version": "2025.33550", "osName": "Windows", "osVersion": "11",
    "mcpApiVersion": "1.15.0",
    "project": {"folder": "D:/work/show", "name": "show.12.toe", "saveNumber": 12,
                "saveVersion": "2025", "saveBuild": "33550", "saveTime": "2026-12-01 10:00",
                "modified": True, "api_dirty_since_snapshot": True},
    "timeline": {"frame": 1234.0, "rate": 60.0, "playing": True, "cookRate": 60.0},
    "followAgent": "off",
    "restorePoint": {"status": "ok", "detail": "D:/work/show/Backup/show.12.toe"},
}
case("info.current", "get_td_info", {}, D(TD_INFO))
case("info.follow_on_paused", "get_td_info", {},
     D(plus(TD_INFO, followAgent="on",
            timeline={"frame": "n/a", "rate": "n/a", "playing": False, "cookRate": "n/a"},
            restorePoint={"status": "not_run"})))
case("info.restore_point_skipped", "get_td_info", {},
     D(plus(TD_INFO, restorePoint={"status": "skipped"},
            project={"folder": None, "name": None, "saveNumber": None, "modified": None})))
case("info.restore_point_unavailable", "get_td_info", {},
     D(plus(TD_INFO, restorePoint={"status": "unavailable", "detail": "copy failed"},
            project={"folder": "D:/work", "name": "a.toe", "saveNumber": None,
                     "saveBuild": "33550", "modified": False},
            timeline={"frame": None, "rate": None, "playing": None, "cookRate": None})))
case("info.project_withheld", "get_td_info", {},
     D(plus(TD_INFO, project={"withheld": "no token"}, timeline=None, restorePoint={})))
case("info.bare", "get_td_info", {}, D({"server": "TouchDesigner"}))
# Two programs listen on the port (ticket 318).
case("info.two_touchdesigners", "get_td_info", {}, D(TD_INFO),
     listeners=["TouchDesigner.exe", "TouchDesigner.exe"])
case("info.another_program_on_the_port", "get_td_info", {}, D(TD_INFO),
     listeners=["TouchDesigner.exe", "python.exe"])
case("info.older_no_project", "get_td_info", {}, D(without(TD_INFO, "project")),
     lacks="project_block", twin="info.current")
case("info.older_no_follow", "get_td_info", {}, D(without(TD_INFO, "followAgent")),
     lacks="follow_agent", twin="info.current")
case("info.older_no_toggle", "get_td_info", {}, D(plus(TD_INFO, followAgent="absent")),
     lacks="follow_agent_toggle", twin="info.current")
case("info.older_no_timeline", "get_td_info", {}, D(without(TD_INFO, "timeline")),
     lacks="timeline", twin="info.current")
case("info.as_1_4_1", "get_td_info", {},
     D(without(plus(TD_INFO, mcpApiVersion="1.4.1"), "project", "timeline", "followAgent",
               "restorePoint")))


# =============================================================================
# get_td_nodes
# =============================================================================
NODES = {
    "nodes": [
        {"name": "noise1", "opType": "noiseTOP", "path": "/project1/noise1", "inputs": []},
        {"name": "comp1", "opType": "baseCOMP", "path": "/project1/comp1",
         "inputs": [{"input": 0, "from": "/project1/noise1", "output": 0},
                    {"input": 1, "from": "/other/src", "output": 2},
                    {"input": 2, "from": "/project1/level1", "output": 1, "kind": "comp"},
                    "not a wire", {"input": 3}]},
        {"name": "odd1", "path": "/project1/odd1"},
    ],
    "returnedCount": 3, "totalCount": 3, "truncated": False,
}
case("nodes.listed", "get_td_nodes", {"parent_path": "/project1"}, D(NODES))
case("nodes.truncated", "get_td_nodes", {"parent_path": "/project1", "limit": 3},
     D(plus(NODES, totalCount=250, truncated=True)))
case("nodes.pattern_and_properties_sent", "get_td_nodes",
     {"parent_path": "/project1", "pattern": "noise*", "include_properties": True, "limit": 50},
     D(NODES))
case("nodes.falsy_not_sent", "get_td_nodes",
     {"parent_path": "/project1", "pattern": "", "include_properties": False, "limit": 0,
      "op_type": "", "family": None}, D(NODES))
case("nodes.empty", "get_td_nodes", {"parent_path": "/project1/empty"},
     D({"nodes": [], "returnedCount": 0, "totalCount": 0, "truncated": False}))
case("nodes.filtered_type", "get_td_nodes", {"parent_path": "/project1", "op_type": "noiseTOP"},
     D(plus(NODES, nodes=NODES["nodes"][:1], returnedCount=1, totalCount=1,
            filter={"type": "noiseTOP", "family": None})))
case("nodes.filtered_both_left_out", "get_td_nodes",
     {"parent_path": "/project1", "op_type": "noiseTOP", "family": "TOP", "limit": 1,
      "pattern": "*"},
     D(plus(NODES, nodes=NODES["nodes"][:1], returnedCount=1, totalCount=4, truncated=True,
            leftOut=3, filter={"type": "noiseTOP", "family": "TOP"})))
case("nodes.filtered_family_no_left_out_field", "get_td_nodes",
     {"parent_path": "/project1", "family": "TOP"},
     D(plus(NODES, nodes=NODES["nodes"][:1], returnedCount=1, totalCount=2,
            filter={"family": "TOP"})))
case("nodes.older_ignores_filter", "get_td_nodes", {"parent_path": "/project1", "family": "TOP"},
     D(NODES), lacks="node_filter", twin="nodes.filtered_family_no_left_out_field")
case("nodes.older_no_counts_no_inputs", "get_td_nodes", {"parent_path": "/project1"},
     D({"nodes": [without(n, "inputs") for n in NODES["nodes"]]}),
     lacks="node_counts", twin="nodes.listed")
# The twin says 250 children where the list holds 3: the counts are the reply's.
case("nodes.older_no_counts_long_list", "get_td_nodes", {"parent_path": "/project1", "limit": 3},
     D({"nodes": [without(n, "inputs") for n in NODES["nodes"]]}),
     lacks="node_counts", twin="nodes.truncated")
case("nodes.older_no_inputs", "get_td_nodes", {"parent_path": "/project1"},
     D(plus(NODES, nodes=[without(n, "inputs") for n in NODES["nodes"]])),
     lacks="node_inputs", twin="nodes.listed")


# =============================================================================
# get_td_node_parameters
# =============================================================================
PARAMETERS = {
    "path": "/project1/noise1", "name": "noise1", "opType": "noiseTOP",
    "properties": {"seed": 1, "period": 4.0, "type": "sparse", "tx": 0.0, "ty": 0.0,
                   "resolutionw": 1280},
    "_expressions": {"tx": {"mode": "expression", "expr": "absTime.seconds"},
                     "ty": {"mode": "export", "exportOP": "/project1/lfo1",
                            "exportSource": "chan1"}},
    "parameterCount": 6, "returnedCount": 6, "offset": 0, "truncated": False,
}
case("parameters.all", "get_td_node_parameters", {"node_path": "/project1/noise1"},
     D(PARAMETERS))
case("parameters.paged_by_server", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "pattern": "t* res*", "limit": 2, "offset": 1},
     D(plus(PARAMETERS, properties={"ty": 0.0, "resolutionw": 1280},
            _expressions={"ty": PARAMETERS["_expressions"]["ty"]}, parameterCount=3,
            returnedCount=2, offset=1, truncated=True, nextOffset=3, pattern="t* res*")))
case("parameters.whole_number_floats", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "limit": 5.0, "offset": 0.0}, D(PARAMETERS))
case("parameters.none_given", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "pattern": None, "limit": None, "offset": None},
     D(PARAMETERS))
for _name, _args in (("limit_bool", {"limit": True}), ("limit_fraction", {"limit": 2.5}),
                     ("limit_zero", {"limit": 0}), ("limit_text", {"limit": "3"}),
                     ("offset_negative", {"offset": -1}), ("offset_fraction", {"offset": 0.5}),
                     ("both_bad", {"limit": 0, "offset": -1})):
    case(f"parameters.refused_{_name}", "get_td_node_parameters",
         {"node_path": "/project1/noise1", **_args})
_OLD_PARAMETERS = without(PARAMETERS, "parameterCount", "returnedCount", "offset", "truncated")
case("parameters.older_everything", "get_td_node_parameters", {"node_path": "/project1/noise1"},
     D(_OLD_PARAMETERS), lacks="parameter_paging", twin="parameters.all")
case("parameters.older_paged_here", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "pattern": "t*, res*", "limit": 2, "offset": 1},
     D(_OLD_PARAMETERS))
case("parameters.older_limit_only", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "limit": 2}, D(_OLD_PARAMETERS))
case("parameters.older_pattern_matches_nothing", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "pattern": "zz*"}, D(_OLD_PARAMETERS))
case("parameters.long_values_shortened", "get_td_node_parameters",
     {"node_path": "/project1/text1"},
     D(plus(PARAMETERS, properties={"text": "t" * 2500, "seed": 1},
            _expressions={"seed": {"mode": "expression", "expr": "e" * 2500}, "text": "odd"},
            parameterCount=2, returnedCount=2)))
_MANY = {f"par{i:02d}": i for i in range(40)}
case("parameters.cut_by_size", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "offset": 10},
     D(plus(PARAMETERS, properties=_MANY, _expressions={"par01": {"expr": "1"},
                                                        "par39": {"expr": "2"}},
            parameterCount=200, returnedCount=40, offset=10, pattern="par*")),
     answer_max_bytes=SMALL)
case("parameters.first_entry_too_large", "get_td_node_parameters",
     {"node_path": "/project1/noise1"},
     D(plus(PARAMETERS, properties={"big": ["v" * 300] * 5, **_MANY},
            _expressions={"big": {"expr": "b" * 900}}, parameterCount=41, returnedCount=41)),
     answer_max_bytes=SMALL)
case("parameters.limit_smaller_than_one_entry", "get_td_node_parameters",
     {"node_path": "/project1/noise1", "offset": 3},
     D(plus(PARAMETERS, properties={"big": ["v" * 300] * 5, "seed": 1, "period": 2},
            _expressions={"big": {"expr": "b" * 900}}, parameterCount=9, returnedCount=3,
            offset=3)),
     answer_max_bytes=1100)
case("parameters.stand_in_makes_all_fit", "get_td_node_parameters",
     {"node_path": "/project1/noise1"},
     D(plus(PARAMETERS, properties={"big": ["v" * 300] * 3, "seed": 1}, _expressions=None,
            parameterCount=2, returnedCount=2)),
     answer_max_bytes=SMALL)
case("parameters.properties_not_an_object", "get_td_node_parameters",
     {"node_path": "/project1/noise1"}, D({"path": "/project1/noise1", "properties": None}))
case("parameters.data_is_a_list", "get_td_node_parameters",
     {"node_path": "/project1/noise1"}, D(["unexpected"]))


# =============================================================================
# create_td_node
# =============================================================================
CREATED = plus(EDIT, name="noise1", type="noiseTOP", path="/project1/noise1", nodeX=200,
               nodeY=-100, placed=True, nameChecked=True, dockedPlaces=[])
_CREATE = {"parent_path": "/project1", "node_type": "noiseTOP"}

case("create.placed", "create_td_node", {**_CREATE, "node_name": "noise1", "nodeX": 200,
                                         "nodeY": -100}, D(CREATED))
case("create.no_name_no_position", "create_td_node", _CREATE,
     D(plus(CREATED, placed=False, nodeX=0, nodeY=0)))
case("create.position_not_applied", "create_td_node", {**_CREATE, "nodeX": 5.0, "nodeY": 7},
     D(plus(CREATED, placed=False, nodeX=0, nodeY=0)))
case("create.parameters_set", "create_td_node",
     {**_CREATE, "node_name": "noise1", "parameters": {"seed": 3, "period": 2}},
     D(plus(CREATED, placed=False, parameters={"set": ["seed", "period"], "failed": [],
                                              "readBackChecked": True, **MENU, "readBackDiffers": {}})))
case("create.one_parameter_set", "create_td_node",
     {**_CREATE, "parameters": {"seed": 3}},
     D(plus(CREATED, parameters={"set": ["seed"], "failed": [], "readBackChecked": True, **MENU,
                                 "readBackDiffers": {}})))
case("create.parameters_read_back_differs", "create_td_node",
     {**_CREATE, "parameters": {"type": "Sparse", "seed": 3}},
     D(plus(CREATED, parameters={"set": ["type", "seed"], "failed": [],
                                 "readBackChecked": True, **MENU,
                                 "readBackDiffers": {"type": "sparse"}})))
case("create.parameters_failed", "create_td_node",
     {**_CREATE, "parameters": {"seed": 3, "nope": 1, "bad": 2}},
     D(plus(CREATED, parameters={
         "set": ["seed"], "readBackChecked": True, **MENU, "readBackDiffers": {},
         "failed": [{"name": "nope", "reason": "no such parameter"},
                    {"name": "bad", "reason": "read-only"}, "odd entry"]})))
case("create.one_parameter_failed_none_set", "create_td_node",
     {**_CREATE, "parameters": {"nope": 1}},
     D(plus(CREATED, parameters={"set": [], "readBackChecked": False, **MENU,
                                 "failed": [{"name": "nope", "reason": "no such parameter"}]})))
_CREATE_GLSL = {"parent_path": "/project1", "node_type": "glslTOP", "node_name": "glsl1",
                "nodeX": 0, "nodeY": 0, "parameters": {"outputresolution": "custom"}}
_CREATED_GLSL = plus(
    CREATED, name="glsl1", type="glslTOP", path="/project1/glsl1", nodeX=0, nodeY=0,
    parameters={"set": ["outputresolution"], "failed": [], "readBackChecked": True, **MENU,
                "readBackDiffers": {}},
    glsl_sidecars={"docked": [{"name": "glsl1_pixel", "type": "textDAT"},
                              {"name": "glsl1_info", "type": "infoDAT"}, {}],
                   "shader_source_pars": {"pixeldat": "glsl1_pixel"}},
    dockedPlaces=[{"name": f"glsl1_{role}", "type": kind, "nodeX": 160 * i, "nodeY": -120,
                   "w": 130, "h": 90, "shown": role != "compute"}
                  for i, (role, kind) in enumerate((("pixel", "textDAT"), ("info", "infoDAT"),
                                                    ("compute", "textDAT")))],
    glslStatus={"checked_node": "/project1/glsl1", "is_glsl": True,
                "compiled": True, "compile_failed": False})
case("create.glsl_sidecars_ok", "create_td_node", _CREATE_GLSL, D(_CREATED_GLSL))
case("create.older_no_glsl_sidecars", "create_td_node", _CREATE_GLSL,
     D(without(_CREATED_GLSL, "glsl_sidecars")),
     lacks="glsl_sidecars", twin="create.glsl_sidecars_ok")
case("create.older_docked_places", "create_td_node", _CREATE_GLSL,
     D(without(_CREATED_GLSL, "dockedPlaces")),
     lacks="docked_places", twin="create.glsl_sidecars_ok")
case("create.older_no_glsl_receipt", "create_td_node", _CREATE_GLSL,
     D(without(_CREATED_GLSL, "glslStatus")),
     lacks="glsl_receipt_on_create", twin="create.glsl_sidecars_ok")
case("create.glsl_no_shader", "create_td_node",
     {"parent_path": "/project1", "node_type": "glslPOP", "node_name": "glsl1", "nodeX": 0,
      "nodeY": 0, "parameters": {"computedat": "glsl1_compute"}},
     D(plus(CREATED, name="glsl1", type="glslPOP", path="/project1/glsl1", nodeX=0, nodeY=0,
            parameters={"set": ["computedat"], "failed": [], "readBackChecked": True, **MENU,
                        "readBackDiffers": {}},
            glsl_sidecars={"docked": [], "shader_source_pars": {"computedat": "glsl1_compute"}},
            glslStatus={"checked_node": "/project1/glsl1", "is_glsl": True, "ok": False,
                        "compiled": False, "compile_failed": False, "compiler_errors": [],
                        "warnings": [_NO_SHADER_WARNING],
                        "shader_sources": GLSL_NO_SHADER["shader_sources"],
                        "shader_pars": ["computedat"]})))
case("create.glsl_compile_failed", "create_td_node",
     {"parent_path": "/project1", "node_type": "glslPOP", "node_name": "glsl1",
      "parameters": {"outputattrs": "Pos Colour"}},
     D(plus(CREATED, name="glsl1", type="glslPOP", path="/project1/glsl1",
            parameters={"set": ["outputattrs"], "failed": [], "readBackChecked": True, **MENU,
                        "readBackDiffers": {}},
            glsl_sidecars={"docked": [], "shader_source_pars": {}},
            glslStatus={"checked_node": "/project1/glsl1", "is_glsl": True,
                        "compile_failed": True,
                        "compiler_errors": [f"ERROR: line {i}" for i in range(12)],
                        "warnings": ["w1\nsecond line"],
                        "shader_sources": [{"dat": "glsl1_compute", "file": ""}],
                        "missing_output_attributes": {"names": ["Colour"],
                                                      "attrclass": "point",
                                                      "present": ["P", "Color"]}})))
case("create.follow_moved", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(plus(CREATED, follow=FOLLOW_MOVED)))
case("create.restore_point_skipped", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(plus(CREATED, restorePoint={"status": "skipped"})))
case("create.restore_point_unavailable", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(plus(CREATED, restorePoint={"status": "unavailable", "detail": "disk full"})))
# An older component sends no "follow" and no "restorePoint". Without "follow" its
# reply is the one a current component sends while Follow Agent is off.
case("create.older_no_follow_note", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(CREATED), lacks="follow_note", twin="create.follow_moved")
case("create.older_no_restore_point", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(without(CREATED, "restorePoint")),
     lacks="restore_point", twin="create.restore_point_skipped")
case("create.name_cleaned", "create_td_node", {**_CREATE, "node_name": "noise 1"},
     D(plus(CREATED, name="noise_1", path="/project1/noise_1")))
case("create.alias_name_and_properties", "create_td_node",
     {**_CREATE, "name": "noise1", "properties": {"seed": 3}},
     D(plus(CREATED, parameters={"set": ["seed"], "failed": [], "readBackChecked": True, **MENU,
                                 "readBackDiffers": {}})))
case("create.alias_same_value_twice", "create_td_node",
     {**_CREATE, "name": "noise1", "node_name": "noise1"}, D(CREATED))
case("create.alias_conflict", "create_td_node",
     {**_CREATE, "name": "a", "node_name": "b"})
case("create.hint_position", "create_td_node", {**_CREATE, "position": [1, 2]})
case("create.unknown_near_name", "create_td_node", {**_CREATE, "nodex": 5, "Parameters": {}})
for _name, _args in (("x_fraction", {"nodeX": 1.5}), ("y_bool", {"nodeY": True}),
                     ("x_text", {"nodeX": "3"}), ("parameters_list", {"parameters": [1]}),
                     ("parameters_text", {"parameters": "seed=3"}),
                     ("x_and_parameters", {"nodeX": 0.5, "parameters": 3})):
    case(f"create.refused_{_name}", "create_td_node", {**_CREATE, **_args})
case("create.refused_illegal_name", "create_td_node", {**_CREATE, "node_name": "noise 1"},
     E("The name 'noise 1' is not a legal node name; nothing was created. Use 'noise_1'.",
       legalName="noise_1", existing=None))
case("create.refused_taken_name", "create_td_node", {**_CREATE, "node_name": "noise1"},
     E("A node named noise1 (noiseTOP) is already at /project1/noise1; nothing was created."))
case("create.older_no_position_asked", "create_td_node",
     {**_CREATE, "node_name": "noise1", "nodeX": 200, "nodeY": -100},
     D(without(CREATED, "nodeX", "nodeY", "placed")),
     lacks="create_position_asked", twin="create.placed",
     context={"how": "place(op('/project1/noise1'), x, y) in execute_python_script"})
case("create.older_no_position_not_asked", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(without(CREATED, "nodeX", "nodeY", "placed")),
     lacks="create_position", twin="create.no_name_no_position",
     context={"how": "place(op('/project1/noise1'), x, y) in execute_python_script"})
case("create.older_no_position_only_parameters_asked", "create_td_node",
     {**_CREATE, "node_name": "noise1", "parameters": {"seed": 3}},
     D(plus(without(CREATED, "nodeX", "nodeY", "placed"),
            parameters={"set": ["seed"], "failed": [], "readBackChecked": True, **MENU,
                        "readBackDiffers": {}})),
     lacks="create_position", twin="create.one_parameter_set",
     context={"how": "place(op('/project1/noise1'), x, y) in execute_python_script"})
case("create.older_numbered_name", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(plus(without(CREATED, "nameChecked"), name="noise2", path="/project1/noise2")),
     lacks="taken_name_refused", twin="create.placed",
     context={"asked": "noise1", "got": "noise2"})
case("create.older_no_parameter_report", "create_td_node",
     {**_CREATE, "node_name": "noise1", "parameters": {"seed": 3}},
     D(CREATED), lacks="create_parameter_report", twin="create.parameters_set",
     context={"path": "/project1/noise1"})
case("create.older_report_without_read_back_count", "create_td_node",
     {**_CREATE, "node_name": "noise1", "parameters": {"seed": 3, "period": 1}},
     D(plus(CREATED, parameters={"set": ["seed", "period"], "failed": [], **MENU})),
     lacks="create_read_back_count", twin="create.parameters_set")
case("create.older_no_undo", "create_td_node", {**_CREATE, "node_name": "noise1"},
     D(without(CREATED, "undo")), lacks="undo_steps", twin="create.placed")
case("create.as_1_4_1", "create_td_node",
     {**_CREATE, "node_name": "noise1", "nodeX": 200, "nodeY": -100,
      "parameters": {"seed": 3}},
     D({"name": "noise2", "type": "noiseTOP", "path": "/project1/noise2"}))
case("create.bare_answer", "create_td_node", _CREATE, D({"id": 17}))
# Menu values (ticket 108, MCP API 1.17.0): the same check as update_td_node_parameters.
_CREATE_LFO = {"parent_path": "/project1", "node_type": "lfoCHOP", "node_name": "lfo1",
               "nodeX": 200, "nodeY": -100}
_CREATED_LFO = plus(CREATED, name="lfo1", type="lfoCHOP", path="/project1/lfo1")
_LFO_REPORT = {"set": ["wavetype"], "failed": [], "readBackChecked": True, **MENU,
               "readBackDiffers": {}}
case("create.menu_word_listed", "create_td_node",
     {**_CREATE_LFO, "parameters": {"wavetype": "tri"}},
     D(plus(_CREATED_LFO, parameters=plus(_LFO_REPORT, menuChecked=1))))
case("create.menu_repaired", "create_td_node",
     {**_CREATE_LFO, "parameters": {"wavetype": "Triangle", "seed": 2}},
     D(plus(_CREATED_LFO, parameters=plus(
         _LFO_REPORT, set=["wavetype", "seed"], menuChecked=1,
         menuRepaired={"wavetype": _repaired(_WAVETYPE, "Triangle")}))))
case("create.menu_value_refused", "create_td_node",
     {**_CREATE_LFO, "parameters": {"seed": 2, "wavetype": "cpr"}},
     D(plus(_CREATED_LFO, parameters=plus(
         _LFO_REPORT, set=["seed"],
         failed=[{"name": "wavetype", "reason": _NO_WORD}]))))
case("create.menu_raw_and_hints", "create_td_node",
     {"parent_path": "/project1", "node_type": "renderTOP", "node_name": "render1",
      "nodeX": 200, "nodeY": -100,
      "parameters": {"antialias": "aa16mid", "channel": {"raw": "anything"}, "seed": 2}},
     D(plus(CREATED, name="render1", type="renderTOP", path="/project1/render1",
            parameters=plus(_LFO_REPORT, set=["antialias", "channel", "seed"], menuChecked=1,
                            menuRepaired={"antialias": {"asked": "aa16mid", "written": "aa8",
                                                        "by": MENU_RULE.OLD_WORD}}))),
     menu_hints={"rendertop": {"old": {"antialias": {"aa16mid": "aa8"}}},
                 "lookuptop": {"any": ["channel"]}})
case("create.older_no_menu_check", "create_td_node",
     {**_CREATE_LFO, "parameters": {"wavetype": "tri"}},
     D(plus(_CREATED_LFO, parameters=without(_LFO_REPORT, *MENU))),
     lacks="menu_check", twin="create.menu_word_listed")
case("create.older_no_menu_check_no_word_written", "create_td_node",
     {**_CREATE_LFO, "parameters": {"amp": 0.5}},
     D(plus(_CREATED_LFO, parameters=without(plus(_LFO_REPORT, set=["amp"]), *MENU))))
case("create.older_menu_rule", "create_td_node",
     {**_CREATE_LFO, "parameters": {"wavetype": "tri"}},
     D(plus(_CREATED_LFO, parameters=plus(_LFO_REPORT, menuChecked=1,
                                          menuRule=MENU["menuRule"] - 1))))


case("create.wrong_object_not_sent", "create_td_node",
     {"parent_path": "/project1", "node_type": "levelTOP",
      "parameters": {"opacity": {"mode": "expression", "expression": "me.time.frame"}}})


# =============================================================================
# update_td_node_parameters
# =============================================================================
UPDATED = plus(EDIT, updated=["seed", "period"], failed=[], readBackChecked=True,
               readBackDiffers={}, **MENU)
_UPDATE = {"node_path": "/project1/noise1", "properties": {"seed": 2, "period": 4}}

case("update.read_back_as_asked", "update_td_node_parameters", _UPDATE, D(UPDATED))
case("update.read_back_differs", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": {"type": "Sparse", "seed": 99999}},
     D(plus(UPDATED, updated=["type", "seed"],
            readBackDiffers={"type": "sparse", "seed": 1000})))
case("update.many_differ", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": {f"p{i}": i for i in range(25)}},
     D(plus(UPDATED, updated=[f"p{i}" for i in range(25)],
            readBackDiffers={f"p{i}": i + 1 for i in range(25)})))
case("update.nothing_checked", "update_td_node_parameters", _UPDATE,
     D(plus(UPDATED, updated=[], readBackChecked=False)))
case("update.partly_done", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": {"seed": 2, "nope": 1, "bad": 3}},
     D(plus(UPDATED, updated=["seed"],
            failed=[{"name": "nope", "reason": "no such parameter"}, "bad"])))
case("update.partly_done_differs", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": {"type": "Sparse", "nope": 1}},
     D(plus(UPDATED, updated=["type"], failed=[{"name": "nope", "reason": "no such parameter"}],
            readBackDiffers={"type": "sparse"})))
_EDIT_SHADER_TEXT = {"node_path": "/project1/glsl1_pixel",
                     "properties": {"text": "void main(){}"}}
_RECEIPT_OK = {"checked_node": "/project1/glsl1", "is_glsl": True,
               "compiled": True, "compile_failed": False,
               "missing_output_attributes": {"names": ["Colour"], "present": []}}
case("update.glsl_ok", "update_td_node_parameters", _EDIT_SHADER_TEXT,
     D(plus(UPDATED, updated=["text"], glslStatus=_RECEIPT_OK)))
case("update.older_no_glsl_receipt", "update_td_node_parameters", _EDIT_SHADER_TEXT,
     D(plus(UPDATED, updated=["text"])),
     lacks="glsl_receipt", twin="update.glsl_ok")
case("update.older_no_missing_output_attributes", "update_td_node_parameters",
     _EDIT_SHADER_TEXT,
     D(plus(UPDATED, updated=["text"],
            glslStatus=without(_RECEIPT_OK, "missing_output_attributes"))),
     lacks="missing_output_attributes", twin="update.glsl_ok")
_RECEIPT = {"checked_node": "/project1/glsl1", "op_type": "glslPOP", "is_glsl": True,
            "ok": False, "compiled": False, "compile_failed": False, "compiler_errors": [],
            "warnings": [], "shader_sources": [], "shader_pars": ["computedat"],
            "unused_shader_pars": []}
_EDIT_SHADER = {"node_path": "/project1/glsl1", "properties": {"computedat": "glsl1_compute"}}
case("update.glsl_no_shader", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"],
            glslStatus=plus(_RECEIPT, warnings=[_NO_SHADER_WARNING],
                            shader_sources=GLSL_NO_SHADER["shader_sources"]))))
case("update.glsl_no_shader_empty_dat", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"],
            glslStatus=plus(_RECEIPT, shader_sources=[plus(_PIXEL, empty=True)],
                            missing_output_attributes={"names": ["Colour"], "present": []}))))
case("update.glsl_no_shader_none_set", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"], glslStatus=_RECEIPT)))
case("update.glsl_no_shader_none_of_several_set", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"], glslStatus=plus(_RECEIPT, shader_pars=_TOP_PARS))))
case("update.glsl_no_shader_to_check", "update_td_node_parameters",
     {"node_path": "/project1/glslselect1", "properties": {"pop": "glsladv1"}},
     D(plus(UPDATED, updated=["pop"],
            glslStatus=plus(_RECEIPT, checked_node="/project1/glslselect1",
                            op_type="glslselectPOP", shader_pars=[]))))
case("update.glsl_no_compile_result", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"],
            glslStatus=plus(_RECEIPT, shader_sources=[_PIXEL]))))
case("update.glsl_compiled_op_has_errors", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"],
            glslStatus=plus(_RECEIPT, compiled=True, shader_sources=[_PIXEL]))))


def _receipt_of(status: dict) -> dict:
    """The receipt the component makes of a status (``receipt_for_mutation``)."""
    return {"checked_node": status["node_path"], "op_type": status["op_type"],
            "is_glsl": status["is_glsl"], "ok": status["ok"],
            "compiled": status["compiled"], "compile_failed": status["compile_failed"],
            "compiler_errors": status["compiler_errors"][:20],
            "warnings": status["warnings"][:20],
            "shader_sources": status["shader_sources"],
            "shader_pars": status["shader_pars"],
            **({"unused_shader_pars": status["unused_shader_pars"]}
               if "unused_shader_pars" in status else {}),
            **({"cooking_off": status["cooking_off"]} if "cooking_off" in status else {})}


# Receipts made of the measured statuses: the edit is a made-up one on that operator.
for _name in ("top_dat_missing", "top_dat_emptied", "pop_dat_emptied", "mat_dat_emptied",
              "multi_syntax_error", "top_compiled"):
    _status = _MEASURED["mcp_api_1_16_0"][_name]
    case(f"update.measured_{_name}", "update_td_node_parameters",
         {"node_path": _status["node_path"], "properties": {"seed": 2}},
         D(plus(UPDATED, updated=["seed"], glslStatus=_receipt_of(_status))))
# Ticket 165: a receipt carries no Info DAT text, so for a component older than 1.19.0 the
# client cannot add the lines after the error and says which tool shows them.
_EDIT_MAT = {"node_path": GLSL_LINES["node_path"], "properties": {"dodeform": True}}
case("update.glsl_error_lines", "update_td_node_parameters", _EDIT_MAT,
     D(plus(UPDATED, updated=["dodeform"], glslStatus=_receipt_of(GLSL_LINES))))
case("update.older_glsl_error_lines", "update_td_node_parameters", _EDIT_MAT,
     D(plus(UPDATED, updated=["dodeform"], glslStatus=_receipt_of(GLSL_LINES_OLDER))),
     lacks="glsl_receipt_error_lines", twin="update.glsl_error_lines")
_RECEIPT_COOKING_OFF = _receipt_of(plus(
    GLSL_COOKING_OFF, shader_pars=["pixeldat"],
    shader_sources=[{"par": "pixeldat", "dat": "/project1/glsl1_pixel", "file": ""}]))
case("update.glsl_cooking_off", "update_td_node_parameters", _EDIT_SHADER_TEXT,
     D(plus(UPDATED, updated=["text"], glslStatus=_RECEIPT_COOKING_OFF)))
case("update.glsl_cooking_off_failed", "update_td_node_parameters", _EDIT_SHADER_TEXT,
     D(plus(UPDATED, updated=["text"], glslStatus=plus(
         _RECEIPT_COOKING_OFF, compile_failed=True, compiler_errors=[
             "ERROR: 0:3: 'x' : undeclared identifier\nvertex stage: \" vec2 v\""]))))
# Ticket 135: the receipt for a GLSL TOP in pixel mode whose compute DAT is gone. A
# receipt carries no Info DAT text, so for a component older than 1.18.0 the client
# cannot tell which stage runs: it says so beside the DAT the component named.
_EDIT_TOP = {"node_path": "/project1/glsl1", "properties": {"resolutionw": 640}}
case("update.glsl_stage_in_use", "update_td_node_parameters", _EDIT_TOP,
     D(plus(UPDATED, updated=["resolutionw"],
            glslStatus=_receipt_of(GLSL_STAGE))))
case("update.glsl_edit_of_the_stage_not_in_use", "update_td_node_parameters",
     {"node_path": "/project1/glsl1_compute", "properties": {"text": "void main(){}"}},
     D(plus(UPDATED, updated=["text"], glslStatus=_receipt_of(GLSL_STAGE))))
case("update.older_glsl_stage_not_in_use", "update_td_node_parameters", _EDIT_TOP,
     D(plus(UPDATED, updated=["resolutionw"], glslStatus=_receipt_of(GLSL_STAGE_OLDER))),
     lacks="glsl_receipt_stage_in_use", twin="update.glsl_stage_in_use")
case("update.older_glsl_stage_not_in_use_failed", "update_td_node_parameters", _EDIT_TOP,
     D(plus(UPDATED, updated=["resolutionw"],
            glslStatus=_receipt_of(plus(GLSL_STAGE_OLDER, compiled=False, compile_failed=True,
                                        compiler_errors=_PIXEL_ERRORS)))))
# A component older than 1.16.0: the receipt has no "compiled" and no Info DAT text.
case("update.older_glsl_compile_not_said", "update_td_node_parameters",
     {"node_path": "/project1/glsl1_pixel", "properties": {"text": "void main(){}"}},
     D(plus(UPDATED, updated=["text"],
            glslStatus={"checked_node": "/project1/glsl1", "is_glsl": True, "ok": True,
                        "compile_failed": False, "shader_sources": [_PIXEL]})),
     lacks="glsl_receipt_compiled", twin="update.glsl_ok",
     context={"node": "/project1/glsl1"})
case("update.older_glsl_no_shader_said_ok", "update_td_node_parameters", _EDIT_SHADER,
     D(plus(UPDATED, updated=["computedat"],
            glslStatus=plus(without(_RECEIPT, *_SINCE_1_16), ok=True,
                            warnings=[_NO_SHADER_WARNING],
                            shader_sources=GLSL_NO_SHADER["shader_sources"]))))
case("update.glsl_failed", "update_td_node_parameters",
     {"node_path": "/project1/glsl1_pixel", "properties": {"text": "void main(){ x }"}},
     D(plus(UPDATED, updated=["text"], follow={"moved": False, "why": "no_network_editor"},
            glslStatus={"checked_node": "/project1/glsl1", "is_glsl": True,
                        "compile_failed": True, "compiler_errors": ["ERROR: 0:1: 'x'"],
                        "warnings": [],
                        "shader_sources": [{"dat": "glsl1_pixel", "file": "s/pixel.glsl"}]})))
case("update.glsl_not_glsl", "update_td_node_parameters", _UPDATE,
     D(plus(UPDATED, glslStatus={"checked_node": "/project1/noise1", "is_glsl": False})))
case("update.older_not_read_back", "update_td_node_parameters", _UPDATE,
     D(without(UPDATED, "readBackChecked", "readBackDiffers")),
     lacks="read_back", twin="update.read_back_as_asked")
case("update.older_partly_done_not_read_back", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": {"seed": 2, "nope": 1}},
     D(plus(without(UPDATED, "readBackChecked", "readBackDiffers"), updated=["seed"],
            failed=[{"name": "nope", "reason": "no such parameter"}])),
     lacks="read_back_partial", twin="update.partly_done")
case("update.as_1_4_1", "update_td_node_parameters", _UPDATE,
     D({"updated": ["seed", "period"], "failed": []}))
case("update.refused_protected", "update_td_node_parameters",
     {"node_path": "/project1/mcp_webserver_base", "properties": {"port": 1}},
     E("Refused: /project1/mcp_webserver_base is the webserver component.", protected=True))
case("update.refused_cooking_off", "update_td_node_parameters",
     {"node_path": "/project1", "properties": {"allowCooking": False}},
     E("Refused: /project1 contains the TD Builder webserver component "
       "/project1/mcp_webserver_base, which this tool talks through. Switching "
       "allowCooking off there stops the webserver. Nothing was changed.",
       protected="/project1/mcp_webserver_base"))
case("update.nothing_set", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": {"nope": 1, "also": 2}},
     E("No parameters were set"))
case("update.nothing_set_properties_not_an_object", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "properties": ["seed", 2]},
     E("properties must be an object"))
case("update.hint_parameters", "update_td_node_parameters",
     {"node_path": "/project1/noise1", "parameters": {"seed": 2}})

# --- values given as an object (ticket 190) ---------------------------------------------
case("update.wrong_objects_not_sent", "update_td_node_parameters",
     {"node_path": "/project1/level1",
      "properties": {"seed": 2, "opacity": {"mode": "expression", "expression": "me.time.frame"},
                     "tx": {"mode": "bind"}, "ty": {"mode": "constant"}, "tz": {"expr": "1"}}})
case("update.expressions_as_read_go_out_as_they_are", "update_td_node_parameters",
     {"node_path": "/project1/level1",
      "properties": {"tx": {"mode": "expression", "expr": "op('gone')[0]", "eval_error": "None"},
                     "ty": {"mode": "bind", "expr": "unused", "bindExpr": "op('ctl').par.Y"},
                     "tz": {"mode": "export", "exportOP": "/project1/lfo1",
                            "exportSource": {"type": "Channel", "name": "chan1"}}}},
     D(plus(UPDATED, updated=["tx", "ty", "tz"])))

# --- menu values (ticket 108, MCP API 1.17.0) ------------------------------------------
# The menus and the refusals are at the top of this file, beside MENU.
_OLD_WORDS = {"rendertop": {"old": {"antialias": {"aa16mid": "aa8"}}, "machine": ["device"]},
              "tcpipdat": {"machine": ["localaddress"]},
              "lookuptop": {"any": ["channel"]}}

case("update.menu_word_listed", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "tri"}},
     D(plus(UPDATED, updated=["wavetype"], menuChecked=1)))
case("update.menu_repaired", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "Gaussian", "seed": 2}},
     D(plus(UPDATED, updated=["wavetype", "seed"], menuChecked=1,
            menuRepaired={"wavetype": _repaired(_WAVETYPE, "Gaussian")})))
case("update.menu_repaired_case_and_position", "update_td_node_parameters",
     {"node_path": "/project1/render1",
      "properties": {"wavetype": "TRI", "antialias": {"mode": "constant", "val": 3}}},
     D(plus(UPDATED, updated=["wavetype", "antialias"], menuChecked=2,
            menuRepaired={"wavetype": _repaired(_WAVETYPE, "TRI"),
                          "antialias": _repaired(_ANTIALIAS, 3)})))
case("update.menu_value_refused", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"seed": 2, "wavetype": "cpr"}},
     D(plus(UPDATED, updated=["seed"], failed=[{"name": "wavetype", "reason": _NO_WORD}])))
case("update.menu_number_refused_beside_a_repair", "update_td_node_parameters",
     {"node_path": "/project1/render1", "properties": {"antialias": 4, "wavetype": "Sine"}},
     D(plus(UPDATED, updated=["wavetype"], menuChecked=1,
            failed=[{"name": "antialias", "reason": _NO_POSITION}],
            menuRepaired={"wavetype": _repaired(_WAVETYPE, "Sine")})))
case("update.menu_only_value_refused", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "cpr"}},
     E(f"Failed to update any properties (wavetype: {_NO_WORD})",
       failed=[{"name": "wavetype", "reason": _NO_WORD}], menuRule=MENU["menuRule"]))
case("update.menu_raw_written_as_it_is", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": {"raw": "cpr"}, "seed": 2}},
     D(plus(UPDATED, updated=["wavetype", "seed"], readBackDiffers={"wavetype": "sin"})))
case("update.menu_old_word_with_hints", "update_td_node_parameters",
     {"node_path": "/project1/render1",
      "properties": {"antialias": "aa16mid", "device": 2, "seed": 2, "active": True}},
     D(plus(UPDATED, updated=["antialias", "device", "seed", "active"], menuChecked=1,
            menuRepaired={"antialias": {"asked": "aa16mid", "written": "aa8",
                                        "by": MENU_RULE.OLD_WORD}})),
     menu_hints=_OLD_WORDS)
case("update.menu_hints_none_for_these_names", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "tri"}},
     D(plus(UPDATED, updated=["wavetype"], menuChecked=1)), menu_hints=_OLD_WORDS)
# A component older than 1.17.0 writes the value as it comes. The client says so
# where a text or a whole number was written, and not for a fraction or a switch.
case("update.older_no_menu_check", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "tri"}},
     D(without(plus(UPDATED, updated=["wavetype"]), *MENU)),
     lacks="menu_check", twin="update.menu_word_listed")
case("update.older_no_menu_check_label_became_first_entry", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "Gaussian", "seed": 2}},
     D(without(plus(UPDATED, updated=["wavetype", "seed"], readBackDiffers={"wavetype": "sin"}),
               *MENU)))
case("update.older_no_menu_check_raw_goes_out_plain", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": {"raw": "tri"}}},
     D(without(plus(UPDATED, updated=["wavetype"]), *MENU)))
case("update.older_no_menu_check_no_word_written", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"amp": 0.5, "active": True,
                                         "phase": {"mode": "expression", "expr": "absTime.seconds"}}},
     D(without(plus(UPDATED, updated=["amp", "active", "phase"]), *MENU)))
case("update.older_menu_rule", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "tri"}},
     D(plus(UPDATED, updated=["wavetype"], menuChecked=1, menuRule=MENU["menuRule"] - 1)),
     lacks="menu_rule_current", twin="update.menu_word_listed",
     context={"ours": MENU["menuRule"], "theirs": MENU["menuRule"] - 1,
              "older": "the component"})
case("update.newer_menu_rule", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "tri"}},
     D(plus(UPDATED, updated=["wavetype"], menuChecked=1, menuRule=MENU["menuRule"] + 1)))
case("update.older_menu_rule_refused_whole", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"wavetype": "cpr"}},
     E(f"Failed to update any properties (wavetype: {_NO_WORD})",
       failed=[{"name": "wavetype", "reason": _NO_WORD}], menuRule=MENU["menuRule"] - 1))
case("update.other_menu_rule_no_word_written", "update_td_node_parameters",
     {"node_path": _LFO, "properties": {"amp": 0.5}},
     D(plus(UPDATED, updated=["amp"], menuRule=MENU["menuRule"] - 1)))


# =============================================================================
# delete_td_node
# =============================================================================
case("delete.done", "delete_td_node", {"node_path": "/project1/noise1"},
     D(plus(EDIT, deleted=True)))
case("delete.done_follow", "delete_td_node", {"node_path": "/project1/noise1"},
     D(plus(EDIT, deleted=True, follow={"moved": False, "why": "nothing_to_show"})))
case("delete.older_no_data", "delete_td_node", {"node_path": "/project1/noise1"},
     J({"success": True, "data": None}))
case("delete.undo_off", "delete_td_node", {"node_path": "/project1/noise1"},
     D({"deleted": True, "undo": {"recorded": False, "why": "off"},
        "restorePoint": {"status": "ok"}}))
case("delete.refused", "delete_td_node", {"node_path": "/project1/mcp_webserver_base"},
     E("Refused: deleting it cuts the live connection.", protected=True))


# =============================================================================
# wire_td_node
# =============================================================================
WIRED = plus(EDIT, node="/project1/level1", action="connect", input=0,
             source="/project1/noise1", output=0, changed=True, replaced=[],
             inputs=[{"input": 0, "from": "/project1/noise1", "output": 0}])
_WIRE = {"node_path": "/project1/level1", "source_path": "noise1"}

case("wire.connected", "wire_td_node", _WIRE, D(WIRED))
case("wire.connected_replacing", "wire_td_node",
     {**_WIRE, "input_index": 1, "output_index": 2, "action": "connect"},
     D(plus(WIRED, input=1, output=2, follow=FOLLOW_MOVED,
            replaced=[{"from": "/project1/ramp1", "output": 0}],
            inputs=[{"input": 1, "from": "/project1/noise1", "output": 2}])))
case("wire.connected_nothing_changed", "wire_td_node", _WIRE,
     D(without(plus(WIRED, changed=False), "undo")))
case("wire.disconnected", "wire_td_node",
     {"node_path": "/project1/level1", "action": "disconnect"},
     D(plus(WIRED, action="disconnect", inputs=[],
            replaced=[{"from": "/project1/noise1", "output": 0}])))
case("wire.disconnect_nothing_there", "wire_td_node",
     {"node_path": "/project1/level1", "action": " Disconnect ", "input_index": 3,
      "source_path": "ignored", "output_index": 9},
     D({"node": "/project1/level1", "action": "disconnect", "input": 3, "changed": False,
        "inputs": []}))
case("wire.bare_answer", "wire_td_node", _WIRE, J({"success": True}))
case("wire.refused_action", "wire_td_node", {**_WIRE, "action": "swap"})
case("wire.refused_action_number", "wire_td_node", {**_WIRE, "action": 5})
case("wire.refused_no_source", "wire_td_node", {"node_path": "/project1/level1"})
case("wire.refused_action_before_source", "wire_td_node",
     {"node_path": "/project1/level1", "action": "swap"})
case("wire.action_none_is_connect", "wire_td_node", {**_WIRE, "action": None}, D(WIRED))
case("wire.not_wired_with_details", "wire_td_node", _WIRE,
     E("TouchDesigner made no wire.",
       inputs=[{"input": 0, "from": "/project1/ramp1", "output": 0}],
       undo={"recorded": True, "step": "TD Builder: wire"}),
     )
case("wire.not_wired_no_inputs", "wire_td_node", _WIRE,
     E("TouchDesigner made no wire.", inputs=[], undo={"recorded": False}))
case("wire.not_wired_text_says_it", "wire_td_node", _WIRE,
     E("Input 0 holds /project1/ramp1; an empty undo step may remain.",
       inputs=[{"input": 0, "from": "/project1/ramp1", "output": 0}],
       undo={"recorded": True, "step": "TD Builder: wire"}))
case("wire.older_refusal_without_details", "wire_td_node", _WIRE,
     E("TouchDesigner made no wire."),
     lacks="wire_refusal_details", twin="wire.not_wired_with_details")
case("wire.older_no_route", "wire_td_node", _WIRE,
     E("No route matched: POST /api/nodes/wire"),
     lacks="wire_route", twin="wire.connected")


# =============================================================================
# execute_python_script
# =============================================================================
SCRIPT = plus(EDIT, result=2, stdout="", stderr="")
_RUN = {"script": "result = 1 + 1"}

case("script.result", "execute_python_script", _RUN, D(SCRIPT))
case("script.everything", "execute_python_script", {"script": "print('a')", "check_path": "/project1"},
     D(plus(SCRIPT, result="done", stdout="a\n", stderr="warned\n", follow=FOLLOW_MOVED)))
case("script.result_not_read", "execute_python_script",
     {"script": "print('edit done')\nresult = (1 // 0 for _ in range(2))"},
     D(plus(SCRIPT, result=None, stdout="edit done\n",
            resultError="ZeroDivisionError: integer division or modulo by zero")))
case("script.nothing_returned", "execute_python_script", _RUN,
     D(plus(SCRIPT, result=None)))
case("script.falsy_result_shown", "execute_python_script", _RUN, D(plus(SCRIPT, result=0)))
for _why in ("off", "touchdesigner_off", "no_undo", "error", "unknown_reason"):
    case(f"script.not_an_undo_step_{_why}", "execute_python_script", _RUN,
         D(plus(SCRIPT, undo={"recorded": False, "why": _why})))
case("script.undo_block_failed_detail", "execute_python_script", _RUN,
     D(plus(SCRIPT, undo={"recorded": False, "why": "error", "error": "block open"})))
case("script.undo_not_an_object", "execute_python_script", _RUN, D(plus(SCRIPT, undo=None)))
case("script.follow_did_not_move", "execute_python_script", _RUN,
     D(plus(SCRIPT, follow={"moved": False, "why": "raised", "error": "pane closed"})))
case("script.follow_did_not_move_no_error", "execute_python_script", _RUN,
     D(plus(SCRIPT, follow={"moved": False, "why": "busy"})))
case("script.older_no_undo", "execute_python_script", _RUN, D(without(SCRIPT, "undo")))
case("script.as_1_4_1", "execute_python_script", _RUN, D({"result": 2, "stdout": "", "stderr": ""}))
# A script that closes the project: the component is asked first (ticket 195).
_CLOSE = {"script": "project.quit(force=True)"}
_LOOKS = D({"mcpApiVersion": "1.26.0", "looksBeforeClosing": True})
case("script.closing", "execute_python_script", _CLOSE, _LOOKS, D(plus(SCRIPT, result=None)))
case("script.closing_held_back", "execute_python_script", _CLOSE, _LOOKS,
     E("The script was not run: it calls project.quit(...), and the project has unsaved work."))
case("script.closing_older", "execute_python_script", _CLOSE, D({"mcpApiVersion": "1.25.0"}),
     D(plus(SCRIPT, result=None)),            # not used: the script is not sent
     lacks="closing_over_unsaved_work", twin="script.closing")
case("script.closing_older_said_so", "execute_python_script",
     {**_CLOSE, "unsaved_work_is_lost": True}, D(plus(SCRIPT, result=None)))
case("script.closing_not_asked", "execute_python_script", _CLOSE, X("ReadTimeout"))
# A load with the statement: a component that takes it for one does not get it (ticket 326).
_LOAD = {"script": "project.load('C:/shows/other.toe')", "unsaved_work_is_lost": True}
case("script.loading", "execute_python_script", _LOAD,
     D({"mcpApiVersion": "1.27.0", "looksBeforeClosing": True, "loadWaitsForASave": True}),
     D(plus(SCRIPT, result=None, loading=True)))
case("script.loading_older", "execute_python_script", _LOAD, _LOOKS,
     D(plus(SCRIPT, result=None)),            # not used: the script is not sent
     lacks="load_waits_for_a_save", twin="script.loading")
case("script.cut", "execute_python_script", _RUN, D(plus(SCRIPT, stdout=LONG)),
     answer_max_bytes=SMALL)
case("script.long_whole", "execute_python_script", _RUN, D(plus(SCRIPT, stdout=LONG)))
case("script.failed", "execute_python_script", _RUN,
     E("Script execution failed: division by zero\nTraceback (most recent call last):\n  line 1"))
case("script.failed_unbound_name", "execute_python_script", {"script": "np.zeros(3)"},
     E("Script execution failed: name 'np' is not defined\nTraceback:\n  line 1"))
case("script.failed_unbound_name_one_line", "execute_python_script", {"script": "np"},
     E("Script execution failed: name 'np' is not defined"))
case("script.failed_cut", "execute_python_script", _RUN, E("Script execution failed: " + LONG),
     answer_max_bytes=SMALL)
case("script.refused_check_path_relative", "execute_python_script",
     {"script": "pass", "check_path": "project1/comp"})
case("script.refused_check_path_not_text", "execute_python_script",
     {"script": "pass", "check_path": None})
for _verdict in ("busy", "closed", "gone", "cannot_look"):
    case(f"script.timeout_stall_{_verdict}", "execute_python_script", _RUN, X("ReadTimeout"),
         stall={"verdict": _verdict, "sentence": f"The stall check says: {_verdict}."})
    case(f"method.timeout_stall_{_verdict}", "exec_node_method",
         {"node_path": "/project1/noise1", "method": "cook"}, X("ReadTimeout"),
         stall={"verdict": _verdict, "sentence": f"The stall check says: {_verdict}."})
case("script.timeout_no_stall_check", "execute_python_script", _RUN, X("ReadTimeout"),
     stall=None)
case("script.connection_lost_stall_closed", "execute_python_script", _RUN,
     X("ReadError", "connection reset"),
     stall={"verdict": "closed", "sentence": "TouchDesigner is not running."})
case("script.request_too_large", "execute_python_script", {"script": "x = '" + "y" * 400 + "'"},
     max_request_bytes=200)


# =============================================================================
# exec_node_method
# =============================================================================
METHOD = plus(EDIT, result=[1, 2, 3], nodePath="/project1/noise1", method="cook")
_METHOD = {"node_path": "/project1/noise1", "method": "cook"}

case("method.result", "exec_node_method", _METHOD, D(METHOD))
case("method.result_not_read", "exec_node_method", _METHOD,
     D(plus(METHOD, result=None,
            resultError="ZeroDivisionError: integer division or modulo by zero")))
case("method.args_sent", "exec_node_method",
     {**_METHOD, "method": "par", "args": ["seed"], "kwargs": {"force": True}}, D(METHOD))
case("method.args_none_sent", "exec_node_method", {**_METHOD, "args": None, "kwargs": None},
     D(METHOD))
case("method.restore_point_skipped", "exec_node_method", _METHOD,
     D(plus(METHOD, restorePoint={"status": "skipped"}, follow=FOLLOW_MOVED)))
case("method.restore_point_not_run", "exec_node_method", _METHOD,
     D(plus(METHOD, restorePoint={"status": "not_run"})))
case("method.older_no_undo", "exec_node_method", _METHOD,
     D(without(METHOD, "undo", "restorePoint")))
case("method.cut", "exec_node_method", _METHOD, D(plus(METHOD, result=LONG)),
     answer_max_bytes=SMALL)
case("method.failed", "exec_node_method", _METHOD, E("Method not found: cook2"))
# Measured on 2025.33550 (ticket 135), on a plain Base COMP and on the one that held a
# second bridge: the type has to be a class, and JSON carries only its name.
case("method.change_type", "exec_node_method",
     {"node_path": "/tdb135_host", "method": "changeType", "args": ["containerCOMP"]},
     E("INTERNAL: Handler execution error: Invalid operator type. "
       "Value:'containerCOMP' Type:<class 'str'>."))
case("method.failed_cut", "exec_node_method", _METHOD, E("Method failed: " + LONG),
     answer_max_bytes=SMALL)
case("method.request_too_large", "exec_node_method", {**_METHOD, "args": ["z" * 400]},
     max_request_bytes=200)


# =============================================================================
# get_td_node_errors, get_td_classes, get_td_class_details, get_td_module_help
# =============================================================================
NODE_ERRORS = {"nodePath": "/project1", "errorCount": 1, "warningCount": 1, "hasErrors": True,
               "errors": [{"nodePath": "/project1/glsl1", "nodeName": "glsl1",
                           "opType": "glslTOP", "message": "Compile Failed é"}],
               "warnings": [{"nodePath": "/project1/script1", "message": "loop",
                             "isCallbackError": True, "dockedTo": "/project1/script1"}]}
case("node_errors.listed", "get_td_node_errors", {"node_path": "/project1"}, D(NODE_ERRORS))
case("node_errors.recurse_false", "get_td_node_errors",
     {"node_path": "/project1", "recurse": False}, D(NODE_ERRORS))
case("node_errors.recurse_true", "get_td_node_errors",
     {"node_path": "/project1", "recurse": True}, D(NODE_ERRORS))
case("node_errors.recurse_none", "get_td_node_errors",
     {"node_path": "/project1", "recurse": None}, D(NODE_ERRORS))
_MANY_ERRORS = plus(NODE_ERRORS, errors=[{"nodePath": f"/project1/op{i}", "message": "m" * 100}
                                         for i in range(60)])
case("node_errors.long_whole", "get_td_node_errors", {"node_path": "/project1"}, D(_MANY_ERRORS))
_MANY_ERRORS = plus(_MANY_ERRORS, errorCount=60, glslNotChecked=[
    {"path": "/project1/glsl2", "why": "cooking is switched off"}])
case("node_errors.long_cut", "get_td_node_errors", {"node_path": "/project1"}, D(_MANY_ERRORS),
     answer_max_bytes=SMALL)
case("node_errors.long_cut_one_node", "get_td_node_errors",
     {"node_path": "/project1/glsl1", "recurse": False}, D(_MANY_ERRORS), answer_max_bytes=SMALL)

CLASSES = {"classes": [{"name": "OP", "description": "Base class"},
                       {"name": "noiseTOP", "description": "Noise"}], "count": 2}
case("classes.full", "get_td_classes", {}, D(CLASSES))
case("classes.full_named", "get_td_classes", {"mode": "full"}, D(CLASSES))
case("classes.summary", "get_td_classes", {"mode": "summary"},
     D({"mode": "summary", "categories": {"TOP": 120, "CHOP": 150}}))
case("classes.names_any_case", "get_td_classes", {"mode": " NAMES "},
     D({"mode": "names", "names": ["OP", "noiseTOP"]}))
case("classes.unknown_mode_not_sent", "get_td_classes", {"mode": "tiny"}, D(CLASSES))
case("classes.mode_none", "get_td_classes", {"mode": None}, D(CLASSES))
case("classes.mode_not_text", "get_td_classes", {"mode": 5})

CLASS_OWN = {"name": "noiseTOP", "type": "class", "mode": "own", "description": "Noise TOP",
             "mro": ["noiseTOP", "TOP", "OP"],
             "methods": [{"name": "cook", "description": "Cook it"}],
             "properties": [{"name": "width", "description": "Width"}]}
_CLASS_OLD = {"name": "noiseTOP", "type": "class", "description": "Noise TOP",
              "methods": [{"name": "cook", "description": "Cook it " * 50},
                          {"name": "destroy", "description": "Destroy it"}, "odd"],
              "properties": [{"name": "width", "description": "Width"}]}
case("class.own", "get_td_class_details", {"class_name": "noiseTOP"}, D(CLASS_OWN))
case("class.chain_any_case", "get_td_class_details",
     {"class_name": "noiseTOP", "mode": " Chain "},
     D({"name": "noiseTOP", "mode": "chain", "chain": {"noiseTOP": ["seed"], "OP": ["cook"]}}))
case("class.full", "get_td_class_details", {"class_name": "noiseTOP", "mode": "full"},
     D(plus(CLASS_OWN, mode="full")))
case("class.mode_none_is_own", "get_td_class_details",
     {"class_name": "noiseTOP", "mode": None}, D(CLASS_OWN))
case("class.name_needs_quoting", "get_td_class_details", {"class_name": "td.OP sub/x"},
     D(CLASS_OWN))
case("class.refused_mode", "get_td_class_details", {"class_name": "noiseTOP", "mode": "All"})
case("class.mode_not_text", "get_td_class_details", {"class_name": "noiseTOP", "mode": 5})
case("class.full_cut", "get_td_class_details", {"class_name": "noiseTOP", "mode": "full"},
     D(plus(CLASS_OWN, mode="full", description=LONG)), answer_max_bytes=SMALL)
case("class.older_own_names_only", "get_td_class_details", {"class_name": "noiseTOP"},
     D(_CLASS_OLD), lacks="class_detail_modes", twin="class.own", context={"asked": "own"})
case("class.older_chain_names_only", "get_td_class_details",
     {"class_name": "noiseTOP", "mode": "chain"}, D(_CLASS_OLD))
case("class.older_full_as_sent", "get_td_class_details",
     {"class_name": "noiseTOP", "mode": "full"}, D(_CLASS_OLD))
case("class.older_own_cut", "get_td_class_details", {"class_name": "noiseTOP"},
     D(plus(_CLASS_OLD, description=LONG)), answer_max_bytes=SMALL)
case("class.older_bare", "get_td_class_details", {"class_name": "noiseTOP"},
     D({"unexpected": True}))

case("help.summary", "get_td_module_help", {"target": "td.OP"},
     D({"helpText": "class OP\n  The base class.", "mode": "summary"}))
case("help.full_any_case", "get_td_module_help", {"target": "td.OP", "mode": " FULL "},
     D({"helpText": "Help on class OP ...\n" + "line\n" * 30}))
case("help.no_text", "get_td_module_help", {"target": "td.nothing", "mode": None},
     D({"moduleName": "td.nothing"}))
case("help.long_cut", "get_td_module_help", {"target": "td", "mode": "full"},
     D({"helpText": LONG * 6}), answer_max_bytes=SMALL)
case("help.mode_not_text", "get_td_module_help", {"target": "td.OP", "mode": 5})


# =============================================================================
# save_td_project
# =============================================================================
CHECKPOINT = {"mode": "checkpoint", "path": "D:/work/show/Backup/show.12.toe",
              "source_path": "D:/work/show/show.12.toe", "source_mtime": "2026-12-01T10:00:00",
              "mutation_seq": 41}
INCREMENT = {"mode": "increment", "path": "D:/work/show/show.13.toe",
             "asked_path": "D:/work/show/show.13.toe",
             "previous_path": "D:/work/show/show.12.toe", "landed_as_asked": True,
             "unnumbered_path": "D:/work/show/show.toe", "unnumbered_rewritten": True,
             "unnumbered_existed": True,
             "increment_preference": {"before": 1, "switched_off": True, "restored": True},
             "mutation_seq": 42, "warnings": []}

case("save.checkpoint", "save_td_project", {}, D(CHECKPOINT))
case("save.checkpoint_named_with_warning", "save_td_project", {"mode": "checkpoint"},
     D(plus(CHECKPOINT, warning="The project has unsaved changes; they are not in the copy.")))
case("save.empty_mode_is_checkpoint", "save_td_project", {"mode": ""}, D(CHECKPOINT))
case("save.increment", "save_td_project", {"mode": "increment"}, D(INCREMENT))
case("save.increment_landed_elsewhere", "save_td_project", {"mode": "increment"},
     D(plus(INCREMENT, path="D:/work/show/show.14.toe", landed_as_asked=False,
            unnumbered_existed=False,
            increment_preference={"before": 1, "switched_off": True, "restored": False,
                                  "restore_error": "preference locked"},
            warnings=["Cooking is off on /project1/heavy.", "The webserver component is in the project."])))
case("save.increment_no_unnumbered", "save_td_project", {"mode": "increment"},
     D(plus(INCREMENT, unnumbered_rewritten=False,
            increment_preference={"before": "", "switched_off": False})))
case("save.increment_preference_not_restored_no_detail", "save_td_project", {"mode": "increment"},
     D(plus(INCREMENT, unnumbered_path=None,
            increment_preference={"before": 1, "switched_off": True, "restored": False})))
case("save.refused_mode", "save_td_project", {"mode": "overwrite"})
case("save.refused_mode_number", "save_td_project", {"mode": 5})
case("save.older_increment_became_checkpoint", "save_td_project", {"mode": "increment"},
     D(without(CHECKPOINT, "mode")), lacks="save_increment", twin="save.increment",
     context={"path": "D:/work/show/Backup/show.12.toe"})
case("save.older_no_increment_preference", "save_td_project", {"mode": "increment"},
     D(without(INCREMENT, "increment_preference")),
     lacks="increment_preference", twin="save.increment")
case("save.failed", "save_td_project", {"mode": "increment"},
     E("Refused: the project is untitled, so there is no numbered file to save to."))


# =============================================================================
# get_mutation_status
# =============================================================================
STATUS = {"last_mutation_seq": 42,
          "last_mutation": {"seq": 42, "tool": "create_node", "outcome": "ok"},
          "api_dirty_since_snapshot": True,
          "explicit_snapshot": None, "implicit_snapshot": {"status": "ok", "age_s": 120},
          "last_script": {"id": "5c1d0a7e", "outcome": "ok"}, "kept_script_ids": ["5c1d0a7e"]}
KEPT = {"id": "5c1d0a7e", "script_head": "result = 1 + 1", "started": "10:00:01",
        "seconds": 0.02, "outcome": "ok", "mutation_seq": 42, "result": 2, "stdout": "out\n",
        "stderr": "err\n", "error": None,
        "cut": {"stdout": {"kept": 4000, "of": 90000}}}

case("status.plain", "get_mutation_status", {}, D(STATUS))
case("status.blank_id_is_plain", "get_mutation_status", {"script_id": "   "}, D(STATUS))
case("status.empty_id_is_plain", "get_mutation_status", {"script_id": ""}, D(STATUS))
case("status.kept_script", "get_mutation_status", {"script_id": " 5c1d0a7e "},
     D(plus(STATUS, script=KEPT)))
case("status.kept_script_failed", "get_mutation_status", {"script_id": "last"},
     D(plus(STATUS, script={"id": "ab12cd34", "script_head": "boom()", "started": "10:00:02",
                            "seconds": 1.5, "outcome": "error",
                            "error": "Script execution failed: boom", "result": None,
                            "stdout": "", "stderr": ""})))
case("status.kept_script_result_not_read", "get_mutation_status", {"script_id": "last"},
     D(plus(STATUS, script=plus(KEPT, result=None, stdout="edit done\n", stderr="", cut={},
                                error="The script ran to its end, but its result could not "
                                      "be read: ZeroDivisionError: integer division or "
                                      "modulo by zero"))))
case("status.no_script_kept_with_reason", "get_mutation_status", {"script_id": "ffffffff"},
     D(plus(STATUS, script=None, script_note="No script with the id ffffffff is kept.")))
case("status.no_script_kept", "get_mutation_status", {"script_id": 5},
     D(plus(STATUS, script=None)))
case("status.kept_script_cut", "get_mutation_status", {"script_id": "last"},
     D(plus(STATUS, script=plus(KEPT, stdout=LONG))), answer_max_bytes=SMALL)
case("status.older_keeps_no_scripts", "get_mutation_status", {"script_id": "last"},
     D(without(STATUS, "last_script", "kept_script_ids")),
     lacks="kept_script_results", twin="status.kept_script")
case("status.timeout_with_id_waits_longer", "get_mutation_status", {"script_id": "last"},
     X("ReadTimeout"))
case("status.timeout_plain", "get_mutation_status", {}, X("ReadTimeout"))


# =============================================================================
# The same failures for every tool
# =============================================================================
MINIMAL = {
    "capture_top_output": {"operator_path": "/project1/noise1"},
    "get_top_info": {"operator_path": "/project1/noise1"},
    "get_cook_performance": {},
    "get_cook_errors": {},
    "get_error_summary": {},
    "capture_network_layout": {"comp_path": "/project1"},
    "get_python_exceptions": {},
    "capture_op_viewer": {"operator_path": "/project1/geo1"},
    "get_glsl_status": {"node_path": "/project1/glsl1"},
    "get_td_info": {},
    "get_td_nodes": {"parent_path": "/project1"},
    "get_td_node_parameters": {"node_path": "/project1/noise1"},
    "create_td_node": {"parent_path": "/project1", "node_type": "noiseTOP"},
    "update_td_node_parameters": {"node_path": "/project1/noise1", "properties": {"seed": 2}},
    "delete_td_node": {"node_path": "/project1/noise1"},
    "wire_td_node": {"node_path": "/project1/level1", "source_path": "noise1"},
    "execute_python_script": {"script": "result = 1 + 1"},
    "exec_node_method": {"node_path": "/project1/noise1", "method": "cook"},
    "get_td_node_errors": {"node_path": "/project1"},
    "get_td_classes": {},
    "get_td_class_details": {"class_name": "noiseTOP"},
    "get_td_module_help": {"target": "td.OP"},
    "save_td_project": {},
    "get_mutation_status": {},
}

_EVERY_TOOL = (
    ("said_no", E("TouchDesigner refused: a made-up reason.")),
    ("said_no_without_reason", J({"success": False})),
    ("said_yes_sent_nothing", J({"success": True})),
    ("data_is_text", D("just a text")),
    ("data_is_unexpected", D({"unexpected": True})),
    ("no_route", E("No route matched: the made-up route")),
    ("http_401", H(401, "Unauthorized")),
    ("http_404_no_json", H(404, "<html>Not Found</html>")),
    ("http_500", H(500, "Internal error")),
    ("not_json", H(200, "<<< not json >>>")),
    ("refused_connection", X("ConnectError", "All connection attempts failed")),
    ("no_answer_in_time", X("ReadTimeout")),
    ("connection_lost", X("RemoteProtocolError", "Server disconnected without sending a response.")),
)
for _tool, _args in MINIMAL.items():
    for _kind, _reply in _EVERY_TOOL:
        case(f"every.{_tool}.{_kind}", _tool, _args, _reply)
    case(f"every.{_tool}.no_arguments", _tool, {}, D({"unexpected": True}))
    case(f"every.{_tool}.unknown_argument", _tool, {**_args, "made_up_argument": 1},
         D({"unexpected": True}), D({"unexpected": True}))

# The status sentences that do not depend on the tool, once for a read and once
# for an edit.
_STATUSES = (
    ("http_401_empty", H(401, "")),
    ("http_404_json_error", H(404, json={"error": "Node not found"})),
    ("http_404_json_message", H(404, json={"message": "nothing here"})),
    ("http_404_json_without_error", H(404, json={"detail": 1})),
    ("http_404_empty", H(404, "")),
    ("http_413_json", H(413, json={"error": "The request is 9,000,000 bytes, over the limit."})),
    ("http_413_text", H(413, "too large")),
    ("http_413_empty", H(413, "")),
    ("http_503", H(503, json={"error": "The webserver modules are loading."})),
    ("http_500_empty", H(500, "")),
    ("connect_timeout", X("ConnectTimeout")),
    ("read_error", X("ReadError", "")),
    ("unsupported_protocol", X("UnsupportedProtocol", "no scheme")),
)
for _tool in ("get_td_info", "create_td_node"):
    for _kind, _reply in _STATUSES:
        case(f"status_line.{_tool}.{_kind}", _tool, MINIMAL[_tool], _reply)
for _kind, _stall in (("no_stall_check", None),
                      ("cannot_look", {"verdict": "cannot_look", "sentence": "It could not look."}),
                      ("no_sentence", {"verdict": "busy", "sentence": ""})):
    for _reply_kind, _reply in (("refused", X("ConnectError", "refused")),
                                ("timeout", X("ReadTimeout")),
                                ("connect_timeout", X("ConnectTimeout")),
                                ("lost", X("ReadError", "reset"))):
        case(f"stall.{_kind}.{_reply_kind}", "get_td_nodes", MINIMAL["get_td_nodes"], _reply,
             stall=_stall)

# A component from before MCP API 1.5.0 has no embedded modules: one of the
# generated cases is the bridge contract's case for that row.
for _c in CASES:
    if _c["id"] == "every.get_td_info.http_404_no_json":
        _c.update(lacks="embedded_modules", context={},
                  twin="status_line.get_td_info.http_404_json_error")

case("unknown_tool", "no_such_tool", {})
case("unknown_tool.get_server_info", "get_server_info", {})
case("no_arguments_object", "get_td_info", None, D(TD_INFO))


# =============================================================================
# The error check after an edit
# =============================================================================
def _problems(*entries):
    errors = [{"nodePath": p, "message": m} for p, m, s in entries if s == "error"]
    warnings = [{"nodePath": p, "message": m} for p, m, s in entries if s == "warning"]
    return D({"errors": errors, "warnings": warnings})


_CLEAN = _problems()
_OLD_PROBLEM = ("/project1/comp/old1", "/project1/comp/old1: was already there", "error")
_NEW_ERROR = ("/project1/comp/math1", "/project1/comp/math1: Error: TypeError\n  second line",
              "error")
_NEW_WARNING = ("/project1/comp/a1", "x" * 400, "warning")
_LISTING = D({"nodes": [{"name": "local", "path": "/local"}, {"name": "project1", "path": "/project1"},
                        {"name": "ui", "path": "/ui"}, {"name": "sys", "path": "/sys"},
                        {"name": "nameless"}]})
_IN_COMP = {"parent_path": "/project1/comp", "node_type": "mathCHOP", "node_name": "math1"}

case("check.create_nothing_new", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_problems(_OLD_PROBLEM), _problems(_OLD_PROBLEM)]})
case("check.create_clean", "create_td_node", _IN_COMP, D(CREATED), check={"errors": [_CLEAN]})
case("check.create_problems_gone", "create_td_node", _IN_COMP, D(CREATED),
     check={"listing": D({"nodes": [{"name": "math1", "path": "/project1/comp/math1"}]}),
            "errors": [_problems(_OLD_PROBLEM, _NEW_ERROR), _problems(_OLD_PROBLEM)]})
case("check.script_moved_it_out_of_the_component", "execute_python_script",
     {"script": "op('/project1/other').copy(op('/project1/comp/math1'))\n"
                "op('/project1/comp/math1').destroy()", "check_path": "/project1/comp"},
     D({"result": None, "stdout": "", "stderr": ""}),
     check={"listing": D({"nodes": [{"name": "old1", "path": "/project1/comp/old1"}]}),
            "errors": [_problems(_OLD_PROBLEM, _NEW_ERROR), _problems(_OLD_PROBLEM)]})
case("check.timeline_paused", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_CLEAN], "timeline": [{"frame": 120.0, "rate": 60.0, "playing": False}]})
case("check.timeline_stands_still", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_CLEAN], "timeline": [{"frame": 120.0, "rate": 60.0, "playing": True}]})
case("check.timeline_plays", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_CLEAN], "timeline": [{"frame": float(n), "rate": 60.0, "playing": True}
                                             for n in (120, 123)]})
case("check.script_failed_on_none", "execute_python_script",
     {"script": "out = op('/project1/out1')\nop('/project1/nope').par.x = 1",
      "check_path": "/project1"},
     E("Script execution failed: 'NoneType' object has no attribute 'par' "
       "(AttributeError at line 2: `op('/project1/nope').par.x = 1`)"),
     check={"errors": [_CLEAN], "nowhere": ["/project1/nope"]})
case("check.create_new_problems", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_problems(_OLD_PROBLEM),
                       _problems(_OLD_PROBLEM, _NEW_WARNING, _NEW_ERROR)]})
case("check.create_one_new_problem", "create_td_node", {**_IN_COMP, "parent_path": "/project1/comp/"},
     D(CREATED), check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.create_more_than_shown", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_CLEAN, _problems(*[(f"/project1/comp/op{i:02d}", f"problem {i}", "error")
                                           for i in range(13)])]})
case("check.create_at_the_top_reads_project", "create_td_node",
     {"parent_path": "/", "node_type": "baseCOMP"}, D(CREATED),
     check={"listing": _LISTING,
            "errors": [_CLEAN, _CLEAN,
                       _problems(*[(f"/local/op{i:02d}", f"problem {i}", "warning")
                                   for i in range(12)]), _CLEAN]})
case("check.create_not_reached_no_check", "create_td_node", _IN_COMP,
     X("ConnectError", "refused"), check={"errors": [_CLEAN]})
case("check.create_http_500_no_check", "create_td_node", _IN_COMP, H(500, "boom"),
     check={"errors": [_CLEAN]})
case("check.create_refused_still_checked", "create_td_node", _IN_COMP,
     E("A node named math1 is already there."),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.create_argument_refused_after_the_first_read", "create_td_node",
     {**_IN_COMP, "nodeX": 1.5}, check={"errors": [_CLEAN]})
case("check.before_failed_http", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [H(500, "scan broke"), _CLEAN]})
case("check.before_failed_said_no", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [E("could not read"), _CLEAN]})
# No reply for the create: one that went out all the same would stop the case.
case("check.before_timeout", "create_td_node", _IN_COMP, check={"errors": [X("ReadTimeout")]})
case("check.after_failed_connection", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_CLEAN, X("ConnectError", "gone")]})
case("check.after_failed_other", "create_td_node", _IN_COMP, D(CREATED),
     check={"errors": [_CLEAN, H(200, "not json")]})
case("check.scope_gone_after_edit", "exec_node_method",
     {"node_path": "/project1/comp/math1", "method": "cook"}, D(METHOD),
     check={"errors": [_CLEAN, E("Node not found at path: /project1/comp")]})
case("check.update_in_parent", "update_td_node_parameters",
     {"node_path": "/project1/comp/math1", "properties": {"gain": 2}}, D(UPDATED),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.update_wrong_object_reads_nothing", "update_td_node_parameters",
     {"node_path": "/project1/comp/math1", "properties": {"gain": {"mode": "expression"}}},
     check={"errors": [_CLEAN]})
case("check.update_rename_reads_project", "update_td_node_parameters",
     {"node_path": "/project1/comp/math1", "properties": {"name": "math2"}}, D(UPDATED),
     check={"listing": _LISTING, "errors": [_CLEAN, _CLEAN, _CLEAN, _problems(_NEW_ERROR)]})
case("check.update_rename_nothing_new", "update_td_node_parameters",
     {"node_path": "/project1/comp/math1", "properties": {"name": "math2"}}, D(UPDATED),
     check={"listing": _LISTING, "errors": [_CLEAN]})
case("check.update_top_level_node", "update_td_node_parameters",
     {"node_path": "/project1", "properties": {"gain": 2}}, D(UPDATED),
     check={"listing": _LISTING, "errors": [_CLEAN]})
case("check.update_partly_done", "update_td_node_parameters",
     {"node_path": "/project1/comp/math1", "properties": {"gain": 2, "nope": 1}},
     D(plus(UPDATED, updated=["gain"], failed=[{"name": "nope", "reason": "no such parameter"}])),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.delete_reads_project", "delete_td_node", {"node_path": "/project1/comp/math1"},
     D(plus(EDIT, deleted=True)),
     check={"listing": _LISTING, "errors": [_CLEAN, _CLEAN, _problems(_NEW_ERROR), _CLEAN]})
case("check.delete_listing_failed", "delete_td_node", {"node_path": "/project1/comp/math1"},
     D(plus(EDIT, deleted=True)),
     check={"listing": E("no listing"), "errors": [_CLEAN]})
case("check.delete_listing_http", "delete_td_node", {"node_path": "/project1/comp/math1"},
     D(plus(EDIT, deleted=True)),
     check={"listing": H(401, "no"), "errors": [_CLEAN]})
case("check.wire_in_parent", "wire_td_node",
     {"node_path": "/project1/comp/math1", "source_path": "noise1"}, D(WIRED),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.wire_relative_path_reads_project", "wire_td_node",
     {"node_path": "math1", "source_path": "noise1"}, D(WIRED),
     check={"listing": _LISTING, "errors": [_CLEAN]})
case("check.method_in_parent", "exec_node_method",
     {"node_path": "/project1/comp/math1", "method": "cook"}, D(METHOD),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.method_destroy_reads_project", "exec_node_method",
     {"node_path": "/project1/comp/math1", "method": "destroy"}, D(METHOD),
     check={"listing": _LISTING, "errors": [_CLEAN, _CLEAN, _CLEAN, _problems(_NEW_ERROR)]})
case("check.script_reads_project", "execute_python_script", _RUN, D(SCRIPT),
     check={"listing": _LISTING, "errors": [_CLEAN, _CLEAN, _CLEAN, _problems(_NEW_ERROR)]})
case("check.script_check_path", "execute_python_script",
     {"script": "pass", "check_path": "/project1/comp/"}, D(SCRIPT),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR, _NEW_WARNING)]})
case("check.script_check_path_root", "execute_python_script",
     {"script": "pass", "check_path": "/"}, D(SCRIPT),
     check={"listing": _LISTING, "errors": [_CLEAN]})
case("check.script_failed_still_checked", "execute_python_script",
     {"script": "boom()", "check_path": "/project1/comp"},
     E("Script execution failed: name 'boom' is not defined"),
     check={"errors": [_CLEAN, _problems(_NEW_ERROR)]})
case("check.script_timeout_no_check", "execute_python_script",
     {"script": "pass", "check_path": "/project1/comp"}, X("ReadTimeout"),
     check={"errors": [_CLEAN]})
case("check.read_tool_has_no_check", "get_td_node_errors", {"node_path": "/project1/comp"},
     D(NODE_ERRORS), check={"errors": [_CLEAN]})
case("check.save_has_no_check", "save_td_project", {}, D(CHECKPOINT),
     check={"errors": [_CLEAN]})
case("check.unknown_argument_note_after_report", "get_td_nodes",
     {"parent_path": "/project1", "made_up": 1}, D(NODES))


def cases() -> list:
    return CASES
