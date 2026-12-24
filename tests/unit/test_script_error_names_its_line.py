"""An error names its kind and the line it stands on (ticket 193).

A script that failed on ``d['speed']`` was answered with "Script execution failed:
'speed'", a bare ``assert`` with nothing after the colon, and never with a line. A method
that raised ``TypeError`` read as if the call itself had been wrong ("Handler argument
mismatch").

Since MCP API 1.20.0 the first line holds what Python says, then the kind of the error and
its place: the line and its text, for a function the line that called it too, for a module of
the project its file or DAT and line. What Python says stays at the front: the live client
looks for it there (tests/unit/test_script_unbound_name_hint.py).

Seams: ``exec_python_script`` and ``exec_node_method`` with a stand-in ``td``, and the
router's ``route_request`` in a child process with the component's own packages.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import types

import pytest
from live_fakes import MODULES_DIR, REPO_ROOT, load_webserver_module

api = load_webserver_module(
    os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
    "td_webserver_api_service_error_lines")

LIVE_PY = os.path.join(REPO_ROOT, "MCP", "live_client", "td_live_client.py")


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(api.td, "ui", types.SimpleNamespace(), raising=False)
    made = api.TouchDesignerApiService()
    monkeypatch.setattr(made, "_ensure_restore_point_tracked", lambda: None)
    return made


def fail(service, script):
    """The error text of a script that fails, and its first line."""
    answer = service.exec_python_script(textwrap.dedent(script).lstrip("\n"))
    assert answer["success"] is False
    return answer["error"]


# =============================================================================
# A script's own lines
# =============================================================================

@pytest.mark.parametrize("script, says", [
    ("""
     d = {'amp': 1}
     x = d['speed']
     """, "Script execution failed: 'speed' (KeyError at line 2: `x = d['speed']`)"),
    ("""
     made = 3

     assert made == 4
     """, "Script execution failed: AssertionError at line 3: `assert made == 4`"),
    ("""
     assert False, 'four nodes expected'
     """, "Script execution failed: four nodes expected (AssertionError at line 1: "
          "`assert False, 'four nodes expected'`)"),
    ("""
     def read(d):
         return d['speed']

     x = read({})
     """, "Script execution failed: 'speed' (KeyError at line 2 in read(): `return d['speed']`, "
          "called at line 4: `x = read({})`)"),
    ("""
     class Rig:
         def cut(self, n):
             return 1 / n

     def main():
         for n in (2, 1, 0):
             Rig().cut(n)

     main()
     """, "Script execution failed: division by zero (ZeroDivisionError at line 3 in cut(): "
          "`return 1 / n`, called at line 7 in main(): `Rig().cut(n)`, called at line 9: `main()`)"),
    # a comprehension is no function of the script
    ("""
     x = [1 / n for n in (1, 0)]
     """, "Script execution failed: division by zero (ZeroDivisionError at line 1: "
          "`x = [1 / n for n in (1, 0)]`)"),
])
def test_the_first_line_names_the_kind_and_the_line(service, script, says):
    assert fail(service, script) == says


def test_the_line_is_right_when_the_last_expression_is_the_result(service):
    """The last expression is rewritten to ``result = ...`` before the script runs."""
    error = fail(service, """
        d = {}
        (len('a') +
         len('b') +
         d['speed'])
        """)
    assert error == "Script execution failed: 'speed' (KeyError at line 4: `d['speed'])`)"


@pytest.mark.parametrize("ends", ["\n", "\r\n", "\r"])
def test_lines_are_counted_as_python_counts_them(service, ends):
    """A form feed and a line separator inside a text end no line."""
    script = ends.join(["a = 'x\x0cy\u2028z'", "b = 1", "b / 0", ""])
    error = service.exec_python_script(script)["error"]
    assert error == "Script execution failed: division by zero (ZeroDivisionError at line 3: `b / 0`)"


def test_a_call_that_goes_deep_shows_both_ends(service):
    error = fail(service, """
        def down(n):
            return down(n + 1)

        down(0)
        """)
    assert error.startswith("Script execution failed: maximum recursion depth exceeded")
    assert error.endswith("(RecursionError at line 2 in down(): `return down(n + 1)`, called at "
                          "line 4: `down(0)`)")
    error = fail(service, """
        def a(): 1 / 0
        def b(): a()
        def c(): b()
        def d(): c()
        d()
        """)
    assert error.endswith("(ZeroDivisionError at line 1 in a(): `def a(): 1 / 0`, called at line "
                          "2 in b(): `def b(): a()`, started at line 5: `d()`)")


def test_a_long_line_is_cut_and_a_long_text_keeps_the_place_on_the_first_line(service):
    long_line = "raise ValueError('first' + chr(10) + 'second')  # " + "x" * 300
    first, second = fail(service, long_line).split("\n")
    assert first.startswith("Script execution failed: first (ValueError at line 1: `raise ValueError(")
    assert first.endswith("...`)") and len(first) < 200
    assert second == "second"


def test_what_was_printed_and_the_undo_note_still_follow(service):
    error = fail(service, """
        print('step 1 done')
        1 / 0
        """)
    assert error.splitlines()[0].endswith("at line 2: `1 / 0`)")
    assert error.splitlines()[1:] == ["--- stdout captured before failure ---", "step 1 done"]


def test_the_kept_record_holds_the_same_words(service):
    service.exec_python_script("{}['speed']", script_id="s1")
    kept = service.get_mutation_status(script_id="s1")["data"]["script"]
    assert kept["error"] == "Script execution failed: 'speed' (KeyError at line 1: `{}['speed']`)"


def test_a_script_that_exits_names_the_line(service):
    error = fail(service, """
        def stop():
            raise SystemExit('enough')

        stop()
        """)
    assert error == (
        "Script execution failed: the script raised SystemExit('enough'). That only stopped the "
        "script: TouchDesigner was not closed and the connection still works. (At line 2 in "
        "stop(): `raise SystemExit('enough')`, called at line 4: `stop()`)")


def test_a_syntax_error_reads_as_before(service):
    error = service.exec_python_script("x = 1\ndef broken(:\n    pass\n")["error"]
    assert re.fullmatch(r"Script execution failed: invalid syntax \(<unknown>, line 2\)", error)


# =============================================================================
# Code outside the script
# =============================================================================

@pytest.fixture
def project_module(monkeypatch):
    """A module of the project: TouchDesigner names a Text DAT's code by the DAT's path."""
    module = types.ModuleType("speeds")
    exec(compile("import json\n\ndef read(d):\n    return d['speed']\n\n"
                 "def parse(text):\n    return json.loads(text)\n",
                 "/project1/speeds", "exec"), module.__dict__)
    monkeypatch.setitem(sys.modules, "speeds", module)
    return module


def test_an_error_in_the_project_s_module_names_its_dat_and_line(service, project_module):
    error = fail(service, """
        import speeds
        x = speeds.read({})
        """)
    assert error == (
        "Script execution failed: 'speed' (KeyError at line 4 in read() of /project1/speeds, "
        "called at line 2: `x = speeds.read({})`)")


def test_python_s_own_library_is_left_out(service, project_module):
    assert fail(service, "import json\njson.loads('x')") == (
        "Script execution failed: Expecting value: line 1 column 1 (char 0) (JSONDecodeError at "
        "line 2: `json.loads('x')`)")
    assert fail(service, "import speeds\nspeeds.parse('x')").endswith(
        "(JSONDecodeError at line 7 in parse() of /project1/speeds, called at line 2: "
        "`speeds.parse('x')`)")


def test_the_component_s_own_helpers_are_left_out(service, monkeypatch):
    """``place``, ``set_menu`` and the stand-ins for ``me`` and ``parent`` are functions of
    this component; the script's line is what can be repaired."""
    monkeypatch.setattr(api.td, "op", lambda path: None)
    error = fail(service, "x = 1\nset_menu('/project1/noise1', 'type', 'sparse')")
    assert "at line 2: `set_menu(" in error and "api_service" not in error


