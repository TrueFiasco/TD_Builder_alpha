"""A parameter value that looks like a field of a .parm file is written letter for letter,
and both tools say so once (ticket 260).

A file holds the text ``Play Sound`` as ``"Play Sound"`` and an empty one as ``""``. The
answers of this project showed values in that form, designs copied them, and the build took
the quotation marks for the file's own. They are letters of the text like any others now, so
a design of that time would show them in TouchDesigner. A warning, never a refusal: a title
may well stand in quotation marks.
"""
import asyncio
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

from core import design as reader  # noqa: E402
from core import menu_values  # noqa: E402


def _op(name, kind="text", family="TOP", **params):
    return {"name": name, "type": kind, "family": family, "parameters": params}


def _said(*operators):
    return menu_values.in_a_files_form(reader.read({"operators": list(operators)}))


@pytest.mark.parametrize("value, text, signs", [
    ('"Play Sound"', "Play Sound", "quotation marks"),
    ('""', "", "quotation marks"),
    ('"tx"', "tx", "quotation marks"),                 # needs none even in a file
    ('"say \\"hi\\""', 'say "hi"', "quotation marks and backslashes"),
    ('dir(sys.modules[\\"io\\"])', 'dir(sys.modules["io"])', "quotation marks and backslashes"),
    ("C:\\\\media\\\\a.mov", "C:\\media\\a.mov", "backslashes"),
    ('\\"Hello\\"', '"Hello"', "quotation marks and backslashes"),
    ('\ufeff"10 °C"', "10 °C", "quotation marks and byte order mark \\ufeff"),
    ("\ufeff°C", "°C", "byte order mark \\ufeff"),
])
def test_a_value_in_the_form_of_a_file_is_named_with_the_text_it_stands_for(value, text, signs):
    """The sentence names the signs the value has, and shows the one nobody sees."""
    shown = json.dumps(value, ensure_ascii=False).replace("\ufeff", "\\ufeff")
    assert _said(_op("t", text=value)) == (
        f"This value is written letter for letter, its {signs} too: t.text {shown}. If it was "
        f"copied from a file, give the text itself: {json.dumps(text, ensure_ascii=False)}.")


@pytest.mark.parametrize("value", [
    "Play Sound", "", 'say "hi" to me', '12"x8"', "'left'", '"one" and "two"', '"open',
    "C:\\media\\a.mov", "\\\\server\\share\\a.mov", "Hello\\nWorld", 3, True, None,
    {"expr": '"tx ty"'}, {"value": 0, "mode": "expression", "expression": '"tx ty"'},
    {"expr": "'C:\\\\media\\\\'+me.name"},                  # how Python writes a backslash
    '"left " + me.name', {"expr": '"left " + me.name'},
    {"raw": '"Play Sound"'},                           # asked for as it is
])
def test_any_other_value_is_not_named(value):
    assert _said(_op("t", text=value)) is None


@pytest.mark.parametrize("field, code", [
    ('"eval(\\"me.\\" + parent().par.What)"', 'eval("me." + parent().par.What)'),
    ('me.source[\\"menu\\"][11]', 'me.source["menu"][11]'),
    ("\"'CUE_' + me.inputCell\"", "'CUE_' + me.inputCell"),
])
def test_an_expression_in_the_form_of_a_file_is_named_too(field, code):
    """Python would read the first as a text, so nothing would be worked out."""
    for given in (field, {"expr": field}, {"value": 0, "mode": "expression", "expression": field}):
        said = _said(_op("t", text=given))
        assert said and said.endswith(f"the text itself: {json.dumps(code)}."), given


def test_one_sentence_names_every_value_and_counts_the_rest():
    ops = [_op(f"t{i}", text='"Play Sound"') for i in range(9)]
    said = _said(*ops, _op("b", "base", "COMP", Title='""'),
                 _op("n", "noise", t=['"1"', 2, 3]))
    assert said.startswith("These values are written letter for letter")
    assert 't0.text "\\"Play Sound\\""' in said and "t8" not in said and "and 3 more" in said
    assert said.endswith('give the texts themselves: "Play Sound", "", "1".')


def test_a_palette_component_has_its_own_warning():
    assert _said({"name": "fx", "palette": "bloom", "parameters": {"Title": '""'}}) is None


@pytest.mark.requires_kb
@pytest.mark.usefixtures("can_pack")
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_both_tools_say_it_once_and_the_file_holds_every_letter(server, tmp_path, mode):
    def ask(tool, **arguments):
        answer = asyncio.run(server.call_tool(tool, copy.deepcopy(arguments)))
        return json.loads(answer[0].text)

    design = {"operators": [_op("title", text='"Play Sound"'), _op("plain", text="Play Sound")]}
    checked = ask("td_validate", network=design)
    built = ask("td_build_project", design=design, project_name="p", output_dir=str(tmp_path),
                mode=mode)
    said = menu_values.in_a_files_form(reader.read(design))
    assert checked["valid"] is True
    assert [w["message"] for w in checked["warnings"]].count(said) == 1
    assert built["warnings"].count(said) == 1
    out, = tmp_path.glob(f"p.{mode}.dir/*/title.parm")
    assert 'text 0 "\\"Play Sound\\""' in out.read_text(encoding="utf-8").splitlines()
