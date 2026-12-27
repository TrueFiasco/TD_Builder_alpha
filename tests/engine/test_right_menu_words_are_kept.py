"""The build does not change a menu word that is right (ticket 320).

The builder had a word table, ``param_name_resolver.MENU_VALUE_MAP``, which turned words
people write into the ones TouchDesigner stores (``sine`` into ``sin``). It knew the
parameter's name and not the operator. On the eight TOPs with an ``operand`` it turned
``multiply`` and ``difference``, both words of that menu, into ``mult`` and ``diff``, which
no menu has. Ticket 320 corrected those rows.

Ticket 107 took the table away: the menu step writes what the menu rule says
(``core/menu_rule.py``), from the operator's own list in the knowledge base. So the tests
here ask the rule and a build, no longer the table: a right word stays, a word in another
letter case or with an underscore is written as the menu's word, and a short form the
table knew (``mult``) is no longer guessed: the build stops and names the word meant.
"""
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import menu_index, menu_rule  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from tests import design_tools as tools  # noqa: E402

pytestmark = [pytest.mark.requires_kb, pytest.mark.usefixtures("no_packing")]
_THE_TABLE_KNEW = ("operand", "wavetype", "type", "combine")     # by the parameter's name


def _menus():
    """Each menu of a parameter the table was asked about; a list the computer fills is not
    looked at."""
    for found in menu_index.installed().records():
        if found.param in _THE_TABLE_KNEW and found.menu.get("menuNames") \
                and not found.menu.get("machine_menu"):
            yield found


def test_no_word_of_a_menu_is_changed():
    """Every word the knowledge base lists, on every operator with such a parameter: the
    rule takes it as it is, or says nothing about that menu."""
    menus = list(_menus())
    assert menus
    changed = [(found.operator, found.param, word, verdict.kind, verdict.word)
               for found in menus for word in map(str, found.menu["menuNames"])
               if (verdict := menu_rule.judge(found.menu, word, found.measured)).kind
               not in (menu_rule.ACCEPT, menu_rule.NOTHING)]
    assert changed == []


def _composite(word):
    return {"operators": [{"name": "comp1", "type": "composite", "family": "TOP",
                           "parameters": {"operand": word}}]}


@pytest.mark.parametrize("given, written", [
    ("multiply", "multiply"), ("Multiply", "multiply"), ("difference", "difference"),
    ("maximum", "maximum"), ("minimum", "minimum"), ("soft_light", "softlight"),
    ("over", "over"), ("chromadifference", "chromadifference"),
])
def test_the_words_of_operand(tmp_path, given, written):
    top, b = tools.run(tmp_path, _composite(given), tox=True)
    assert tools.parm(top / "comp1.parm")["operand"] == f"0 {written}"
    assert len(b.adjusted()) == (given != written)


@pytest.mark.parametrize("given, meant", [
    # the short forms the table wrote as the word meant; two of them a build's own answer
    # used to name
    ("mult", "multiply"), ("diff", "difference"), ("max", "maximum"), ("min", "minimum"),
])
def test_a_short_form_is_refused_and_the_word_meant_is_named(tmp_path, given, meant):
    said = tools.refusal(tmp_path / "a", _composite(given), tox=True)
    assert f"'operand' has no word '{given}'" in said and f"Likely meant: {meant} " in said
    paste, = re.findall(r'if so, write ("operand": "\w+")', said)
    top, b = tools.run(tmp_path / "b", {"operators": [
        {"name": "comp1", "type": "composite", "family": "TOP",
         "parameters": json.loads("{" + paste + "}")}]}, tox=True)
    assert tools.parm(top / "comp1.parm")["operand"] == f"0 {meant}" and b.adjusted() == []


def test_a_build_writes_the_word_and_calls_nothing_adjusted(tmp_path):
    kinds = {"composite": "comp1", "text": "text1", "layermix": "mix1"}
    b = ToeBuilderBridge(str(tmp_path), verbose=False)
    b.build_from_design({"operators": [
        {"name": name, "type": kind, "family": "TOP", "parameters": {"operand": "difference"}}
        for kind, name in kinds.items()]}, "p")
    for name in kinds.values():
        lines = (b.project_dir / "project1" / f"{name}.parm").read_text(encoding="utf-8")
        assert "operand 0 difference\n" in lines
    assert b.adjusted() == []
