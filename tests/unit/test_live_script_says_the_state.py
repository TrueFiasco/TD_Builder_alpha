"""What a live edit did and TouchDesigner does not say (ticket 227, MCP API 1.25.0).

A script that changed a shader answers with its compile state. It says when a plain value
ended an expression, when ``connect()`` made no wire, when a reference finds nothing although
TouchDesigner gives no warning for it, when cooking is off where it worked, and when it worked
in a component that is loaded from a file at the next start. An answer with nothing of this
to say has not a word more.

HERMETIC: ``fake_td_network`` stands for TouchDesigner. The first half asks the webserver's
service, the second the live client's sentences.
"""
from __future__ import annotations

import ast
import json
import os
import sys

import pytest
from fake_td_network import ParMode, network
from live_fakes import MODULES_DIR, load_webserver_module

api = load_webserver_module(os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
                            "td_webserver_api_service_says_the_state")
script_watch = sys.modules["utils.script_watch"]


@pytest.fixture
def td(monkeypatch, tmp_path):
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "restore_points"))
    fake = network()
    monkeypatch.setattr(api, "td", fake)
    monkeypatch.setattr(script_watch, "MOST_SECONDS", 60)    # not a race on a busy computer
    return fake


@pytest.fixture
def service(td, monkeypatch):
    made = api.TouchDesignerApiService()
    monkeypatch.setattr(made, "_ensure_restore_point_tracked", lambda: None)
    monkeypatch.setattr(api, "_shader_states", lambda changed, dats: {})
    return made


@pytest.fixture
def noticed(service):
    """What the answer to a script says was noticed; None when nothing was."""
    def run(script):
        answer = json.loads(json.dumps(service.exec_python_script(script)))
        assert answer["success"] is True, answer.get("error")
        return answer["data"].get("noticed")
    return run


P = "p = op('/project1')\n"


# =============================================================================
# Item 7: an assignment that ended an expression, a connect() without a wire
# =============================================================================

ENDS = {
    "attribute of .par": "n.par.period = 2",
    "item of .par": "n.par['period'] = 2",
    "the parameter's val": "n.par.period.val = 2",
    "setattr on .par": "setattr(n.par, 'period', 2)",
    "a name for .par": "q = n.par\nq.period = 2",
    "a name for the parameter": "q = n.par.period\nq.val = 2",
    "in a loop": "for name in ('period', 'amp'):\n    setattr(n.par, name, 2)",
    "in a function": "def f(o):\n    o.par.period = 2\nf(n)",
    "several at once": "n.par.period, n.par.seed = 2, 3",
    "a chain": "n.par.seed = n.par.period = 2",
}


@pytest.mark.parametrize("line", ENDS.values(), ids=ENDS)
def test_a_plain_value_that_ends_an_expression_is_named(td, noticed, line):
    noise = td.op("/project1").create("noiseTOP", "noise1")
    noise.par.period.expr = "absTime.seconds * 2"
    said = noticed(P + "n = p.op('noise1')\n" + line)
    assert said == {"endedExpressions": [{
        "path": "/project1/noise1", "parameter": "period", "was": "expression",
        "text": "absTime.seconds * 2"}]}
    assert noise.par.period.val == 2 and noise.par.period.mode is ParMode.CONSTANT


def test_adding_to_a_parameter_reads_it_first(td, noticed):
    noise = td.op("/project1").create("noiseTOP", "noise1")
    noise.par.period.bindExpr = "parent().par.Speed"
    said = noticed(P + "p.op('noise1').par.period += 2")
    assert said["endedExpressions"][0]["was"] == "bind"
    assert said["endedExpressions"][0]["text"] == "parent().par.Speed"
    assert noise.par.period.val == 3.0


@pytest.mark.parametrize("line", [
    "n.par.amp = 2",                                             # held a plain value before
    "n.par.period.expr = 'absTime.frame'",                       # another expression
    "n.par.period.mode = ParMode.CONSTANT\nn.par.period = 2",    # ended on purpose
    "n.par.period = 2\nn.par.period.expr = 'absTime.frame'",     # follows one again
    "x = n.par.period.eval()",                                   # only read
    "n.nodeX = 200",
    "class A: pass\na = A()\na.b = 1\nd = {}\nd['x'] = 2\nd.copy()",
])
def test_nothing_is_said_when_no_expression_ended(td, noticed, line):
    td.op("/project1").create("noiseTOP", "noise1").par.period.expr = "absTime.seconds"
    assert noticed(P + "n = p.op('noise1')\n" + line) is None


def test_an_expression_a_new_operator_starts_with_is_not_missed(td, noticed):
    """162 of 11,080 parameters of new operators follow one, the rate of a CHOP for one."""
    assert noticed(P + "p.create('noiseCHOP', 'c').par.rate = 30") is None
    td.op("/project1/c").par.rate.expr = "op('clock')['rate']"
    assert noticed(P + "p.op('c').par.rate = 30")["endedExpressions"][0]["parameter"] == "rate"


