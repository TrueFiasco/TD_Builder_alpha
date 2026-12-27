"""Ticket 319: a build keeps what fills a Button or Slider COMP, whichever KB is in use.

A new Button or Slider COMP starts with ``enablecloning`` and ``enableexternaltox`` off; the
declared default of both is on. A KB that records what a new operator starts with
(``starts_at``) made the build write both beside a ``clone`` or an ``externaltox`` the design
gives. TouchDesigner then loads neither: the component opens empty, and both tools had said
nothing, because they take such a component for filled (``wires.filled_by``).

Every build here runs twice over: with a small KB of the test's own that has the field, and
with the KB in use, whatever it holds. The published 0.2.2 has no such field; the ones built
after it have, and a made-up KB hides what is different in them.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import wires  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

pytestmark = pytest.mark.requires_kb        # a build asks the KB for a parameter's name

SWITCH = {"clone": "enablecloning", "externaltox": "enableexternaltox"}
OFF = [{"code": code, "default": True, "starts_at": {"val": False}} for code in SWITCH.values()]
SMALL = {"metadata": {"starts_measured_on": "099.2025.33550"}, "operators": [
    {"type": "operator", "name": f"{name} COMP", "family": "COMP", "parameters": OFF}
    for name in ("Button", "Slider")]}

TYPES = pytest.mark.parametrize("kind", ["button", "slider"])
BOTH = pytest.mark.parametrize("tox", [True, False], ids=["tox", "toe"])


@pytest.fixture(params=["small KB", "KB in use"])
def kb(request, tmp_path, monkeypatch):
    """True when the KB has the two starting values."""
    if request.param == "small KB":
        path = tmp_path / "operators.json"
        path.write_text(json.dumps(SMALL), encoding="utf-8")
        monkeypatch.setattr(bridge._STARTS, "kb_source", lambda: path)
    return bool(bridge._STARTS.load(bridge._STARTS.kb_source()))


def _build(tmp_path, design, tox) -> dict:
    """{operator of the top level: {parameter: the rest of its line}} of the built files."""
    b = (ToxBuilder if tox else ToeBuilderBridge)(str(tmp_path), verbose=False)
    if tox:
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
    top = tmp_path / ("p.tox.dir/p" if tox else "p.toe.dir/project1")
    out = {}
    for path in top.glob("*.parm"):
        lines = [ln for ln in path.read_text(encoding="utf-8").split("\n") if ln and ln != "?"]
        out[path.stem] = dict(ln.partition(" ")[::2] for ln in lines)
        assert len(out[path.stem]) == len(lines), f"a parameter is written twice: {lines}"
    return out


def _design(kind, **more):
    master = {"name": "master", "type": kind, "family": "COMP", "operators": [
        {"name": "label", "type": "text", "family": "TOP"}]}
    return {"operators": [master, {"name": "c", "type": kind, "family": "COMP", **more}]}


GIVEN = [
    ("clone", {"parameters": {"clone": "master"}}),
    ("clone", {"parameters": {"clone": "../project1/master"}}),
    ("clone", {"parameters": {"clone": {"expr": "op('master')"}}}),
    ("clone", {"parameters": {"clone": {"value": "master"}}}),
    ("clone", {"parameters": {"Clone": "master"}}),
    ("clone", {"expressions": {"clone": "op('master')"}}),
    ("externaltox", {"parameters": {"externaltox": "knob.tox"}}),
    ("externaltox", {"parameters": {"externaltox": {"expr": "'knob.tox'"}}}),
]


@TYPES
@BOTH
@pytest.mark.parametrize("name, more", GIVEN, ids=[f"{i}-{g[0]}" for i, g in enumerate(GIVEN)])
def test_what_fills_it_is_not_switched_off(tmp_path, kb, tox, kind, name, more):
    design = _design(kind, **more)
    assert wires.filled_by(design["operators"][1]) == name or "expressions" in more
    c = _build(tmp_path, design, tox)["c"]
    assert name in c
    assert SWITCH[name] not in c                # left out: the declared default, on
    # the other switch has nothing to switch off, so it starts where a new one starts
    other = next(s for s in SWITCH.values() if s != SWITCH[name])
    assert c.get(other) == ("0 off" if kb else None)


@TYPES
@BOTH
def test_both_given_neither_is_switched_off(tmp_path, kb, tox, kind):
    c = _build(tmp_path, _design(kind, parameters={"clone": "master", "externaltox": "k.tox"}),
               tox)["c"]
    assert set(SWITCH) <= set(c) and not set(SWITCH.values()) & set(c)


@TYPES
@BOTH
def test_a_plain_one_starts_as_a_new_one(tmp_path, kb, tox, kind):
    c = _build(tmp_path, _design(kind), tox)["c"]
    assert [c.get(s) for s in SWITCH.values()] == (["0 off"] * 2 if kb else [None] * 2)


@TYPES
@BOTH
@pytest.mark.parametrize("value, line", [(False, "0 off"), (True, "0 on")])
def test_a_switch_the_design_sets_wins(tmp_path, kb, tox, kind, value, line):
    c = _build(tmp_path, _design(kind, parameters={"clone": "master", "enablecloning": value}),
               tox)["c"]
    assert c["enablecloning"] == line


def test_no_other_switch_of_the_kb_in_use_turns_off_what_fills_a_component():
    """The KB in use may record more such switches than the two known here."""
    starts = bridge._STARTS.load(bridge._STARTS.kb_source())
    off = {code for values in starts.values.values() for code, (value, expr) in values.items()
           if code.startswith("enable") and value is False and not expr}
    assert off <= set(bridge._STARTS.SWITCH_FOR)
