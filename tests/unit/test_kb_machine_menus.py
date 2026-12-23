"""Menus TouchDesigner fills from the machine keep no values in the KB data.

HERMETIC: hand-made records and the tracked files of this checkout. No KB, no
installed TouchDesigner. Every address below is a documentation address
(192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32) and every font
name is made up: a test of this rule must never carry a real machine's values.

WHY. The KB corrections for TouchDesigner 2025.33070 were measured on the
owner's machine and recorded the menus TouchDesigner fills from it: the Local
Address menus listed that machine's network addresses and the Text POP Font
menu its installed fonts. They reached a tracked file of a public repo. Such a
list is also wrong on every other machine, so a check of menu values built on
it would refuse correct values. The rule (kb_build/machine_menus.py) drops the
values and marks the parameter in the generator, in every KB build, and here
in a guard over every tracked data file.

Ticket 66: the default of such a menu is one of the machine's values too (the
first address, a font, a device), so it goes with the list.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO / "kb_build"), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

import corrections as K  # noqa: E402
import gen_corrections as G  # noqa: E402
import machine_menus as M  # noqa: E402

BUILD = "099.2025.33070"          # the hand-made data
# The tracked corrections are for the build the census names.
TRACKED = json.loads((REPO / "eval" / "ground_truth" / "td_census.json")
                     .read_text(encoding="utf-8"))["td_build"]


# --- the value shapes -------------------------------------------------------------
@pytest.mark.parametrize("value, shape", [
    ("192.0.2.10", "a network address"),
    ("198.51.100.7 (Ethernet)", "a network address"),
    ("203.0.113.250", "a network address"),
    ("2001:db8::10", "a network address"),
    ("D:\\media\\clip.mov", "a drive path"),
    ("c:/Users/someone/fonts", "a drive path"),
    ("\\\\fileserver\\share", "a network share"),
    ("http://example.com/stream", "a URL"),
    ("COM3", "a serial port"),
    ("COM12 (USB Serial)", "a serial port"),
    ("/dev/ttyUSB0", "a device path"),
    ("{01234567-89ab-cdef-0123-456789abcdef}", "a GUID"),
    ("V1|||1|||1|||0|||Example Camera", "a device id"),
    ("USB\\VID_1234&PID_5678", "a device id"),
    ("00-00-5E-00-53-01", "a hardware address"),
])
def test_machine_values_are_recognised(value, shape):
    assert M.machine_shape(value) == shape


@pytest.mark.parametrize("value", [
    "127.0.0.1", "0.0.0.0", "::1", "::",                 # the same on every machine
    "over", "multiply", "rgba8fixed", "8192", "1920x1080", "4.6", "1.2.3",
    "256.1.1.1", "12:30:00", "Rec.709", "Example Sans", "", None,
])
def test_ordinary_menu_words_are_not(value):
    assert M.machine_shape(value) is None


# --- the rule on one record -------------------------------------------------------
def _address_menu(code="localaddress"):
    return {"code": code, "display_name": "Local Address", "type": "string", "default": "",
            "page": "Connect", "menuNames": ["127.0.0.1", "192.0.2.10", "198.51.100.7"],
            "menuLabels": ["127.0.0.1", "192.0.2.10", "198.51.100.7"]}


def test_a_name_test_or_a_value_test_is_enough():
    fonts = {"code": "font", "type": "menu", "default": "Example Sans",
             "menuNames": ["Example Sans", "Example Serif"],
             "menuLabels": ["Example Sans", "Example Serif"]}
    assert M.is_machine_menu(fonts), "fonts look ordinary: the name decides"
    assert M.is_machine_menu(_address_menu("something")), "an unknown name: the values decide"
    assert not M.is_machine_menu({"code": "operand", "type": "menu",
                                  "menuNames": ["add", "over"], "menuLabels": ["Add", "Over"]})


def test_a_name_alone_never_marks_a_record_without_values():
    """The KB has `port` as a number and `camera` as an operator reference."""
    for rec in ({"code": "port", "type": "int", "default": 7000},
                {"code": "camera", "type": "op", "default": "cam1"},
                {"code": "sendername", "type": "string", "default": ""}):
        before = dict(rec)
        assert not M.is_machine_menu(rec) and not M.strip(rec)
        assert rec == before


def test_strip_keeps_the_parameter_and_drops_only_the_values():
    rec = dict(_address_menu(), min=0, max=1, readOnly=False)
    assert M.strip(rec) is True
    assert rec == {"code": "localaddress", "display_name": "Local Address", "type": "string",
                   "page": "Connect", "min": 0, "max": 1, "readOnly": False,
                   M.MARK: True}
    assert M.strip(rec) is False, "idempotent"
    assert M.why(rec) is None


def test_why_names_the_reason_without_quoting_a_value():
    assert M.why(_address_menu("something")) == "values look like a network address"
    assert M.why(_address_menu()) == "values look like a network address"
    assert "fills this menu" in M.why({"code": "font", "menuNames": ["Example Sans"]})
    assert "192.0.2" not in M.why(_address_menu())


# --- the generator ----------------------------------------------------------------
def _measured_operator():
    def par(style, **kw):
        return {"style": style, "label": kw.pop("label", "X"), "page": "Connect",
                "default": kw.pop("default", None), "readOnly": False, **kw}
    names = ["127.0.0.1", "192.0.2.10"]
    return {"family": "DAT", "opType": "exampleDAT", "pars": {
        "localaddress": par("StrMenu", label="Local Address", default="",
                            menuNames=names, menuLabels=names),
        "font": par("Menu", label="Font", default="Example Sans",
                    menuNames=["Example Sans", "Example Serif"],
                    menuLabels=["Example Sans", "Example Serif"]),
        "format": par("Menu", label="Format", default="text",
                      menuNames=["text", "bytes"], menuLabels=["Text", "Bytes"]),
        "port": par("Int", label="Port", default=7000),
    }}


def test_the_generator_writes_no_machine_values_for_a_new_operator():
    rec = G._new_operator("Example DAT", _measured_operator(), "DAT:example", [])
    by = {p["code"]: p for p in rec["parameters"]}
    for code in ("localaddress", "font"):
        assert M.MARK in by[code] and "menuNames" not in by[code] and "menuLabels" not in by[code]
    assert "default" not in by["font"] and by["font"]["type"] == "menu"
    assert "default" not in by["localaddress"]
    assert by["format"]["default"] == "text", "an ordinary menu keeps its default"
    assert by["format"]["menuNames"] == ["text", "bytes"] and M.MARK not in by["format"]
    assert "menuNames" not in by["port"] and M.MARK not in by["port"]
    assert "192.0.2.10" not in json.dumps(rec)


def test_the_generator_writes_no_machine_values_for_an_approved_record():
    """Added, renamed and group records all pass through _no_prose."""
    rec = G._no_prose(dict(_address_menu(), description="Derivative's words"))
    assert "description" not in rec and M.MARK in rec and "menuNames" not in rec
    assert "default" not in rec


def test_a_machine_default_goes_with_the_list():
    rec = dict(_address_menu(), default="192.0.2.10")
    assert M.strip(rec) is True
    assert "default" not in rec and "192.0.2.10" not in json.dumps(rec)


def test_a_marked_record_that_still_carries_a_default_loses_it():
    """A record marked by an earlier generator keeps no list but may keep its
    default: strip() finishes the job, and says it changed something."""
    rec = {"code": "font", "type": "menu", "default": "Example Sans", M.MARK: True}
    assert M.why(rec) == "keeps a default"
    assert M.strip(rec) is True
    assert rec == {"code": "font", "type": "menu", M.MARK: True}
    assert M.strip(rec) is False and M.why(rec) is None


def test_a_machine_shaped_default_on_any_menu_is_named():
    rec = {"code": "something", "type": "menu", "default": "198.51.100.7",
           "menuNames": ["a", "b"], "menuLabels": ["A", "B"]}
    assert M.why(rec) == "default looks like a network address"
    assert M.strip(rec) is True and "default" not in rec


def test_the_generator_adds_no_machine_default_for_a_new_parameter():
    """_record (a parameter the build added, edit 15) writes no menu list; its
    default must still not carry the machine's value."""
    spec = _measured_operator()["pars"]["font"]
    rec = G._record("font", spec, "live_33550")
    assert "default" not in rec and rec[M.MARK] is True and "menuNames" not in rec
    spec = _measured_operator()["pars"]["format"]
    assert G._record("format", spec, "live_33550")["default"] == "text"