def test_a_parameter_of_an_operator_the_script_deleted_is_not_named(td, noticed):
    td.op("/project1").create("noiseTOP", "noise1").par.period.expr = "absTime.seconds"
    assert noticed(P + "n = p.op('noise1')\nn.par.period = 2\nn.destroy()") is None


REPAIRS = {
    "another expression": "n.par.period.expr = 'absTime.seconds'",
    "another expression, by item": "n.par['period'].expr = 'absTime.seconds'",
    "another expression, setattr": "setattr(n.par.period, 'expr', 'absTime.seconds')",
    "its mode": "n.par.period.mode = ParMode.CONSTANT",
    "a bind": "n.par.period.bindExpr = 'parent().par.Speed'",
    "a value": "n.par.period = 2",
    "a value, on the parameter": "n.par.period.val = 2",
}


@pytest.mark.parametrize("line", REPAIRS.values(), ids=REPAIRS)
def test_a_script_can_repair_an_expression_that_raises(td, noticed, line):
    """A parameter acts as its value: to ask whether there is one evaluates it."""
    noise = td.op("/project1").create("noiseTOP", "noise1")
    noise.par.period.expr = "1/0"
    with pytest.raises(ZeroDivisionError):
        bool(noise.par.period)
    noticed(P + "n = p.op('noise1')\n" + line)
    noise.par.period.eval()


@pytest.fixture
def silent(monkeypatch):
    """``connect()`` makes no wire and says nothing. TouchDesigner 2025.33550 was not seen to do
    that: what it does not take, it raises about. ``silent(at=0)`` puts the wire at that input
    instead, wherever it was asked for."""
    from fake_td_network import Connector

    def become(at=None):
        def connect(self, target):       # by its name the watch knows it
            if at is not None:
                into, out = (self, target) if self.isInput else (target, self)
                out = getattr(out, "outputConnectors", [out])[0]
                into.owner.inputConnectors[at].connections[:] = [out]
        monkeypatch.setattr(Connector, "connect", connect)
    return become


@pytest.mark.parametrize("op_type", ["compositeTOP", "switchTOP"])
def test_the_wires_of_an_operator_with_many_inputs(td, noticed, op_type):
    """As read in TouchDesigner, step by step; nothing is said of any of them."""
    p = td.op("/project1")
    p.create("noiseTOP", "a"), p.create("noiseTOP", "b"), p.create(op_type, "c")

    def wires():
        return [[wire.owner.name for wire in c.connections] for c in p.op("c").inputConnectors]
    for line, after in [
        ("c.inputConnectors[0].connect(a)", [["a"], []]),
        ("c.inputConnectors[1].connect(a)", [["a"], ["a"], []]),
        ("c.inputConnectors[1].connect(b)", [["a"], ["b"], []]),
        ("b.outputConnectors[0].connect(c.inputConnectors[0])", [["b"], ["b"], []]),
        ("c.inputConnectors[0].disconnect()", [["b"], []]),
    ]:
        assert noticed(P + "a, b, c = p.op('a'), p.op('b'), p.op('c')\n" + line) is None, line
        assert wires() == after, line


@pytest.mark.parametrize("line", [
    "c.inputConnectors[1].connect(n)", "n.outputConnectors[0].connect(c.inputConnectors[1])"])
def test_a_wire_that_landed_on_another_input_is_a_wire(td, noticed, silent, line):
    p = td.op("/project1")
    p.create("noiseTOP", "noise1"), p.create("levelTOP", "c1")
    silent(at=0)
    assert noticed(P + "n, c = p.op('noise1'), p.op('c1')\n" + line) is None
    assert p.op("c1").inputConnectors[0].connections


ON_INPUT_ONE = ["c.inputConnectors[1].connect(n)",
                "c.inputConnectors[1].connect(n.outputConnectors[0])",
                "n.outputConnectors[0].connect(c.inputConnectors[1])"]
AT_INPUT_ZERO = P + "c = p.create('{}', 'c1')\nn = p.create('noiseTOP', 'noise2')\nc.inputConnectors[0].connect(n)\n"


@pytest.mark.parametrize("line", ON_INPUT_ONE)
@pytest.mark.parametrize("component", [False, True], ids=["an operator", "a component"])
def test_a_wire_the_target_had_before_does_not_hide_a_missing_one(
        td, noticed, silent, line, component):
    """The operator is at input 0 already, and the connect to input 1 makes nothing. Of a
    component, ``inputs`` holds the Out operator inside, not the component."""
    if component:
        n = td.op("/project1").create("baseCOMP", "noise2")
        n.outputConnectors[0].inside = n.create("outTOP", "out1")
        assert noticed(P + "c = p.create('levelTOP', 'c1')\n"
                           "c.inputConnectors[0].connect(p.op('noise2').outputConnectors[0])") is None
        assert td.op("/project1/c1").inputs == [n.op("out1")]
    else:
        assert noticed(AT_INPUT_ZERO.format("levelTOP")) is None
    silent()
    said = noticed(P + "c, n = p.op('c1'), p.op('noise2')\n" + line)
    ends = ["/project1/c1", "/project1/noise2"]
    if line.startswith("n."):
        ends.reverse()
    assert said == {"noWire": [{"from": ends[0], "to": ends[1]}]}


