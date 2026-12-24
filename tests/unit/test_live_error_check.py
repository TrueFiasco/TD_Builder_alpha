"""The live edit tools check for new errors themselves.

After an edit that reached TouchDesigner, the client reads the errors and warnings of
the edited component (the whole project for a rename or delete, leaving out
TouchDesigner's own /ui and /sys) and adds to the answer only the ones that were not
there just before the edit. Nothing is added when there is nothing new; when the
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
        self.edit = lambda request: None          # may change self.problems / self.paths
        self.edit_response = None                  # default: a success for the route
        self.fail = None                           # (method, path, n) -> exception or Response

    def handle(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        params = dict(request.url.params)
        self.requests.append((method, path, params.get("nodePath") or params.get("parentPath")))
        n = len(self.requests)
        if self.fail is not None:
            outcome = self.fail(method, path, n)
            if isinstance(outcome, Exception):
                raise outcome
            if isinstance(outcome, httpx.Response):
                return outcome
        if method == "GET" and path == "/api/nodes":
            nodes = [{"name": name, "path": "/" + name, "opType": "baseCOMP"}
                     for name in self.top[:self.listed]]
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

    def scanned(self):
        return [where for method, path, where in self.requests
                if method == "GET" and path == "/api/nodes/errors"]

    def edits(self):
        return [(m, p) for m, p, _ in self.requests if p not in ("/api/nodes/errors",)
                and not (m == "GET" and p == "/api/nodes")]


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


# ---- silence when nothing is new --------------------------------------------

def test_an_edit_that_breaks_nothing_adds_nothing(td):
    td.problems.append(_problem("/project1/comp/math1", "an old error"))
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert not isinstance(out, live.LiveFailure)
    assert len(out) == 1 and out[0].text.startswith("Updated 1 parameters")
    # the component was read before and after the edit, nothing else
    assert td.scanned() == ["/project1/comp", "/project1/comp"]
    assert td.edits() == [("PATCH", "/api/nodes/detail")]


def test_an_old_problem_is_never_reported_as_new(td):
    td.problems.append(_problem("/project1/comp/math1", "an old error"))
    _breaks(td, "/project1/comp/math1", "a new error")
    text = _text(_call("update_td_node_parameters",
                       {"node_path": "/project1/comp/math1", "properties": {"gain": 2}}))
    assert "a new error" in text and "an old error" not in text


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
    assert len(_gain(td)) == 1


_LEFT_LINE = ("Error check: these GLSL COMPs were not checked after this edit, since compiling the "
              "shaders before them took the time one read has: {}. Each may be broken: call "
              "get_glsl_status on it, or get_td_node_errors again, which goes further.")


def test_one_the_limit_left_out_is_said_and_not_counted_as_a_problem(td):
    """An edit that changes many shaders: silence would call the rest clean."""
    td.why = "left for the next call"
    td.edit = lambda request: td.not_checked.append(_GLSL)
    out = _gain(td)
    assert [block.text for block in out[1:]] == [_LEFT_LINE.format(_GLSL)]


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
    assert out[1].text.splitlines()[0] == _CUT_LINE.format(4, 9, 5, 9)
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
    assert len(_call("update_td_node_parameters", {
        "node_path": "/project1/comp/math1", "properties": {"gain": 2}})) == 1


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
    note = out[-1].text
    assert note.startswith("Not covered by this check:")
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
    td.fail = lambda method, path, n: (httpx.ReadTimeout("slow") if n == 3 else None)
    out = _call("update_td_node_parameters",
                {"node_path": "/project1/comp/math1", "properties": {"gain": 2}})
    assert out[1].text == ("Error check not run: TouchDesigner did not answer within 5 s "
                           "after the edit.")


def test_a_refused_check_request_says_so(td):
    td.fail = lambda method, path, n: (httpx.Response(401, json={"success": False})
                                       if n == 3 else None)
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

