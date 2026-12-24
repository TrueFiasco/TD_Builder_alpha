"""Reading a script's result always ends, and the answer says the script ran (ticket 189).

The value of a script's last line is made ready for JSON on TouchDesigner's main thread.
Before MCP API 1.20.0 that walked through an object's attributes without remembering
where it had been. An extension with two helper objects that each know it was walked
twice at every level, and TouchDesigner never came back; with one such helper the answer
was "Internal server error", although the script had run. A generator without an end was
read for ever, and a list of operators evaluated every parameter of every one of them.

Now an object is shown once and named where it comes again, a value is read up to a
limit that the answer names, and an operator inside a result is given by path, name and
type.

HERMETIC: stand-ins for TouchDesigner. ``Watched`` counts how often it is read and stops
the walk by itself, so a fault here fails a test and does not hang the run. The cases
that need real library objects run in a child process with a time limit.
"""
from __future__ import annotations

import enum
import itertools
import json
import os
import re
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import pytest
from live_fakes import MODULES_DIR, load_webserver_module

REPO = Path(__file__).resolve().parents[2]
WEBSERVER = REPO / "MCP" / "td-webserver"

api = load_webserver_module(
    os.path.join(MODULES_DIR, "mcp", "services", "api_service.py"),
    "td_webserver_api_service_result_ends")
serialization = sys.modules["utils.serialization"]


# =============================================================================
# Stand-ins
# =============================================================================

class ReadTooOften(BaseException):
    """Not an Exception, so that nothing on the way takes it for a value's own fault."""


class Watched:
    """A plain Python object that notes each time its attributes are listed, and ends
    the walk when that gets out of hand."""

    reads = 0
    ENOUGH = 5_000

    def __getattribute__(self, name):
        if name == "__dict__":
            Watched.reads += 1
            if Watched.reads > Watched.ENOUGH:
                raise ReadTooOften
        return object.__getattribute__(self, name)


class Par:
    def __init__(self, name, value):
        self.name, self._value = name, value
        self.evaluated = 0

    def eval(self):
        self.evaluated += 1
        return self._value


class Op:
    valid = True
    OPType = "baseCOMP"
    id = 7

    def __init__(self, path, pars=(), **methods):
        self.path, self.name = path, path.rsplit("/", 1)[-1]
        self._pars = list(pars)
        for name, method in methods.items():
            setattr(self, name, method)

    def pars(self, *patterns):
        return list(self._pars)


@pytest.fixture
def td(monkeypatch, tmp_path):
    """TouchDesigner, with ``td.nodes`` as its network and ``td.thing`` as whatever a
    script's last line, ``thing()``, gives."""
    monkeypatch.setenv("TD_RESTORE_DIR", str(tmp_path / "restore_points"))
    fake = types.ModuleType("td")
    fake.OP, fake.Par = Op, Par
    fake.nodes = {}
    fake.op = lambda path: fake.nodes.get(path)
    fake.parent = lambda *a: None
    fake.ui = types.SimpleNamespace()
    for name in ("ops", "project", "root", "absTime", "app", "iop", "ipar", "ext", "mod",
                 "families", "monitors", "licenses", "sysinfo"):
        setattr(fake, name, object())
    fake.value = None
    fake.thing = lambda: fake.value
    fake.__all__ = ["thing"]
    monkeypatch.setattr(api, "td", fake)
    monkeypatch.setattr(Watched, "reads", 0)
    return fake


@pytest.fixture
def service(td, monkeypatch):
    made = api.TouchDesignerApiService()
    monkeypatch.setattr(made, "_ensure_restore_point_tracked", lambda: None)
    return made


def sent(answer):
    """The answer as the client gets it: through the controller's own last step."""
    return json.loads(json.dumps(serialization.safe_serialize(answer)))


def run(service, script="thing()", script_id="s1"):
    answer = sent(service.exec_python_script(script, script_id=script_id))
    assert answer["success"] is True, answer.get("error")
    return answer["data"]


