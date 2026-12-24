"""One error collector in the webserver component (ticket 61).

``utils/td_errors.collect`` reads what TouchDesigner reports at or under a path:
errors, warnings, GLSL compile failures, Engine COMP problems and failed Python
callbacks, one record shape for all. ``get_td_node_errors``, ``get_cook_errors``,
``get_error_summary``, ``get_python_exceptions`` and ``get_glsl_status`` are views
over it.

Three parts, all on ONE stand-in network (``network()`` below, read through
fake_td_tree.Tree):

1. The five tools' answers, written out in full. They were written against the
   code BEFORE the collector existed and passed there, so they hold the refactor to
   "the same answers", key order included.
2. The collector's own table: each kind, an error of several lines, TouchDesigner's
   interface on and off, Engine COMPs, one operator without its children.
3. What the ticket changed on purpose: an error of several lines is one entry in
   ``get_glsl_status`` too, and its project scan no longer walks /ui and /sys.
"""
from __future__ import annotations

import json
import os

import pytest
from fake_td_tree import Par, Tree
from live_fakes import load_webserver_module as _load

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_SERVICES = os.path.join(_MODULES_DIR, "mcp", "services")

api = _load(os.path.join(_SERVICES, "api_service.py"), "api_service_one_collector")
monitor = _load(os.path.join(_SERVICES, "error_monitor.py"), "error_monitor_one_collector")
glsl = _load(os.path.join(_SERVICES, "glsl_status.py"), "glsl_status_one_collector")
td_errors = _load(os.path.join(_MODULES_DIR, "utils", "td_errors.py"), "td_errors_one_collector")


# =============================================================================
# The network
# =============================================================================

EXPRESSION = (
    "Traceback (most recent call last):\n"
    "NameError: name 'frequency' is not defined\n"
    "Context:(Parameter: Gain)"
)
BANNER = "The GLSL Shader has compile errors (Use Info DAT to see details)."
COMPILE_LOG = (
    "Pixel Shader Compile Results:\n"
    "ERROR: 0:3: 'vTexCoord' : undeclared identifier\n"
    "Compile Failed\n"
)
# As TouchDesigner gives a failed callback: once as "Error:", once as "Warning:",
# the DAT's path alone on the closing line.
_TRACEBACK_RAW = (
    "Traceback (most recent call last):\n"
    '  File "/project1/script1_callbacks", line 5, in onCook\n'
    "ZeroDivisionError: division by zero"
)
SCRIPT_ERRORS = (
    f"Error: {_TRACEBACK_RAW}\n(/project1/script1_callbacks)\n"
    f"Warning: {_TRACEBACK_RAW}\n(/project1/script1_callbacks)"
)
# ... and as the tools give it (each line without its indent).
TRACEBACK = (
    "Traceback (most recent call last):\n"
    'File "/project1/script1_callbacks", line 5, in onCook\n'
    "ZeroDivisionError: division by zero"
)
CALLBACK = "Python callback failed (callback of /project1/script1):\n" + TRACEBACK
ENGINE_MESSAGE = (
    "Engine COMP: TouchEngine reports component_error=1 (its docked Info CHOP). The "
    "component did not load or stopped; check its File parameter and open the "
    ".tox in TouchDesigner to see the cause."
)
ENGINE_NOTE = (
    "Errors of single operators inside an Engine COMP's loaded component run in "
    "another process and are not visible to these tools. Open the component's "
    ".tox (its File parameter) in TouchDesigner to see them, or check that its "
    "outputs carry the values you expect."
)
LIMITED = "Resolution limited by the non-commercial licence."