@pytest.mark.parametrize("line", ON_INPUT_ONE + [
    "c.inputConnectors[0].connect(n)", "n.outputConnectors[0].connect(c)",     # there already
])
def test_a_second_wire_from_the_same_operator_is_a_wire(td, noticed, line):
    assert noticed(AT_INPUT_ZERO.format("compositeTOP") + line) is None


def test_many_inputs_are_not_read_at_every_connect(td, noticed, monkeypatch):
    """Only an operator that has a wire there already costs a look at all inputs."""
    c = td.op("/project1").create("compositeTOP", "c1")
    kind, reads = type(c.inputConnectors[0]), []
    c.inputConnectors[:] = [kind(c, True, n) for n in range(100)]

    class Counted(kind):
        @property
        def connections(self):
            reads.append(self.index)
            return self.__dict__["connections"]

        @connections.setter
        def connections(self, value):
            self.__dict__["connections"] = value
    monkeypatch.setattr(type(c), "inputs", property(lambda self: ()))      # one read in TouchDesigner
    for connector in c.inputConnectors:
        connector.__class__ = Counted

    def connect(self, other):
        self.connections.append(other.outputConnectors[0])
    monkeypatch.setattr(kind, "connect", connect)
    assert noticed(P + "for n in range(100):\n    p.op('c1').inputConnectors[n].connect("
                       "p.create('noiseTOP', f'x{n}'))") is None
    assert len(reads) <= 400


def test_a_connect_that_makes_no_wire_is_named(td, noticed, silent):
    p = td.op("/project1")
    p.create("noiseTOP", "noise1"), p.create("noiseTOP", "noise2"), p.create("levelTOP", "level1")
    silent()
    said = noticed(P + "p.op('level1').inputConnectors[0].connect(p.op('noise2'))")
    assert said == {"noWire": [{"from": "/project1/level1", "to": "/project1/noise2"}]}
    said = noticed(P + "a = p.op('noise2').outputConnectors[0]\n"
                       "a.connect(p.op('level1').inputConnectors[1])")
    assert said == {"noWire": [{"from": "/project1/noise2", "to": "/project1/level1"}]}


def test_a_connect_that_left_the_old_wire_in_place_is_named(td, noticed, silent):
    p = td.op("/project1")
    p.create("noiseTOP", "noise1"), p.create("noiseTOP", "noise2"), p.create("levelTOP", "level1")
    p.op("level1").inputConnectors[0].connect(p.op("noise1"))
    silent()
    said = noticed(P + "p.op('level1').inputConnectors[0].connect(p.op('noise2'))")
    assert said == {"noWire": [{"from": "/project1/level1", "to": "/project1/noise2"}]}
    said = noticed(P + "p.op('noise1').outputConnectors[0].connect(p.op('noise2'))")
    assert said == {"noWire": [{"from": "/project1/noise1", "to": "/project1/noise2"}]}


@pytest.mark.parametrize("line", [
    "l.inputConnectors[0].connect(n)",
    "n.outputConnectors[0].connect(l)",
    "l.inputConnectors[0].connect(n)\nl.inputConnectors[0].connect(n)",
    "l.inputConnectors[0].connect(p.create('noiseTOP', 'new1'))",
    "l.inputConnectors[0].connect(n)\nl.inputConnectors[0].connect(p.create('noiseTOP', 'new1'))",
])
def test_nothing_is_said_of_a_connect_that_made_its_wire(td, noticed, line):
    p = td.op("/project1")
    p.create("noiseTOP", "noise1"), p.create("levelTOP", "level1")
    assert noticed(P + "n, l = p.op('noise1'), p.op('level1')\n" + line) is None
    assert p.op("level1").inputConnectors[0].connections


# =============================================================================
# Item 8: a reference that finds nothing
# =============================================================================

@pytest.mark.parametrize("op_type, name", [
    (op_type, name) for op_type, names in script_watch.SILENT_REFERENCES.items() for name in names])
def test_a_written_reference_that_finds_nothing_is_named(noticed, op_type, name):
    said = noticed(P + f"o = p.create('{op_type}', 'one')\no.par.{name} = 'nothing_here'")
    assert said == {"deadReferences": [
        {"path": "/project1/one", "parameter": name, "value": "nothing_here"}]}


@pytest.mark.parametrize("value", ["geo1", "geo*", "/project1/geo1", "*", ""])
def test_a_reference_that_finds_something_or_is_empty_is_not_named(td, noticed, value):
    td.op("/project1").create("geometryCOMP", "geo1")
    assert noticed(P + f"p.create('renderTOP', 'r').par.geometry = '{value}'") is None


def test_a_reference_touchdesigner_warns_about_itself_is_left_to_its_warning(noticed):
    assert noticed(P + "p.create('selectTOP', 's').par.top = 'nothing_here'") is None