# =============================================================================
# An object that leads back to itself
# =============================================================================

class Show(Watched):
    """An extension with helper objects that each hold a reference to it."""

    def __init__(self, *helpers):
        self.title = "evening"
        self.helpers = [kind(self) for kind in helpers]


class Player(Watched):
    def __init__(self, show):
        self.show, self.speed = show, 1.5


class Screen(Watched):
    def __init__(self, show):
        self.show, self.lit = show, True


def test_two_helpers_that_know_their_owner_are_each_shown_once(service, td):
    td.value = Show(Player, Screen)
    data = run(service, "print('made')\nthing()")
    assert data["result"] == {"title": "evening", "helpers": [
        {"show": "<Show, already shown at the top>", "speed": 1.5},
        {"show": "<Show, already shown at the top>", "lit": True},
    ]}
    assert data["stdout"] == "made\n" and "resultError" not in data
    assert Watched.reads < 20


def test_one_helper_that_knows_its_owner_is_an_answer_and_no_server_error(service, td):
    td.value = Show(Player)
    shown = {"title": "evening",
             "helpers": [{"show": "<Show, already shown at the top>", "speed": 1.5}]}
    data = run(service, "print('made')\nthing()", script_id="once")
    assert data["result"] == shown and data["stdout"] == "made\n"
    # The kept copy is the finished text, so collecting it cannot fail either.
    kept = sent(service.get_mutation_status(script_id="once"))["data"]["script"]
    assert kept["outcome"] == "ok" and kept["stdout"] == "made\n"
    assert kept["result"] == shown and kept["error"] is None


def test_an_object_met_again_elsewhere_is_named_by_the_place_that_shows_it(service, td):
    show, player = Show(), Player(None)
    show.main, show.playing = {"player": player}, [None, player]
    td.value = show
    assert run(service)["result"] == {
        "title": "evening", "helpers": [],
        "main": {"player": {"show": None, "speed": 1.5}},
        "playing": [None, "<Player, already shown at main.player>"]}


def test_a_list_that_holds_itself_says_so(service, td):
    rows = [1]
    rows += [rows, {"rows": rows}]
    td.value = rows
    data = run(service)
    assert "resultError" not in data
    assert data["result"] == [1, "<list, already shown at the top>",
                              {"rows": "<list, already shown at the top>"}]


def test_the_same_when_a_method_returns_it(service, td):
    td.nodes["/project1/show"] = Op("/project1/show", start=lambda: Show(Player, Screen))
    answer = sent(service.exec_node_method("/project1/show", "start", [], {}))
    assert answer["success"] is True
    assert [h["show"] for h in answer["data"]["result"]["helpers"]] == [
        "<Show, already shown at the top>"] * 2
    assert Watched.reads < 20


def test_the_same_when_a_custom_parameter_holds_it(service, td):
    td.nodes["/project1/show"] = Op("/project1/show", [
        Par("Speed", 2.0), Par("Show", Show(Player, Screen)), Par("Rows", [[1, 2], [3]])])
    answer = sent(service.get_node_detail("/project1/show"))
    assert answer["success"] is True
    values = answer["data"]["properties"]
    assert values["Speed"] == 2.0 and values["Rows"] == [[1, 2], [3]]
    assert [h["show"] for h in values["Show"]["helpers"]] == [
        "<Show, already shown at the top>"] * 2
    assert "_expressions" not in answer["data"]
    assert Watched.reads < 20


# =============================================================================
# The limits, and saying what was left out
# =============================================================================

@pytest.fixture
def small_limits(monkeypatch):
    """Limits a test can reach with a few values; the shipped ones are checked below."""
    monkeypatch.setattr(serialization, "MAX_VALUES", 50)
    monkeypatch.setattr(serialization, "MAX_TEXT", 400)
    monkeypatch.setattr(serialization, "MAX_DEPTH", 5)