def network() -> Tree:
    """A project with one of everything the error tools read:

    =========================  ===========  ==========================================
    operator                   type         what TouchDesigner reports there
    =========================  ===========  ==========================================
    /project1/math1            mathCHOP     an error of three lines (a failed expression)
    /project1/null1            nullTOP      an error of one line
    /project1/level1           levelTOP     a warning
    /project1/glsl1            glslTOP      the compile-failure banner, as a WARNING;
                                            the compiler's lines are in glsl1_info
    /project1/script1          scriptCHOP   nothing: its callback failed, and the
                                            traceback is in script1_callbacks only
    /project1/script1_callbacks textDAT     scriptErrors (twice), and a copy of the
                                            exception line in errors()
    /project1/engine1          engineCOMP   component_error=1 on its docked Info CHOP
    /project1/engine2          engineCOMP   no Info CHOP: its state cannot be read
    /project1/error1           errorDAT     four rows (one repeats the callback, one
                                            is about /ui)
    /ui/dialogs/broken         textDAT      an error, in TouchDesigner's own interface
    /sys/quiet                 nullCHOP     a warning, in TouchDesigner's own interface
    =========================  ===========  ==========================================
    """
    t = Tree()
    t.add("/project1", "containerCOMP")
    t.add("/project1/noise1", "noiseTOP")
    t.add("/project1/math1", "mathCHOP", errors=f"{EXPRESSION} (/project1/math1)")
    t.add("/project1/null1", "nullTOP", errors="Not enough sources specified. (/project1/null1)")
    t.add("/project1/level1", "levelTOP", warnings=f"{LIMITED} (/project1/level1)")
    shader = t.add("/project1/glsl1", "glslTOP", warnings=f"{BANNER} (/project1/glsl1)")
    pixel = t.add("/project1/glsl1_pixel", "textDAT", dock=shader,
                  text="out vec4 fragColor;\nvoid main()\n{ fragColor = vTexCoord; }\n")
    pixel.par.file = Par("shaders/pixel.glsl")
    shader.par.pixeldat = Par("glsl1_pixel", pixel)
    t.add("/project1/glsl1_info", "infoDAT", dock=shader, text=COMPILE_LOG)
    script = t.add("/project1/script1", "scriptCHOP")
    t.add("/project1/script1_callbacks", "textDAT", dock=script, script=SCRIPT_ERRORS,
          errors="ZeroDivisionError: division by zero (/project1/script1_callbacks)")
    engine = t.add("/project1/engine1", "engineCOMP")
    t.add("/project1/engine1_info1", "infoCHOP", dock=engine,
          chans={"engine_error": 0.0, "component_error": 1.0})
    t.add("/project1/engine2", "engineCOMP")
    t.add("/project1/error1", "errorDAT", rows=[
        ["source", "message", "absframe", "frame", "severity", "type"],
        ["/project1/null1", "Not enough sources specified.", "1200", "200", "2", "TOP"],
        ["/project1/noise1", "Cook took longer than a frame.", "1210", "210", "1", "TOP"],
        ["/project1/script1_callbacks", "ZeroDivisionError: division by zero",
         "1220", "220", "abort", "DAT"],
        ["/ui/dialogs/broken", "Invalid OP reference.", "1230", "230", "2", "DAT"],
    ])
    t.add("/ui", "containerCOMP")
    t.add("/ui/dialogs", "containerCOMP")
    t.add("/ui/dialogs/broken", "textDAT", errors="Invalid OP reference. (/ui/dialogs/broken)")
    t.add("/sys", "containerCOMP")
    t.add("/sys/quiet", "nullCHOP", warnings="Time slice is off. (/sys/quiet)")
    return t


@pytest.fixture
def net(monkeypatch):
    tree = network()
    for module in (api, monitor, glsl):
        monkeypatch.setattr(module, "td", tree)
    return tree


def same(got, expected):
    """Equal, and written the same: key order is part of an answer that reaches the
    reader as JSON text (get_td_node_errors)."""
    assert got == expected
    assert json.dumps(got, indent=1) == json.dumps(expected, indent=1)


# =============================================================================
# 1. The five tools' answers, as they were before the collector
# =============================================================================

# ---- get_td_node_errors ---------------------------------------------------------

N_GLSL = {"nodePath": "/project1/glsl1", "nodeName": "glsl1", "opType": "glslTOP",
          "message": f"GLSL COMPILE FAILURE: {BANNER}", "severity": "error",
          "isGlslCompileFailure": True}
N_ENGINE = {"nodePath": "/project1/engine1", "nodeName": "engine1", "opType": "engineCOMP",
            "message": ENGINE_MESSAGE, "severity": "error"}
N_CALLBACK = {"nodePath": "/project1/script1_callbacks", "nodeName": "script1_callbacks",
              "opType": "textDAT", "dockedTo": "/project1/script1", "message": CALLBACK,
              "severity": "error", "isCallbackError": True}
N_MATH = {"nodePath": "/project1/math1", "nodeName": "math1", "opType": "mathCHOP",
          "message": EXPRESSION}
N_NULL = {"nodePath": "/project1/null1", "nodeName": "null1", "opType": "nullTOP",
          "message": "Not enough sources specified."}
N_UI = {"nodePath": "/ui/dialogs/broken", "nodeName": "broken", "opType": "textDAT",
        "message": "Invalid OP reference."}