@pytest.mark.parametrize("line", ["p.op('geo1').destroy()", "p.op('geo1').name = 'other'"])
def test_a_script_that_deletes_or_renames_names_the_references_it_broke(td, noticed, line):
    p = td.op("/project1")
    p.create("geometryCOMP", "geo1")
    p.create("renderTOP", "render1").par.geometry = "geo1"
    p.create("feedbackTOP", "old").par.top = "gone_before"
    assert noticed(P + line) == {"deadReferences": [
        {"path": "/project1/render1", "parameter": "geometry", "value": "geo1"}]}


def test_the_project_is_walked_only_for_a_script_that_deletes_or_renames(td, noticed, monkeypatch):
    walks = []
    monkeypatch.setattr(script_watch, "project_ops", lambda root: walks.append(1) or [])
    noticed(P + "p.create('noiseTOP', 'n').par.amp = 2")
    assert walks == []
    noticed(P + "p.op('n').destroy()")
    assert walks == [1, 1]


def test_a_project_that_takes_too_long_to_walk_gives_no_word_and_no_second_walk(
        td, noticed, monkeypatch):
    p, walks, real = td.op("/project1"), [], script_watch.project_ops
    p.create("geometryCOMP", "geo1")
    p.create("renderTOP", "render1").par.geometry = "geo1"
    monkeypatch.setattr(script_watch, "MOST_SECONDS", -1)
    monkeypatch.setattr(script_watch, "project_ops", lambda root: walks.append(1) or real(root))
    assert noticed(P + "p.op('geo1').destroy()") is None
    assert walks == [1]


# =============================================================================
# Item 5: cooking switched off; item 9: a component loaded from a file
# =============================================================================

@pytest.mark.parametrize("line", ["op('/project1/in1/n').name", "op('/project1/in1/n').par.amp = 2",
                                  "op('/project1/in1').create('noiseTOP')"])
def test_a_script_that_works_where_cooking_is_off_is_told(td, noticed, line):
    inside = td.op("/project1").create("baseCOMP", "in1")
    inside.create("noiseTOP", "n")
    assert noticed(line) is None
    td.op("/project1").allowCooking = False
    assert noticed(line) == {"cookingOff": ["/project1"]}


def test_a_script_that_switches_cooking_itself_is_not_told_so(td, noticed):
    td.op("/project1").create("baseCOMP", "in1")
    assert noticed("op('/project1/in1').allowCooking = False") is None
    assert noticed("op('/project1/in1').allowCooking = True") is None


FROM_A_FILE = {"path": "/project1/in1", "file": "clock.tox"}


@pytest.fixture
def from_a_file(td):
    inside = td.op("/project1").create("baseCOMP", "in1")
    inside.par.externaltox = "C:/show/parts/clock.tox"
    inside.create("noiseTOP", "n"), inside.create("baseCOMP", "deeper").create("noiseTOP", "m")
    return inside


@pytest.mark.parametrize("line", [
    "op('/project1/in1/n').par.amp = 2",
    "op('/project1/in1/deeper/m').par.amp = 2",
    "op('/project1/in1').create('noiseTOP')",
    "op('/project1/in1/n').destroy()",
    "op('/project1/in1/n').nodeX = 100",
    "op('/project1/in1/n').inputConnectors[0].connect(op('/project1/in1').create('noiseTOP'))",
])
def test_an_edit_inside_a_component_loaded_from_a_file_is_told(from_a_file, noticed, line):
    assert noticed(line) == {"loadedFromFile": [FROM_A_FILE]}


@pytest.mark.parametrize("line", ["op('/project1/in1/n').par.amp.eval()",
                                  "op('/project1/in1').par.Speed = 3",
                                  "op('/project1').create('noiseTOP')"])
def test_a_read_and_an_edit_beside_it_are_not(from_a_file, noticed, line):
    assert noticed(line) is None


def test_a_component_whose_file_is_switched_off_is_not_told(from_a_file, noticed):
    from_a_file.par.enableexternaltox = False
    assert noticed("op('/project1/in1/n').par.amp = 2") is None


def test_the_edit_tools_say_the_same_two_things(from_a_file, service, td, monkeypatch):
    p = td.op("/project1")

    def said(answer):
        assert answer["success"] is True, answer
        return answer["data"].get("noticed")
    # Only so that a made operator, a plain object here, is not read through to its end.
    monkeypatch.setattr(service, "_read_result", lambda result: (None, None))
    inside = "/project1/in1"
    loaded = {"loadedFromFile": [FROM_A_FILE]}
    assert said(service.create_node(inside, "noiseTOP", "a")) == loaded
    assert said(service.create_node("/project1", "noiseTOP", "a")) is None
    assert said(service.update_node(f"{inside}/n", {"amp": 2})) == loaded
    assert said(service.wire_node(f"{inside}/n", 0, "a", 0)) == loaded
    assert said(service.wire_node(f"{inside}/n", 0, action="disconnect")) == loaded
    assert said(service.exec_node_method(inside, "create", ["noiseTOP", "b"], {})) == loaded
    assert said(service.exec_node_method(f"{inside}/n", "cook", [], {})) is None
    assert said(service.delete_node(f"{inside}/a")) == loaded
    assert said(service.create_node("/project1", "renderTOP", "render1",
                                    {"geometry": "geo1"})) == {
        "deadReferences": [{"path": "/project1/render1", "parameter": "geometry", "value": "geo1"}]}
    p.create("geometryCOMP", "geo1")
    assert said(service.update_node("/project1/render1", {"lights": "geo*"})) is None
    dead = {"deadReferences": [
        {"path": "/project1/render1", "parameter": "geometry", "value": "geo1"},
        {"path": "/project1/render1", "parameter": "lights", "value": "geo*"}]}
    assert said(service.delete_node("/project1/geo1")) == dead
    p.create("geometryCOMP", "geo1")
    assert said(service.exec_node_method("/project1/geo1", "destroy", [], {})) == dead