def test_a_generator_without_an_end_is_read_up_to_the_limit(service, td, small_limits):
    given = []

    def endless():
        for number in itertools.count():
            if number > 5_000:                  # the old code would read for ever
                raise ReadTooOften
            given.append(number)
            yield number

    td.value = endless()
    result = run(service, "print('a')\nthing()")["result"]
    assert result["item_0"] == 0 and result["item_40"] == 40
    assert result["<not read>"] == "there is more; the limit is 50 values"
    assert len(given) <= 51


def test_a_long_list_says_how_many_it_left_out(service, td, small_limits):
    td.value = list(range(80))
    result = run(service)["result"]
    assert result == list(range(49)) + ["<31 of 80 not read; the limit is 50 values>"]


def test_a_long_dict_says_how_many_it_left_out(service, td, small_limits):
    td.value = {f"k{n}": n for n in range(80)}
    result = run(service)["result"]
    assert result.pop("<not read>") == "31 of 80; the limit is 50 values"
    assert result == {f"k{n}": n for n in range(49)}


def test_every_list_that_was_cut_says_so(service, td, small_limits):
    td.value = [[n] * 9 for n in range(9)]
    result = run(service)["result"]
    assert result[:4] == [[n] * 9 for n in range(4)]
    assert result[4] == [4] * 8 + ["<1 of 9 not read; the limit is 50 values>"]
    assert result[5:] == ["<4 of 9 not read; the limit is 50 values>"]


def test_a_long_text_keeps_its_start_and_its_end(service, td, small_limits):
    td.value = "a" * 500 + "z" * 500
    result = run(service)["result"]
    assert result.startswith("a" * 350) and result.endswith("z" * 50)
    assert "[... 600 of 1000 characters left out here ...]" in result


def test_texts_in_a_list_share_one_limit(service, td, small_limits):
    td.value = ["x" * 150] * 6
    result = run(service)["result"]
    assert result[:2] == ["x" * 150] * 2
    assert "characters left out here" in result[2]
    assert result[3:] == ["<3 of 6 not read; the limit is 400 characters of text>"]


def test_lists_inside_lists_are_read_a_number_of_levels_down(service, td, small_limits):
    nested = "bottom"
    for _ in range(9):
        nested = [nested]
    td.value = nested
    assert run(service)["result"] == [[[[["<list, not read: more than 5 levels down>"]]]]]


def test_shared_lists_that_double_at_every_level_end_at_the_limit(service, td):
    """Each list holds the one below it twice, 45 levels down: no list holds itself, and
    written out they are more items than anybody can wait for."""
    leaf = Watched()
    leaf.speed = 1
    shared = [leaf]
    for _ in range(45):
        shared = [shared, shared]
    td.value = shared
    data = run(service)
    assert "resultError" not in data
    assert " not read; the limit is " in data["result"][-1]


def test_the_shipped_limits_leave_what_a_session_reads_whole(service, td):
    """A session is shown 24 KB of an answer unless told otherwise (TD_ANSWER_MAX_BYTES)."""
    assert serialization.MAX_VALUES == 100_000
    assert serialization.MAX_TEXT == 1_000_000
    assert serialization.MAX_DEPTH == 50
    samples = [n / 7 for n in range(48_000)]                # one second of an audio CHOP
    td.value = {"samples": samples, "text": "x" * 300_000}
    assert run(service)["result"] == {"samples": samples, "text": "x" * 300_000}


# =============================================================================
# Operators, code and other values
# =============================================================================

def test_a_list_of_operators_reads_none_of_their_parameters(service, td):
    pars = [Par(f"par{n}", n) for n in range(60)]
    td.value = [Op(f"/project1/geo{n}", pars) for n in range(300)]
    result = run(service)["result"]
    assert len(result) == 300
    assert result[4] == {"path": "/project1/geo4", "name": "geo4", "opType": "baseCOMP"}
    assert sum(par.evaluated for par in pars) == 0


def test_one_operator_alone_still_comes_with_its_parameters(service, td):
    td.value = Op("/project1/geo1", [Par("tx", 0.25)])
    result = run(service)["result"]
    assert result["path"] == "/project1/geo1" and result["properties"] == {"tx": 0.25}


