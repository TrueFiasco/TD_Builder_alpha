"""Ticket 165: a GLSL COMP whose shader does not compile is an error in the error tools.

TouchDesigner reports nothing on it: ``errors()``, ``warnings()`` and ``scriptErrors()``
are empty, and only the Info DAT docked to it holds the compiler's lines (measured on
2025.33550, ticket 135's live run; the two Info DAT texts below are from there). So
get_td_node_errors, get_cook_errors and get_error_summary called it clean, and the
guidance ends every piece of work with one of them.

Since MCP API 1.19.0 ``utils/td_errors.collect`` reads the Info DAT that is docked to a
GLSL COMP as it stands. It makes none and cooks nothing. A GLSL COMP whose Info DAT is
not there, or holds no compile result, is named as not checked.
"""
from __future__ import annotations

import json
import os

import pytest
from fake_td_tree import Tree
from live_fakes import load_webserver_module as _load

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_SERVICES = os.path.join(_MODULES_DIR, "mcp", "services")

api = _load(os.path.join(_SERVICES, "api_service.py"), "api_service_glsl_comp")
monitor = _load(os.path.join(_SERVICES, "error_monitor.py"), "error_monitor_glsl_comp")
glsl = _load(os.path.join(_SERVICES, "glsl_status.py"), "glsl_status_glsl_comp")
td_errors = _load(os.path.join(_MODULES_DIR, "utils", "td_errors.py"), "td_errors_glsl_comp")

with open(os.path.join(_REPO_ROOT, "tests", "fixtures", "glsl_status_measured",
                       "replies_2025_33550.json"), encoding="utf-8") as _f:
    _MEASURED = json.load(_f)["mcp_api_1_18_0"]
BROKEN_LOG = _MEASURED["comp_syntax_error"]["compiler_log"]
HEALTHY_LOG = _MEASURED["comp_compiled"]["compiler_log"]
SAYS = ("the operator reports no error itself; its Info DAT /project1/{0}_info says:\n"
        "ERROR: /tdb135/glsl/comp_ok_pixel:25: 'tdbNotDeclared' : undeclared identifier\n"
        "ERROR: 1 compilation errors.  No code generated.")
NOTE = ("TouchDesigner reports no error for a GLSL COMP whose shader does not compile, and "
        "for these no compile result could be read: call get_glsl_status on each.")


def network() -> Tree:
    t = Tree()
    t.add("/project1", "containerCOMP")
    t.add("/project1/null1", "nullTOP", errors="Not enough sources specified. (/project1/null1)")
    for name, log in (("broken", BROKEN_LOG), ("healthy", HEALTHY_LOG), ("empty", "")):
        comp = t.add(f"/project1/{name}", "glslCOMP")
        t.add(f"/project1/{name}_info", "infoDAT", dock=comp, text=log)
    t.add("/project1/noinfo", "glslCOMP")
    return t


@pytest.fixture
def net(monkeypatch):
    tree = network()
    for module in (api, monitor, glsl):
        monkeypatch.setattr(module, "td", tree)
    return tree


def entry(name="broken"):
    return {"nodePath": f"/project1/{name}", "nodeName": name, "opType": "glslCOMP",
            "message": "GLSL COMPILE FAILURE: " + SAYS.format(name),
            "severity": "error", "isGlslCompileFailure": True}


# ---- the three tools ------------------------------------------------------------------

def test_node_errors_list_it_first_as_a_compile_failure(net):
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert data["errors"][0] == entry()
    assert [e["nodePath"] for e in data["errors"]] == ["/project1/broken", "/project1/null1"]
    assert (data["errorCount"], data["glslCompileFailureCount"]) == (2, 1)
    assert data["warnings"] == []


def test_node_errors_of_the_operator_alone(net):
    data = api.TouchDesignerApiService().get_node_errors("/project1/broken", recurse=False)["data"]
    assert data["errors"] == [entry()] and "glslNotChecked" not in data


def test_node_errors_without_the_children_do_not_name_one(net):
    data = api.TouchDesignerApiService().get_node_errors("/project1", recurse=False)["data"]
    assert data["errors"] == [] and "glslNotChecked" not in data


def test_cook_errors_list_it_first_as_a_compile_failure(net):
    data = monitor.ErrorMonitorService().get_cook_errors(include_interface=False)["data"]
    first = data["errors"][0]
    assert (first["source"], first["kind"], first["severity"], first["type"]) == (
        "/project1/broken", "glsl_compile_failure", "error", "glslCOMP")
    assert first["message"] == "GLSL COMPILE FAILURE: " + SAYS.format("broken")
    assert data["matched_count"] == 2


def test_the_summary_counts_it_as_an_error(net):
    data = monitor.ErrorMonitorService().get_error_summary(include_interface=False)["data"]
    assert data["summary"]["error"]["count"] == 2 and data["total_count"] == 2