def test_an_error_read_names_where_cooking_is_off(td, service):
    inside = td.op("/project1").create("baseCOMP", "in1")
    inside.create("baseCOMP", "deeper").create("noiseTOP", "n")
    assert "cookingOff" not in service.get_node_errors("/")["data"]
    inside.allowCooking = inside.op("deeper").allowCooking = False
    for asked, where in (("/", ["/project1/in1"]), ("/project1/in1", ["/project1/in1"]),
                         ("/project1/in1/deeper/n", ["/project1/in1/deeper"])):
        data = service.get_node_errors(asked)["data"]
        assert data["cookingOff"] == where, asked
        assert "last cook" in data["cookingOffNote"]
    assert "cookingOff" not in service.get_node_errors("/", recurse=False)["data"]


def test_the_two_project_wide_error_tools_name_it_in_their_notes(td, monkeypatch):
    module = load_webserver_module(
        os.path.join(MODULES_DIR, "mcp", "services", "error_monitor.py"),
        "td_webserver_error_monitor_says_the_state", monkeypatch, td_stub=td)
    monitor = module.ErrorMonitorService()
    for read in (monitor.get_cook_errors, monitor.get_error_summary):
        assert "cooking_off" not in read()["data"]["notes"]
        td.op("/project1").allowCooking = False
        notes = read()["data"]["notes"]
        assert notes["cooking_off"] == ["/project1"] and "last cook" in notes["cooking_off_note"]
        td.op("/project1").allowCooking = True


# =============================================================================
# Item 4: the compile state of a shader the script changed
# =============================================================================

SHADER = "void main() { fragColor = vec4(1.0); }"


@pytest.fixture
def glsl(td, service, monkeypatch):
    """A maker of GLSL TOPs, and the real reader behind ``_shader_states``. An Info DAT
    says what the shader's text decides, once its operator has cooked."""
    module = load_webserver_module(
        os.path.join(MODULES_DIR, "mcp", "services", "glsl_status.py"),
        "td_webserver_glsl_status_says_the_state", monkeypatch, td_stub=td)
    reader = module.GlslStatusService()
    reader._SCRIPT_SECONDS = 60
    monkeypatch.setattr(api, "_shader_states", reader.states_after_script)

    def make(name, info=True, around="/project1"):
        p = td.op(around)
        top, pixel, compute = (p.create("glslTOP", name), p.create("textDAT", name + "_pixel"),
                               p.create("textDAT", name + "_compute"))
        pixel.text = compute.text = SHADER
        top.par.pixeldat, top.par.computedat = pixel.name, compute.name
        if info:
            class Info(type(top)):
                @property
                def text(self):
                    broken = "broken" in top.par.pixeldat.eval().text
                    return "ERROR: 0:1: 'x'" if broken else "Pixel Shader Compiled Successfully"

                @text.setter
                def text(self, value):
                    pass
            dat = Info(td, p, "infoDAT", name + "_info")
            p.children.append(dat)
            top.docked.append(dat)
        return top
    return make


def test_the_state_of_each_shader_the_script_changed_is_read_after_a_cook(td, glsl, noticed):
    one, two, other = glsl("glsl1"), glsl("glsl2"), glsl("glsl3")
    said = noticed(P + "p.op('glsl1_pixel').text = 'void main() { }'\n"
                       "p.op('glsl2_pixel').text = 'void main() { broken }'")
    assert said == {"shaders": [{"path": "/project1/glsl1", "state": "compiled"},
                                {"path": "/project1/glsl2", "state": "failed"}]}
    assert (one.cooked, two.cooked, other.cooked) == (1, 1, 0)


WRITES = {
    "clear and write": "d.clear()\nd.write('void main() { }')",
    "copy": "d.copy(p.op('new'))",
    "add": "d.text += '// more'",
    "another DAT": "p.op('glsl1').par.pixeldat = 'new'",
}


@pytest.mark.parametrize("line", WRITES.values(), ids=WRITES)
def test_every_way_to_change_a_shader_is_seen(td, glsl, noticed, line):
    glsl("glsl1")
    td.op("/project1").create("textDAT", "new").text = "void main() { /* new */ }"
    said = noticed(P + "d = p.op('glsl1_pixel')\n" + line)
    assert said == {"shaders": [{"path": "/project1/glsl1", "state": "compiled"}]}


