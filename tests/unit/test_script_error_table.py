"""TouchDesigner's Python where it differs from what a model remembers (ticket 223).

A script that fails on such a difference gets one sentence under the error, and the tool's
own text holds the seven facts that go wrong most often.

An error comes in two forms: a component before MCP API 1.20.0 sends Python's words alone, a
later one adds the kind of the error and the line it stands on (ticket 193). Every case runs
in both; the second is written by the component's own ``_script_error``.

Seam: the real ``execute_python_script`` handler with a faked HTTP client.
"""
from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import os
import sys
from pathlib import Path

import httpx
import pytest
from live_fakes import MODULES_DIR, load_webserver_module

REPO = Path(__file__).resolve().parents[2]
LONGEST = 2576      # the tool's text as a session gets it (2,627 before ticket 223): it may not grow


def _load(name="td_live_client_error_table"):
    spec = importlib.util.spec_from_file_location(
        name, REPO / "MCP" / "live_client" / "td_live_client.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


live = _load()
api = load_webserver_module(
    os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
    "td_webserver_api_service_error_table")


def words_alone(error, script, line):
    """The error as a component before MCP API 1.20.0 sends it."""
    return f"Script execution failed: {error}"


def with_its_place(error, script, line):
    """... and as a later one does: raised on ``line``, worded by the component."""
    kind = ("TypeError" if "subscriptable" in error or "serializable" in error else
            "OSError" if error.startswith("source code") else
            "tdAttributeError" if "'td." in error else "AttributeError")
    names = {"Raised": type(kind, (Exception,), {}), "error": error}
    code = compile("\n" * (line - 1) + "raise Raised(error)", api._SCRIPT_FILE, "exec")
    try:
        exec(code, names)
    except names["Raised"] as raised:
        return api._script_error(raised, script, names)


FORMS = (words_alone, with_its_place)


class _Client:
    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def post(self, *a, **k):
        return httpx.Response(200, json=self.body)


def answer_to(monkeypatch, error, script):
    """What the tool answers when TouchDesigner refuses ``script`` with ``error``."""
    body = {"success": False, "data": None, "error": error}
    monkeypatch.setattr(live, "TDClient", lambda **kw: _Client(body))
    answer = asyncio.run(live.execute_python_script({"script": script}))
    assert isinstance(answer, live.LiveFailure)
    return answer[0].text


# (what Python says, the script, what the added sentence holds). The script fails on its
# last line.
ORIGINAL = [
    ("'NoneType' object has no attribute 'name'",
     "for p in op('/project1').pars():\n    print(p.page.name)", "`Par.page` is None"),
    ("source code not available",
     "import inspect\nprint(inspect.getsource(op('mod1').module))", "op('x').text"),
    ("module 'td' has no attribute 'ParMode'",
     "import td\np = op('a').par.tx\np.mode = td.ParMode.EXPRESSION", "`ParMode`, not `td.ParMode`"),
    ("module 'td' has no attribute 'PaneType'",
     "import td\nui.panes[0].changeType(td.PaneType.TOPVIEWER)", "`PaneType`, not `td.PaneType`"),
    ("module 'td' has no attribute 'performMode'", "td.performMode = True", "`ui.performMode`"),
    ("'td.Project' object has no attribute 'performMode'",
     "print(project.performMode)", "`ui.performMode`"),
    ("'td.AbsTime' object has no attribute 'rate'", "fps = absTime.rate", "`project.cookRate`"),
    ("'td.ParCollection' object has no attribute 'cookrate' Context:/project1",
     "print(op('/project1').par.cookrate)", "`project.cookRate`"),
    ("'td.containerCOMP' object has no attribute 'cookRate' Context:/project1/ui1",
     "print(op('ui1').cookRate)", "`project.cookRate`"),
    ("'td.scriptCHOP' object has no attribute 'module' Context:/project1/script1",
     "m = op('script1').module", "callbacks DAT"),
    ("'td.scriptTOP' object has no attribute 'module' Context:/project1/script2",
     "m = op('script2').module", "callbacks DAT"),
    ("'td.Connector' object has no attribute 'path'",
     "print([c.path for c in op('a').inputConnectors[0].connections])", "`.owner`"),
    ("'td.outTOP' object has no attribute 'owner' Context:/project1/out1",
     "print([i.owner.path for i in op('null1').inputs])", "holds operators"),
    ("'builtin_function_or_method' object is not subscriptable",
     "p = op('pop1').points[0]", "`points('P')`"),
    ("'td.nullPOP' object has no attribute 'vertexAttributes' Context:/project1/null1",
     "print(op('null1').vertexAttributes)", "`vertAttributes`"),
    ("'td.copyPOP' object has no attribute 'pointAttribs' Context:/project1/copy1",
     "print(op('copy1').pointAttribs)", "`pointAttributes`"),
    ("'td.ParCollection' object has no attribute 'cooktime' Context:/project1/noise1",
     "print(op('noise1').par.cooktime)", "op('x').par['cooktime']"),
    ("Invalid number or type of arguments. See help for details. Value:type:baseCOMP "
     "path:/project1/base1 Type:<class 'td.baseCOMP'>.",
     "op('null1').inputConnectors[0].connect(op('base1'))",
     "`inputConnectors[0].connect()` takes its `outputConnectors[0]`, once it has an Out "
     "operator inside."),
    # a Perform CHOP has parameters of nearly these names: never the whole program's setting alone
    ("'td.ParCollection' object has no attribute 'performMode' Context:/project1/perform1",
     "op('perform1').par.performMode = 1", "op('x').par['performMode']"),
    ("'td.ParCollection' object has no attribute 'cookRate' Context:/project1/perform1",
     "op('perform1').par.cookRate = 1", "only a Perform CHOP has a parameter `cookrate`"),
    ("'td.performCHOP' object has no attribute 'cookRate' Context:/project1/perform1",
     "print(op('perform1').cookRate)", "only a Perform CHOP has a parameter `cookrate`"),
    ("'td.ParCollection' object has no attribute 'rate' Context:/project1/lfo1",
     "op('lfo1').par.rate = 1", "op('x').par['rate']"),
    ("'td.ParCollection' object has no attribute 'module' Context:/project1/script1",
     "print(op('script1').par.module)", "op('x').par['module']"),
    ("Object of type nullTOP is not JSON serializable",
     "import json\nprint(json.dumps({'out': op('null1')}))", "`.path`"),
    ("Object of type geometryCOMP is not JSON serializable",
     "import json\njson.dumps(op('/project1').children)", "`.path`"),
    ("Object of type Cell is not JSON serializable",
     "import json\njson.dumps(op('table1').row(0))", "`.val`"),
    ("Object of type Par is not JSON serializable",
     "import json\njson.dumps({'tx': op('geo1').par.tx})", "`.eval()`"),
]

# Errors that look alike and get no sentence: the difference is not the one a row explains.
SIMILAR = [
    # an operator that is not there, not a parameter's page
    ("'NoneType' object has no attribute 'name'", "print(op('nothing_here').name)"),
    # ... also where a page is read in the same line
    ("'NoneType' object has no attribute 'name'", "print(op('gone').name, p.page.index)"),
    ("source code not available", "print(open('a.py').read())"),
    ("module 'td' has no attribute 'chanmixTOP'", "op('/project1').create(td.chanmixTOP)"),
    ("'Settings' object has no attribute 'performMode'", "print(s.performMode)"),
    ("'Clock' object has no attribute 'rate'", "print(clock.rate)"),
    ("module '/project1/control_py' has no attribute 'module'", "op('control_py').module.module"),
    ("'td.Par' object has no attribute 'path'", "print(op('a').par.tx.path)"),
    ("'td.Par' object has no attribute 'tupletIndex'", "print(op('a').par.tx.tupletIndex)"),
    ("'builtin_function_or_method' object is not subscriptable", "print(max[0])"),
    ("'td.glslPOP' object has no attribute 'split' Context:/project1/glsl1", "op('glsl1').split()"),
    ("'dict' object has no attribute 'cooktime'", "d.cooktime"),
    # connect() with nothing, and a component given to another method
    ("Invalid number or type of arguments. See help for details. Value:None "
     "Type:<class 'NoneType'>.", "op('null1').inputConnectors[0].connect(op('gone'))"),
    ("Invalid number or type of arguments. See help for details. Value:type:baseCOMP "
     "path:/project1/base1 Type:<class 'td.baseCOMP'>.", "op('table1').appendRow(op('base1'))"),
    # the output's direction was not read in TouchDesigner: no sentence
    ("Invalid number or type of arguments. See help for details. Value:type:baseCOMP "
     "path:/project1/base1 Type:<class 'td.baseCOMP'>.",
     "op('n').outputConnectors[0].connect(op('base1'))"),
    ("Invalid number or type of arguments. See help for details. Value:type:baseCOMP "
     "path:/project1/base1 Type:<class 'td.baseCOMP'>.",
     "a.inputConnectors[0].disconnect(); b.outputConnectors[0].connect(op('base1'))"),
    # an operator's `.owner` where no `.inputs` was read
    ("'td.baseCOMP' object has no attribute 'owner' Context:/project1/base1",
     "print(op('base1').owner)"),
    ("'td.performCHOP' object has no attribute 'performMode' Context:/project1/perform1",
     "print(op('perform1').performMode)"),
    # no callbacks DAT here
    ("'td.noiseCHOP' object has no attribute 'module' Context:/project1/noise1",
     "print(op('noise1').module)"),
    # a member no operator has either
    ("'td.Connector' object has no attribute 'disconnectAll'",
     "op('a').inputConnectors[0].disconnectAll()"),
    # a list's method, on a list that is called points
    ("'builtin_function_or_method' object is not subscriptable", "self.points.append[p]"),
    ("module 'td' has no attribute 'JustifyType'", "print(td.JustifyType.CENTER)"),
    ("Object of type set is not JSON serializable", "import json\njson.dumps({1, 2})"),
    ("Object of type builtin_function_or_method is not JSON serializable",
     "import json\njson.dumps(op('pop1').numPoints)"),
]


def _last_line(script):
    return script.count("\n") + 1


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("error, script, holds", ORIGINAL)
def test_one_sentence_explains_the_error(monkeypatch, error, script, holds, form):
    sent = form(error, script, _last_line(script))
    lines = answer_to(monkeypatch, sent, script).splitlines()
    assert lines[0] == f"Failed: {sent}"
    assert len(lines) == 2 and holds in lines[1], lines


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("error, script", SIMILAR)
def test_a_similar_error_keeps_its_text(monkeypatch, error, script, form):
    sent = form(error, script, _last_line(script))
    assert answer_to(monkeypatch, sent, script) == f"Failed: {sent}"


def test_the_two_forms_are_the_components():
    script = "x = 1\nprint(op('gone').name)"
    error = "'NoneType' object has no attribute 'name'"
    assert words_alone(error, script, 2) == f"Script execution failed: {error}"
    assert with_its_place(error, script, 2) == (
        f"Script execution failed: {error} (AttributeError at line 2: `print(op('gone').name)`)")


@pytest.mark.parametrize("form", FORMS)
def test_every_row_of_the_table_has_its_case(form):
    used = {id(live._script_hint(form(error, script, _last_line(script)), script)[0])
            for error, script, _ in ORIGINAL}
    assert used == {id(row) for row in live._SCRIPT_HINTS}


def test_the_sentence_on_connect_names_the_direction_it_is_true_for(monkeypatch):
    """A component before MCP API 1.20.0 says no line, so the row is asked with the whole
    script, and the other direction may be the one that failed."""
    script = ("op('a').inputConnectors[0].connect(op('b').outputConnectors[0])\n"
              "op('n').outputConnectors[0].connect(op('base1'))")
    error = ("Invalid number or type of arguments. See help for details. Value:type:baseCOMP "
             "path:/project1/base1 Type:<class 'td.baseCOMP'>.")
    assert "\n" not in answer_to(monkeypatch, with_its_place(error, script, 2), script)
    told = answer_to(monkeypatch, words_alone(error, script, 2), script)
    assert "`inputConnectors[0].connect()` takes" in told


def test_source_code_not_available_is_pythons_own_error():
    """Code that stands in a DAT is compiled under the DAT's path, which is no file."""
    names = {}
    exec(compile("def show():\n    return 1\n", "/project1/names", "exec"), names)
    with pytest.raises(OSError, match="^source code not available$"):
        inspect.getsource(names["show"])


NO_NAME = "'NoneType' object has no attribute 'name'"


def test_the_failing_line_decides_when_the_error_gives_it(monkeypatch):
    """A word elsewhere in the script explains nothing."""
    script = "x = op('a').par.tx.page.name\nprint(op('gone').name)"
    assert "`Par.page` is None" in answer_to(monkeypatch, with_its_place(NO_NAME, script, 1), script)
    assert "\n" not in answer_to(monkeypatch, with_its_place(NO_NAME, script, 2), script)


def test_a_long_line_is_read_whole(monkeypatch):
    """The component cuts a line it shows; the script itself is at hand."""
    script = "found = [" + "p.val, " * 20 + "op('a').par.tx.page.name]"
    sent = with_its_place(NO_NAME, script, 1)
    assert "...`" in sent and ".page" not in sent
    assert "`Par.page` is None" in answer_to(monkeypatch, sent, script)


def test_an_error_inside_other_code_is_not_judged_by_the_scripts_lines(monkeypatch):
    """The line belongs to a DAT's module, whose text the client does not have."""
    script = "a = op('a').par.tx.page\nop('names').module.show(a)"
    sent = (f"Script execution failed: {NO_NAME} (AttributeError at line 1 in show() of "
            "/project1/names, called at line 2: `op('names').module.show(a)`)")
    assert "\n" not in answer_to(monkeypatch, sent, script)


@pytest.mark.parametrize("form", FORMS)
def test_what_the_script_printed_follows_the_sentence(monkeypatch, form):
    script = "print('hello')\nimport inspect; inspect.getsource(m)"
    sent = form("source code not available", script, 2)
    sent += "\n--- stdout captured before failure ---\nhello"
    lines = answer_to(monkeypatch, sent, script).splitlines()
    assert "op('x').text" in lines[1]
    assert lines[2:] == ["--- stdout captured before failure ---", "hello"]


# --- the tool's own text --------------------------------------------------------

def _text() -> str:
    """As a session gets it: the row's text and what the client adds to it."""
    return next(t.description for t in live.TD_LIVE_TOOLS if t.name == "execute_python_script")


def test_the_tools_text_holds_the_facts_and_is_not_longer():
    text = _text()
    assert len(text) <= LONGEST, len(text)
    for fact in ("maxDepth=2", "Par.page is None", "outputConnectors[0]", "op.inputs holds operators",
                 "numPoints() and points('P')", ".par['Name']", "../ goes one network up",
                 "me and parent raise"):
        assert fact in text, fact


@pytest.fixture(scope="module")
def kb():
    path = REPO / "KB" / "operators.json"
    if not path.exists():
        pytest.skip("KB/operators.json is not in this checkout")
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.requires_kb
def test_the_facts_are_the_class_records(kb):
    """Where a class record of the KB has the member, it says what the texts say."""
    classes = kb["classes"]

    def member(cls, name):
        found = [m for c in classes if c["name"].replace("_", " ").split(" ")[0] == cls
                 for m in c.get("members") or [] if m["name"].partition("(")[0] == name]
        assert found, f"{cls}.{name} is in no class record"
        return found[0]

    for name in ("numPoints", "points", "numVerts", "verts", "numPrims", "prims", "bounds"):
        assert "(" in member("POP", name)["name"], f"POP.{name} is a call"
    assert "operator or another connector" in member("Connector", "connect")["description"]
    find = member("containerCOMP", "findChildren")["name"]
    assert "depth=None" in find and "maxDepth=None" in find
    assert "Custom Parameters" in member("Par", "page")["description"]
    assert "Perform Mode" in member("UI", "performMode")["description"]
    assert "frames processed each second" in member("Project", "cookRate")["description"]
    assert member("DAT", "text")["return_type"] == "str"


def test_me_and_parent_raise_as_the_text_says():
    """The component's own two sentences; both name op() with a full path."""
    source = Path(MODULES_DIR, "mcp", "services", "api_service.py").read_text(encoding="utf-8")
    for name in ("me", "parent"):
        start = source.index(f'"{name}":')
        entry = source[start:source.index("),\n", start)]
        assert "_NoContextSentinel(" in entry and "op('/abs/path" in entry, name


@pytest.mark.requires_kb
def test_the_parameters_a_row_must_leave_alone(kb):
    has = {o["name"]: {p["code"] for p in o["parameters"]} for o in kb["operators"]}
    assert "performmode" in has["Perform CHOP"]
    assert [n for n in has if "cookrate" in has[n]] == ["Perform CHOP"]
    scripts = [n for n in has if n.startswith("Script ")]
    assert len(scripts) >= 4 and [n for n in scripts if "callbacks" not in has[n]] == []


@pytest.mark.requires_kb
@pytest.mark.parametrize("operator, says, names", [
    ("Feedback TOP", "**The Feedback TOP's wire", ("top", "reset")),
    ("Texture 3D TOP", "**Filling a Texture 3D TOP",
     ("active", "replacesingle", "replaceindex", "resetpulse")),
    ("Movie File Out TOP", "**A Movie File Out TOP", ("type", "addframe")),
])
def test_the_skill_names_parameters_the_operator_has(kb, operator, says, names):
    page = (REPO / "Agents" / "td-builder-howto" / "pops-and-rendering.md").read_text(encoding="utf-8")
    line = next(x for x in page.splitlines() if says in x)
    has = {p["code"]: p for o in kb["operators"] if o["name"] == operator for p in o["parameters"]}
    assert [n for n in names if n not in has or n not in line] == []
    if operator == "Movie File Out TOP":
        assert {"movie", "stopframemovie"} <= set(has["type"]["menuNames"])
        assert "`movie`" in line and "`stopframemovie`" in line