N_LEVEL = {"nodePath": "/project1/level1", "nodeName": "level1", "opType": "levelTOP",
           "message": LIMITED, "severity": "warning"}
N_SYS = {"nodePath": "/sys/quiet", "nodeName": "quiet", "opType": "nullCHOP",
         "message": "Time slice is off.", "severity": "warning"}
_ENGINES = ["/project1/engine1", "/project1/engine2"]


@pytest.fixture
def service(net):
    return api.TouchDesignerApiService()


def test_node_errors_of_a_component(service):
    same(service.get_node_errors("/project1"), {"success": True, "data": {
        "nodePath": "/project1", "nodeName": "project1", "opType": "containerCOMP",
        "errorCount": 5, "hasErrors": True,
        # compile failures, Engine COMPs, failed callbacks, then errors()
        "errors": [N_GLSL, N_ENGINE, N_CALLBACK, N_MATH, N_NULL],
        "warningCount": 1, "hasWarnings": True, "warnings": [N_LEVEL],
        "glslCompileFailureCount": 1,
        "engineComps": _ENGINES, "engineNote": ENGINE_NOTE,
    }, "error": None})


def test_node_errors_of_the_root_keep_the_interface(service):
    """Asked for a path, this tool answers for all of it: ``/`` holds /ui and /sys."""
    same(service.get_node_errors("/"), {"success": True, "data": {
        "nodePath": "/", "nodeName": "", "opType": "rootCOMP",
        "errorCount": 6, "hasErrors": True,
        "errors": [N_GLSL, N_ENGINE, N_CALLBACK, N_MATH, N_NULL, N_UI],
        "warningCount": 2, "hasWarnings": True, "warnings": [N_LEVEL, N_SYS],
        "glslCompileFailureCount": 1,
        "engineComps": _ENGINES, "engineNote": ENGINE_NOTE,
    }, "error": None})


def test_node_errors_of_one_operator_read_its_docked_callbacks(service):
    same(service.get_node_errors("/project1/script1", recurse=False), {"success": True, "data": {
        "nodePath": "/project1/script1", "nodeName": "script1", "opType": "scriptCHOP",
        "errorCount": 1, "hasErrors": True, "errors": [N_CALLBACK],
        "warningCount": 0, "hasWarnings": False, "warnings": [],
        "glslCompileFailureCount": 0,
    }, "error": None})


def test_node_errors_of_one_operator_leave_its_children_out(service, net):
    data = service.get_node_errors("/project1", recurse=False)["data"]
    assert data["errors"] == [] and data["warnings"] == [] and "engineComps" not in data
    assert ("errors", False) in net.op("/project1").asked
    same(service.get_node_errors("/project1/engine1", recurse=False)["data"], {
        "nodePath": "/project1/engine1", "nodeName": "engine1", "opType": "engineCOMP",
        "errorCount": 1, "hasErrors": True, "errors": [N_ENGINE],
        "warningCount": 0, "hasWarnings": False, "warnings": [],
        "glslCompileFailureCount": 0,
        "engineComps": ["/project1/engine1"], "engineNote": ENGINE_NOTE,
    })


def test_node_errors_name_an_operator_that_is_gone(service, net):
    """TouchDesigner's text can name an operator that no longer answers. An error
    keeps the path it names, with no name and type; a warning is put at the
    operator that was asked for."""
    net.op("/project1")._errors = "Cook failed. (/project1/gone)"
    net.op("/project1")._warnings = "Old warning. (/project1/gone)"
    data = service.get_node_errors("/project1", recurse=False)["data"]
    assert data["errors"] == [{"nodePath": "/project1/gone", "nodeName": "", "opType": "",
                               "message": "Cook failed."}]
    assert data["warnings"] == [{"nodePath": "/project1", "nodeName": "project1",
                                 "opType": "containerCOMP", "message": "Old warning.",
                                 "severity": "warning"}]


def test_node_errors_put_a_line_without_a_path_at_the_asked_operator(service, net):
    net.op("/project1/noise1")._errors = "Something failed"
    net.op("/project1/noise1")._warnings = "compile error in the shader"
    data = service.get_node_errors("/project1/noise1", recurse=False)["data"]
    assert data["errors"] == [
        # a warning that names GLSL and a compile failure is promoted without a path
        {"nodePath": "/project1/noise1", "nodeName": "noise1", "opType": "noiseTOP",
         "message": "GLSL COMPILE FAILURE: compile error in the shader", "severity": "error",
         "isGlslCompileFailure": True},
        {"nodePath": "/project1/noise1", "nodeName": "noise1", "opType": "noiseTOP",
         "message": "Something failed"}]


