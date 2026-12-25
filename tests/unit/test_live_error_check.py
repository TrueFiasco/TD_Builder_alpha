"""The live edit tools check for new errors themselves.

After an edit that reached TouchDesigner, the client reads the errors and warnings of
the edited component (the whole project for a rename or delete, leaving out
TouchDesigner's own /ui and /sys) and says which were not there just before the edit,
which are still there and which are gone, or that nothing is new (ticket 222); when the
check could not run, one short line says so. When TouchDesigner does not answer the read
before the edit in time, the edit is not sent at all (ticket 194).

The client runs end to end here: its real TDClient talks to a stand-in TouchDesigner
through httpx's MockTransport, so every request the check sends is seen.
"""
from __future__ import annotations

import asyncio
import functools
import importlib.util
import json
import os
import re
import sys

import httpx
import pytest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_CLIENT_PY = os.path.join(_REPO_ROOT, "MCP", "live_client", "td_live_client.py")


def _load_client():
    spec = importlib.util.spec_from_file_location("td_live_client_error_check", _CLIENT_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load_client()
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _ok(data):
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _problem(path, message, severity="error"):
    return {"nodePath": path, "nodeName": path.rsplit("/", 1)[-1], "opType": "mathCHOP",
            "message": message, "severity": severity}


class FakeTD:
    """A stand-in TouchDesigner: a few operators, the problems on them, and the
    routes the edit tools and the check use. ``edit`` decides what an edit does."""

    def __init__(self):
        self.top = ["local", "project1", "ui", "sys"]
        self.paths = {"/local", "/project1", "/project1/comp", "/project1/comp/math1",
                      "/project1/other", "/ui", "/sys"}
        self.problems = [_problem("/ui/dialogs/x", "interface warning", "warning")]
        self.requests = []
        self.not_checked = []                      # GLSL COMPs the component did not read
        self.why = "cooking is switched off"       # and why
        self.listed = 200                          # so many operators the component names
        self.timeline = lambda: {"frame": len(self.requests), "rate": 60.0, "playing": True}
        self.edit = lambda request: None          # may change self.problems / self.paths
        self.edit_response = None                  # default: a success for the route
        self.fail = None                           # (method, path, n) -> exception or Response

    def handle(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        params = dict(request.url.params)
        for there in [p["nodePath"] for p in self.problems]:    # what has a problem is there,
            while there:                                        # and all that is around it
                self.paths.add(there)
                there = there.rpartition("/")[0]
        self.requests.append((method, path, params.get("nodePath") or params.get("parentPath")))
        n = len(self.requests)
        if self.fail is not None:
            outcome = self.fail(method, path, n)
            if isinstance(outcome, Exception):
                raise outcome
            if isinstance(outcome, httpx.Response):
                return outcome
        if method == "GET" and path == "/api/td/server/td":
            timeline = self.timeline()
            return _ok({"server": "TouchDesigner", **({"timeline": timeline} if timeline else {})})
        if method == "GET" and path == "/api/nodes" and params["parentPath"] != "/":
            where = params["parentPath"]
            if where not in self.paths:
                said = f"Parent node not found at path: {where}"
            elif where.endswith("1") and where != "/project1":      # no component: no children
                said = "'td.mathCHOP' object has no attribute 'findChildren'"
            else:
                inside = sorted(p for p in self.paths if p.rpartition("/")[0] == where)
                shown = inside[:int(params.get("limit", self.listed))]
                return _ok({"nodes": [{"name": p.rpartition("/")[2], "path": p} for p in shown],
                            "totalCount": len(inside), "returnedCount": len(shown),
                            "truncated": len(inside) > len(shown)})
            return httpx.Response(200, json={"success": False, "data": None, "error": said})
        if method == "GET" and path == "/api/nodes":
            nodes = [{"name": name, "path": "/" + name, "opType": "baseCOMP"}
                     for name in self.top[:int(params.get("limit", self.listed))]]
            return _ok({"nodes": nodes, "totalCount": len(self.top), "returnedCount": len(nodes),
                        "truncated": len(self.top) > len(nodes)})
        if method == "GET" and path == "/api/nodes/errors":
            where = params["nodePath"]
            if where not in self.paths:
                return httpx.Response(200, json={"success": False, "data": None,
                                                 "error": f"Node not found at path: {where}"})
            inside = [p for p in self.problems
                      if p["nodePath"] == where or p["nodePath"].startswith(where.rstrip("/") + "/")]
            errors = [p for p in inside if p["severity"] == "error"]
            warnings = [p for p in inside if p["severity"] == "warning"]
            data = {"nodePath": where, "errorCount": len(errors), "errors": errors,
                    "warningCount": len(warnings), "warnings": warnings}
            if self.not_checked:
                data["glslNotChecked"] = [{"path": p, "why": self.why}
                                          for p in self.not_checked]
                data["glslNote"] = "each of these may be broken"
            return _ok(data)
        self.edit(request)
        if self.edit_response is not None:
            return self.edit_response
        return _ok(_EDIT_ANSWERS[(method, path)])

    def write(self, path):
        """A DAT gets a new text, whatever it is: the failure of its callback is dropped at
        once, and comes back only when the callback fails again (read on a Parameter Execute
        DAT, 2025.33550)."""
        self.problems = [p for p in self.problems
                         if not (p["nodePath"] == path and p.get("isCallbackError"))]

    def scanned(self):
        return [where for method, path, where in self.requests
                if method == "GET" and path == "/api/nodes/errors"]

    def edits(self):
        return [(m, p) for m, p, _ in self.requests if m != "GET"]

    def looked_up(self):
        return [where for method, path, where in self.requests
                if (method, path) == ("GET", "/api/nodes") and where != "/"]


_EDIT_ANSWERS = {
    ("POST", "/api/td/server/exec"): {"result": 1, "stdout": "", "stderr": ""},
    ("PATCH", "/api/nodes/detail"): {"path": "/project1/comp/math1", "updated": ["gain"],
                                     "failed": [], "readBack": {"gain": 2}},
    ("DELETE", "/api/nodes"): {"deleted": True},
    ("POST", "/api/nodes"): {"result": {"name": "math2", "path": "/project1/comp/math2",
                                        "opType": "mathCHOP", "nodeX": 0, "nodeY": 0}},
    ("POST", "/api/td/nodes/exec"): {"result": None},
    ("POST", "/api/nodes/wire"): {"node": "/project1/comp/math1", "inputIndex": 0,
                                  "action": "connect", "inputs": []},
}


@pytest.fixture()
def td(monkeypatch):
    fake = FakeTD()
    transport = httpx.MockTransport(fake.handle)
    monkeypatch.setattr(live.httpx, "AsyncClient",
                        functools.partial(_REAL_ASYNC_CLIENT, transport=transport))
    monkeypatch.delenv("TD_LIVE_ERROR_CHECK", raising=False)
    monkeypatch.setattr(live.td_stall_probe, "diagnose", lambda *a, **k: None)
    return fake


def _call(tool, arguments):
    return asyncio.run(live.call_live_tool(tool, arguments))


def _text(content):
    return "\n\n".join(getattr(block, "text", "") for block in content)


def _breaks(fake, path, message="Error: TypeError: 'NoneType' object is not subscriptable"):
    def edit(_request):
        fake.problems.append(_problem(path, message))
    fake.edit = edit


# ---- nothing new ------------------------------------------------------------

_NOTHING = "Error check: nothing new in /project1/comp."
_NOTHING_IN_PROJECT = "Error check: nothing new in the project (without /ui and /sys)."


def test_an_edit_that_breaks_nothing_adds_one_line_and_two_reads(td):
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert not isinstance(out, live.LiveFailure)
    assert len(out) == 2 and out[0].text.startswith("Updated 1 parameters")
    assert out[1].text == _NOTHING
    # the component and the timeline were read before and after the edit, nothing else
    assert td.scanned() == ["/project1/comp", "/project1/comp"]
    assert td.edits() == [("PATCH", "/api/nodes/detail")]
    assert len(td.requests) == 5


def test_an_old_problem_is_never_reported_as_new(td):
    td.problems.append(_problem("/project1/comp/math1", "an old error"))
    _breaks(td, "/project1/comp/math1", "a new error")
    text = _text(_call("update_td_node_parameters",
                       {"node_path": "/project1/comp/math1", "properties": {"gain": 2}}))
    new, old = text.split("Still there from before")
    assert "1 new problem" in new and "a new error" in new and "an old error" not in new
    assert "an old error" in old


# ---- what is reported --------------------------------------------------------

def test_a_new_error_in_the_component_is_reported_with_its_path(td):
    _breaks(td, "/project1/comp/math1")
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert not isinstance(out, live.LiveFailure)       # the edit itself worked
    assert len(out) == 2
    report = out[1].text
    assert report.startswith("Error check: 1 new problem in /project1/comp since this edit:")
    assert "- error in /project1/comp/math1: Error: TypeError" in report


# ---- a GLSL COMP whose shader the component did not read (ticket 165) -------

_GLSL = "/project1/comp/glsl1"
_GLSL_FAILED = ("GLSL COMPILE FAILURE: the Info DAT /project1/comp/glsl1_info says:\n"
                "ERROR: /project1/comp/glsl1_pixel:3: 'x' : undeclared identifier")
_GLSL_LINE = ("- error in /project1/comp/glsl1: GLSL COMPILE FAILURE: the Info DAT "
              "/project1/comp/glsl1_info says: | ERROR: /project1/comp/glsl1_pixel:3: 'x' : "
              "undeclared identifier")


def _gain(td):
    return _call("update_td_node_parameters",
                 {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})


def test_one_that_is_not_checked_after_the_edit_is_not_a_new_problem(td):
    td.edit = lambda request: td.not_checked.append(_GLSL)
    assert [block.text for block in _gain(td)[1:]] == [
        _NOTHING + " 1 GLSL COMP was not checked (cooking is switched off)."]


_LEFT_LINE = ("Error check: these GLSL COMPs were not checked after this edit, since compiling the "
              "shaders before them took the time one read has: {}. Each may be broken: call "
              "get_glsl_status on it, or get_td_node_errors again, which goes further.")


def test_one_the_limit_left_out_is_said_and_not_counted_as_a_problem(td):
    """An edit that changes many shaders: silence would call the rest clean."""
    td.why = "left for the next call"
    td.edit = lambda request: td.not_checked.append(_GLSL)
    out = _gain(td)
    assert [block.text for block in out[1:]] == [_NOTHING + "\n" + _LEFT_LINE.format(_GLSL)]


def test_those_the_limit_left_out_come_after_the_new_problems(td):
    td.why = "left for the next call"
    td.not_checked = [f"/project1/comp/g{n}" for n in range(7)]      # before the edit too
    _breaks(td, "/project1/comp/math1")
    lines = _gain(td)[1].text.splitlines()
    assert lines[0] == "Error check: 1 new problem in /project1/comp since this edit:"
    assert lines[2:] == [_LEFT_LINE.format(", ".join(td.not_checked[:5]) + " and 2 more")]


def test_the_client_knows_the_component_s_words_for_it():
    import re
    source = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules", "utils", "td_errors.py")
    with open(source, encoding="utf-8") as f:
        assert re.search(r'^GLSL_LEFT = "(.*)"$', f.read(), re.M).group(1) == live._GLSL_LEFT


def test_a_shader_the_edit_broke_is_reported_with_its_place(td):
    _breaks(td, _GLSL, _GLSL_FAILED)
    assert _gain(td)[1].text.splitlines()[1:] == [_GLSL_LINE]


def test_a_failure_found_only_after_the_edit_is_not_called_the_edit_s(td):
    """The read before the edit stopped at its limit, the one after it got further."""
    td.not_checked.append(_GLSL)

    def edit(_request):
        td.not_checked.clear()
        td.problems.append(dict(_problem(_GLSL, _GLSL_FAILED), isGlslCompileFailure=True))
    td.edit = edit
    assert _gain(td)[1].text.splitlines()[1:] == [
        _GLSL_LINE + " (not checked before the edit, so it may be older)"]


def test_new_warnings_count_too_and_errors_come_first(td):
    def edit(_request):
        td.problems.append(_problem("/project1/comp/b", "a new warning", "warning"))
        td.problems.append(_problem("/project1/comp/a", "a new error"))
    td.edit = edit
    report = _call("update_td_node_parameters",
                   {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})[1].text
    assert report.startswith("Error check: 2 new problems in /project1/comp since this edit:")
    assert report.index("a new error") < report.index("a new warning")
    assert "- warning in /project1/comp/b: a new warning" in report


def test_a_multi_line_message_stays_on_one_line(td):
    _breaks(td, "/project1/comp/math1",
            "Traceback\n  File \"<op>\", line 1\nTypeError: bad (/project1/comp/math1)")
    report = _call("update_td_node_parameters",
                   {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})[1].text
    line = next(l for l in report.splitlines() if l.startswith("- error"))
    assert "Traceback | File \"<op>\", line 1 | TypeError: bad" in line


def test_a_long_list_is_cut_and_says_where_the_rest_is(td):
    def edit(_request):
        for i in range(25):
            td.problems.append(_problem(f"/project1/comp/n{i:02d}", f"broken {i}"))
    td.edit = edit
    report = _call("update_td_node_parameters",
                   {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})[1].text
    assert report.startswith("Error check: 25 new problems in /project1/comp")
    assert sum(1 for l in report.splitlines() if l.startswith("- ")) == live.ERROR_CHECK_SHOWN
    assert "15 more" in report and 'get_td_node_errors(node_path="/project1/comp")' in report


def test_the_path_is_not_repeated_when_the_message_starts_with_it(td):
    _breaks(td, "/project1/comp/math1",
            "/project1/comp/math1:  Error: TypeError: bad\nContext:(Parameter: Multiply)")
    report = _call("update_td_node_parameters",
                   {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})[1].text
    assert "- error in /project1/comp/math1: Error: TypeError: bad | Context:(Parameter: Multiply)" in report


def test_a_very_long_message_is_shortened(td):
    _breaks(td, "/project1/comp/math1", "x" * 5000)
    report = _call("update_td_node_parameters",
                   {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})[1].text
    assert len(report) < 1000


# ---- the scope ---------------------------------------------------------------

def test_creating_a_node_checks_the_component_it_is_created_in(td):
    _breaks(td, "/project1/comp/math2")
    report = _text(_call("create_td_node", {"parent_path": "/project1/comp",
                                            "node_type": "mathCHOP", "node_name": "math2",
                                            "nodeX": 0, "nodeY": 0}))
    assert td.scanned() == ["/project1/comp", "/project1/comp"]
    assert "1 new problem in /project1/comp" in report


def test_a_method_call_checks_the_component_the_node_is_in(td):
    _call("exec_node_method", {"node_path": "/project1/comp/math1", "method": "cook",
                               "args": [], "kwargs": {"force": True}})
    assert td.scanned() == ["/project1/comp", "/project1/comp"]


def test_a_wire_checks_the_component_the_node_is_in(td):
    _breaks(td, "/project1/comp/math1", "wrong input type")
    report = _text(_call("wire_td_node", {"node_path": "/project1/comp/math1",
                                          "source_path": "/project1/comp/const1"}))
    assert td.scanned() == ["/project1/comp", "/project1/comp"]
    assert "1 new problem in /project1/comp" in report and "wrong input type" in report


def test_an_edit_at_the_top_checks_the_whole_project(td):
    _call("update_td_node_parameters", {"node_path": "/project1", "properties": {"nodeX": 5}})
    assert td.scanned() == ["/local", "/project1", "/local", "/project1"]


def test_the_whole_project_leaves_out_touchdesigners_own_interface(td):
    td.problems.append(_problem("/sys/x", "system warning", "warning"))
    def edit(_request):
        td.problems.append(_problem("/ui/dialogs/y", "another interface warning", "warning"))
        td.problems.append(_problem("/project1/other/z", "broken reference"))
    td.edit = edit
    out = _call("delete_td_node", {"node_path": "/project1/comp"})
    assert "/ui" not in td.scanned() and "/sys" not in td.scanned()
    report = out[1].text
    assert report.startswith("Error check: 1 new problem in the project "
                             "(TouchDesigner's own /ui and /sys left out) since this edit:")
    assert "broken reference" in report and "interface warning" not in report


# ---- a project with more operators at the top level than the component lists --

_CUT_LINE = ("Error check: TouchDesigner listed {} of the {} operators at the top level of the "
             "project, so {} were not checked. get_td_nodes(parent_path=\"/\", limit={}) names them "
             "all, and get_td_node_errors reads one with everything in it.")


def _many_at_the_top(td, names=5):
    td.listed = 4
    td.top = ["local", "project1", "ui", "sys"] + [f"late{n}" for n in range(names)]
    td.paths.update("/" + name for name in td.top)


def test_a_cut_list_of_the_project_is_said_after_every_edit_that_read_it(td):
    """200 are listed. Without a word the answer called the others clean."""
    _many_at_the_top(td)
    td.edit = lambda request: td.problems.append(_problem("/late3/x", "broken reference"))
    out = _call("delete_td_node", {"node_path": "/project1/comp"})
    assert td.scanned() == ["/local", "/project1", "/local", "/project1"]
    assert out[1].text.splitlines()[:2] == [_NOTHING_IN_PROJECT, _CUT_LINE.format(4, 9, 5, 9)]
    assert "broken reference" not in out[1].text


def test_the_new_problems_come_before_it(td):
    _many_at_the_top(td, 1)
    _breaks(td, "/project1/other")
    lines = _call("execute_python_script", {"script": "result = 1"})[1].text.splitlines()
    assert lines[0].startswith("Error check: 1 new problem in the project")
    assert lines[2:] == [_CUT_LINE.format(4, 5, 1, 5)]


def test_an_operator_that_moves_into_the_list_is_not_called_broken_by_the_edit(td):
    """After a delete the list reaches one further. What that operator had before the
    edit is no news of this edit."""
    _many_at_the_top(td, 1)
    td.problems.append(_problem("/late0/x", "an old fault"))

    def edit(_request):
        td.top.remove("local")
        td.problems.append(_problem("/project1/other", "a new fault"))
    td.edit = edit
    lines = _call("delete_td_node", {"node_path": "/local"})[1].text.splitlines()
    assert lines[1:3] == [
        "- error in /late0/x: an old fault (not checked before the edit, so it may be older)",
        "- error in /project1/other: a new fault"]
    assert "Error check: TouchDesigner listed" not in "\n".join(lines), "the second list was whole"


def test_a_check_of_one_component_reads_no_list(td):
    _many_at_the_top(td)
    assert _gain(td)[1].text == _NOTHING
    assert td.looked_up() == [] and ("GET", "/api/nodes", "/") not in td.requests


@pytest.mark.parametrize("tool,arguments", [
    ("delete_td_node", {"node_path": "/project1/comp/math1"}),
    ("update_td_node_parameters", {"node_path": "/project1/comp/math1",
                                   "properties": {"name": "math9"}}),
    ("exec_node_method", {"node_path": "/project1/comp/math1", "method": "destroy",
                          "args": [], "kwargs": {}}),
])
def test_renames_and_deletes_check_the_project_and_say_what_they_cannot_see(td, tool, arguments):
    out = _call(tool, arguments)
    assert td.scanned() == ["/local", "/project1", "/local", "/project1"]
    said, note = out[-1].text.splitlines()
    assert said == _NOTHING_IN_PROJECT and note.startswith("Not covered by this check:")
    assert "only once" in note and "old name" in note


def test_a_script_checks_the_whole_project_unless_told_which_component(td):
    _call("execute_python_script", {"script": "result = 1"})
    assert td.scanned() == ["/local", "/project1", "/local", "/project1"]
    td.requests.clear()
    _call("execute_python_script", {"script": "result = 1", "check_path": "/project1/comp"})
    assert td.scanned() == ["/project1/comp", "/project1/comp"]


def test_the_check_path_is_not_sent_to_touchdesigner(td):
    seen = []
    td.edit = lambda request: seen.append(json.loads(request.content))
    _call("execute_python_script", {"script": "result = 1", "check_path": "/project1/comp"})
    assert "check_path" not in seen[0] and seen[0]["script"] == "result = 1"


@pytest.mark.parametrize("bad", ["project1/comp", "", 5, ["/project1"]])
def test_a_check_path_that_is_not_an_operator_path_is_refused_before_running(td, bad):
    out = _call("execute_python_script", {"script": "result = 1", "check_path": bad})
    assert isinstance(out, live.LiveFailure)
    assert "was not run" in out[0].text and "check_path" in out[0].text
    assert td.requests == []


def test_a_component_that_a_script_creates_can_be_its_check_path(td):
    def edit(_request):
        td.paths.add("/project1/made")
        td.problems.append(_problem("/project1/made/x", "broken in the new component"))
    td.edit = edit
    report = _text(_call("execute_python_script",
                         {"script": "...", "check_path": "/project1/made"}))
    assert "1 new problem in /project1/made" in report


def test_a_check_path_that_does_not_exist_after_the_edit_says_so(td):
    out = _call("execute_python_script", {"script": "result = 1", "check_path": "/project1/nope"})
    assert out[-1].text == ("Error check: /project1/nope does not exist after this edit, "
                            "so nothing there was checked.")


# ---- when the edit did not reach TouchDesigner --------------------------------

def test_no_check_after_an_edit_that_did_not_reach_touchdesigner(td):
    td.fail = lambda method, path, n: (httpx.ConnectError("refused")
                                       if path == "/api/nodes/detail" else None)
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert isinstance(out, live.LiveFailure) and len(out) == 1
    assert td.scanned() == ["/project1/comp"]          # only the before state


def test_no_check_after_a_refused_edit(td):
    td.fail = lambda method, path, n: (httpx.Response(403, json={"success": False,
                                                                 "error": "read-only"})
                                       if path == "/api/nodes/detail" else None)
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert isinstance(out, live.LiveFailure) and len(out) == 1
    assert td.scanned() == ["/project1/comp"]


def test_no_check_after_a_script_timed_out(td):
    td.fail = lambda method, path, n: (httpx.ReadTimeout("slow")
                                       if path == "/api/td/server/exec" else None)
    out = _call("execute_python_script", {"script": "result = 1",
                                          "check_path": "/project1/comp"})
    assert isinstance(out, live.LiveFailure) and len(out) == 1
    assert "may still be running" in out[0].text
    assert td.scanned() == ["/project1/comp"]


def test_a_script_that_raised_is_still_checked(td):
    _breaks(td, "/project1/comp/math1", "half-done change broke this")
    td.edit_response = httpx.Response(200, json={"success": False, "data": None,
                                                 "error": "Script execution failed: boom"})
    out = _call("execute_python_script", {"script": "...", "check_path": "/project1/comp"})
    assert isinstance(out, live.LiveFailure)
    assert "boom" in out[0].text
    assert "half-done change broke this" in out[-1].text


def test_read_only_tools_are_not_checked(td):
    _call("get_td_node_errors", {"node_path": "/project1/comp"})
    assert td.scanned() == ["/project1/comp"]          # the tool's own request only


# ---- when the check itself could not run --------------------------------------

_EDITS = {
    "create_td_node": {"parent_path": "/project1/comp", "node_type": "mathCHOP"},
    "update_td_node_parameters": {"node_path": "/project1/comp/math1", "properties": {"gain": 2}},
    "delete_td_node": {"node_path": "/project1/comp/math1"},
    "wire_td_node": {"node_path": "/project1/comp/math1", "source_path": "lfo1"},
    "execute_python_script": {"script": "result = 1"},
    "exec_node_method": {"node_path": "/project1/comp/math1", "method": "cook"},
}


@pytest.mark.parametrize("slow", [httpx.ReadTimeout, httpx.ConnectTimeout])
@pytest.mark.parametrize("tool", sorted(_EDITS))
def test_an_edit_is_not_sent_when_the_check_before_it_gets_no_answer_in_time(td, tool, slow):
    """TouchDesigner has just shown that it does not answer: an edit sent now would run
    later, after the client has given up (ticket 194)."""
    td.fail = lambda method, path, n: slow("") if method == "GET" else None
    out = _call(tool, _EDITS[tool])
    assert td.edits() == [], "no POST, PATCH or DELETE may go out"
    assert isinstance(out, live.LiveFailure) and len(out) == 1
    text = out[0].text
    assert text.startswith(f"{tool} was not sent") and "nothing was changed" in text
    assert slow.__name__ in text and "5 s" in text
    assert "may still" not in text                     # nothing is on its way


def test_the_edits_above_are_all_the_tools_with_a_check():
    assert set(_EDITS) == set(live.ERROR_CHECK_TOOLS)


def test_a_late_answer_to_the_second_read_stops_the_edit_too(td):
    """The whole project is read in several requests; one without an answer is enough."""
    td.fail = lambda method, path, n: httpx.ReadTimeout("") if n == 3 else None
    out = _call("delete_td_node", {"node_path": "/project1/comp/math1"})
    assert td.edits() == [] and "was not sent" in out[0].text


def test_an_edit_not_sent_names_the_reason_the_stall_check_found(td, monkeypatch):
    seen = []
    monkeypatch.setattr(
        live.td_stall_probe, "diagnose",
        lambda url, stage="timeout", **k: seen.append(stage) or live.td_stall_probe.Diagnosis(
            verdict="minimized", sentence="The TouchDesigner window is minimized.", signals={}))
    td.fail = lambda method, path, n: httpx.ReadTimeout("")
    text = _call("delete_td_node", {"node_path": "/project1/comp/math1"})[0].text
    assert seen == ["timeout"] and "was not sent" in text
    assert "The TouchDesigner window is minimized." in text


@pytest.mark.parametrize("fault,reason", [
    (lambda: httpx.ConnectError("refused"), "TouchDesigner did not answer"),
    (lambda: httpx.RemoteProtocolError("gone"), "TouchDesigner did not answer"),
    (lambda: httpx.Response(500, text="boom"), "the webserver answered HTTP 500"),
    (lambda: httpx.Response(200, json={"success": False, "error": "no"}),
     "the webserver could not read the errors"),
    (lambda: httpx.Response(200, text="no json"), "JSONDecodeError in the check"),
])
def test_after_any_other_fault_of_the_check_the_edit_goes_ahead(td, fault, reason):
    def fail(method, path, n):
        return fault() if n == 1 else None
    td.fail = fail
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert not isinstance(out, live.LiveFailure)
    assert out[0].text.startswith("Updated 1 parameters")
    assert out[1].text == f"Error check not run: {reason} before the edit."
    assert td.scanned() == ["/project1/comp"]          # no read after: nothing to compare


def test_without_the_check_the_edit_goes_out_as_before(td, monkeypatch):
    monkeypatch.setenv("TD_LIVE_ERROR_CHECK", "0")
    td.fail = lambda method, path, n: httpx.ReadTimeout("") if method == "GET" else None
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert not isinstance(out, live.LiveFailure) and len(td.edits()) == 1


def test_a_check_that_could_not_read_the_state_after_says_so_in_one_line(td):
    td.fail = lambda method, path, n: (httpx.ReadTimeout("slow")
                                       if len(td.scanned()) == 2 else None)
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert out[1].text == ("Error check not run: TouchDesigner did not answer within 5 s "
                           "after the edit.")


def test_a_refused_check_request_says_so(td):
    td.fail = lambda method, path, n: (httpx.Response(401, json={"success": False})
                                       if len(td.scanned()) == 2 else None)
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert out[1].text == ("Error check not run: the webserver answered HTTP 401 "
                           "after the edit.")


# ---- switching it off ---------------------------------------------------------

@pytest.mark.parametrize("value", ["0", "off", "false", "no", "OFF"])
def test_it_can_be_switched_off(td, monkeypatch, value):
    monkeypatch.setenv("TD_LIVE_ERROR_CHECK", value)
    _breaks(td, "/project1/comp/math1")
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert len(out) == 1 and td.scanned() == []


# ---- the tool texts ------------------------------------------------------------

def test_every_edit_tool_says_it_checks_and_the_script_tool_takes_a_check_path():
    for name in live.ERROR_CHECK_TOOLS:
        assert "checks for new errors" in live._TOOLS_BY_NAME[name].description, name
    for name, tool in live._TOOLS_BY_NAME.items():
        if name not in live.ERROR_CHECK_TOOLS:
            assert "checks for new errors" not in (tool.description or ""), name
        else:
            assert "still there from before" in tool.description and "nothing new" not in tool.description
    script = live._TOOLS_BY_NAME["execute_python_script"]
    prop = script.inputSchema["properties"]["check_path"]
    assert prop["type"] == "string" and "check_path" not in script.inputSchema["required"]
    assert "whole project" in prop["description"]
    assert live.check_arguments("execute_python_script",
                                {"script": "x", "check_path": "/project1"})[1] is None
    # the risk map still lists the same edit tools
    with open(os.path.join(_REPO_ROOT, "MCP", "live_tool_risk.json"), encoding="utf-8") as fh:
        risk = json.load(fh)["operations"]
    destructive = {v["client_tool"] for v in risk.values() if v["class"] == "DESTRUCTIVE"}
    assert destructive == set(live.ERROR_CHECK_TOOLS)


# ---- ticket 222: the check always says what it found --------------------------
#
# Clean before and after, broken and still broken, broken and repaired: all three gave the
# same silence, so a shader fix that changed nothing looked like a success.

def _repairs(td):
    td.edit = lambda request: td.problems.clear()


def _script(script="result = 1", **more):
    return _call("execute_python_script", {"script": script, "check_path": "/project1/comp", **more})


def test_clean_before_and_after_is_said_in_one_line(td):
    assert [block.text for block in _gain(td)[1:]] == ["Error check: nothing new in /project1/comp."]


def test_an_error_that_is_still_there_is_named(td):
    td.problems.append(_problem(_GLSL, _GLSL_FAILED))
    out = _gain(td)
    assert not isinstance(out, live.LiveFailure)            # the edit itself worked
    assert [block.text for block in out[1:]] == [
        "Error check: nothing new in /project1/comp. Still there from before (as of the last "
        "cook): " + _GLSL_LINE[2:] + "."]


def test_an_error_that_is_gone_is_named(td):
    td.problems.append(_problem(_GLSL, _GLSL_FAILED))
    _repairs(td)
    assert [block.text for block in _gain(td)[1:]] == [
        "Error check: nothing new in /project1/comp. Gone since this edit: " + _GLSL_LINE[2:] + "."]


def test_a_shader_error_that_must_be_short_keeps_its_line_and_what_is_wrong(td):
    td.problems += [_problem(f"/project1/comp/glsl{n}", _GLSL_FAILED.replace("glsl1", f"glsl{n}"))
                    for n in range(1, 7)]
    text = _gain(td)[1].text
    assert "error in /project1/comp/glsl1: ERROR: glsl1_pixel:3: 'x' : undeclared identifier; " in text
    assert text.endswith("; and 3 more.") and len(text) <= 400


def test_three_old_problems_are_named_errors_first_and_the_rest_counted(td):
    td.problems += [_problem(f"/project1/comp/w{n}", "old warning", "warning") for n in range(3)]
    td.problems += [_problem(f"/project1/comp/e{n}", "old error") for n in range(2)]
    text = _gain(td)[1].text
    assert text.endswith("error in /project1/comp/e0: old error; error in /project1/comp/e1: old "
                         "error; warning in /project1/comp/w0: old warning; and 2 more.")


def test_new_still_there_and_gone_are_three_things(td):
    td.problems += [_problem("/project1/comp/a", "stays"), _problem("/project1/comp/b", "goes")]

    def edit(_request):
        td.problems[:] = [p for p in td.problems if p["message"] != "goes"]
        td.problems.append(_problem("/project1/comp/c", "comes"))
    td.edit = edit
    assert _gain(td)[1].text.splitlines() == [
        "Error check: 1 new problem in /project1/comp since this edit:",
        "- error in /project1/comp/c: comes",
        "Still there from before (as of the last cook): error in /project1/comp/a: stays. "
        "Gone since this edit: error in /project1/comp/b: goes."]


def test_another_error_on_the_same_operator_is_new_and_the_old_one_is_not_called_gone(td):
    """The next error of the same shader: the operator is as broken as before."""
    td.problems.append(_problem(_GLSL, "ERROR: 3: 'x' : undeclared identifier"))

    def edit(_request):
        td.problems[-1] = _problem(_GLSL, "ERROR: 5: 'y' : undeclared identifier")
    td.edit = edit
    text = _gain(td)[1].text
    assert "1 new problem" in text and "Gone" not in text and "Still" not in text


@pytest.mark.parametrize("why,said", [
    ("left for the next call", "Each may be broken"),
    ("cooking is switched off on /project1/comp",
     "1 GLSL COMP was not checked (cooking is switched off on /project1/comp)."),
])
def test_a_broken_shader_that_was_not_read_again_is_not_called_gone(td, why, said):
    td.problems.append(dict(_problem(_GLSL, _GLSL_FAILED), isGlslCompileFailure=True))

    def edit(_request):
        td.problems.clear()
        td.not_checked, td.why = [_GLSL], why
    td.edit = edit
    text = _gain(td)[1].text
    assert "Gone" not in text and said in text


def test_what_the_list_of_the_project_no_longer_reaches_is_not_called_gone(td):
    _many_at_the_top(td, 0)
    td.problems.append(_problem("/project1/x", "an old fault"))

    def edit(_request):
        td.top[:] = ["local", "ui", "sys", "made", "project1"]
        td.paths.add("/made")
    td.edit = edit
    text = _call("execute_python_script", {"script": "result = 1"})[1].text
    assert "Gone" not in text and "listed 4 of the 5 operators" in text


def test_an_error_that_moved_with_its_operator_is_not_called_gone(td):
    td.problems.append(_problem("/project1/comp/math1", "/project1/comp/math1: no input"))

    def edit(_request):
        td.problems[-1] = _problem("/project1/comp/math9", "/project1/comp/math9: no input")
    td.edit = edit
    text = _call("update_td_node_parameters", {"node_path": "/project1/comp/math1",
                                               "properties": {"name": "math9"}})[1].text
    assert "- error in /project1/comp/math9: no input" in text and "Gone" not in text


# ---- ticket 289: a problem that moved with its operator is never called gone -----
#
# The path stands further in as well: in the Info DAT a failed shader names, in the file of
# a traceback. A traceback was written before the rename, so it may keep the old path.

_TRACEBACK = ("Python callback failed:\nTraceback (most recent call last):\n"
              "  File \"{}\", line 2, in onFrameStart\nNameError: name 'foo' is not defined")
_COMP2 = ("/project1/comp", "/project1/comp2")      # the component around it is renamed
_ITSELF = (_GLSL, "/project1/comp/shader")          # the operator itself


def _renames(td, *move, unread=False, says=lambda message: message, repaired=()):
    """The edit gives an operator another path, all below it included. ``says`` makes the
    text a problem has afterwards; with ``unread`` no shader is read any more."""
    was, now = move

    def moved(path):
        return now + path[len(was):] if (path + "/").startswith(was + "/") else path

    def edit(_request):
        td.paths = {moved(path) for path in td.paths}
        left = [p for p in td.problems if p["nodePath"] not in repaired]
        td.problems = [dict(p, nodePath=moved(p["nodePath"]), message=says(p["message"]))
                       for p in left if not (unread and p.get("isGlslCompileFailure"))]
        if unread:
            td.not_checked = [moved(p["nodePath"]) for p in left if p.get("isGlslCompileFailure")]
    td.edit = edit


def _shader(path=_GLSL):
    return dict(_problem(path, _GLSL_FAILED.replace(_GLSL, path)), isGlslCompileFailure=True)


def _whole_project(script="op('/project1/comp').name = 'comp2'"):
    return _call("execute_python_script", {"script": script})[1].text


@pytest.mark.parametrize("move", [_COMP2, _ITSELF], ids=["component", "itself"])
@pytest.mark.parametrize("keeps", ["the new path", "the old path"])
@pytest.mark.parametrize("message", [
    "Not enough sources specified.",
    _GLSL + ": no input",
    _GLSL_FAILED,
    _TRACEBACK.format(_GLSL),
    f"Error: Invalid path in {_GLSL} par gain",
    "x" * 280 + f" {_GLSL} " + "y" * 200,
    "glsl1: bad wire into comp",
    "Cannot find 'glsl1_pixel' in comp/glsl1.",
], ids=["no path", "in front", "shader", "callback", "in the middle", "long", "only the name",
        "a relative path"])
def test_a_problem_that_moved_is_not_called_gone(td, move, keeps, message):
    was, now = move
    if _GLSL not in message:
        was, now = (path.rsplit("/", 1)[-1] for path in move)
    td.paths.add(_GLSL)
    td.problems.append(_problem(_GLSL, message))
    _renames(td, *move, says=(lambda text: text.replace(was, now)) if keeps == "the new path"
             else (lambda text: text))
    text = _whole_project()
    assert "1 new problem in the project" in text and f"- error in {move[1]}" in text
    assert "Gone" not in text and "Moved" not in text


def test_the_helper_dats_may_keep_their_names(td):
    """The operator is renamed; the Info DAT beside it is not, but the component around is."""
    td.paths.add(_GLSL)
    td.problems.append(_shader())
    _renames(td, _GLSL, "/project1/comp2/shader",
             says=lambda text: text.replace("/project1/comp/", "/project1/comp2/"))
    text = _whole_project()
    assert "- error in /project1/comp2/shader" in text and "Gone" not in text


def test_a_problem_that_went_a_level_down_is_not_called_gone(td):
    td.paths.add(_GLSL)
    td.problems.append(_problem(_GLSL, f"{_GLSL} cannot read /project1/other"))
    _renames(td, _GLSL, "/project1/comp/base1/glsl1",
             says=lambda text: text.replace(_GLSL, "/project1/comp/base1/glsl1"))
    text = _whole_project()
    assert "1 new problem" in text and "Gone" not in text


@pytest.mark.parametrize("why,said", [
    ("cooking is switched off", "1 GLSL COMP was not checked (cooking is switched off)."),
    ("left for the next call", "not checked after this edit"),
])
@pytest.mark.parametrize("move", [_COMP2, _ITSELF], ids=["component", "itself"])
@pytest.mark.parametrize("tool", ["script", "name"])
def test_a_shader_that_moved_and_was_not_read_is_not_called_gone(td, move, why, said, tool):
    td.paths.add(_GLSL)
    td.problems.append(_shader())
    td.why = why
    _renames(td, *move, unread=True)
    text = _whole_project() if tool == "script" else _call(
        "update_td_node_parameters",
        {"node_path": move[0], "properties": {"name": move[1].rsplit("/", 1)[-1]}})[1].text
    assert "nothing new in the project" in text and said in text
    assert "Gone" not in text and _AWAY in text
    assert td.looked_up() == ["/project1/comp"]     # is it still where it was? one read


def test_a_shader_that_was_removed_is_called_gone_only_when_all_were_read(td):
    """With one unread nobody can tell a deleted shader from one that moved: that is said."""
    for unread, said in (([], "Gone since this edit: "), (["/project1/other/glsl9"], _MOVED)):
        td.problems.append(_shader())
        td.not_checked = unread
        _removes(td, _GLSL)
        text = _whole_project("op('/project1/comp/glsl1').destroy()")
        assert said + "error in /project1/comp/glsl1: " in text, unread
        assert ("Gone" in text) == ("Moved" not in text), unread


def test_a_repaired_shader_is_gone_though_another_one_was_not_read(td):
    """It is still at its place and was read: only the other one is not known."""
    td.paths.add(_GLSL)
    td.problems.append(_shader())
    td.not_checked = ["/project1/other/glsl9"]
    _repairs(td)
    text = _whole_project("result = 1")
    assert "Gone since this edit: error in /project1/comp/glsl1" in text
    assert "1 GLSL COMP was not checked" in text


@pytest.mark.parametrize("fault", [
    lambda: httpx.ReadTimeout("slow"), lambda: httpx.ConnectError("gone"),
    lambda: httpx.Response(500, text="broken"),
    lambda: httpx.Response(200, json={"success": False, "data": None, "error": "busy"})])
def test_it_is_not_called_gone_when_that_question_gets_no_answer(td, fault):
    td.paths.add(_GLSL)
    td.problems.append(_shader())
    td.not_checked = ["/project1/other/glsl9"]
    _repairs(td)
    td.fail = lambda method, path, n: fault() if (
        method, path) == ("GET", "/api/nodes") and td.requests[-1][2] == "/project1/comp" else None
    text = _whole_project("result = 1")
    assert "nothing new" in text and "not run" not in text
    assert "Gone" not in text and "Moved" not in text
    assert "Of the old problems, 1 was not looked up." in text


def _counted(text, words):
    """How many problems a sentence names and counts."""
    said = text.partition(words)[2].partition(". ")[0]
    more = re.search(r"and (\d+) more", said)
    return said.count("error in ") + (int(more[1]) if more else 0)


def _left_out(text):
    """How many old problems the answer only counts."""
    whole = re.search(r"Of the old problems, ([^.]*)\.", text)
    short = re.search(r"(\d+) old problems? (?:is|are) left out\.", text)
    return sum(map(int, re.findall(r"\d+", whole[1] if whole else short[1] if short else "")))


@pytest.mark.parametrize("unread", [False, True])
def test_one_read_for_each_component_and_not_more_than_ten(td, unread):
    """30 repaired in one component are one read and all counted; of 12 components ten are
    read, and the problems in the other two are said to be not looked up."""
    call = _whole_project if unread else lambda _script_: _script()[1].text
    td.not_checked = ["/project1/other/glsl9"] if unread else []
    for paths, reads, counted in (
            ([f"/project1/comp/glsl{n}" for n in range(30)], 1, 30),
            ([f"/project1/comp/box{n}x/glsl1" for n in range(12)], 10, 10)):
        td.problems = [_shader(path) for path in paths]
        td.requests.clear()
        _repairs(td)
        text = call("result = 1")
        assert len(td.looked_up()) == reads
        assert _counted(text, "Gone since this edit: ") == counted and "Moved" not in text
        assert _left_out(text) == len(paths) - counted
        assert ("Of the old problems, 2 were not looked up." in text) == (counted == 10)


def test_the_components_with_the_most_problems_are_looked_up_first(td):
    td.problems = [_problem(f"/project1/comp/a{n}x/m", "no input") for n in range(12)]
    td.problems += [_problem(f"/project1/comp/z/m{n}", "no input") for n in range(5)]
    _repairs(td)
    text = _script()[1].text
    assert "/project1/comp/z" in td.looked_up() and len(td.looked_up()) == 10
    assert _counted(text, "Gone since this edit: ") == 14 and _left_out(text) == 3


# A check of one component does not see what left it, and the list of the project may be cut.

_MOVED = "Moved or deleted with its operator: "
_AWAY = _MOVED + "error in /project1/comp/glsl1: "


def _removes(td, path):
    def edit(_request):
        td.paths.discard(path)
        td.problems[:] = [p for p in td.problems if p["nodePath"] != path]
    td.edit = edit


def _as_kind(message):
    """The problem of glsl1 as the component sends it."""
    return dict(_problem(_GLSL, message), isGlslCompileFailure="GLSL" in message,
                isCallbackError="callback" in message)


_KINDS = pytest.mark.parametrize("message", [
    "Not enough sources specified.", _GLSL_FAILED, _TRACEBACK.format(_GLSL)],
    ids=["plain", "shader", "callback"])


@_KINDS
@pytest.mark.parametrize("move", [(_GLSL, "/project1/other/glsl1"), (_GLSL, "/project1/glsl1"), None],
                         ids=["another component", "one level up", "deleted"])
def test_what_left_the_checked_component_is_not_called_gone(td, move, message):
    td.problems.append(_as_kind(message))
    _renames(td, *move) if move else _removes(td, _GLSL)
    text = _script()[1].text
    assert text.startswith("Error check: nothing new in /project1/comp. " + _AWAY)
    assert "Gone" not in text and td.looked_up() == ["/project1/comp"]


def test_what_left_with_the_component_around_it_is_not_called_gone(td):
    td.problems.append(_problem("/project1/comp/base/math1", "no input"))
    _renames(td, "/project1/comp/base", "/project1/other/base")
    text = _script()[1].text
    assert _MOVED + "error in /project1/comp/base/math1: no input." in text and "Gone" not in text


def test_what_is_repaired_and_what_left_are_two_things(td):
    td.problems += [_problem(f"/project1/comp/{name}", "no input") for name in ("a", "b")]
    _renames(td, "/project1/comp/a", "/project1/other/a", repaired=["/project1/comp/b"])
    assert _script()[1].text == (
        "Error check: nothing new in /project1/comp. Gone since this edit: error in "
        "/project1/comp/b: no input. " + _MOVED + "error in /project1/comp/a: no input.")


def test_a_problem_of_the_checked_component_itself_can_be_gone(td):
    td.problems.append(_problem("/project1/comp", "a bad extension"))
    _repairs(td)
    assert "Gone since this edit: error in /project1/comp: a bad extension." in _script()[1].text
    assert td.looked_up() == ["/project1"]


def test_an_operator_the_list_of_its_component_leaves_out_is_not_judged(td, monkeypatch):
    monkeypatch.setattr(live, "_LISTED", 2)
    td.problems += [_problem(f"/project1/comp/{name}", "no input") for name in ("a", "z")]
    _repairs(td)
    text = _script()[1].text
    assert "Gone since this edit: error in /project1/comp/a: no input." in text
    assert "/comp/z" not in text and "Moved" not in text
    assert "Of the old problems, 1 was not looked up." in text


@_KINDS
def test_what_moved_into_a_component_the_cut_list_leaves_out_is_not_called_gone(td, message):
    td.top, td.listed = ["local", "project1", "zz"], 2
    td.paths.add("/zz")
    td.problems.append(_as_kind(message))
    _renames(td, _GLSL, "/zz/glsl1")
    text = _whole_project()
    assert _AWAY in text and "Gone" not in text and "so 1 were not checked" in text


def test_a_whole_project_that_was_read_needs_no_question(td):
    td.problems.append(_shader())
    _removes(td, _GLSL)
    assert "Gone since this edit: error in /project1/comp/glsl1" in _whole_project()
    assert td.looked_up() == []


@pytest.mark.parametrize("message", ["Not enough sources specified.", None], ids=["same text", "own path"])
def test_what_really_went_beside_one_that_moved_is_still_called_gone(td, message):
    a, b = "/project1/comp/a", "/project1/comp/b"
    td.problems += [_problem(path, message or f"Invalid path in {path}") for path in (a, b)]
    _renames(td, *_COMP2, repaired=[a], says=lambda text: text.replace(*_COMP2))
    text = _whole_project()
    assert "1 new problem" in text and "- error in /project1/comp2/b: " in text
    assert "Gone since this edit: error in /project1/comp/a: " in text
    assert "error in /project1/comp/b" not in text


def test_very_many_with_one_text_are_not_compared_one_by_one(td, monkeypatch):
    """60 moved, one of them was repaired as well: comparing each with each takes too long,
    so none of them is called gone, and that is said. The one with another text is gone."""
    monkeypatch.setattr(live, "_PAIRED", 2_500)
    paths = [f"/project1/comp/n{n}" for n in range(60)]
    td.problems += [_problem(path, "no input") for path in paths]
    td.problems.append(_problem("/project1/comp/z", "another text"))
    _renames(td, *_COMP2, repaired=[paths[0], "/project1/comp/z"])
    compared = []
    real = live._names_changed
    monkeypatch.setattr(live, "_names_changed", lambda *two: compared.append(two) or real(*two))
    text = _whole_project()
    assert "59 new problems" in text and len(compared) == 0
    assert text.count("Gone since this edit") == 1
    assert "Gone since this edit: error in /project1/comp/z: another text." in text
    assert "Of the old problems, 60 were not compared one by one." in text


_IN_BASE = "/project1/comp/base1/glsl1"


@pytest.mark.parametrize("was,now,said,says", [
    (_IN_BASE, _GLSL, "Cannot read base1/glsl1.", "Cannot read glsl1."),
    (_IN_BASE, _GLSL, "Cannot read comp/base1/glsl1 here", "Cannot read comp/glsl1 here"),
    (_IN_BASE, _GLSL, "No 'base1/glsl1_pixel'", "No 'glsl1_pixel'"),
    (_IN_BASE, "/project1/glsl1", "in comp/base1/glsl1: bad", "in glsl1: bad"),
    (_IN_BASE, _GLSL, "Cannot find ../noise1", "Cannot find noise1"),
    (_IN_BASE, "/project1/glsl1", "Cannot find ../../noise1", "Cannot find noise1"),
    (_IN_BASE, _GLSL, "Bad path ../..", "Bad path .."),
    (_IN_BASE, "/project1/other/glsl1", "Cannot find ../base1/x", "Cannot find ../other/x"),
], ids=["its component in front", "two components in front", "a docked DAT", "two levels", "the way up",
        "two levels up", "only dots", "up and down"])
@pytest.mark.parametrize("way", ["up", "down"])
def test_a_relative_path_is_known_again_on_another_level(td, was, now, said, says, way):
    """A path that does not begin with / changes with the operator's level as well."""
    if way == "down":
        was, now, said, says = now, was, says, said
    td.problems.append(_problem(was, said))

    def edit(_request):
        td.problems = [_problem(now, says)]
    td.edit = edit
    text = _whole_project()
    assert "1 new problem" in text and f"- error in {now}: " in text
    assert "Gone" not in text and _left_out(text) == 0


@pytest.mark.parametrize("said,says", [
    ("Cannot read base1/glsl1.", "Cannot read base1/glsl2."),
    ("Cannot find ../noise1", "Cannot find ../noise2")])
def test_another_relative_path_is_another_problem(td, said, says):
    td.problems.append(_problem(_IN_BASE, said))

    def edit(_request):
        td.problems = [_problem(_GLSL, says)]
    td.edit = edit
    assert "Gone since this edit: error in /project1/comp/base1/glsl1" in _whole_project()


@pytest.mark.parametrize("old,new", [(300, 1), (2, 1), (5, 3), (3, 3), (3, 5)])
def test_those_that_are_as_near_as_one_that_moved_are_counted(td, old, new):
    """Each new problem may be one of the old ones; which, nobody can tell. The others are
    gone, and that many are counted."""
    td.problems = [_problem(f"/project1/comp/n{n}", "no input") for n in range(old)]

    def edit(_request):
        td.problems = [_problem(f"/project1/comp/m{n}", "no input") for n in range(new)]
    td.edit = edit
    text = _whole_project()
    assert f"{new} new problem" in text and "Gone" not in text
    assert _left_out(text) == max(old - new, 0)
    if old > new:
        were = "was" if old - new == 1 else "were"
        assert f"Of the old problems, {old - new} {were} not told from one that moved." in text


def test_an_operator_with_a_new_problem_is_not_counted_there(td):
    """a has another problem now, so nothing is said of its old one. That one may be the one
    that moved to c, so b and d both count."""
    td.problems = [_problem(f"/project1/comp/{name}", "no input") for name in "abd"]

    def edit(_request):
        td.problems = [_problem("/project1/comp/a", "other"), _problem("/project1/comp/c", "no input")]
    td.edit = edit
    text = _whole_project()
    assert "2 new problems" in text and "Gone" not in text and _left_out(text) == 2


def _pairs(monkeypatch):
    """The pairs of an old and a new problem that are compared from now on."""
    pairs, real = [], live._names_changed
    monkeypatch.setattr(live, "_names_changed", lambda *two: pairs.append(two) or real(*two))
    return pairs


def test_the_limit_holds_for_all_texts_together(td, monkeypatch):
    """Four texts, each on six operators renamed in place: 36 pairs for each text."""
    monkeypatch.setattr(live, "_PAIRED", 100)
    pairs = _pairs(monkeypatch)
    td.problems = [_problem(f"/project1/comp/n{n}", f"fault {k}") for n in range(6) for k in range(4)]

    def edit(_request):
        td.problems = [_problem(f"/project1/comp/m{n}", f"fault {k}") for n in range(6) for k in range(4)]
    td.edit = edit
    text = _whole_project()
    assert len(pairs) == 72 and "24 new problems" in text and "Gone" not in text
    assert "Of the old problems, 12 were not compared one by one." in text


@pytest.mark.parametrize("says", ["fault {k}: no input", "fault {k} in {path} par gain",
                                  "{name}: fault {k}"], ids=["no path", "its path", "its name"])
@pytest.mark.parametrize("each", [1, 6])
def test_operators_renamed_in_place_are_compared_quickly(td, monkeypatch, says, each):
    """50 operators get another name, every one still broken: 2,500 pairs for each text. A
    pattern built for each pair took five seconds, after the edit had landed."""
    def broken(name):
        return [_problem(f"/project1/comp/{name}{n}", says.format(
            k=k, path=f"/project1/comp/{name}{n}", name=f"{name}{n}"))
            for n in range(50) for k in range(each)]
    td.problems = broken("n")

    def edit(_request):
        td.problems = broken("m")
    td.edit = edit
    pairs, patterns = _pairs(monkeypatch), []
    for call in ("compile", "sub", "findall", "search", "match"):
        monkeypatch.setattr(live.re, call, lambda *a, _real=getattr(re, call), **k:
                            patterns.append(a[0]) or _real(*a, **k))
    text = _whole_project()
    monkeypatch.undo()
    assert f"{50 * each} new problems" in text and "Gone" not in text and _left_out(text) == 0
    assert len(pairs) == 2_500 * each
    assert len(patterns) <= 50 * each * 2 * 5       # a few for each problem, none for a pair


def test_when_either_may_have_moved_neither_is_called_gone(td):
    """a became c or b did, and the other one is repaired: nobody can tell which."""
    td.problems += [_problem(f"/project1/comp/{name}", "no input") for name in "ab"]

    def edit(_request):
        td.problems[:] = [_problem("/project1/comp/c", "no input")]
    td.edit = edit
    text = _whole_project()
    assert "1 new problem" in text and "Gone" not in text


@pytest.mark.parametrize("other", ["Invalid path in /project1/comp2/glsl12 par gain",
                                   "Invalid path in /project1/zz par gain", "Another error"])
def test_another_problem_at_the_new_place_does_not_hide_it(td, other):
    """Only the operator's own path may differ between the two texts."""
    td.problems.append(_problem(_GLSL, f"Invalid path in {_GLSL} par gain"))

    def edit(_request):
        td.problems[:] = [_problem("/project1/comp2/glsl1", other)]
    td.edit = edit
    assert "Gone since this edit: error in /project1/comp/glsl1" in _whole_project()


# ---- ticket 297: the failure of a callback goes with any write to its DAT ---------
#
# TouchDesigner drops it when the text is written, also when the text is as broken as
# before, and brings it back when the callback fails again. So it is not known to be gone.

_PAREXEC = "/project1/comp/parexec1"
_CLEARED = "Not known to be repaired until the callback runs again: "
_FAULT = "error in /project1/comp/parexec1: Python callback failed: "


def _callback(path=_PAREXEC, said="name 'foo' is not defined", kind="parameterexecuteDAT"):
    message = _TRACEBACK.format(path).replace("name 'foo' is not defined", said)
    return dict(_problem(path, message), opType=kind, dockedTo=None, isCallbackError=True)


_WRITES = {
    "script": ("execute_python_script", {"script": "op('/project1/comp/parexec1').text = t"}),
    "script with check_path": ("execute_python_script", {
        "script": "op('/project1/comp/parexec1').text = t", "check_path": "/project1/comp"}),
    "parameter": ("update_td_node_parameters", {"node_path": _PAREXEC,
                                                "properties": {"text": "t"}}),
    "method": ("exec_node_method", {"node_path": _PAREXEC, "method": "write", "args": ["t"]}),
}


@pytest.mark.parametrize("tool", list(_WRITES))
@pytest.mark.parametrize("next_run", [None, "name 'bar' is not defined", "name 'foo' is not defined"],
                         ids=["the repair", "another fault", "the same broken text"])
def test_a_callback_whose_text_was_written_is_not_called_gone(td, tool, next_run):
    td.problems.append(_callback())
    td.edit = lambda _request: td.write(_PAREXEC)
    text = _call(*_WRITES[tool])[1].text
    assert "Error check: nothing new in " in text and _CLEARED + _FAULT in text
    assert "Gone" not in text and "Moved" not in text and "Still" not in text

    td.edit = lambda _request: None                 # the callback runs, then nothing is written
    td.problems += [_callback(said=next_run)] if next_run else []
    text = _call(*_WRITES[tool])[1].text
    assert ("Still there from before" in text) == bool(next_run) and _CLEARED not in text


@pytest.mark.parametrize("tool", list(_WRITES))
def test_a_callback_that_nobody_wrote_to_is_still_there(td, tool):
    td.problems.append(_callback())
    text = _call(*_WRITES[tool])[1].text
    assert "Still there from before (as of the last cook): " + _FAULT in text
    assert _CLEARED not in text and td.looked_up() == []


def test_a_callback_that_ran_again_before_the_check_needs_no_such_sentence(td):
    for said, words in (("name 'foo' is not defined", "Still there from before"),
                        ("name 'bar' is not defined", "1 new problem in the project")):
        td.problems = [_callback()]

        def edit(_request):
            td.write(_PAREXEC)
            td.problems.append(_callback(said=said))
        td.edit = edit
        text = _call(*_WRITES["script"])[1].text
        assert words in text and _CLEARED not in text and "Gone" not in text


def test_a_callback_dat_that_a_script_took_away_may_have_moved(td):
    """In the whole project too: a script moves a DAT by a copy, and the copy says nothing
    until it runs."""
    td.problems.append(_callback())
    _removes(td, _PAREXEC)
    text = _whole_project(f"op('{_PAREXEC}').destroy()")
    assert _MOVED + _FAULT in text and _CLEARED not in text and "Gone" not in text


_DELETES = pytest.mark.parametrize("tool,more", [
    ("delete_td_node", {}), ("exec_node_method", {"method": "destroy"})], ids=["delete", "destroy"])


@_DELETES
@pytest.mark.parametrize("deleted", [_PAREXEC, "/project1/comp", "/project1/comp/"])
@pytest.mark.parametrize("problem", [_callback(), _shader(_PAREXEC)], ids=["callback", "shader"])
def test_what_a_tool_deleted_is_gone(td, tool, more, deleted, problem):
    """The tool says what it deletes, so it did not move; not even with a shader unread."""
    td.problems.append(problem)
    td.not_checked = ["/project1/other/glsl9"]

    def edit(_request):
        td.paths = {p for p in td.paths if not (p + "/").startswith(deleted.rstrip("/") + "/")}
        td.problems = [p for p in td.problems if p["nodePath"] in td.paths]
    td.edit = edit
    text = _call(tool, {"node_path": deleted, **more})[1].text
    assert "Gone since this edit: error in /project1/comp/parexec1: " in text
    assert "Moved" not in text and _CLEARED not in text and _left_out(text) == 0


@_DELETES
@pytest.mark.parametrize("asked", ["/project1/comp/parexec", _PAREXEC], ids=["another one", "it stayed"])
def test_only_what_the_tool_deleted_is(td, tool, more, asked):
    """parexec1 is not below parexec; and one that is still there was not deleted."""
    td.problems.append(_callback())
    _removes(td, _PAREXEC) if asked != _PAREXEC else setattr(
        td, "edit", lambda _request: td.write(_PAREXEC))
    text = _call(tool, {"node_path": asked, **more})[1].text
    assert (_MOVED if asked != _PAREXEC else _CLEARED) + _FAULT in text and "Gone" not in text


def test_a_renamed_callback_dat_that_still_fails_is_a_new_problem(td):
    td.problems.append(_callback())
    _renames(td, *_COMP2, says=lambda text: text.replace(*_COMP2))
    text = _whole_project()
    assert "1 new problem" in text and "- error in /project1/comp2/parexec1" in text
    assert _CLEARED not in text and "Gone" not in text and "Moved" not in text


@pytest.mark.parametrize("problem", [
    _callback("/project1/comp", "no such module", "baseCOMP"),
    dict(_problem("/project1/comp/script1", _TRACEBACK.format("/project1/comp/script1_callbacks")),
         opType="scriptCHOP"),
], ids=["an extension", "a Script CHOP"])
def test_what_is_judged_by_the_edit_itself_is_gone(td, problem):
    """An extension is built again by the write, and a Script CHOP keeps its failure in
    errors() until it has cooked again."""
    td.problems.append(problem)
    _repairs(td)
    text = _whole_project("result = 1")
    assert f"Gone since this edit: error in {problem['nodePath']}: " in text
    assert _CLEARED not in text


def test_a_repair_beside_a_written_callback_is_told_apart(td):
    td.problems += [_problem("/project1/comp/b", "no input"), _callback()]
    _repairs(td)
    assert _script()[1].text == (
        "Error check: nothing new in /project1/comp. Gone since this edit: error in "
        "/project1/comp/b: no input. " + _CLEARED + _FAULT + "| Traceback (most recent call last): | "
        "File \"/project1/comp/parexec1\", line 2, in onFrameStart | NameError: name 'foo' is not "
        "defined.")


# ---- ticket 222: the timeline --------------------------------------------------

@pytest.fixture()
def waits(monkeypatch):
    seen = []
    real = asyncio.sleep

    async def sleep(seconds, *args):
        seen.append(seconds)
        await real(0)
    monkeypatch.setattr(live.asyncio, "sleep", sleep)
    return seen


def test_a_paused_timeline_is_said(td, waits):
    td.timeline = lambda: {"frame": 120.0, "rate": 60.0, "playing": False}
    assert _gain(td)[1].text.splitlines()[1:] == [
        "The timeline is paused at frame 120, so nothing that follows time moves."]
    assert waits == []


def test_a_timeline_that_plays_and_stands_still_is_said(td, waits):
    td.timeline = lambda: {"frame": 120.0, "rate": 60.0, "playing": True}
    assert _gain(td)[1].text.splitlines()[1:] == [
        "The timeline stands still at frame 120 although it is set to play."]
    assert len(waits) == 2 and sum(waits) <= 0.5


@pytest.mark.parametrize("frames", [[120, 120, 121], [120, 120, 120, 5]])
def test_the_same_frame_number_once_proves_nothing(td, waits, frames):
    """It runs in a loop, and two requests can fall into one frame."""
    left = list(frames)
    td.timeline = lambda: {"frame": left.pop(0), "rate": 60.0, "playing": True}
    assert _gain(td)[1].text == "Error check: nothing new in /project1/comp."
    assert left == []


@pytest.mark.parametrize("timeline", [
    None, {"frame": None, "playing": None}, {"frame": "n/a", "rate": "n/a", "playing": "n/a"},
    {"rate": 60.0}, {"frame": None, "playing": True}, "playing",
])
def test_nothing_is_said_when_the_component_does_not_send_the_timeline(td, waits, timeline):
    td.timeline = lambda: timeline
    assert _gain(td)[1].text == "Error check: nothing new in /project1/comp."
    assert waits == []


@pytest.mark.parametrize("fault", [
    lambda: httpx.ReadTimeout("slow"), lambda: httpx.ConnectError("gone"),
    lambda: httpx.Response(500, text="boom"), lambda: httpx.Response(200, text="no json"),
    lambda: httpx.Response(200, json=["odd"]),
])
def test_a_timeline_that_cannot_be_read_stops_nothing(td, fault):
    td.fail = lambda method, path, n: fault() if path == "/api/td/server/td" else None
    out = _gain(td)
    assert not isinstance(out, live.LiveFailure) and len(td.edits()) == 1
    assert out[1].text == "Error check: nothing new in /project1/comp."


# ---- ticket 222: a script that failed on None ------------------------------------

_NONE = ("Script execution failed: 'NoneType' object has no attribute 'par' (AttributeError at "
         "line {}: `x`)")


_NONE_OLDER = "Script execution failed: 'NoneType' object has no attribute 'par'"    # before 1.20.0


def _fails_on_none(td, line=2, said=None):
    td.edit_response = httpx.Response(200, json={
        "success": False, "data": None, "error": said or _NONE.format(line)})


def test_the_path_that_does_not_exist_is_named(td):
    _fails_on_none(td)
    out = _script("a = op('/project1/comp')\nop('/project1/nope').par.x = 1\n")
    assert isinstance(out, live.LiveFailure)
    assert [block.text for block in out[1:]] == [
        "op('/project1/nope') does not exist.", "Error check: nothing new in /project1/comp."]


@pytest.mark.parametrize("script,said", [
    ("op('/project1/comp').op('nope').par.x = 1", "op('/project1/comp/nope') does not exist."),
    ("op('/nope').op('a').par.x = 1", "op('/nope') does not exist."),
    ("root.op('nope').par.x = 1", "op('/nope') does not exist."),
    ("op('/nope').par.x = op('/none').par.y", "op('/nope') and op('/none') do not exist."),
    ("op('nope').par.x = 1",
     "op('nope') does not exist. Write paths from /: a script stands in no network."),
])
def test_how_it_is_written(td, script, said):
    _fails_on_none(td, 1)
    assert _script(script)[1].text == said


@pytest.mark.parametrize("line", [None, 1, 2])
@pytest.mark.parametrize("script", [
    "op('/project1/comp/math1').inputs[0].par.x = 1",       # there, and no component
    "p = '/nope'\nop(p).par.x = 1", "op(f'/nope{1}').par.x = 1", "parent().op('nope').par.x = 1",
    "me.par.x = 1",
])
def test_nothing_is_said_when_no_written_path_is_missing(td, script, line):
    _fails_on_none(td, line, None if line else _NONE_OLDER)
    assert [block.text for block in _script(script)[1:]] == [
        "Error check: nothing new in /project1/comp."]


@pytest.mark.parametrize("ready", [
    "old = op('/old')\nif old: old.destroy()", "if not op('/old'): pass",
    "old = op('/old')\nif old is not None: pass", "old = op('/old') or op('/project1')",
    "if (old := op('/old')): pass",
])
def test_an_operator_the_script_does_not_count_on_is_no_reason(td, ready):
    """It destroys the old one first, or asks whether it is there."""
    _fails_on_none(td, said=_NONE_OLDER)
    assert _script(ready + "\nop('/nope').par.x = 1")[1].text == "op('/nope') does not exist."


def test_it_is_named_when_nothing_else_is_missing(td):
    _fails_on_none(td, said=_NONE_OLDER)
    script = "old = op('/old')\nif old: pass\nold.par.x = op('/project1').par.y"
    assert _script(script)[1].text == "op('/old') does not exist."


@pytest.mark.parametrize("said", [
    _NONE_OLDER, "Script execution failed: unsupported operand type(s) for +: 'NoneType' and 'int'",
])
def test_an_older_component_names_no_line_so_the_whole_script_is_read(td, said):
    _fails_on_none(td, said=said)
    assert _script("op('/a').par.x = 1\nop('/b')")[1].text == "op('/a') and op('/b') do not exist."


_PLACES = "Script execution failed: 'NoneType' object has no attribute 'par' (AttributeError at {})"


@pytest.mark.parametrize("where,script,asked", [
    # the answer holds the line that failed: a missing path on another line is no reason
    ("line 2: `x`", "a = op('/first')\nop('/second').par.x = 1\nop('/third')", ["/second"]),
    ("line 2: `x`", "a = op('/first')\na.par.x = 1", []),
    # and the line that called the function it failed in
    ("line 2 in put(): `n.par.x = 1`, called at line 3: `put(op('/gone'))`",
     "def put(n):\n    n.par.x = 1\nput(op('/gone'))\nop('/other')", ["/gone"]),
    ("line 1 in put(): `x`, called at line 3 in run(): `x`, started at line 4: `x`",
     "op('/a')\nop('/b')\nop('/c')\nop('/d')", ["/a", "/c", "/d"]),
    # a line of a module in the project is no line of the script
    ("line 1 in read() of /project1/speeds, called at line 2: `x`",
     "op('/first')\nmod.speeds.read(op('/second'))", ["/second"]),
    ("line 1 of /project1/speeds, called at line 2: `x`", "op('/first')\nop('/second')", ["/second"]),
    # one statement on several lines, and the head of a block without what is in it
    ("line 2: `x`", "move(op('/a'),\n     op('/b').x,\n     op('/c'))\nop('/d')", ["/a", "/b", "/c"]),
    ("line 1: `x`", "for c in op('/a').children:\n    op('/b').par.x = 1", ["/a"]),
])
def test_the_path_is_taken_from_the_line_that_failed(td, where, script, asked):
    _fails_on_none(td, said=_PLACES.format(where))
    out = _script(script)
    assert td.looked_up() == asked
    assert ("not exist" in out[1].text) == bool(asked)


def test_a_line_number_that_is_not_in_the_script_names_nothing(td):
    _fails_on_none(td, 99)
    _script("op('/nope')")
    assert td.looked_up() == []


def test_below_a_missing_operator_nothing_else_is_named(td):
    _fails_on_none(td)
    assert _script("x = 1\nop('/nope/a/b').par.x = op('/nope').par.y")[1].text == (
        "op('/nope') does not exist.")


def test_nothing_is_looked_up_after_another_error_or_a_success(td):
    _script("op('/nope')")
    _fails_on_none(td, said="Script execution failed: 'speed' (KeyError at line 2: `x`)")
    _script("op('/nope')\nx = {}['speed']")
    assert td.looked_up() == []


def test_ten_paths_at_most_are_looked_up_as_they_are_written(td):
    _fails_on_none(td, said=_NONE_OLDER)
    out = _script("".join(f"n{i} = op('/gone{i}')\n" for i in range(1, 31)))
    assert td.looked_up() == [f"/gone{i}" for i in range(1, 11)]
    assert out[1].text == "op('/gone1'), op('/gone2'), op('/gone3') and 7 more do not exist."
    assert len(td.edits()) == 1


def test_a_lookup_that_gets_no_answer_says_nothing(td):
    _fails_on_none(td)
    td.fail = lambda method, path, n: (httpx.ReadTimeout("slow")
                                       if (method, path) == ("GET", "/api/nodes") else None)
    assert len(_script("op('/nope').par.x = 1")) == 2


# ---- ticket 222: all of it together ------------------------------------------------

@pytest.mark.parametrize("long", [1, 12])
def test_an_answer_grows_by_400_characters_at_most(td, waits, long):
    deep = "/project1/comp" + "/a_component_name" * long
    td.problems += [_problem(f"{deep}/e{n}", "ERROR: " + "it went wrong " * 40) for n in range(12)]
    td.timeline = lambda: {"frame": 120.0, "rate": 60.0, "playing": True}
    _fails_on_none(td, 1)

    def edit(_request):
        del td.problems[1:7]
    td.edit = edit
    out = _script("; ".join(f"op('{deep}/gone{n}').par.x = 1" for n in range(12)))
    added = "\n".join(block.text for block in out[1:])
    assert len(added) <= 400, added
    for words in ("do not exist", "nothing new in", "Still there from before", "Gone since this edit",
                  "stands still"):
        assert words in added, words


@pytest.mark.parametrize("scope", ["/project1/comp", "/" + "deep/" * 40 + "comp", None])
@pytest.mark.parametrize("still", [0, 1, 2, 30])
@pytest.mark.parametrize("gone", [0, 1, 30])
@pytest.mark.parametrize("went,cleared,boxes", [(0, 0, 0), (30, 0, 12), (1, 1, 0), (30, 30, 12)])
def test_whatever_there_is_to_say_it_stays_within_the_limit(td, waits, scope, still, gone, went,
                                                            cleared, boxes):
    """And every old problem is named or counted. ``boxes`` components hold one more each
    that is gone: too many to look up."""
    where = scope or "/project1"
    td.paths.add(where)
    td.not_checked = [f"{where}/g{n}" for n in range(12)]
    td.why = "cooking is switched off on /project1/" + "deep/" * 30
    td.timeline = lambda: {"frame": 1234567.25, "rate": 60.0, "playing": True}
    for length in (3, 60, 700):
        td.problems = [dict(_problem(f"{where}/{word}{'x' * length}{n}", f"{word} {'long ' * length}"),
                            isCallbackError=word == "cleared")
                       for word, count in (("still", still), ("gone", gone), ("went", went),
                                           ("cleared", cleared)) for n in range(count)]
        td.problems += [_problem(f"{where}/box{n}x/gone", "gone") for n in range(boxes)]
        there_were = len(td.problems)

        def edit(_request):
            td.paths -= {p["nodePath"] for p in td.problems if "went" in p["message"]}
            td.problems = [p for p in td.problems if "still" in p["message"]]
        td.edit = edit
        _fails_on_none(td, 1)
        out = _call("execute_python_script", {
            "script": f"op('/{'x' * length}').par.x = op('rel{'x' * length}')",
            **({"check_path": scope} if scope else {})})
        added = "\n".join(block.text for block in out[1:])
        assert len(added) <= 400, added
        assert ("Still there" in added) == bool(still)
        assert ("Gone since" in added) == bool(gone or boxes or went and not scope)
        assert went and scope or "Moved" not in added
        assert cleared or "Not known to be" not in added
        assert there_were == _left_out(added) + sum(_counted(added, words) for words in (
            "(as of the last cook): ", "Gone since this edit: ", _CLEARED, _MOVED)), added


@pytest.mark.parametrize("part", ["_scan_errors", "_timeline_line", "_what_else", "_paths_not_there"])
def test_a_fault_in_the_check_never_costs_the_answer_of_the_edit(td, monkeypatch, part):
    real = live._scan_errors
    _fails_on_none(td)

    def broken(*args, **kwargs):
        if part == "_scan_errors" and not td.edits():
            return real(*args, **kwargs)
        raise KeyError("a fault")
    monkeypatch.setattr(live, part, broken)
    out = _script("op('/nope').par.x = 1")
    assert isinstance(out, live.LiveFailure) and "'NoneType'" in out[0].text
    assert out[-1].text == "Error check not run: KeyError in the check after the edit."


def test_the_check_switched_off_says_and_reads_nothing(td, monkeypatch):
    monkeypatch.setenv("TD_LIVE_ERROR_CHECK", "0")
    td.timeline = lambda: {"frame": 120.0, "rate": 60.0, "playing": False}
    _fails_on_none(td)
    assert len(_script("op('/nope').par.x = 1")) == 1
    assert [method for method, _, _ in td.requests] == ["POST"]


@pytest.mark.parametrize("file", ["Agents/td-builder-howto/SKILL.md", "Agents/td-builder-howto/live.md",
                                  "Config/SETTINGS.md", "MCP/td-webserver/README.md",
                                  "Tools/TOOLS.md"])
def test_no_text_promises_silence_when_nothing_is_new(file):
    """Ticket 222: the answer says it, and what is still there and what is gone."""
    with open(os.path.join(_REPO_ROOT, *file.split("/")), encoding="utf-8") as f:
        text = " ".join(f.read().split())
    for promise in ("adds only problems", "or nothing. Give a script", "reports only the new",
                    "Nothing is added when there is nothing new", "add only those to the answer"):
        assert promise not in text
    assert "still there" in text.lower() and "gone" in text.lower()


# ---- what a live call costs ----------------------------------------------------

def test_every_client_shares_one_tls_context(monkeypatch):
    """Building a TLS context loads the whole certificate bundle (about 450 ms on
    Windows); a live call makes a new client each time, and the check adds two."""
    made = []
    real = live.httpx.create_ssl_context
    monkeypatch.setattr(live, "_TLS_CONTEXT", None)
    monkeypatch.setattr(live.httpx, "create_ssl_context",
                        lambda *a, **k: made.append(1) or real(*a, **k))
    seen = []
    monkeypatch.setattr(live.httpx, "AsyncClient",
                        lambda **kw: seen.append(kw.get("verify")) or _REAL_ASYNC_CLIENT(**kw))

    async def three_clients():
        for _ in range(3):
            async with live.TDClient():
                pass

    asyncio.run(three_clients())
    assert made == [1]
    assert len(seen) == 3 and seen[0] is seen[1] is seen[2]
    assert seen[0].verify_mode == __import__("ssl").CERT_REQUIRED   # https is still checked

