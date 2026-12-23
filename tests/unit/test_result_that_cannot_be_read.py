"""A result that cannot be read is an answer, not a lost call (ticket 79).

Code review of 2026-12-23, finding 18. ``execute_python_script`` and
``exec_node_method`` read the script's ``result`` (or the method's return value)
AFTER the script ran and BEFORE the edit was recorded. A result that raises while it
is read (a generator with a fault in it) left the tool there: the caller got
"Handler execution error", which reads as if the script had failed, while its edits
were in the project; the session was not marked as changed, no edit was recorded and
nothing was kept under the script's id.

Now the edit is recorded and the printed output kept as for any script that ran,
and the answer says the script (or method) ran to its end and why there is no
result.

Seams: the webserver's service with stand-ins for ``td``; the client's answer
through the recorded-answers harness.
"""
from __future__ import annotations

import os
import types

import pytest
from live_fakes import load_webserver_module as _load

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_MODULES_DIR = os.path.join(_REPO_ROOT, "MCP", "td-webserver", "modules")
_API_SERVICE_PY = os.path.join(_MODULES_DIR, "mcp", "services", "api_service.py")

api = _load(_API_SERVICE_PY, "td_webserver_api_service_unread_result")

REASON = "ZeroDivisionError: integer division or modulo by zero"


@pytest.fixture(autouse=True)
def _restore_points_in_tmp(monkeypatch, tmp_path):
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "restore_points"))


@pytest.fixture
def service(monkeypatch):
    svc = api.TouchDesignerApiService()
    monkeypatch.setattr(svc, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(), raising=False)
    monkeypatch.setattr(api.td, "parent", lambda *a: None, raising=False)
    return svc


# =============================================================================
# execute_python_script
# =============================================================================

# The review's script: the print stands for any edit the script made.
FAULTY = "print('edit done')\nresult = (1 // 0 for _ in range(2))\n"


def _run(service, script, script_id="gen1"):
    try:
        return service.exec_python_script(script, script_id=script_id)
    except BaseException as escaped:  # noqa: BLE001
        pytest.fail(f"{escaped!r} left the tool: the caller sees 'Handler execution "
                    "error' though the script ran to its end")


def test_a_script_whose_result_cannot_be_read_still_answers(service):
    r = _run(service, FAULTY)
    assert r["success"] is True
    data = r["data"]
    assert data["result"] is None
    assert data["resultError"] == REASON
    assert data["stdout"] == "edit done\n"


def test_its_edit_is_recorded_like_any_script_that_ran(service):
    before = service._mutation_seq
    r = _run(service, FAULTY)
    assert service._dirty_since_snapshot is True
    assert service._mutation_seq == before + 1 == r["data"]["mutation_seq"]
    status = service.get_mutation_status()["data"]
    assert status["last_mutation"]["tool"] == "execute_python_script"
    assert status["last_mutation"]["outcome"] == "ok"
    assert status["api_dirty_since_snapshot"] is True


def test_its_output_is_kept_under_the_script_s_id(service):
    _run(service, FAULTY, script_id="gen1")
    status = service.get_mutation_status(script_id="gen1")["data"]
    assert status["last_script"]["id"] == "gen1"
    kept = status["script"]
    assert kept["outcome"] == "ok" and kept["stdout"] == "edit done\n"
    assert kept["result"] is None
    assert kept["error"] == (
        "The script ran to its end, but its result could not be read: " + REASON)


@pytest.mark.parametrize("script", [
    "def gen():\n    yield 1\n    raise SystemExit(3)\nresult = gen()\n",
    "def gen():\n    yield 1\n    raise KeyboardInterrupt\nresult = gen()\n",
])
def test_a_result_that_raises_something_that_is_no_exception_still_answers(service, script):
    r = _run(service, script)
    assert r["success"] is True and r["data"]["result"] is None
    assert r["data"]["resultError"].split(":")[0] in ("SystemExit", "KeyboardInterrupt")
    assert service._dirty_since_snapshot is True


def test_a_result_that_reads_normally_answers_as_before(service):
    r = _run(service, "print('a')\nresult = [n * 2 for n in range(3)]\n")
    assert r["success"] is True
    assert r["data"]["result"] == [0, 2, 4] and r["data"]["stdout"] == "a\n"
    assert "resultError" not in r["data"]
    kept = service.get_mutation_status(script_id="gen1")["data"]["script"]
    assert kept["outcome"] == "ok" and kept["result"] == [0, 2, 4] and kept["error"] is None


def test_a_generator_that_works_is_still_walked(service):
    r = _run(service, "result = (n for n in range(3))\n")
    assert r["data"]["result"] == {"item_0": 0, "item_1": 1, "item_2": 2}
    assert "resultError" not in r["data"]


# =============================================================================
# exec_node_method
# =============================================================================

class _Node:
    valid = True
    path = "/project1/n"

    def __init__(self):
        self.called = 0

    def lazy(self):
        self.called += 1
        return (1 // 0 for _ in range(2))

    def plain(self):
        return [1, 2]


@pytest.fixture
def node(service, monkeypatch):
    n = _Node()
    monkeypatch.setattr(api.td, "op", lambda p: n if p == "/project1/n" else None)
    return n


def test_a_method_whose_return_value_cannot_be_read_still_answers(service, node):
    before = service._mutation_seq
    try:
        r = service.exec_node_method("/project1/n", "lazy", [], {})
    except BaseException as escaped:  # noqa: BLE001
        pytest.fail(f"{escaped!r} left the tool though the method ran")
    assert node.called == 1
    assert r["success"] is True
    assert r["data"]["result"] is None and r["data"]["resultError"] == REASON
    assert service._dirty_since_snapshot is True
    assert service._mutation_seq == before + 1
    last = service.get_mutation_status()["data"]["last_mutation"]
    assert last["tool"] == "exec_node_method" and last["outcome"] == "ok"
    assert last["target"] == "/project1/n"


def test_a_method_whose_return_value_reads_normally_answers_as_before(service, node):
    r = service.exec_node_method("/project1/n", "plain", [], {})
    assert r["success"] is True and r["data"]["result"] == [1, 2]
    assert "resultError" not in r["data"]


# =============================================================================
# The client says it
# =============================================================================

@pytest.fixture(scope="module")
def answers():
    import live_answer_cases
    import live_answers_harness as harness

    live = harness.load_client(harness.CLIENT_PY, name="td_live_client_unread_result")
    cases = {c["id"]: c for c in live_answer_cases.cases()}

    def text(case_id):
        outcome = harness.run_case(live, cases[case_id])
        assert "raised" not in outcome, outcome.get("raised")
        return outcome, "\n".join(b.get("text", "") for b in outcome["content"])
    return text


def test_the_script_tool_says_the_script_ran_and_why_there_is_no_result(answers):
    outcome, text = answers("script.result_not_read")
    assert outcome["failure"] is False        # the script ran: not a failed call
    assert ("**Result**: could not be read (" + REASON + "). The script ran to its end, "
            "so what it changed is in the project: do not run it again for the result. "
            "Give `result` a plain value (a number, a text, a list or a dict of those).") in text
    assert "edit done" in text


def test_the_method_tool_says_the_method_ran_and_why_there_is_no_result(answers):
    outcome, text = answers("method.result_not_read")
    assert outcome["failure"] is False
    assert ("The method ran, so what it changed is in the project: do not call it again "
            "for the result. Its return value could not be read (" + REASON + "); call it "
            "in execute_python_script and return a plain value.") in text