def test_node_errors_of_a_path_that_is_not_there(service):
    r = service.get_node_errors("/project1/nope")
    assert r["success"] is False and r["error"] == "Node not found at path: /project1/nope"


# ---- get_cook_errors / get_error_summary / get_python_exceptions -------------------

def _m(source, message, kind, op_type, severity="error", **more):
    return {"source": source, **{k: v for k, v in more.items() if k == "docked_to"},
            "message": message, "absframe": more.get("absframe", 0),
            "frame": more.get("frame", 0), "severity": severity, "type": op_type,
            "kind": kind, **{k: v for k, v in more.items() if k.startswith("_")}}


M_GLSL = _m("/project1/glsl1", f"GLSL COMPILE FAILURE: {BANNER}", "glsl_compile_failure", "glslTOP")
M_DAT_NULL = _m("/project1/null1", "Not enough sources specified.", "error_dat", "TOP",
                absframe=1200, frame=200, _dat_path="/project1/error1", _row=1)
M_DAT_NOISE = _m("/project1/noise1", "Cook took longer than a frame.", "error_dat", "TOP",
                 "warning", absframe=1210, frame=210, _dat_path="/project1/error1", _row=2)
M_DAT_UI = _m("/ui/dialogs/broken", "Invalid OP reference.", "error_dat", "DAT",
              absframe=1230, frame=230, _dat_path="/project1/error1", _row=4)
M_MATH = _m("/project1/math1", EXPRESSION, "op_errors", "mathCHOP")
M_NULL = _m("/project1/null1", "Not enough sources specified.", "op_errors", "nullTOP")
M_UI = _m("/ui/dialogs/broken", "Invalid OP reference.", "op_errors", "textDAT")
M_ENGINE = _m("/project1/engine1", ENGINE_MESSAGE, "engine_status", "engineCOMP")
M_CALLBACK = _m("/project1/script1_callbacks", CALLBACK, "script_error", "textDAT",
                docked_to="/project1/script1")
M_LEVEL = _m("/project1/level1", LIMITED, "op_warnings", "levelTOP", "warning")
M_SYS = _m("/sys/quiet", "Time slice is off.", "op_warnings", "nullCHOP", "warning")

NOTES = {
    "scope_path": "/", "error_dats_found": 1,
    # entries in errors() and in warnings(), before any was dropped or left out
    "op_errors_lines": 4, "op_warnings_lines": 3,
    "error_dat_paths": ["/project1/error1"],
    "engine_comps": _ENGINES, "engine_note": ENGINE_NOTE,
    "engine_status_unread": ["/project1/engine2"],
    "script_errors": 1,
}


@pytest.fixture
def errors_service(net):
    return monitor.ErrorMonitorService()


def test_the_record_shape_of_a_monitor_entry():
    same(M_CALLBACK, {"source": "/project1/script1_callbacks", "docked_to": "/project1/script1",
                      "message": CALLBACK, "absframe": 0, "frame": 0, "severity": "error",
                      "type": "textDAT", "kind": "script_error"})
    same(M_DAT_NULL, {"source": "/project1/null1", "message": "Not enough sources specified.",
                      "absframe": 1200, "frame": 200, "severity": "error", "type": "TOP",
                      "kind": "error_dat", "_dat_path": "/project1/error1", "_row": 1})


def test_cook_errors_of_the_project(errors_service):
    """The compile failure first, then errors, then warnings; the Error DAT's row and
    errors()'s copy of the failed callback are dropped; three entries of
    TouchDesigner's own interface are left out and counted."""
    same(errors_service.get_cook_errors(include_interface=False), {"success": True, "data": {
        "errors": [M_GLSL, M_DAT_NULL, M_MATH, M_NULL, M_ENGINE, M_CALLBACK,
                   M_DAT_NOISE, M_LEVEL],
        "total_count": 8, "matched_count": 8, "interface_left_out": 3, "notes": NOTES,
    }})


def test_cook_errors_with_the_interface(errors_service):
    same(errors_service.get_cook_errors(), {"success": True, "data": {
        "errors": [M_GLSL, M_DAT_NULL, M_DAT_UI, M_MATH, M_NULL, M_UI, M_ENGINE, M_CALLBACK,
                   M_DAT_NOISE, M_LEVEL, M_SYS],
        "total_count": 11, "matched_count": 11, "interface_left_out": 0, "notes": NOTES,
    }})


