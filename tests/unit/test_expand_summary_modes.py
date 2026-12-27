"""Ticket 134: expand_toe_file's summary reports what a parameter runs on.

TouchDesigner saves a parameter as `<name> <mode number> <constant> [texts]`. The last
two bits of the mode number are the mode in use (0 constant, 1 expression, 2 export,
3 binding); the higher bits say, among other things, which texts are saved beside the
constant. TouchDesigner keeps the text of an expression that is switched off and runs on
the constant (read live in 2025.33550, ticket 124). The summary looked the whole number up
in a table of 0 to 3, so nearly every line with a text was an "expression".

Hermetic: the committed fixture component with one saved line added, through the tool.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

import mcp_server as srv  # noqa: E402
from core import component_manifest as cm  # noqa: E402

FIXTURES = REPO / "tests" / "fixtures" / "user_components"


def _saved(tmp_path, line) -> dict:
    """The summary's entry for the parameter `Try`, saved as `line` says."""
    dst = tmp_path / "quotefont.tox.dir"
    shutil.copytree(FIXTURES / "quotefont.tox.dir", dst)
    shutil.copy2(FIXTURES / "quotefont.tox.toc", tmp_path / "quotefont.tox.toc")
    parm = dst / "quotefont.parm"
    text = parm.read_text(encoding="utf-8")
    assert text.count("Mix 64 0.75") == 1
    parm.write_text(text.replace("Mix 64 0.75", f"Try {line}\nMix 64 0.75"), encoding="utf-8")
    out = json.loads(asyncio.run(srv.call_tool("expand_toe_file", {"toe_path": str(dst)}))[0].text)
    assert out["ok"] is True
    entry, = [p for o in out["data"]["operators"] for p in o["params"] if p["name"] == "Try"]
    assert entry.pop("custom") is True      # by its capital letter (ticket 252)
    return entry


@pytest.mark.parametrize("line, constant", [
    pytest.param(f"{0x10} 0 -me.nodeY", "0", id="built-in-parameter"),
    pytest.param(f"{0x40000D0} 119 None", "119", id="custom-parameter"),
    pytest.param(f"{0x40002C0} 26 parent.C.par.Mix", "26", id="binding"),
    pytest.param(f"{0x4200240} 1 parent.C.par.Mix parent.C.par.Mix", "1",
                 id="binding-and-default-binding"),
    pytest.param(f"{0x210} 3 me.par.A parent.C.par.Mix", "3", id="expression-and-binding"),
    pytest.param(f"{0x30} off \"me.par.A if me.par.B else 0\"", "off", id="text-with-spaces"),
    # the text itself: the quotes around it are the file's (ticket 260)
    pytest.param(f'{0x50} "My value" me.par.A', "My value", id="constant-with-a-space"),
    pytest.param(f'{0x50} "" me.par.A', "", id="empty-constant"),
    # not a quoted field: code that begins with a quote, which TouchDesigner does not wrap
    pytest.param(f"{0x30} 'a'+str(me.digits) 'b'+str(me.digits)", "'a'+str(me.digits)",
                 id="constant-that-begins-with-a-quote"),
])
def test_a_text_that_is_not_in_use_is_not_the_value(tmp_path, line, constant):
    assert _saved(tmp_path, line) == {"name": "Try", "value": constant, "mode": "constant"}


@pytest.mark.parametrize("line, constant", [
    pytest.param('0 "My value"', "My value", id="plain"),
    # was: value `value"`, mode expression
    pytest.param(f'{0x4000040} "My value"', "My value", id="custom-parameter"),
    # an old line, whose spaces stand in no quotes: nothing of it is dropped
    pytest.param(f"{0x4000040} My value", "My value", id="without-quotes"),
    pytest.param(f"{0x4000040} 0.75", "0.75", id="a-number"),
])
def test_a_constant_without_a_text_is_whole(tmp_path, line, constant):
    assert _saved(tmp_path, line) == {"name": "Try", "value": constant, "mode": "constant"}