def test_an_operator_an_object_holds_is_given_the_same_way(service, td):
    player = Player(None)
    player.owner = Op("/project1/show", [Par("Speed", 1)])
    td.value = player
    assert run(service)["result"] == {
        "show": None, "speed": 1.5,
        "owner": {"path": "/project1/show", "name": "show", "opType": "baseCOMP"}}


def test_an_object_with_a_name_is_shown_like_any_other(service, td):
    td.value = [types.SimpleNamespace(name="a", level=1)]
    assert run(service)["result"] == [{"name": "a", "level": 1}]


class TDEnum(enum.Enum):
    """The class behind ParMode, JustifyType ... (``tdutils.TDDefinitions``)."""

    def __repr__(self):
        return "<" + self.__class__.__name__ + "." + self.name + ">"


ParMode = TDEnum("ParMode", "CONSTANT EXPRESSION EXPORT BIND")


def test_a_parameters_mode_is_given_by_its_name(service, td):
    """``op('/project1/noise1').par.period.mode`` as the last line: an enum member has
    attributes too, and none of them is what the script asked for."""
    td.value = ParMode.EXPRESSION
    assert run(service)["result"] == "ParMode.EXPRESSION"
    td.value = {"mode": ParMode.CONSTANT, "all": [ParMode.EXPORT, ParMode.BIND]}
    assert run(service)["result"] == {
        "mode": "ParMode.CONSTANT", "all": ["ParMode.EXPORT", "ParMode.BIND"]}
    td.value = ParMode
    assert run(service)["result"] == {
        "CONSTANT": "ParMode.CONSTANT", "EXPRESSION": "ParMode.EXPRESSION",
        "EXPORT": "ParMode.EXPORT", "BIND": "ParMode.BIND"}


NEVER = "(no answer: read for ever)"
MODE = "import enum\nclass Mode(enum.Enum):\n    A = 0\n    B = 1\n"
ROW = "<ndarray shape=(3,) dtype=float64>"