def test_the_generator_takes_no_changed_default_of_a_machine_menu():
    """Edit 17 takes a changed default; a machine menu's default changes with the
    machine, not with TouchDesigner, and must not be carried."""
    before = _measured_operator()
    after = _measured_operator()
    after["pars"]["font"]["default"] = "Example Serif"
    after["pars"]["format"]["default"] = "bytes"
    notes: list = []
    out = G.build_delta({"Example DAT": after}, {"exampleDAT": before["pars"]},
                        {"Example DAT": {"font", "format"}}, "live_33550", notes)
    upd = out["Example DAT"]["update"]
    assert "font" not in upd and upd["format"] == {"default": "bytes"}
    assert "Example Serif" not in json.dumps(out) + json.dumps(notes)


# --- every KB build ---------------------------------------------------------------
def _registry():
    return [{"name": "Example DAT", "family": "DAT", "summary": "An example.",
             "parameters": [_address_menu(),
                            {"code": "format", "type": "menu", "menuNames": ["text"],
                             "menuLabels": ["Text"]}]}]


def _apply(ops):
    return K.apply(ops, {"td_build": BUILD}, {}, param_description=lambda t, c: None,
                   summary=lambda page: None, page_of=lambda fam, name: None,
                   in_census=lambda fam, name: True)


