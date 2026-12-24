"""Every parameter given to the chunk writer is in some chunk text (ticket 210).

HERMETIC: made-up operators and a made-up token count (one token per word). No KB,
no corpus, no ML deps, no model.

WHY. A parameter group names the first 14 parameters of a page and details the
first 12. On build three that left 4,788 of 21,581 parameters (22 %), the 15th of
a page and later, in no chunk text at all: only in the `parameters` metadata,
which neither half of the search reads. For a question about one of them the right
page came first in 15 of 30 coverage questions (ticket 91). The page's chunk stays
as it is; a page with more than 12 parameters gets further chunks, from the 13th
parameter on, each one the size the embedding model reads.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "kb_build")):
    if p not in sys.path:
        sys.path.insert(0, p)

import chunking  # noqa: E402
import ingest_operators as O  # noqa: E402

BUDGET = chunking.EMBED_TEXT_TOKENS


def words(text: str) -> int:
    """The made-up model: one token per word."""
    return len(text.split())


def _param(i: int, page: str, **kw) -> dict:
    p = {"code": f"par{i}", "display_name": f"Param Number {i}", "type": "float",
         "default": float(i), "page": page,
         "description": f"Sets the {i}th thing of this page to a value that matters a great deal."}
    p.update(kw)
    return p


class _Idn:
    def __init__(self, operators):
        self.operators = operators

    def identity_meta(self, o):
        return {"name": o["name"], "family": o["family"], "python_class": o.get("python_class")}


def _op(n_params: int, page: str = "Main", name: str = "Test TOP", **kw) -> dict:
    o = {"name": name, "family": "TOP", "python_class": "testTOP_Class", "summary": "Tests.",
         "parameters": [_param(i, page) for i in range(1, n_params + 1)]}
    o.update(kw)
    return o


def _groups(rows):
    return [r for r in rows if r["chunk_type"] == "parameter_group"]


def _named(text: str, p: dict) -> bool:
    """The parameter's name and code stand in the text as "Name (code" ."""
    return f"{p['display_name']} ({p['code']}" in text


@pytest.mark.parametrize("n", [1, 12, 13, 14, 15, 30, 61])
def test_every_parameter_of_a_page_is_named_in_some_chunk(n):
    o = _op(n)
    rows = _groups(O.build(_Idn([o]), count=words))
    for p in o["parameters"]:
        assert any(_named(r["text"], p) for r in rows), (n, p["code"])


@pytest.mark.parametrize("n", [1, 12, 13, 14, 15, 30, 61])
def test_every_parameter_past_the_twelfth_is_detailed_in_a_further_chunk(n):
    """The 13th and 14th are named in the page's chunk but not detailed there."""
    o = _op(n)
    rows = _groups(O.build(_Idn([o]), count=words))
    more = [r for r in rows if r["id"] != "param:testtop_class:main"]
    for p in o["parameters"][12:]:
        held = [r for r in more if _named(r["text"], p) and f"({p['code']}, {float(p['default'])})" in r["text"]]
        assert len(held) == 1, (n, p["code"])
    assert bool(more) == (n > 12)


def test_the_page_chunk_stays_as_it_is():
    """The first chunk of a page is today's chunk, word for word: name list of 14,
    details of 12, "(+N more)", the class and the Hydrate line."""
    o = _op(30)
    rows = {r["id"]: r for r in _groups(O.build(_Idn([o]), count=words))}
    page = rows["param:testtop_class:main"]["text"]
    assert page.startswith("Test TOP (TOP operator) 'Main' parameters: Param Number 1 (par1), ")
    assert "Param Number 14 (par14). Codes & defaults — par1 (Param Number 1, 1.0)" in page
    assert "Param Number 15 (par15)" not in page
    assert page.endswith(" (+18 more). class testTOP_Class. Hydrate: get_parameter_detail('Test TOP', <code>).")
    assert rows["param:testtop_class:main"]["meta"]["parameters"] == [f"par{i}" for i in range(1, 31)]


def test_a_further_chunk_is_read_whole_and_says_what_it_is():
    o = _op(61, lifecycle="deprecated", successor="New TOP")
    rows = _groups(O.build(_Idn([o]), count=words))
    more = rows[1:]
    assert len(more) >= 2
    for j, r in enumerate(more, 1):
        assert words(r["text"]) <= BUDGET, (r["id"], words(r["text"]))
        assert r["id"] == f"param:testtop_class:main:more{j}"
        assert r["text"].startswith(
            f"Test TOP (TOP operator, deprecated, use New TOP) 'Main' parameters (more {j} of {len(more)}): ")
        assert r["text"].endswith(". class testTOP_Class.")
        assert r["parent_chunk"] == "param:testtop_class:main"
        assert r["meta"]["parameter_group"] == "Main"
        assert r["meta"]["type"] == "parameter_group"
        codes = re.findall(r"\((par\d+)[,)]", r["text"])
        assert r["meta"]["parameters"] == codes
    # together they hold the 13th parameter on, each once, in order
    held = [c for r in more for c in r["meta"]["parameters"]]
    assert held == [f"par{i}" for i in range(13, 62)]


def test_one_further_chunk_needs_no_count_of_parts():
    rows = _groups(O.build(_Idn([_op(15)]), count=words))
    assert [r["id"] for r in rows] == ["param:testtop_class:main", "param:testtop_class:main:more1"]
    assert "'Main' parameters (more): Param Number 13 (par13, 13.0)" in rows[1]["text"]


def test_a_page_of_twelve_needs_no_count_at_all():
    """The tokenizer is loaded only when a page has more than 12 parameters, so a
    build of small pages needs neither the model nor `transformers`."""
    def no_count(_text):
        raise AssertionError("counted a page that needs no further chunk")
    rows = _groups(O.build(_Idn([_op(12)]), count=no_count))
    assert len(rows) == 1


def test_an_entry_longer_than_the_window_still_stands_alone():
    """Nothing is dropped: an entry the window cannot hold gets a chunk of its own."""
    o = _op(14)
    o["parameters"].append(_param(15, "Main", menuLabels=["word " * 300]))
    rows = _groups(O.build(_Idn([o]), count=words))
    assert any(_named(r["text"], o["parameters"][14]) for r in rows[1:])
    assert all(_named(" ".join(r["text"] for r in rows), p) for p in o["parameters"])


def test_every_page_of_several_operators():
    ops = [_op(40, page="One", name="Alpha TOP"),
           _op(3, page="Two", name="Beta TOP", python_class="betaTOP_Class")]
    ops[0]["parameters"] += [_param(i, "Two") for i in range(41, 60)]
    rows = _groups(O.build(_Idn(ops), count=words))
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    for o in ops:
        for p in o["parameters"]:
            assert any(_named(r["text"], p) and f"'{p['page']}' parameters" in r["text"]
                       and r["meta"]["name"] == o["name"] for r in rows), (o["name"], p["code"])