# What the last line of a script gives: the script, the answer of MCP API 1.19.0 (its own
# modules were asked), and the answer now where it is another one. A change here is a change
# somebody sees: say so in the changelog.
KINDS = {
    "an enum member": (MODE + "Mode.B", "Mode.B"),
    "enum members in a dict": (MODE + "{'now': Mode.B, 'all': [Mode.A]}",
                               {"now": "Mode.B", "all": ["Mode.A"]}),
    "an enum member that is a number": (
        "import enum\nclass Level(enum.IntEnum):\n    HIGH = 3\nLevel.HIGH", 3),
    "such a member in a list": (
        "import enum\nclass Level(enum.IntEnum):\n    HIGH = 3\n[Level.HIGH]", [3]),
    "two flags at once": (
        "import enum\nclass Side(enum.Flag):\n    L = 1\n    R = 2\nSide.L | Side.R",
        {"L": "Side.L", "R": "Side.R"}),
    "an enum class": (MODE + "Mode", {"A": "Mode.A", "B": "Mode.B"}),
    "an enum class in a list": (MODE + "[Mode]", NEVER, ["<enum 'Mode'>"]),
    "an array": ("import numpy as np\nnp.zeros((2, 3))", {"item_0": ROW, "item_1": ROW}),
    "an array in a list": ("import numpy as np\n[np.zeros((2, 3))]",
                           ["<ndarray shape=(2, 3) dtype=float64>"]),
    "numpy's numbers": ("import numpy as np\n[np.float32(1.5), np.int64(3), np.bool_(True)]",
                        [1.5, 3, True]),
    "a path": ("import pathlib\npathlib.PurePosixPath('a/b')", "a/b"),
    "a path in a list": ("import pathlib\n[pathlib.PurePosixPath('a/b')]", ["a/b"]),
    "a named tuple": ("import collections\ncollections.namedtuple('P', 'x y')(1, 2)", [1, 2]),
    "a named tuple in a list": (
        "import collections\n[collections.namedtuple('P', 'x y')(1, 2)]", [[1, 2]]),
    "a date and a length of time": (
        "import datetime\n[datetime.date(2026, 12, 24), datetime.timedelta(1)]",
        ["2026-12-24", "1 day, 0:00:00"]),
    "a dataclass": ("import dataclasses\n@dataclasses.dataclass\nclass D:\n    a: int = 1\nD()",
                    {"a": 1}),
    "an object with a name": (
        "class T:\n    def __init__(self):\n        self.name, self.size = 'n', 3\n[T()]",
        ["<T object at 0x..>"], [{"name": "n", "size": 3}]),
    "an object without attributes": ("[object()]", ["<object object at 0x..>"]),
    "bytes": ("b'ab'", {"item_0": 97, "item_1": 98}),
    "bytes in a list": ("[b'ab']", ["b'ab'"]),
    "a decimal number": ("import decimal\n[decimal.Decimal('1.10')]", ["1.10"]),
    "a fraction": ("import fractions\n[fractions.Fraction(1, 3)]", ["1/3"]),
    "a complex number": ("[1 + 2j]", ["(1+2j)"]),
    "a set": ("{3}", {"item_0": 3}),
    "a set in a list": ("[{3}]", [[3]]),
    "a tuple": ("(1, (2, 3))", [1, [2, 3]]),
    "functions": ("def f(): pass\n[f, len]", [{}, "<built-in function len>"],
                  ["<function f at 0x..>", "<built-in function len>"]),
    "an exception": ("[ValueError('x')]", [{}], ["ValueError('x')"]),
    "a match of a pattern": ("import re\nre.match('a', 'abc')",
                             "<re.Match object; span=(0, 1), match='a'>"),
    "a module in a list": ("import json\n[json]", ["<module 'json' from '..'>"]),
    "a namespace": ("import types\ntypes.SimpleNamespace(a=1)", {"a": 1}),
    "a generator": ("(i for i in range(3))", {"item_0": 0, "item_1": 1, "item_2": 2}),
    "a range": ("range(3)", {"item_0": 0, "item_1": 1, "item_2": 2}),
    "a dict's items": ("{'a': 1}.items()", {"item_0": ["a", 1]}),
    "keys that are no texts": ("{1: 'a', 2.5: 'b', None: 'c'}", {"1": "a", "2.5": "b", "None": "c"}),
    "not a number": ("float('nan')", float("nan")),
    "a counter": ("import collections\ncollections.Counter('aab')", {"a": 2, "b": 1}),
    "a counter in a list": ("import collections\n[collections.Counter('aab')]", [{"a": 2, "b": 1}]),
    "a deque": ("import collections\ncollections.deque([1, 2])", {"item_0": 1, "item_1": 2}),
    "an ordered dict": ("import collections\ncollections.OrderedDict(a=1)", {"a": 1}),
    "a unique id": ("import uuid\n[uuid.UUID(int=5)]", ["00000000-0000-0000-0000-000000000005"]),
    "a file in memory": ("import io\n[io.StringIO('x')]", [{}], ["<_io.StringIO object at 0x..>"]),
}


def without_places(result):
    """The result as text, without where an object lies in memory or a module on the disk."""
    text = re.sub(r"0x[0-9A-Fa-f]+", "0x..", json.dumps(result))
    return re.sub(r"(<module '\w+' from ')[^']*", r"\1..", text)


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_of_result_is_answered_as_before_or_better(service, td, kind):
    script, before, *now = KINDS[kind]
    if "numpy" in script:
        pytest.importorskip("numpy")
    assert without_places(run(service, script)["result"]) == json.dumps((now or [before])[0])