def test_every_operator_that_reads_the_changed_dat_is_named(td, glsl, noticed):
    glsl("glsl1"), glsl("glsl2").par.__setattr__("pixeldat", "glsl1_pixel")
    said = noticed("op('/project1/glsl1_pixel').text = 'void main() { broken }'")
    assert [e["path"] for e in said["shaders"]] == ["/project1/glsl1", "/project1/glsl2"]


def test_no_shader_is_called_good_that_was_not_read(td, glsl, noticed):
    glsl("no_info", info=False), glsl("idle"), glsl("empty")
    off = td.op("/project1").create("baseCOMP", "off")
    glsl("asleep", around="/project1/off")
    off.allowCooking = False
    said = noticed(P + "p.op('no_info_pixel').text += ' '\np.op('idle_compute').text += ' '\n"
                       "p.op('empty_pixel').text = ''\n"
                       "op('/project1/off/asleep_pixel').text += ' '")
    states = {e["path"].rsplit("/", 1)[1]: e["state"] for e in said["shaders"]}
    assert states == {"no_info": "no_info_dat", "idle": "not_run", "empty": "missing",
                      "asleep": "cooking_off"}
    assert td.op("/project1").op("no_info_info") is None        # and nothing was made for it


def test_no_further_shader_is_cooked_when_the_time_is_up(td, glsl, noticed, monkeypatch):
    reader = api._shader_states.__self__
    reader._SCRIPT_SECONDS = -1
    top = glsl("glsl1")
    assert noticed("op('/project1/glsl1_pixel').text += ' '") == {
        "shadersNotRead": ["/project1/glsl1"]}
    assert top.cooked == 0


def test_the_shaders_beyond_the_limit_are_named_as_not_read(td, glsl, noticed):
    for n in range(12):
        glsl(f"g{n:02}")
    said = noticed(P + "for n in range(12):\n    p.op(f'g{n:02}_pixel').text += ' '")
    assert len(said["shaders"]) == 10
    assert said["shadersNotRead"] == ["/project1/g10", "/project1/g11"]


@pytest.mark.parametrize("line", ["p.op('glsl1_pixel').text = p.op('glsl1_pixel').text",
                                  "p.create('textDAT', 'notes').text = 'a, b, c'"])
def test_a_text_that_is_the_same_or_no_shader_costs_no_cook_and_no_word(td, glsl, noticed, line):
    top = glsl("glsl1")
    assert noticed(P + line) is None
    assert top.cooked == 0


# =============================================================================
# The script itself: the same as without the watch
# =============================================================================

def failure(service, script):
    answer = service.exec_python_script(script)
    assert answer["success"] is False
    return answer["error"]


@pytest.mark.parametrize("line, says", [
    ("n.par.nothing = 1", "'td.ParCollection' object has no attribute 'nothing'"),
    ("n.inputConnectors[0].connect(p)", "Invalid number or type of arguments"),
    ("n.inputConnectors[0].connect(p.create('noiseCHOP', 'c'))", "Invalid number or type of arg"),
    ("p.create('switchTOP', 's').inputConnectors[1].connect(n)", "list index out of range"),
    ("p.op('missing').par.amp = 1", "'NoneType' object has no attribute 'par'"),
    ("setattr(n.par, 'amp')", "setattr expected 3 arguments"),
    ("me.par.amp = 1", "`me` is not available"),
])
def test_an_error_is_the_script_s_own_and_so_is_its_line(td, service, line, says):
    td.op("/project1").create("noiseTOP", "n")
    said = failure(service, P + "n = p.op('n')\n" + line)
    assert says in said
    assert f"at line 3: `{line}`" in said          # the stand-in's own lines may come before
    assert "script_watch" not in said


def test_each_part_of_an_assignment_runs_once_and_in_its_order(service):
    said = service.exec_python_script(
        "ran = []\n"
        "def at(name, value):\n    ran.append(name)\n    return value\n"
        "class A: pass\n"
        "a = A()\na.par = {}\n"
        "at('object', a).x = at('value', 1)\n"
        "at('holder', a).par[at('key', 'k')] = at('second', 2)\n"
        "at('object', a).x += 1\n"
        "[ran, a.x, a.par]")
    assert said["data"]["result"] == [
        ["value", "object", "second", "holder", "key", "object"], 2, {"k": 2}]


def test_what_a_script_leaves_behind_runs_without_the_watch(td, service, noticed):
    noise = td.op("/project1").create("noiseTOP", "n")
    noise.par.amp.expr = "1"
    kept = []
    td.later, td.__all__ = kept.append, ["ParMode", "later"]
    assert noticed("def f():\n    op('/project1/n').par.amp = 5\nlater(f)") is None
    td.reads = 0
    kept[0]()
    assert noise.par.amp.val == 5 and td.reads == 0
    watch = kept[0].__globals__[script_watch.WATCH]
    assert not any(value for value in vars(watch).values()
                   if isinstance(value, (dict, list, set)))       # it holds no operator


