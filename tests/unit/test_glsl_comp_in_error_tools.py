"""Ticket 165: a GLSL COMP whose shader does not compile is an error in the error tools.

TouchDesigner reports nothing on it: ``errors()``, ``warnings()`` and ``scriptErrors()``
are empty, and only the Info DAT docked to it holds the compiler's lines (measured on
2025.33550, ticket 135's live run; the two Info DAT texts below are from there). So
get_td_node_errors, get_cook_errors and get_error_summary called it clean, and the
guidance ends every piece of work with one of them.

Since MCP API 1.19.0 ``utils/td_errors.collect`` reads the Info DAT that is docked to a
GLSL COMP. It makes none. The read of its text can compile the shader: TouchDesigner
cooks the GLSL COMP for it when something changed since the last cook (measured in ticket
165's live run: 0.005 ms and no cook when nothing changed, 24 and 537 ms after a changed
shader). So the text is always right, and the reads stop once they have taken 50 ms. A
GLSL COMP that was not read, or whose Info DAT says nothing, is named as not checked.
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
SAYS = ("the Info DAT /project1/{0}_info says:\n"
        "ERROR: /tdb135/glsl/comp_ok_pixel:25: 'tdbNotDeclared' : undeclared identifier\n"
        "ERROR: 1 compilation errors.  No code generated.")
NOTE = ("TouchDesigner reports no error for a GLSL COMP whose shader does not compile, so each "
        "of these may be broken: call get_glsl_status on it.")
FURTHER = (" Those left for the next call were not read because the compiles before them took "
           "50 ms: asking again goes further, since a shader that is compiled is read at once.")
SWITCH_ON = (" Where cooking is switched off, switch it on first: until then the compile result "
             "is that of an older shader.")
NO_RESULT, COOKING_OFF, LIMIT = ("no compile result to read", "cooking is switched off on {}",
                                 "left for the next call")


def named(*pairs):
    return [{"path": f"/project1/{name}", "why": why} for name, why in pairs]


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


# ---- every GLSL operator, as TouchDesigner really reports it ------------------------------

with open(os.path.join(_REPO_ROOT, "tests", "fixtures", "glsl_errors_measured",
                       "readings_2025_33550.json"), encoding="utf-8") as _f:
    READ = json.load(_f)["broken_and_cooked"]


@pytest.fixture
def measured_net(monkeypatch):
    """The 14 operators of ticket 165's live read, each with the errors, warnings and
    Info DAT text it had."""
    tree = Tree()
    tree.add("/tdb165", "baseCOMP")
    for name, op in READ.items():
        made = tree.add(f"/tdb165/{name}", op["type"], errors=op["errors"],
                        warnings=op["warnings"])
        tree.add(f"/tdb165/{name}_info", "infoDAT", dock=made, text=op["info"])
    for module in (api, monitor, glsl):
        monkeypatch.setattr(module, "td", tree)
    return tree


def test_only_a_glsl_comp_is_silent_about_a_shader_that_does_not_compile():
    silent = [name for name, op in READ.items()
              if "ERROR:" in op["info"] and not op["errors"] and not op["warnings"]]
    assert silent == ["comp", "complink"]
    assert {READ[name]["type"] for name in silent} == set(td_errors.SILENT_GLSL_TYPES)


def test_every_broken_one_is_in_the_three_tools_and_the_unused_stage_is_not(measured_net):
    broken = {f"/tdb165/{name}" for name in READ if name != "topunused"}
    data = api.TouchDesignerApiService().get_node_errors("/tdb165")["data"]
    assert {e["nodePath"] for e in data["errors"]} == broken
    assert "glslNotChecked" not in data
    rows = monitor.ErrorMonitorService().get_cook_errors(include_interface=False)["data"]["errors"]
    assert {r["source"] for r in rows if r["severity"] == "error"} == broken
    count = monitor.ErrorMonitorService().get_error_summary(include_interface=False)["data"][
        "summary"]["error"]["count"]
    assert count == len([r for r in rows if r["severity"] == "error"])


def test_the_link_error_of_a_glsl_comp_is_said_in_the_compiler_s_words(measured_net):
    data = api.TouchDesignerApiService().get_node_errors("/tdb165/complink")["data"]
    assert [e["message"] for e in data["errors"]] == [
        "GLSL COMPILE FAILURE: the Info DAT /tdb165/complink_info says:\n"
        "ERROR: Linking vertex and fragment stages: Input 'vTdbNobody' in fragment shader has "
        "no corresponding output in vertex shader."]


# ---- what could not be checked is named -------------------------------------------------

def test_one_without_a_compile_result_is_named_as_not_checked(net):
    """/project1/noinfo has no Info DAT; the Info DAT of /project1/empty holds nothing."""
    unread = named(("empty", NO_RESULT), ("noinfo", NO_RESULT))
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert data["glslNotChecked"] == unread and data["glslNote"] == NOTE
    for read in (monitor.ErrorMonitorService().get_cook_errors,
                 monitor.ErrorMonitorService().get_error_summary):
        notes = read(include_interface=False)["data"]["notes"]
        assert notes["glsl_not_checked"] == unread and notes["glsl_note"] == NOTE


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
    assert named(("broken", NO_RESULT))[0] in data["glslNotChecked"]


# ---- the limit: a read can compile a shader --------------------------------------------------

class Clock:
    """The time inside TouchDesigner. Reading an Info DAT moves it on by what compiling
    its shader takes: once after a change, nothing from then on. One in ``always`` cooks
    at every read (its inputs move)."""

    def __init__(self, tree, costs, always=()):
        self.now, self.reads, self.tree = 0.0, [], tree
        costs, clock = dict(costs), self
        for name, ms in costs.items():
            info = tree.op(f"/project1/{name}_info")

            class Timed(type(info)):
                cost, held, stays, totalCooks = ms, info.text, name in always, 0

                @property
                def text(self):
                    clock.reads.append(self.name[:-5])
                    clock.now += self.cost / 1000.0
                    self.totalCooks += bool(self.cost)
                    self.cost = self.cost if self.stays else 0.0
                    return self.held

                @text.setter
                def text(self, value):
                    pass
            info.__class__ = Timed

    def __call__(self):
        return self.now

    def change(self, name, ms):
        self.tree.op(f"/project1/{name}_info").cost = ms


def changed(monkeypatch, always=(), **costs) -> tuple:
    """GLSL COMPs, each with a shader that compiles in the given milliseconds. The one
    named c is broken."""
    tree = Tree()
    tree.add("/project1", "containerCOMP")
    for name in costs:
        comp = tree.add(f"/project1/{name}", "glslCOMP")
        tree.add(f"/project1/{name}_info", "infoDAT", dock=comp,
                 text=BROKEN_LOG if name == "c" else HEALTHY_LOG)
    clock = Clock(tree, costs, always)
    monkeypatch.setattr(api, "td", tree)
    collector = api.collect_findings.__globals__
    monkeypatch.setitem(collector, "_clock", clock)
    monkeypatch.setitem(collector, "_glsl_reads", {})
    return tree, clock


def test_a_broken_one_behind_an_expensive_one_is_named_and_found_by_the_next_call(monkeypatch):
    _tree, clock = changed(monkeypatch, a=20.0, b=500.0, c=30.0)
    read = api.TouchDesignerApiService().get_node_errors
    first = read("/project1")["data"]
    assert clock.reads == ["a", "b"]        # begun at 0 and 20 ms; at 520 ms no more
    assert first["errors"] == [] and first["glslNotChecked"] == named(("c", LIMIT))
    assert first["glslNote"] == NOTE + FURTHER
    second = read("/project1")["data"]
    assert [e["nodePath"] for e in second["errors"]] == ["/project1/c"]
    assert "glslNotChecked" not in second and "glslNote" not in second


def test_the_limit_is_looked_at_before_each_read(monkeypatch):
    """So one long compile goes over it, and a cheap one after 49 ms is still read."""
    _tree, clock = changed(monkeypatch, a=49.0, b=1.0, c=5.0)
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert clock.reads == ["a", "b"] and data["glslNotChecked"] == named(("c", LIMIT))
    _tree, clock = changed(monkeypatch, a=2000.0, b=1.0, c=5.0)
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert clock.reads == ["a"]
    assert data["glslNotChecked"] == named(("b", LIMIT), ("c", LIMIT))


def test_the_ones_read_before_come_first(monkeypatch):
    """Found on port 9982: a failure one call had listed was "left for the next call" in
    a later one, behind new expensive shaders. Reading it again costs nothing."""
    _tree, clock = changed(monkeypatch, a=400.0, b=400.0, c=5.0)
    read = api.TouchDesignerApiService().get_node_errors
    assert [e["nodePath"] for e in read("/project1/c")["data"]["errors"]] == ["/project1/c"]
    data = read("/project1")["data"]
    assert clock.reads == ["c", "c", "a"]
    assert [e["nodePath"] for e in data["errors"]] == ["/project1/c"]
    assert data["glslNotChecked"] == named(("b", LIMIT))


def test_known_ones_that_all_changed_do_not_keep_a_new_broken_one_away(monkeypatch):
    known = ["k0", "k1", "k2", "k3", "k4"]
    _tree, clock = changed(monkeypatch, **dict.fromkeys(known, 0.0), c=60.0)
    read = api.TouchDesignerApiService().get_node_errors
    for name in known:
        read(f"/project1/{name}")
    for name in known:
        clock.change(name, 60.0)
    left = []
    for _call in range(6):
        clock.reads.clear()
        data = read("/project1")["data"]
        left.append(len(data.get("glslNotChecked", [])))
    assert left == [5, 4, 3, 2, 1, 0]           # every call gets one further
    assert [e["nodePath"] for e in data["errors"]] == ["/project1/c"]


def test_known_ones_that_cook_at_every_read_do_not_keep_the_rest_away(monkeypatch):
    """GLSL COMPs whose inputs move: each read cooks them, so they never become cheap."""
    moving = ["k0", "k1", "k2", "k3"]
    _tree, clock = changed(monkeypatch, always=moving, **dict.fromkeys(moving, 60.0), c=60.0)
    read = api.TouchDesignerApiService().get_node_errors
    for name in moving * 2:
        read(f"/project1/{name}")
    clock.reads.clear()
    listed = [[e["nodePath"] for e in read("/project1")["data"]["errors"]] for _call in range(5)]
    assert listed == [["/project1/c"]] * 5      # found at once, and it stays listed
    assert clock.reads == ["c", "c", "k0", "c", "k1", "c", "k2", "c", "k3"]    # each in turn


def test_unchanged_ones_are_all_read(monkeypatch):
    _tree, clock = changed(monkeypatch, a=0.005, b=0.005, c=0.005)
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert clock.reads == ["a", "b", "c"] and data["glslCompileFailureCount"] == 1


def test_the_python_exceptions_compile_nothing(net, monkeypatch):
    """That tool drops every shader finding, so it does not read for one."""
    clock = Clock(net, {"broken": 5.0, "healthy": 5.0})
    data = monitor.ErrorMonitorService().get_python_exceptions()["data"]
    assert clock.reads == [] and "glsl_not_checked" not in data["notes"]


# ---- cooking off: the text may be old --------------------------------------------------------

# Measured on 2025.33550 (port 9982): with cooking off on the GLSL COMP or on a component
# above it the Info DAT keeps the text of the last compile, after a break and after a
# repair, and cook(force=True) does not renew it. With cooking on again it is right.

@pytest.mark.parametrize("where", ["/project1/broken", "/project1", "/"])
def test_one_that_cannot_cook_is_not_read(net, where):
    net.op(where).allowCooking = False
    clock = Clock(net, {"broken": 5.0})
    data = api.TouchDesignerApiService().get_node_errors("/project1")["data"]
    assert clock.reads == [] and data["glslCompileFailureCount"] == 0
    assert named(("broken", COOKING_OFF.format(where)))[0] in data["glslNotChecked"]
    assert data["glslNote"] == NOTE + SWITCH_ON


@pytest.mark.parametrize("where", ["/project1/healthy", "/project1"])
def test_get_glsl_status_gives_no_ok_with_cooking_off(net, where):
    """It said "GLSL COMPILE OK" about a shader that had been broken since."""
    service = glsl.GlslStatusService()
    before = service.get_glsl_status("/project1/healthy")["data"]
    assert before["ok"] is before["compiled"] is True and before["cooking_off"] is None
    net.op(where).allowCooking = False
    now = service.get_glsl_status("/project1/healthy")["data"]
    assert now["ok"] is now["compiled"] is False and now["cooking_off"] == where
    assert now["compile_failed"] is False           # what the text says, and no more
    receipt = service.receipt_for_mutation(net.op("/project1/healthy"), {"pixeldat": "x"})
    assert receipt["cooking_off"] == where and receipt["compiled"] is False


@pytest.mark.parametrize("case_id, text", [
    ("glsl.cooking_off", "⚠️ NOT COMPILED, COOKING IS OFF: `/project1/glsl1` (glslTOP)\n"
     "  Cooking is switched off on `/project1`, so TouchDesigner has not compiled what changed "
     "since. This is not a pass. Switch cooking on and ask again.\n"
     "  The last compile, perhaps of an older shader, reported no error."),
    ("glsl.cooking_off_failed", "⚠️ NOT COMPILED, COOKING IS OFF: `/project1/glsl1` (glslTOP)\n"
     "  Cooking is switched off on `/project1/glsl1`, so TouchDesigner has not compiled what "
     "changed since. This is not a pass. Switch cooking on and ask again.\n"
     "  The last compile, perhaps of an older shader, reported the errors below.\n"
     "**Compiler errors:**\n  - ERROR: 0:3: 'x' : undeclared identifier"),
    ("update.glsl_cooking_off", "⚠️ Cooking is switched off on `/project1`, so `/project1/glsl1` "
     "was not compiled after this edit. This is not a pass. Switch cooking on and read it with "
     "get_glsl_status."),
    ("update.glsl_cooking_off_failed", "Switch cooking on and read it with get_glsl_status.\n"
     "The last compile, perhaps of an older shader, reported:\n"
     "  - ERROR: 0:3: 'x' : undeclared identifier\n    vertex stage: \" vec2 v\"")])
def test_the_client_says_that_cooking_is_off(answers, case_id, text):
    said = answers(case_id)
    assert said.endswith(text) and "COMPILE OK" not in said and "compile OK" not in said


def test_the_client_s_headline_for_a_file_is_no_pass_with_cooking_off(answers):
    assert answers("glsl.file_cooking_off").startswith("⚠️ NOT EVERY SHADER WAS COMPILED")


# ---- it reads, and nothing else -----------------------------------------------------------

def test_no_cook_is_forced_and_nothing_is_made(net):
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


@pytest.mark.parametrize("case_id, shown, note", [
    ("cook_errors.glsl_not_checked", f"/project1/glsl1 ({NO_RESULT})", NOTE),
    ("summary.glsl_not_checked",
     f"/project1/glsl1 ({NO_RESULT}), /project1/glsl2 ({COOKING_OFF.format('/project1')}), "
     f"/project1/glsl3 ({LIMIT}), /project1/glsl4 ({LIMIT}), /project1/glsl5 ({LIMIT}) "
     "and 2 more", NOTE + FURTHER + SWITCH_ON)])
def test_the_client_names_the_ones_not_checked(answers, case_id, shown, note):
    assert answers(case_id).splitlines()[-1] == f"GLSL COMP(s) not checked: {shown}. {note}"