def test_a_function_an_earlier_script_left_behind_is_not_called_this_script_s(service):
    service.exec_python_script("import sys\ndef old(d):\n    return d['speed']\nsys.t193 = old")
    try:
        error = fail(service, "import sys\nsys.t193({})")
    finally:
        del sys.t193
    assert "KeyError at line 3 in old() of an earlier script, called at line 2: " in error


# =============================================================================
# The client's hint
# =============================================================================

@pytest.fixture(scope="module")
def live():
    import importlib.util
    spec = importlib.util.spec_from_file_location("td_live_client_error_lines", LIVE_PY)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("script, paths", [
    ("a = op('/first')\nop('/gone').par.x = 1\nop('/last')", ["/gone"]),
    ("def put(n):\n    n.par.x = 1\nput(op('/gone'))\nop('/last')", ["/gone"]),
    ("a = 1\nx = [op('/gone').par for _ in range(2)]", ["/gone"]),
    ("a = op('/first')\nimport speeds\nspeeds.read(op('/gone'))", ["/gone"]),
    ("move = print\nmove(1,\n     op('/gone').par,\n     2)", ["/gone"]),
    ("a = op('/first')\na.par.x = 1", []),
])
def test_the_client_takes_the_missing_path_from_that_line(
        service, live, project_module, monkeypatch, script, paths):
    """Ticket 222: its error check looks up the paths written on the line named here."""
    monkeypatch.setattr(api.td, "op", lambda path: None)
    error = fail(service, script)
    assert "'NoneType'" in error.partition("\n")[0]
    assert [path for path, _ in live._paths_in(script, error)] == paths