@pytest.mark.parametrize("line, text", [
    pytest.param(f"{0x11} 0 -me.nodeY", "-me.nodeY", id="built-in-parameter"),
    pytest.param(f"{0x40000D1} 119 me.par.A", "me.par.A", id="custom-parameter"),
    pytest.param(f"{0x31} on \"me.par.A if me.par.B else 0\"",
                 "me.par.A if me.par.B else 0", id="text-with-spaces"),
    pytest.param(f"{0x31} on me.par.A if me.par.B else 0",
                 "me.par.A if me.par.B else 0", id="without-quotes"),
    # code that begins with a quote is no quoted field: one text is never split
    pytest.param(f"{0x11} 0 'a'+str(me.digits)", "'a'+str(me.digits)",
                 id="text-that-begins-with-a-quote"),
    pytest.param(f"{0x31} 'a'+str(me.digits) 'b'+str(me.digits)", "'b'+str(me.digits)",
                 id="both-begin-with-a-quote"),
    pytest.param(f'{0x31} "one two" \'b\'+str(me.digits)', "'b'+str(me.digits)",
                 id="constant-with-a-space-and-a-text-that-begins-with-a-quote"),
    # was: `value" me.par.A`
    pytest.param(f'{0x11} "My value" me.par.A', "me.par.A", id="constant-with-a-space"),
    # was: both texts, `me.par.A parent.C.par.Old`
    pytest.param(f"{0x211} 0 me.par.A parent.C.par.Old", "me.par.A",
                 id="an-unused-binding-beside-it"),
])
def test_an_expression_in_use_is_the_value(tmp_path, line, text):
    assert _saved(tmp_path, line) == {"name": "Try", "value": text, "mode": "expression"}


@pytest.mark.parametrize("line, text", [
    pytest.param(f"{0x203} 0 parent.C.par.Mix", "parent.C.par.Mix", id="built-in-parameter"),
    pytest.param(f"{0x1C200243} 0 parent.C.par.Mix parent.C.par.First", "parent.C.par.Mix",
                 id="custom-parameter-with-a-default-binding"),
    pytest.param(f"{0x213} 0 me.par.Old parent.C.par.Mix", "parent.C.par.Mix",
                 id="an-unused-expression-beside-it"),
])
def test_a_binding_in_use_is_the_value(tmp_path, line, text):
    # `bind` is what the td-network-analysis skill promises; it was `expression`
    assert _saved(tmp_path, line) == {"name": "Try", "value": text, "mode": "bind"}


@pytest.mark.parametrize("line, constant", [
    pytest.param("2 0.5", "0.5", id="built-in-parameter"),
    pytest.param(f"{0x42} 0.5", "0.5", id="custom-parameter"),
    pytest.param(f"{0x12} 0.5 me.par.A", "0.5", id="an-unused-expression-beside-it"),
])
def test_an_exported_parameter_is_a_reference_with_its_constant(tmp_path, line, constant):
    assert _saved(tmp_path, line) == {"name": "Try", "value": constant, "mode": "reference"}


def test_the_summary_and_register_component_share_the_rule(monkeypatch, tmp_path):
    """One rule, one place: turned round, both readers turn with it."""
    from kb_build import user_components as uc
    fixture = FIXTURES / "quotefont.tox.dir"             # Source runs on its expression
    monkeypatch.setattr(cm, "_parm_text_in_use", lambda td_mode: False)
    source, = [p for p in uc.parse_component(fixture)["custom_parameters"]
               if p["name"] == "Source"]
    assert "default_is_expression" not in source
    assert _saved(tmp_path, f"{0x11} 0 me.par.A")["value"] == "0"
    assert not hasattr(srv, "_TD_PARM_MODE")


@pytest.mark.parametrize("bits, name", enumerate(["constant", "expression", "reference", "bind"]))
def test_the_label_is_the_last_two_bits_whatever_the_others_say(bits, name):
    for others in (0, 0x10, 0x40, 0x200, 0x40000D0, 0x1C200240):
        assert cm._parm_mode(others | bits) == name
        assert cm._parm_text_in_use(others | bits) is (name in ("expression", "bind"))