def test_cook_errors_filters_and_limit(errors_service):
    d = errors_service.get_cook_errors(severity_filter="warning", include_interface=False)["data"]
    assert d["errors"] == [M_DAT_NOISE, M_LEVEL] and d["interface_left_out"] == 3
    d = errors_service.get_cook_errors(source_filter="null1", include_interface=False)["data"]
    assert d["errors"] == [M_DAT_NULL, M_NULL]
    d = errors_service.get_cook_errors(limit=2, include_interface=False)["data"]
    assert d["errors"] == [M_GLSL, M_DAT_NULL]
    assert (d["total_count"], d["matched_count"]) == (2, 8)


def test_error_summary_of_the_project(errors_service):
    same(errors_service.get_error_summary(include_interface=False), {"success": True, "data": {
        "summary": {
            "info": {"count": 0, "latest": None},
            "warning": {"count": 2, "latest": M_DAT_NOISE},
            "error": {"count": 6, "latest": M_DAT_NULL},
            "fatal": {"count": 0, "latest": None},
        },
        "total_count": 8, "interface_left_out": 3, "notes": NOTES,
    }})
    with_interface = errors_service.get_error_summary()["data"]
    assert with_interface["total_count"] == 11 and with_interface["interface_left_out"] == 0
    assert with_interface["summary"]["error"] == {"count": 8, "latest": M_DAT_UI}


def test_python_exceptions_of_the_project(errors_service):
    """Failed callbacks first, then records that read as Python; warnings and the
    compile failure are not Python exceptions."""
    same(errors_service.get_python_exceptions(include_interface=False), {"success": True, "data": {
        "exceptions": [M_CALLBACK, M_MATH],
        "total_count": 2, "interface_left_out": 3, "notes": NOTES,
    }})
    assert errors_service.get_python_exceptions(limit=1, include_interface=False)["data"][
        "exceptions"] == [M_CALLBACK]


def test_the_monitor_says_which_read_failed(errors_service, net, monkeypatch):
    def boom(recurse=False):
        raise RuntimeError("errors() is not available")

    monkeypatch.setattr(net.root, "errors", boom)
    d = errors_service.get_cook_errors(include_interface=False)["data"]
    assert d["notes"]["op_errors_scan_error"] == "errors() is not available"
    assert d["notes"]["op_errors_lines"] == 0
    # the other sources are still read
    assert d["errors"] == [M_GLSL, M_DAT_NULL, M_ENGINE, M_CALLBACK, M_DAT_NOISE, M_LEVEL]


# ---- get_glsl_status ---------------------------------------------------------------

GLSL1_STATUS = {
    "node_path": "/project1/glsl1", "op_type": "glslTOP", "is_glsl": True,
    "ok": False, "compiled": False, "compile_failed": True, "cooking_off": None,
    "errors": [],
    "warnings": [f"{BANNER} (/project1/glsl1)"],
    "compiler_log": COMPILE_LOG,
    "compiler_errors": ["ERROR: 0:3: 'vTexCoord' : undeclared identifier", "Compile Failed"],
    "shader_sources": [{"par": "pixeldat", "dat": "/project1/glsl1_pixel",
                        "dat_name": "glsl1_pixel", "file": "shaders/pixel.glsl"}],
    "shader_pars": ["pixeldat"], "unused_shader_pars": [],
}


@pytest.fixture
def glsl_service(net):
    return glsl.GlslStatusService()


def test_glsl_status_of_a_shader_that_failed(glsl_service, net):
    same(glsl_service.get_glsl_status("/project1/glsl1"),
         {"success": True, "data": GLSL1_STATUS, "error": None})
    assert net.op("/project1/glsl1").cooked == 1          # cooked before it is read


def test_glsl_status_of_a_shader_file(glsl_service):
    same(glsl_service.get_glsl_status(file_path="shaders/pixel.glsl"), {"success": True, "data": {
        "file_path": "shaders/pixel.glsl",
        "matched_dats": ["/project1/glsl1_pixel"],
        "checked_ops": ["/project1/glsl1"],
        "ok": False, "compiled": False, "compile_failed": True,
        "statuses": [GLSL1_STATUS],
    }, "error": None})