def test_the_client_still_finds_an_unbound_name(service, live):
    error = fail(service, "a = np.zeros(4)")
    assert error == ("Script execution failed: name 'np' is not defined (NameError at line 1: "
                     "`a = np.zeros(4)`)")
    first, hint = live._script_failure(error).split("\n")
    assert first == error and hint.startswith("`np` is not bound in this script.")


# =============================================================================
# A method of a node
# =============================================================================

class _Node:
    path, valid, OPType = "/project1/noise1", True, "noiseTOP"

    def cook(self, force=False):
        return len(force)

    def run(self):
        raise SystemExit(3)


@pytest.mark.parametrize("method, kwargs, says", [
    ("cook", {"force": 1}, "TypeError: object of type 'int' has no len()"),
    ("cook", {"now": 1}, "TypeError: _Node.cook() got an unexpected keyword argument 'now'"),
    ("run", {}, "SystemExit: 3"),
])
def test_a_method_that_raises_is_named_with_the_kind_of_error(
        service, monkeypatch, method, kwargs, says):
    monkeypatch.setattr(api.td, "op", lambda path: _Node())
    answer = service.exec_node_method("project1/noise1", method, [], kwargs)
    assert answer["success"] is False
    assert answer["error"] == f"/project1/noise1.{method}() raised {says}"
    last = service.get_mutation_status()["data"]["last_mutation"]
    assert last["outcome"] == "error" and last["target"] == "/project1/noise1"


# =============================================================================
# The router
# =============================================================================

ROUTER = r'''
import json, sys, types
sys.path.insert(0, sys.argv[1])
td = types.ModuleType("td")
td.op = td.ops = lambda *a: None
td.parent = lambda *a: None
sys.modules["td"], sys.modules["tdu"] = td, types.ModuleType("tdu")
import mcp
mcp.openapi_schema = {"paths": {}}
from mcp.controllers.openapi_router import OpenAPIRouter

router = OpenAPIRouter(load_schema=False)

def takes_two(nodePath, method):
    return {"success": True, "data": nodePath}

def raises_type_error(nodePath):
    return len(5)

def raises_key_error(nodePath):
    return {}["speed"]

for name in ("takes_two", "raises_type_error", "raises_key_error"):
    router.register_route("GET", f"/api/{name}", name, globals()[name])
answers = {name: router.route_request("GET", f"/api/{name}", {"nodePath": "/x"}, None)
           for name in ("takes_two", "raises_type_error", "raises_key_error")}
print("ANSWERS" + json.dumps(answers, default=str))
'''


@pytest.fixture(scope="module")
def routed(tmp_path_factory):
    script = tmp_path_factory.mktemp("t193") / "router_child.py"
    script.write_text(ROUTER, encoding="utf-8")
    # -S: without the installed packages, whose `mcp` would hide the component's own.
    done = subprocess.run([sys.executable, "-S", str(script), MODULES_DIR],
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.split("ANSWERS", 1)[1])


def test_only_arguments_that_do_not_fit_are_called_a_mismatch(routed):
    assert routed["takes_two"]["error"] == (
        "VALIDATION: Handler argument mismatch: missing a required argument: 'method'")


def test_every_other_error_names_its_kind(routed):
    assert routed["raises_type_error"]["error"] == (
        "INTERNAL: Handler execution error: TypeError: object of type 'int' has no len()")
    assert routed["raises_key_error"]["error"] == (
        "INTERNAL: Handler execution error: KeyError: 'speed'")
