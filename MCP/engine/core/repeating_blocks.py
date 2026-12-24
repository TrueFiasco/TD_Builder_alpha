"""Repeating blocks of parameters: what the KB's block 0 says about block N (ticket 224).

A Constant CHOP has `const0name` and `const0value`, and as many more blocks as it is given.
TouchDesigner calls that a sequence: `op('x').seq.const` holds the blocks, `.numBlocks` is
how many. The KB records a new operator, so it lists block 0 and, as an entry of its own,
the sequence (`const`, "Sequence of name/value pairs"). This module finds the sequences of
an operator in its parameter list and says which entry a name of block N belongs to.

Only a recorded sequence repeats: a number alone does not make one (`aspect1` and `aspect2`
are one group, `input0preop` and `input1preop` of a Transform CHOP belong to its two
inputs). Pure: ``records`` is [(code, record)] of one operator.

The server's `get_parameter_detail` asks it, and so does the build: a value given under the
name of a sequence, and a name of block N, are placed by `core/param_groups.py` (ticket 248).
"""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional

# Sequences the KB lists the fields of and not the sequence itself: the points of Line,
# Point and Primitive POP and the layers of Layer Mix TOP (engine/core/item_lists.py,
# read from TouchDesigner's own files).
_WITHOUT_AN_ENTRY = ("pt", "lay")


class Block(NamedTuple):
    sequence: str            # 'const'
    number: int              # 3 of 'const3value'
    first: str               # 'const0value', the name in block 0

    def rename(self, text: str) -> str:
        """``text`` with every name of block 0 under its name in this block."""
        return re.sub(rf"\b{re.escape(self.sequence)}0(?=[A-Za-z_])",
                      f"{self.sequence}{self.number}", text)


def sequences(records) -> Dict[str, List[str]]:
    """{sequence: the names of its block 0}, in the order of the operator's parameters."""
    records = list(records or [])
    codes = [c for c, _ in records]
    heads = [c for c, p in records if p.get("type") in ("int", "unknown")
             and not p.get("tuple_components")]
    heads += [s for s in _WITHOUT_AN_ENTRY if s not in codes]
    out = {}
    for head in heads:
        block_0 = [c for c in codes if re.fullmatch(rf"{re.escape(head)}0[A-Za-z_]\w*", c)]
        if block_0:
            out[head] = block_0
    return out


def block_of(records, name: Optional[str]) -> Optional[Block]:
    """The block ``name`` belongs to ('const3value'), or None. Whether block 0 has such a
    field is the caller's to look up."""
    for seq in sorted(sequences(records), key=len, reverse=True):
        m = re.fullmatch(rf"{re.escape(seq)}(0|[1-9]\d*)([A-Za-z_]\w*)", name or "", re.I)
        if m:
            return Block(seq, int(m.group(1)), f"{seq}0{m.group(2)}")
    return None


def count_meant(records, name: Optional[str]) -> List[str]:
    """The sequences whose number of blocks ``name`` asks for: 'numconst' that of `const`,
    'numblocks' that of each."""
    low = (name or "").lower()
    if not low.startswith("num"):
        return []
    seqs = list(sequences(records))
    return seqs if low == "numblocks" else [s for s in seqs if s.lower() == low[3:]]


def fields_in(records, guess: str) -> List[str]:
    """Names of one block whose fields make up at least half of ``guess`` when its number
    stands at the end, best block first: 'value0' is `const0value`; 'chopuniname0', the
    name of an older GLSL TOP, holds `name` and `chop` of `array0`."""
    m = re.fullmatch(r"([a-z_]+?)(\d+)", (guess or "").lower())
    if not m:
        return []
    word, found = m.group(1), []
    for n, (seq, block_0) in enumerate(sequences(records).items()):
        held = {}
        for code in block_0:
            field = code[len(seq) + 1:].lower()
            if len(field) >= 3 and field in word:
                held[code] = len(field)
        if sum(held.values()) * 2 >= len(word):
            found.append((-sum(held.values()), n, sorted(held, key=lambda c: -held[c])))
    return [code for *_, codes in sorted(found) for code in codes]