def test_glsl_status_of_an_operator_that_is_no_shader(glsl_service, net):
    same(glsl_service.get_glsl_status("/project1/null1")["data"], {
        "node_path": "/project1/null1", "op_type": "nullTOP", "is_glsl": False,
        "ok": False, "compiled": False, "compile_failed": False, "cooking_off": None,
        "errors": ["Not enough sources specified. (/project1/null1)"], "warnings": [],
        "compiler_log": "", "compiler_errors": [], "shader_sources": [], "shader_pars": [],
        "unused_shader_pars": [],
    })
    assert net.op("/project1/null1").cooked == 0
    clean = glsl_service.get_glsl_status("/project1/noise1")["data"]
    assert clean["ok"] is True and clean["errors"] == [] and clean["warnings"] == []


def test_glsl_status_reads_only_the_operator_itself(glsl_service, net):
    """Not its children, not its docked DATs' callbacks, not Engine COMPs."""
    data = glsl_service.get_glsl_status("/project1")["data"]
    assert data["errors"] == [] and data["warnings"] == [] and data["ok"] is True
    assert net.op("/project1").asked == [("errors", False), ("warnings", False)]


def test_the_receipt_after_an_edit_carries_the_same_warnings(glsl_service, net):
    receipt = glsl_service.receipt_for_mutation(net.op("/project1/glsl1"), {"pixeldat": "x"})
    assert receipt["compile_failed"] is True and receipt["ok"] is False
    assert receipt["warnings"] == [f"{BANNER} (/project1/glsl1)"]
    assert receipt["compiler_errors"] == GLSL1_STATUS["compiler_errors"]


# =============================================================================
# 2. The collector
# =============================================================================

def _f(kind, path, name, op_type, message, named=True, found=True, docked_to=None):
    return {"kind": kind, "path": path, "named": path if named else None, "found": found,
            "name": name, "op_type": op_type, "message": message, "docked_to": docked_to}


F_MATH = _f("error", "/project1/math1", "math1", "mathCHOP", EXPRESSION)
F_NULL = _f("error", "/project1/null1", "null1", "nullTOP", "Not enough sources specified.")
F_UI = _f("error", "/ui/dialogs/broken", "broken", "textDAT", "Invalid OP reference.")
F_LEVEL = _f("warning", "/project1/level1", "level1", "levelTOP", LIMITED)
F_SYS = _f("warning", "/sys/quiet", "quiet", "nullCHOP", "Time slice is off.")
F_GLSL = _f("glsl_compile", "/project1/glsl1", "glsl1", "glslTOP", BANNER)
F_ENGINE = _f("engine", "/project1/engine1", "engine1", "engineCOMP", ENGINE_MESSAGE, named=False)
F_CALLBACK = _f("script", "/project1/script1_callbacks", "script1_callbacks", "textDAT",
                TRACEBACK, docked_to="/project1/script1")


def test_one_record_shape_for_every_kind():
    tree = network()
    got = td_errors.collect(tree.op("/project1"), tree)
    same(got, {
        # errors(), then warnings() (a compile failure where the warning stood), then
        # Engine COMPs, then failed callbacks
        "findings": [F_MATH, F_NULL, F_LEVEL, F_GLSL, F_ENGINE, F_CALLBACK],
        "left_out": [],
        # entries TouchDesigner's text held, before the callback's copy was dropped
        "read": {"errors": 3, "warnings": 2, "script": 1},
        "engine_comps": _ENGINES,
        "engine_unread": ["/project1/engine2"],
        "glsl_unread": [],
        "cooking_off": [],
        "unread": {},
    })
    # ... and the failed compile only an Info DAT tells of, on a GLSL COMP (ticket 165)
    comp = tree.add("/project1/glslcomp1", "glslCOMP")
    tree.add("/project1/glslcomp1_info", "infoDAT", dock=comp, text=COMPILE_LOG)
    got = td_errors.collect(tree.op("/project1"), tree)
    assert sorted({f["kind"] for f in got["findings"]}) == sorted(td_errors.KINDS)
    assert all(list(f) == list(F_MATH) for f in got["findings"])


def test_an_error_of_several_lines_is_one_finding():
    tree = network()
    found = td_errors.collect(tree.op("/project1/math1"), tree, recurse=False)["findings"]
    assert found == [F_MATH] and found[0]["message"].count("\n") == 2
    assert td_errors.finding_text(found[0]) == f"{EXPRESSION} (/project1/math1)"