def test_code_is_named_and_not_walked(service, td):
    module = types.ModuleType("text1")
    exec(compile("import itertools\nlevel = 3\nclass Player: pass\n"
                 "def play(x):\n    return x\n", "text1", "exec"), module.__dict__)
    td.value = {"module": module, "class": module.Player, "function": module.play}
    result = run(service)["result"]
    assert result["module"] == "<module 'text1'>"
    assert result["class"] == "<class 'text1.Player'>"
    assert result["function"].startswith("<function play at 0x")
    # A module by itself: the names it defines.
    td.value = module
    result = run(service)["result"]
    assert set(result) == {"itertools", "level", "Player", "play"}
    assert result["level"] == 3 and result["itertools"] == "<module 'itertools' (built-in)>"


def test_what_can_be_stepped_through_is_read_step_by_step(service, td):
    td.value = range(3)
    assert run(service)["result"] == {"item_0": 0, "item_1": 1, "item_2": 2}
    td.value = iter(())
    assert run(service)["result"] == {}


def test_a_fault_in_a_generator_is_never_taken_for_a_value_that_has_no_steps(service, td):
    def faulty():
        raise TypeError("'int' object is not iterable")
        yield

    td.value = faulty()
    data = run(service)
    assert data["result"] is None
    assert data["resultError"] == "TypeError: 'int' object is not iterable"


def test_a_value_that_refuses_its_first_step_is_read_as_one_value(service, td):
    class Table(Op):
        def __getitem__(self, cell):
            raise TypeError("cell must be a tuple of row and column")

    td.value = Table("/project1/table1", [Par("rows", 2)])
    assert run(service)["result"]["properties"] == {"rows": 2}


def test_an_exception_as_a_result_says_what_it_is(service, td):
    assert run(service, "try:\n    {}['speed']\nexcept KeyError as e:\n    result = e\n"
               )["result"] == "KeyError('speed')"


@pytest.mark.parametrize("value", [
    None, True, 0, -3, 2.5, "text", "", [], {}, [1, "two", None, 3.5], {"a": {"b": [1, {}]}},
    [[1, 2], [1, 2]], {"empty": [], "zero": 0, "no": False}, "line\nnext \u00e9 \u4e2d",
    list(range(500)), {str(n): [n] * 3 for n in range(200)},
])
def test_plain_results_keep_their_bytes(service, td, value):
    td.value = value
    answer = service.exec_python_script("thing()", script_id="plain")
    text = json.dumps(serialization.safe_serialize(answer)["data"]["result"])
    assert text == json.dumps(value)


def test_a_whole_number_too_long_to_write_out_is_an_answer(service, td):
    """Python refuses to write a number of more than 4,300 digits, on both sides."""
    td.value = [1, 10 ** 5000]
    assert run(service)["result"] == [1, "<int of 16,610 bits, too long to write out>"]


def test_a_result_that_cannot_be_made_text_says_the_script_ran(service, td):
    class Broken:
        __slots__ = ()

        def __str__(self):
            raise ValueError("no text")

    td.value = [1, Broken()]
    data = run(service, "print('made')\nthing()", script_id="broken")
    assert data["result"] is None and data["resultError"] == "ValueError: no text"
    assert data["stdout"] == "made\n"
    assert sent(service.get_mutation_status(script_id="broken"))[
        "data"]["script"]["outcome"] == "ok"


def test_a_parameter_that_holds_such_a_value_leaves_the_others_readable(service, td):
    class Broken:
        __slots__ = ()

        def __str__(self):
            raise ValueError("no text")

    td.nodes["/project1/show"] = Op("/project1/show", [Par("Odd", Broken()), Par("Speed", 2)])
    answer = sent(service.get_node_detail("/project1/show"))
    assert answer["success"] is True
    assert answer["data"]["properties"] == {
        "Odd": "<Broken, could not be read (ValueError: no text)>", "Speed": 2}


# =============================================================================
# The real component, asked over its own HTTP handler, with real library objects
# =============================================================================

