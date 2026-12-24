"""The builder's word table does not change a menu word that is right (ticket 320).

``param_name_resolver.MENU_VALUE_MAP`` turns words people write into the ones TouchDesigner
stores (``sine`` into ``sin``). It knows the parameter's name and not the operator. On the
eight TOPs with an ``operand`` it turned ``multiply`` and ``difference``, both words of that
menu, into ``mult`` and ``diff``, which no menu has.
"""
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import menu_index  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402


def _menus():
    """(operator, parameter, its words) for each menu the table is asked about; a list the
    computer fills is not looked at."""
    for found in menu_index.installed().records():
        if found.param in resolver.MENU_VALUE_MAP and found.menu.get("menuNames") \
                and not found.menu.get("machine_menu"):
            yield found.operator, found.param, [str(word) for word in found.menu["menuNames"]]


@pytest.mark.requires_kb
def test_no_word_of_a_menu_is_changed():
    """Every word the knowledge base lists, on every operator with such a parameter."""
    assert list(_menus())
    changed = [(op, code, word, resolver.resolve_menu_value(code, word))
               for op, code, words in _menus() for word in words
               if resolver.resolve_menu_value(code, word) != word]
    assert changed == []


@pytest.mark.requires_kb
def test_what_the_table_gives_for_operand_is_a_word_of_the_menu():
    given = set(resolver.MENU_VALUE_MAP["operand"].values())
    menus = [(op, words) for op, code, words in _menus() if code == "operand"]
    assert menus
    assert [(op, sorted(given - set(words))) for op, words in menus if given - set(words)] == []


@pytest.mark.parametrize("given, written", [
    ("multiply", "multiply"), ("Multiply", "multiply"), ("difference", "difference"),
    ("maximum", "maximum"), ("minimum", "minimum"),
    # the short forms, two of which a build's own answer used to name
    ("mult", "multiply"), ("diff", "difference"), ("max", "maximum"), ("min", "minimum"),
    ("soft_light", "softlight"), ("over", "over"), ("chromadifference", "chromadifference"),
])
def test_the_words_of_operand(given, written):
    assert resolver.resolve_menu_value("operand", given) == written


@pytest.mark.requires_kb
@pytest.mark.usefixtures("no_packing")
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
