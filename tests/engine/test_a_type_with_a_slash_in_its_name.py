"""The TCP/IP DAT, by the word the KB's own name gives: ``"tcp/ip"``.

It is the one operator whose name holds a sign no type may hold. The type check knew the
word, and gives it as advice ("Did you mean one of: tcp/ip?"); the build wrote
``DAT:tcpip`` from it; and td_validate then refused ``DAT:tcp/ip`` by the pattern of its
schema. One design, built by one tool and refused by the other. Found by the build gate of
the 0.3.0 knowledge base, which spells every type that way.

``core/op_types.type_judged`` is where both tools read the word: such a name is the type of
the token the build writes.
"""
import re

import pytest

from design_tools import built

from core import kb_operators, node_layout, op_types  # design_tools has set the paths up

WAYS = {"field": {"type": "tcp/ip", "family": "DAT"}, "prefix": {"type": "DAT:tcp/ip"},
        "ending": {"type": "tcp/ipDAT"}, "without the sign": {"type": "tcpip", "family": "DAT"}}


def _names():
    """(FAMILY, the word the KB's name gives, the token) of each operator with a token."""
    return [(o.family, o.name[:-len(o.family)].replace(" ", "").lower(), o.build_token)
            for o in kb_operators.entries() if o.build_token]


@pytest.mark.requires_kb
@pytest.mark.parametrize("nested", [False, True], ids=["top", "in a component"])
@pytest.mark.parametrize("way", list(WAYS))
def test_both_tools_take_the_word(server, tmp_path, way, nested):
    node = {"name": "net1", **WAYS[way]}
    design = {"operators": [{"name": "c", "type": "base", "family": "COMP",
                             "operators": [node]}] if nested else [node]}
    for top in built(server, tmp_path, design).values():
        text = (top / "c" if nested else top).joinpath("net1.n").read_text(encoding="utf-8")
        assert text.splitlines()[0] == "DAT:tcpip"


@pytest.mark.requires_kb
def test_the_word_every_name_gives_is_a_type_td_validate_takes():
    names = _names()
    assert len(names) > 600
    for family, word, token in names:
        judged = node_layout.split_family({"type": word, "family": family})
        assert re.fullmatch("[a-z0-9-]+", judged[1]), (family, word, judged)
        assert op_types.resolve(f"{family}:{judged[1]}") == token, (family, word, judged)


@pytest.mark.parametrize("word", ["noise!", "tcp/ip!", "tc/pip", "nosuch/type"])
def test_a_sign_in_any_other_word_stays_as_the_design_wrote_it(word):
    assert op_types.type_judged(word, "DAT") == word


def test_without_the_kb_the_word_stays_as_written(monkeypatch):
    monkeypatch.setattr(op_types, "_BUILD_TOKEN_INDEX", {})
    monkeypatch.setattr(op_types._kb_operators, "entries", lambda path=None: ())
    assert op_types.type_judged("tcp/ip", "DAT") == "tcp/ip"