def test_it_is_not_a_python_exception(net):
    data = monitor.ErrorMonitorService().get_python_exceptions()["data"]
    assert "/project1/broken" not in [e["source"] for e in data["exceptions"]]


# ---- what could not be checked is named -------------------------------------------------

def test_one_without_a_compile_result_is_named_as_not_checked(net):
    """/project1/noinfo has no Info DAT; the Info DAT of /project1/empty holds nothing."""
    unread = ["/project1/empty", "/project1/noinfo"]
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert sorted(data["glslNotChecked"]) == unread and data["glslNote"] == NOTE
    for read in (monitor.ErrorMonitorService().get_cook_errors,
                 monitor.ErrorMonitorService().get_error_summary):
        notes = read(include_interface=False)["data"]["notes"]
        assert sorted(notes["glsl_not_checked"]) == unread and notes["glsl_note"] == NOTE


def test_a_project_whose_glsl_comps_all_compile_has_no_note(net):
    for name in ("broken", "empty", "noinfo"):
        net.delete(f"/project1/{name}")
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert "glslNotChecked" not in data and "glslNote" not in data
    notes = monitor.ErrorMonitorService().get_cook_errors()["data"]["notes"]
    assert "glsl_not_checked" not in notes and "glsl_note" not in notes


def test_an_info_dat_that_cannot_be_read_does_not_break_the_answer(net, monkeypatch):
    class Unreadable(type(net.op("/project1/broken_info"))):
        @property
        def text(self):
            raise RuntimeError("no text")

        @text.setter
        def text(self, value):
            pass
    net.op("/project1/broken_info").__class__ = Unreadable
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert [e["nodePath"] for e in data["errors"]] == ["/project1/null1"]
    assert "/project1/broken" in data["glslNotChecked"]


# ---- it reads, and nothing else -----------------------------------------------------------

def test_nothing_is_cooked_and_nothing_is_made(net):
    before = sorted(net._ops)
    api.TouchDesignerApiService().get_node_errors("/project1")
    monitor.ErrorMonitorService().get_cook_errors()
    monitor.ErrorMonitorService().get_error_summary()
    assert sorted(net._ops) == before
    assert [o.path for o in net._ops.values() if o.cooked] == []


def test_the_components_are_walked_once_for_engine_and_glsl_comps(net, monkeypatch):
    walks = []
    project = net.op("/project1")
    walk = project.findChildren
    monkeypatch.setattr(project, "findChildren",
                        lambda **kw: walks.append(kw) or walk(**kw), raising=False)
    td_errors.collect(project, net)
    assert walks == [{"type": net.COMP}]


def test_one_that_touchdesigner_does_report_is_listed_once(net):
    """Should another build put the warning on a GLSL COMP as well."""
    net.op("/project1/broken")._warnings = (
        "The GLSL Shader has compile errors (Use Info DAT to see details). (/project1/broken)")
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert [e["nodePath"] for e in data["errors"]].count("/project1/broken") == 1
    assert data["glslCompileFailureCount"] == 1


def test_get_glsl_status_answers_as_before(net):
    """It reads the Info DAT itself: the finding is not repeated among the warnings."""
    status = glsl.GlslStatusService().get_glsl_status("/project1/broken")["data"]
    assert status["compile_failed"] is True and status["warnings"] == [] and status["errors"] == []


def test_a_shader_of_more_errors_than_ten_says_how_many_more(net):
    net.op("/project1/broken_info").text = "\n".join(f"ERROR: line {n}" for n in range(14))
    message = api.TouchDesignerApiService().get_node_errors("/project1/broken")["data"][
        "errors"][0]["message"].splitlines()
    assert message[1:] == [f"ERROR: line {n}" for n in range(10)] + ["and 4 more"]


# ---- what the agent reads -------------------------------------------------------------------

@pytest.fixture(scope="module")
def answers():
    import live_answer_cases
    import live_answers_harness as harness

    live = harness.load_client(harness.CLIENT_PY, name="td_live_client_glsl_comp")
    cases = {c["id"]: c for c in live_answer_cases.cases()}

    def text(case_id):
        outcome = harness.run_case(live, cases[case_id])
        assert "raised" not in outcome, outcome.get("raised")
        return "\n".join(b.get("text", "") for b in outcome["content"])
    return text


@pytest.mark.parametrize("case_id, named", [
    ("cook_errors.glsl_not_checked", "/project1/glsl1"),
    ("summary.glsl_not_checked", "/project1/glsl1, /project1/glsl2, /project1/glsl3, "
                                 "/project1/glsl4, /project1/glsl5 and 2 more")])
def test_the_client_names_the_ones_not_checked(answers, case_id, named):
    assert answers(case_id).splitlines()[-1] == f"GLSL COMP(s) not checked: {named}. {NOTE}"