def test_a_long_script_is_watched_to_a_limit_that_the_answer_names(td, noticed, monkeypatch):
    monkeypatch.setattr(script_watch, "MOST_LOOKS", 20)
    noise = td.op("/project1").create("noiseTOP", "n")
    noise.par.amp.expr = "1"
    said = noticed("n = op('/project1/n')\nfor i in range(50):\n    n.par.seed = i\nn.par.amp = 2")
    assert said == {"lookedAt": 20}
    assert (noise.par.seed.val, noise.par.amp.val) == (49, 2)


def test_reads_are_no_changes_and_use_up_none(td, noticed, monkeypatch):
    monkeypatch.setattr(script_watch, "MOST_LOOKS", 20)
    td.op("/project1").create("noiseTOP", "n").par.amp.expr = "1"
    reads = "for i in range(50):\n    op('/project1/n'), op('/project1').op('n')\n"
    assert noticed(reads) is None
    said = noticed(reads + "op('/project1/n').par.amp = 2")
    assert said["endedExpressions"][0]["parameter"] == "amp" and "lookedAt" not in said


def test_as_many_changes_as_are_looked_at_were_all_looked_at(td, noticed, monkeypatch):
    monkeypatch.setattr(script_watch, "MOST_LOOKS", 20)
    td.op("/project1").create("noiseTOP", "n")
    script = "n = op('/project1/n')\nfor i in range({}):\n    n.par.seed = i"
    assert noticed(script.format(20)) is None
    assert noticed(script.format(21)) == {"lookedAt": 20}


def test_the_walk_over_the_project_is_given_up_among_operators_without_references(
        td, noticed, monkeypatch):
    """The time was looked at only at an operator with such a reference: 30,000 others
    took 99 ms."""
    p, asked, real = td.op("/project1"), [], script_watch.op_type_of
    for n in range(50):
        p.create("noiseTOP", f"n{n}")
    monkeypatch.setattr(script_watch, "MOST_SECONDS", -1)
    monkeypatch.setattr(script_watch, "op_type_of", lambda op: asked.append(op) or real(op))
    assert script_watch.dead_references(td) is None
    assert len(asked) <= 1


def test_a_reading_that_fails_costs_a_word_and_not_the_script(td, noticed, monkeypatch):
    def broken(*_):
        raise RuntimeError("not today")
    noise = td.op("/project1").create("noiseTOP", "n")
    for name in ("_mode", "op_type_of", "loaded_from_file", "cooking_off_at", "project_ops"):
        monkeypatch.setattr(script_watch, name, broken)
    monkeypatch.setattr(api, "_shader_states", broken)
    assert noticed("n = op('/project1/n')\nn.par.amp = 2\nn.name = 'm'\nn.destroy()") is None
    assert noise.par.amp.val == 2 and noise.valid is False


def test_only_the_parameters_the_script_assigns_are_read(td, noticed):
    p = td.op("/project1")
    for n in range(50):
        p.create("noiseTOP", f"n{n}")
    td.reads = 0
    noticed("op('/project1/n1').par.amp = 2\nop('/project1/n2').par.amp.val = 2")
    assert td.reads == 2


def test_the_watch_leaves_a_line_number_on_everything_it_adds():
    tree = ast.parse("op('a').par.x = 1\nop('b').par['x'] = 2\na.connect(b)\nx.y += 1")
    script_watch.Watch(network()).follow(tree)
    compile(tree, "s", "exec")


# =============================================================================
# The client's sentences
# =============================================================================

@pytest.fixture
def client(monkeypatch):
    sys.path.insert(0, os.path.join(os.path.dirname(MODULES_DIR), "..", "live_client"))
    import td_live_client
    monkeypatch.setattr(td_live_client, "_said_loaded", set())
    return td_live_client


ONE_OF_EACH = {
    "noWire": [{"from": "/project1/a", "to": "/project1/b"}],
    "deadReferences": [{"path": "/project1/r", "parameter": "geometry", "value": "geo9"}],
    "endedExpressions": [{"path": "/project1/n", "parameter": "period", "was": "expression",
                          "text": "absTime.seconds"}],
    "shaders": [{"path": "/project1/g", "state": "compiled"}],
    "shadersNotRead": ["/project1/h"],
    "loadedFromFile": [{"path": "/project1/in1", "file": "clock.tox"}],
    "cookingOff": ["/project1/off"],
}
SAYS = {
    "noWire": "`connect()` made no wire: `/project1/a` and `/project1/b`.",
    "deadReferences": "TouchDesigner does not say so: `/project1/r` geometry = `geo9`.",
    "endedExpressions": "ended what drove `/project1/n` period (expression `absTime.seconds`).",
    "shaders": "Shaders after a forced cook: `/project1/g` compiles.",
    "shadersNotRead": "not read, call get_glsl_status: `/project1/h`.",
    "loadedFromFile": "unless the file is saved too: `/project1/in1` (clock.tox).",
    "cookingOff": "Cooking is off on `/project1/off`: what is read inside is from the last cook",
}