_CHILD = textwrap.dedent(
    """
    import importlib.util, json, os, sys, types
    from unittest import mock
    td = mock.MagicMock(name="td")
    td.OP, td.Par = type("OP", (), {}), type("Par", (), {})
    td.__all__ = []
    sys.modules["td"], sys.modules["tdu"] = td, mock.MagicMock(name="tdu")
    spec = importlib.util.spec_from_file_location("import_modules", sys.argv[1])
    im = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(im)
    sys.path.insert(0, sys.argv[2])
    import build_standalone_tox as gen
    controller = im.boot([], gen.collect_module_files(), {"built_from": "test build"},
                         os.path.join(os.getcwd(), "modules [embedded in .tox]"))["controller"]

    def ask(method, path, pars=None, body=None):
        req = {"method": method, "uri": path, "pars": pars or {},
               "data": json.dumps(body) if body else "", "Authorization": "Bearer test-token"}
        resp = controller.onHTTPRequest(None, req, {})
        return {"status": resp["statusCode"], "bytes": len(resp["data"]),
                **json.loads(resp["data"])}

    out = {}
    for name, script in json.loads(sys.argv[3]).items():
        out[name] = ask("POST", "/api/td/server/exec", body={"script": script, "script_id": name})
        out[name]["kept"] = ask("GET", "/api/td/server/mutation_status",
                                {"script_id": name})["data"]["script"]["outcome"]
    print(json.dumps(out))
    """
)

SCRIPTS = {
    "parser": "import argparse\nargparse.ArgumentParser(prog='show')",
    "module": ("import types\nm = types.ModuleType('text1')\n"
               "exec('import json\\ndef load(t):\\n    return json.loads(t)\\n', m.__dict__)\nm"),
    "extension": ("class Helper:\n    def __init__(self, ext):\n        self.ext = ext\n"
                  "class MainExt:\n    def __init__(self):\n"
                  "        self.player, self.ui = Helper(self), Helper(self)\n"
                  "print('made')\nMainExt()"),
    "one_way_back": ("class Ext: pass\nclass Store: pass\n"
                     "e = Ext()\ne.stored = Store()\ne.stored.ext = e\nprint('made')\ne"),
}


@pytest.fixture(scope="module")
def answers(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("result_ends")
    (tmp / "child.py").write_text(_CHILD, encoding="utf-8")
    env = dict(os.environ, TD_API_TOKEN="test-token", TD_RESTORE_DIR=str(tmp / "restore"))
    for name in ("TD_BUILDER_WEBSERVER_MODULES", "TD_BUILDER_LIVE_READONLY",
                 "TD_BUILDER_LIVE_LOCAL_ONLY", "TD_BUILDER_LIVE_UNDO",
                 "TD_BUILDER_LIVE_MAX_REQUEST_BYTES"):
        env.pop(name, None)
    proc = subprocess.run(
        [sys.executable, "-S", str(tmp / "child.py"), str(WEBSERVER / "import_modules.py"),
         str(WEBSERVER), json.dumps(SCRIPTS)],
        capture_output=True, text=True, timeout=float(os.environ.get("T189_LIMIT", 120)),
        env=env, cwd=str(tmp))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_the_real_component_answers_and_keeps_every_one_of_them(answers, name):
    answer = answers[name]
    assert answer["status"] == 200 and answer["success"] is True, answer
    assert "resultError" not in answer["data"] and answer["kept"] == "ok"
    assert answer["bytes"] < 24 * 1024


def test_what_the_real_component_says_of_them(answers):
    result = {name: answer["data"]["result"] for name, answer in answers.items()}
    assert result["parser"]["prog"] == "show"
    assert result["parser"]["formatter_class"] == "<class 'argparse.HelpFormatter'>"
    assert result["module"]["json"].startswith("<module 'json' from ")
    assert result["module"]["load"].startswith("<function load at 0x")
    assert result["extension"] == {"player": {"ext": "<MainExt, already shown at the top>"},
                                   "ui": {"ext": "<MainExt, already shown at the top>"}}
    assert result["one_way_back"] == {"stored": {"ext": "<Ext, already shown at the top>"}}
    assert answers["one_way_back"]["data"]["stdout"] == "made\n"