def test_the_interface_is_left_out_unless_asked():
    tree = network()
    project = td_errors.collect(tree.root, tree)
    assert project["findings"] == [F_MATH, F_NULL, F_LEVEL, F_GLSL, F_ENGINE, F_CALLBACK]
    assert project["left_out"] == [F_UI, F_SYS]
    assert project["read"] == {"errors": 4, "warnings": 3, "script": 1}
    everything = td_errors.collect(tree.root, tree, include_interface=True)
    assert everything["findings"] == [F_MATH, F_NULL, F_UI, F_LEVEL, F_GLSL, F_SYS,
                                      F_ENGINE, F_CALLBACK]
    assert everything["left_out"] == []


def test_asked_inside_the_interface_it_is_still_left_out_unless_asked():
    tree = network()
    assert td_errors.collect(tree.op("/ui"), tree)["findings"] == []
    assert td_errors.collect(tree.op("/ui"), tree)["left_out"] == [F_UI]
    assert td_errors.collect(tree.op("/ui"), tree, include_interface=True)["findings"] == [F_UI]


def test_one_operator_without_its_children():
    tree = network()
    assert td_errors.collect(tree.op("/project1"), tree, recurse=False)["findings"] == []
    # asked for a Script CHOP, the DAT docked to it is where the traceback is
    assert td_errors.collect(tree.op("/project1/script1"), tree, recurse=False)["findings"] == [
        F_CALLBACK]
    engine = td_errors.collect(tree.op("/project1/engine1"), tree, recurse=False)
    assert engine["findings"] == [F_ENGINE] and engine["engine_comps"] == ["/project1/engine1"]


def test_only_the_kinds_asked_for_are_read():
    tree = network()
    project = tree.op("/project1")
    got = td_errors.collect(project, tree, kinds=("error", "warning", "glsl_compile"))
    # no callbacks read: errors()'s copy of the failed callback is not dropped
    copy = _f("error", "/project1/script1_callbacks", "script1_callbacks", "textDAT",
              "ZeroDivisionError: division by zero")
    assert got["findings"] == [F_MATH, F_NULL, copy, F_LEVEL, F_GLSL]
    assert got["engine_comps"] == [] and got["read"] == {"errors": 3, "warnings": 2, "script": 0}
    assert project.asked == [("errors", True), ("warnings", True)]
    assert td_errors.collect(project, tree, kinds=("engine",))["findings"] == [F_ENGINE]
    assert td_errors.collect(project, tree, kinds=("script",))["findings"] == [F_CALLBACK]
    assert td_errors.collect(project, tree, kinds=("warning",))["findings"] == [F_LEVEL]
    assert td_errors.collect(project, tree, kinds=("glsl_compile",))["findings"] == [F_GLSL]


def test_a_path_that_is_gone_and_a_line_without_a_path():
    tree = network()
    noise = tree.op("/project1/noise1")
    noise._errors = "Cook failed. (/project1/gone)\nSomething failed"
    found = td_errors.collect(noise, tree, recurse=False)["findings"]
    assert found == [
        _f("error", "/project1/gone", "", "", "Cook failed.", found=False),
        # no path in the text: the finding is put at the operator that was read
        _f("error", "/project1/noise1", "noise1", "noiseTOP", "Something failed", named=False),
    ]
    assert td_errors.finding_text(found[1]) == "Something failed"


def test_an_operator_that_tests_false_is_still_found():
    """Whether an operator is there is an identity test (ticket 62): its truth
    value is TouchDesigner's to define."""
    tree = network()
    type(tree.op("/project1/null1")).__bool__ = lambda self: False
    try:
        found = td_errors.collect(tree.op("/project1/null1"), tree, recurse=False)["findings"]
    finally:
        del type(tree.op("/project1/null1")).__bool__
    assert found == [F_NULL]


@pytest.mark.parametrize("op_type, text, kind", [
    ("glslTOP", "Compile failed, see the log.", "glsl_compile"),     # a GLSL operator's own
    ("nullTOP", "Compile failed, see the log.", "warning"),          # not GLSL, GLSL not named
    ("nullTOP", "The shader has compile errors.", "glsl_compile"),   # names itself
    ("glslTOP", "Uniform uTime is not used.", "warning"),
])
def test_a_compile_failure_among_the_warnings(op_type, text, kind):
    tree = Tree()
    tree.add("/a", op_type, warnings=f"{text} (/a)")
    assert [f["kind"] for f in td_errors.collect(tree.op("/a"), tree)["findings"]] == [kind]
    assert td_errors.glsl_failure_text(text) == f"GLSL COMPILE FAILURE: {text}"