@pytest.mark.parametrize("kind", ONE_OF_EACH)
def test_each_kind_has_its_sentence(client, kind):
    data = {"noticed": {kind: ONE_OF_EACH[kind]}}
    said = client._noticed_note(data)
    assert SAYS[kind] in said and said.count("\n") == 2
    client._said_loaded.clear()
    assert said in client._edit_notes(data)


@pytest.mark.parametrize("data", [{}, {"noticed": None}, {"noticed": {}}, None])
def test_no_word_without_something_to_say(client, data):
    assert client._noticed_note(data) == ""


ODD = [None, 7, "text", [], {}, {"from": "/a"}, {"path": "/a"}, {"path": ["/a"], "file": {}},
       {"path": "/a", "state": ["compiled"]}, {"path": "/a", "state": "cooking_off"}]


@pytest.mark.parametrize("kind", ONE_OF_EACH)
def test_an_odd_entry_does_not_cost_the_answer(client, kind):
    """A later or a damaged component: what the edit did still arrives, with what is known."""
    for odd in ODD:
        for noticed in ({kind: [odd]}, {kind: odd}, {kind: [odd, *ONE_OF_EACH[kind]], "more": odd},
                        {kind: ONE_OF_EACH[kind], "more": {kind: odd}}, {"lookedAt": odd}):
            client._said_loaded.clear()
            answer = client._answer_execute_python_script(
                {"data": {"result": "it ran", "noticed": noticed}}, {}, {})
            assert "it ran" in answer[0].text, noticed
    client._said_loaded.clear()
    said = client._noticed_note({"noticed": {kind: [{}, *ONE_OF_EACH[kind]]}})
    assert "/project1/" in said


def test_every_state_the_component_sends_has_words_and_only_one_is_good(client):
    states = {"compiled", "failed", "missing", "cooking_off", "not_run", "no_result", "no_info_dat"}
    assert set(client._SHADER_STATES) == states
    for state in states | {"one of a later component"}:
        said = client._noticed_note({"noticed": {"shaders": [
            {"path": "/g", "state": state, "at": "/project1"}]}})
        assert ("`/g` compiles." in said) == (state == "compiled"), said
        assert "{" not in said


def test_the_answer_grows_by_400_characters_at_most_and_says_what_it_left_out(client):
    long = "/project1/a_component_with_a_name/another_one/op"
    noticed = {
        "noWire": [{"from": f"{long}{n}", "to": f"{long}{n + 1}"} for n in range(5)],
        "deadReferences": [{"path": f"{long}{n}", "parameter": "geometry", "value": "x" * 83}
                           for n in range(5)],
        "endedExpressions": [{"path": f"{long}{n}", "parameter": "period", "was": "expression",
                              "text": "y" * 83} for n in range(5)],
        "loadedFromFile": [{"path": long, "file": "clock.tox"}],
        "cookingOff": ["/project1"], "more": {"noWire": 3},
    }
    said = client._noticed_note({"noticed": noticed})
    assert len(said) <= 400
    assert "and 7 more" in said and "did not fit here" in said
    alone = client._noticed_note({"noticed": {"noWire": noticed["noWire"], "more": {"noWire": 3}}})
    assert len(alone) <= 400 and "more" in alone
    # Not shown is not said: the next answer still says it.
    assert "clock.tox" in client._noticed_note(
        {"noticed": {"loadedFromFile": noticed["loadedFromFile"]}})


def test_a_component_loaded_from_a_file_is_said_once_for_each_project(client):
    data = {"noticed": {"loadedFromFile": ONE_OF_EACH["loadedFromFile"]}, "openProject": "a.toe"}
    assert "clock.tox" in client._noticed_note(data)
    assert client._noticed_note(data) == ""
    assert "clock.tox" in client._noticed_note({**data, "openProject": "b.toe"})


def test_the_answers_of_the_tools_carry_the_sentences(client):
    data = {"result": 1, "noticed": {"cookingOff": ["/project1"]}}
    script = client._answer_execute_python_script({"data": data}, {}, {})[0].text
    method = client._answer_exec_node_method({"data": data}, {}, {})[0].text
    for text in (script, method):
        assert "Cooking is off on `/project1`" in text
        assert '"noticed"' not in text and "cookingOff" not in text


def test_an_error_answer_names_where_cooking_is_off(client):
    lines = client._engine_note_lines({"cooking_off": ["/project1"], "cooking_off_note": "Old."})
    assert lines == ["\nCooking is off on: /project1. Old."]


@pytest.mark.parametrize("states, told", [
    (["failed"], True), (["compiled", "failed"], True), (["compiled"], False), (["not_run"], False)])
def test_a_shader_that_fails_is_sent_to_the_tool_with_the_lines(client, states, told):
    """The check after the edit says "Use Info DAT to see details" of a GLSL TOP, no more
    (read in TouchDesigner 2025.33550)."""
    note = client._noticed_note({"noticed": {"shaders": [
        {"path": f"/project1/g{n}", "state": state} for n, state in enumerate(states)]}})
    assert ("get_glsl_status gives the compiler's lines" in note) is told