def test_every_build_drops_machine_values_whatever_listed_them():
    ops = _registry()
    counts, _ = _apply(ops)
    la, fmt = ops[0]["parameters"]
    assert counts["machine_menus"] == 1
    assert la[M.MARK] is True and "menuNames" not in la
    assert fmt["menuNames"] == ["text"]
    assert "values dropped: 1" in K.summary_line(counts)
    assert "default" not in la
    once = json.dumps(ops)
    counts, _ = _apply(ops)
    assert counts["machine_menus"] == 0 and json.dumps(ops) == once


# --- the tracked data -------------------------------------------------------------
def _tracked_data_files() -> list[Path]:
    """Every tracked JSON and JSON Lines file of this checkout."""
    try:
        out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--",
                              "*.json", "*.jsonl"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        pytest.fail(f"cannot list the tracked files with git: {e}")
    files = [REPO / f for f in out.decode("utf-8").split("\0") if f]
    return [f for f in files if f.is_file()]


def _records(doc):
    """Every dict in a parsed JSON document that lists menu values or is marked
    as a machine menu."""
    stack = [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if any(k in x for k in M.VALUE_KEYS) or x.get(M.MARK):
                yield x
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)


def _offenders(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    docs = ([json.loads(line) for line in text.splitlines() if line.strip()]
            if path.suffix == ".jsonl" else [json.loads(text)])
    return [f"{path.relative_to(REPO).as_posix() if path.is_relative_to(REPO) else path.name}: "
            f"{r.get('code')}: {M.why(r)}"
            for d in docs for r in _records(d) if M.why(r)]


def test_no_tracked_data_file_lists_machine_values():
    files = _tracked_data_files()
    assert any(f.name.startswith("kb_") and f.parent.name == "corrections_data" for f in files)
    bad = [o for f in files for o in _offenders(f)]
    assert not bad, ("menus TouchDesigner fills from the machine list values in tracked data; "
                     "regenerate with kb_build/gen_corrections.py:\n  " + "\n  ".join(bad))


def test_the_guard_finds_a_machine_value(tmp_path):
    f = tmp_path / "data.json"
    f.write_text(json.dumps({"operators": {"Example DAT": {"add": [_address_menu("x")]}}}),
                 encoding="utf-8")
    assert _offenders(f) == ["data.json: x: values look like a network address"]


def test_the_guard_finds_a_machine_default(tmp_path):
    f = tmp_path / "data.json"
    marked = {"code": "font", "type": "menu", "default": "Example Sans", M.MARK: True}
    shaped = {"code": "mode", "type": "menu", "default": "203.0.113.5",
              "menuNames": ["a"], "menuLabels": ["A"]}
    f.write_text(json.dumps({"x": [marked, shaped]}), encoding="utf-8")
    assert sorted(_offenders(f)) == ["data.json: font: keeps a default",
                                     "data.json: mode: default looks like a network address"]
    assert "203.0.113" not in " ".join(_offenders(f))


def test_the_tracked_corrections_mark_the_machine_menus():
    data, _ = K.load(TRACKED)
    marked = sorted(
        (name, r["code"])
        for section in ("operators", "new_operators")
        for name, c in data[section].items()
        for r in (c.get("parameters", []) if section == "new_operators" else
                  c.get("add", []) + c.get("group_records", []) + list(c.get("rename", {}).values()))
        if r.get(M.MARK))
    assert marked == sorted([("Art-Net DAT", "localaddress"), ("Web Server DAT", "localaddress"),
                             ("FreeD In CHOP", "localaddress"), ("Stype In CHOP", "localaddress"),
                             ("TCP/IP DAT", "localaddress"), ("Text POP", "font"),
                             ("Text POP", "typeface")])
    # Those whose record says nothing are named; their words are nowhere in the file.
    assert data["machine_menus"] == M.UNLISTED
    assert [(n, c) for n, o in data["operators"].items() for key in ("menus", "text_menus")
            for c in o.get(key, ()) if c in M.NAMES or c in M.UNLISTED.get(n, ())] == []


# --- what an agent reads ----------------------------------------------------------
class _Graph:
    def __init__(self, params):
        self._params = params

    def get_operator_info(self, name):
        return {"name": name, "wiki_parameters": self._params}

    def get_operator_parameters(self, name):
        return self._params


_MARKED = {"localaddress": {"code": "localaddress", "display_name": "Local Address",
                            "type": "string", "default": "", M.MARK: True},
           "format": {"code": "format", "type": "menu", "default": "text",
                      "menuNames": ["text"], "menuLabels": ["Text"]}}


def _call(monkeypatch, tool, args):
    import mcp_server as srv
    monkeypatch.setattr(srv, "knowledge_graph", _Graph(_MARKED))
    return json.loads(asyncio.run(srv._dispatch_tool(tool, args))[0].text)


def test_parameter_detail_says_the_values_come_from_the_machine(monkeypatch):
    d = _call(monkeypatch, "get_parameter_detail",
              {"operator_name": "Example DAT", "parameter_name": "localaddress"})
    assert d["options"] == [] and d["machine_menu"] is True
    assert "from the machine it runs on" in d["options_note"]
    assert "op('<path>').par.localaddress.menuNames" in d["options_note"]
    plain = _call(monkeypatch, "get_parameter_detail",
                  {"operator_name": "Example DAT", "parameter_name": "format"})
    assert "machine_menu" not in plain and "options_note" not in plain


def test_query_graph_short_form_marks_it(monkeypatch):
    d = _call(monkeypatch, "query_graph", {"command": "params", "operator": "Example DAT"})
    assert d["parameters"]["localaddress"] == {"type": "string", "default": "",
                                               "machine_menu": True}
    assert d["parameters"]["format"]["menu"] == ["text"]
    assert "machine_menu: TouchDesigner fills that menu" in d["_note"]