def test_a_source_that_cannot_be_read_is_named_and_the_rest_is_read():
    tree = network()
    project = tree.op("/project1")

    def boom(recurse=False):
        raise RuntimeError("warnings() is not available")

    project.warnings = boom
    got = td_errors.collect(project, tree)
    assert got["unread"] == {"warnings": "warnings() is not available"}
    assert got["findings"] == [F_MATH, F_NULL, F_ENGINE, F_CALLBACK]


def test_the_project_walk_leaves_the_interface_out():
    tree = network()
    assert [o.path for o in td_errors.project_roots(tree.root)] == ["/project1"]
    walked = td_errors.project_ops(tree.root)
    assert walked[0].path == "/project1" and len(walked) == 14
    assert not any(td_errors.is_interface_path(o.path) for o in walked)
    # an operator at the top that is no component has nothing below it
    tree.add("/note1", "textDAT").findChildren = None
    assert "/note1" in [o.path for o in td_errors.project_ops(tree.root)]


# =============================================================================
# 3. What ticket 61 changed on purpose
# =============================================================================

def test_glsl_status_keeps_an_error_of_several_lines_together(glsl_service):
    """It was three entries, one per line, and only the last named the operator."""
    data = glsl_service.get_glsl_status("/project1/math1")["data"]
    assert data["errors"] == [f"{EXPRESSION} (/project1/math1)"]
    assert data["ok"] is False and data["compile_failed"] is False


def test_the_shader_file_scan_does_not_walk_the_interface(glsl_service, net):
    """A DAT in /ui synced to a file of the same name is not the project's shader,
    and /ui and /sys (about 32,000 operators) are not walked at all.

    This stand-in's root hands /ui and /sys back from ``findChildren()``. The root
    of TouchDesigner 2025.33550 does not (measured 2026-12-23: 847 operators from
    ``op('/').findChildren()``, none of them under /ui or /sys), so there the old
    plain walk scanned the same operators. The test holds the rule for a
    TouchDesigner that does hand them back."""
    theirs = net.add("/ui/dialogs/pixel", "textDAT")
    theirs.par.file = Par("C:/TouchDesigner/ui/pixel.glsl")
    walked = []
    for top in ("/ui", "/sys"):
        monkeypatch_walk = net.op(top).findChildren
        net.op(top).findChildren = lambda *a, _w=monkeypatch_walk, _t=top, **k: (
            walked.append(_t), _w(*a, **k))[1]
    data = glsl_service.get_glsl_status(file_path="pixel.glsl")["data"]
    assert data["matched_dats"] == ["/project1/glsl1_pixel"]
    assert walked == []
    missing = glsl_service.get_glsl_status(file_path="nowhere.glsl")
    assert missing["success"] is False and "scanned 14 ops" in missing["error"]


def test_the_client_shows_a_finding_of_several_lines_under_one_bullet(live_server):
    client = live_server.td_live_client
    lines = client._glsl_status_lines({
        "node_path": "/project1/math1", "op_type": "mathCHOP", "ok": False, "compiled": True,
        "errors": [f"{EXPRESSION} (/project1/math1)"], "warnings": [], "compiler_errors": [],
    })
    assert lines[1:] == ["**Op errors:**", (
        "  - Traceback (most recent call last):\n"
        "    NameError: name 'frequency' is not defined\n"
        "    Context:(Parameter: Gain) (/project1/math1)")]
    # the verdict lines are unchanged
    assert client._glsl_status_lines({"node_path": "/g", "op_type": "glslTOP",
                                      "compile_failed": True})[0] == "❌ GLSL COMPILE FAILED: `/g` (glslTOP)"
    assert client._glsl_status_lines({"node_path": "/g", "op_type": "glslTOP", "ok": True,
                                      "compiled": True})[0] == "✅ GLSL COMPILE OK: `/g` (glslTOP)"
    # ticket 79: "ok" alone is not a pass; the Info DAT must say the shader compiled
    assert client._glsl_status_lines({"node_path": "/g", "op_type": "glslTOP", "ok": True,
                                      "compiler_log": ""})[0] == "⚠️ NO COMPILE RESULT: `/g` (glslTOP)"
    assert client._glsl_status_lines({"node_path": "/g", "op_type": "glslTOP",
                                      "ok": True})[0] == "⚠️ NO COMPILE RESULT: `/g` (glslTOP)"
