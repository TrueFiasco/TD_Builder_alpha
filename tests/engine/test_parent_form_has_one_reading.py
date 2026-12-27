"""Ticket 97: ``"parent"`` puts a node inside a component, in a ``.toe`` and in a ``.tox``.

A design may list the inside of a component beside it::

    {"operators": [{"name": "geo1", "type": "COMP:geo"},
                   {"name": "sphere1", "type": "SOP:sphere", "parent": "geo1"}]}

The ``.tox`` builder read that form with loops of its own, the ``.toe`` builder did not
read it, and td_validate took the one or the other by ``meta.mode``, a key td_build_project
does not look at. The code review of December 2026 (findings 32 and 34) found what came of
it: a second ``geo1`` in a made-up ``project1`` for ``"parent": "/project1"``, a refusal
for a component that lists some of its inside itself, members at the top level of a
``.toe``, a chain of parents that was not followed, wires over the edge of a component that
TouchDesigner drops; all of it behind the answer SUCCESS or against a design that was fine.

``core/parent_form.folded`` makes the form the design that lists the nodes inside, once,
before anything else reads it. So the tests put the two designs side by side.
"""
import copy
import itertools
import random
import re

import pytest

from design_tools import (BOTH, build, built, files_in, inputs, joined, refusal, refused, run,
                          said_by, tree_of, validate, with_kb)

from core import design as reader  # design_tools has set the paths up
from core import node_layout
from core.format_converter import FormatConverter

SHADER = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"


def _op(name, kind, **more):
    family, _, type_ = kind.partition(":")
    return {"name": name, "type": type_, "family": family, **more}


def _in(parent, *nodes):
    return [{**node, "parent": parent} for node in nodes]


GEO = _op("geo1", "COMP:geo", position=[400, 0])
BASE = _op("g", "COMP:base")
A, B, C = _op("a", "TOP:noise"), _op("b", "TOP:null"), _op("c", "TOP:noise")
IN1, SPHERE, EXTRA = _op("in1", "SOP:in"), _op("sphere1", "SOP:sphere"), _op("extra", "SOP:null")
TO_CHOP = _op("s", "CHOP:sopto")
NULL = _op("n", "COMP:null")
A_TO_B, C_TO_D = [{"from": "a", "to": "b"}], {"from": "c", "to": "d"}
A_TO_B_IN_G = [{"from": "g/a", "to": "g/b"}]
M, IN_OUT = _op("m", "COMP:base"), [_op("in1", "TOP:in"), _op("out1", "TOP:out", inputs=["in1"])]
P, Q, V = _op("p", "COMP:base"), _op("q", "COMP:base"), _op("v", "COMP:base")

# label: (the design that names a "parent", the design that lists the nodes inside)
PAIRS = {
    "a name": (
        {"operators": [GEO, *_in("geo1", IN1, SPHERE), C]},
        {"operators": [{**GEO, "operators": [IN1, SPHERE]}, C]}),
    "a path from the root": (
        {"operators": [GEO, *_in("/project1/geo1", IN1, SPHERE)]},
        {"operators": [{**GEO, "operators": [IN1, SPHERE]}]}),
    # the project of these tests is called "p", which td_validate is not told
    "a path from a root of another name": (
        {"operators": [BASE, *_in("/p/g", A), *_in("/p/viz", B)]},
        {"operators": [{**BASE, "operators": [A]}],
         "containers": [{**_op("viz", "COMP:base"), "operators": [B]}]}),
    "a path from a root that has the name of an operator": (       # (which is no component)
        {"operators": [BASE, *_in("/a/g", A, {**B, "inputs": ["a"]})]},
        {"operators": [{**BASE, "operators": [A, {**B, "inputs": ["a"]}]}]}),
    # ("/p/g" ends in the name of the second one, and is not its own path)
    "the same, and one inside has the name of the component": (
        {"operators": [BASE, _op("p", "TOP:noise"), *_in("/p/g", A, _op("g", "TOP:null"))]},
        {"operators": [{**BASE, "operators": [A, _op("g", "TOP:null")]}, _op("p", "TOP:noise")]}),
    "a path from a root that has the name of a component inside another": (
        {"operators": [BASE, {**V, "operators": [P]}, *_in("/p/g", A)]},
        {"operators": [{**BASE, "operators": [A]}, {**V, "operators": [P]}]}),
    "the same, and one inside has the name of its component": (
        {"operators": [BASE, {**V, "operators": [P]}, *_in("/p/g", A, _op("g", "TOP:null"))]},
        {"operators": [{**BASE, "operators": [A, _op("g", "TOP:null")]}, {**V, "operators": [P]}]}),
    "the same, the other one in its place by a parent": (
        {"operators": [*_in("v", P), BASE, V, *_in("/p/g", A)]},
        {"operators": [{**BASE, "operators": [A]}, {**V, "operators": [P]}]}),
    "the same beside an operator of that name": (
        {"operators": [BASE, _op("p", "TOP:noise"), {**V, "operators": [P]}, *_in("/p/g", A)]},
        {"operators": [{**BASE, "operators": [A]}, _op("p", "TOP:noise"), {**V, "operators": [P]}]}),
    # (the second "g" names the first one: it stands in "v/g", and not at the top level)
    "a path from the root, a component that gives its own name beside it": (
        {"operators": [{**V, "operators": [BASE]}, *_in("/p/g", A),
                       *_in("g", {**BASE, "operators": [{**P, "operators": [{**BASE}]}]})]},
        {"operators": [{**V, "operators": [{**BASE, "operators": [{**BASE, "operators": [
            {**P, "operators": [{**BASE, "operators": [A]}]}]}]}]}]}),
    "a path from a root to a component of its name": (
        {"operators": [{**V, "operators": [P]}, *_in("/p/v/p", A)]},
        {"operators": [{**V, "operators": [{**P, "operators": [A]}]}]}),
    "a path that begins further down": (
        {"operators": [{**_op("outer", "COMP:base"), "operators": [
            {**_op("viz", "COMP:base"), "operators": [BASE]}]},
            {**_op("q", "COMP:base"), "operators": [{**BASE}]}, *_in("/viz/g", A)]},
        {"operators": [{**_op("outer", "COMP:base"), "operators": [
            {**_op("viz", "COMP:base"), "operators": [{**BASE, "operators": [A]}]}]},
            {**_op("q", "COMP:base"), "operators": [BASE]}]}),
    "the name of the file": (
        {"operators": _in("/p", A)},
        {"operators": [], "containers": [{**_op("p", "COMP:base"), "operators": [A]}]}),
    "the members first": (
        {"operators": [*_in("g", A, B), BASE], "connections": A_TO_B},
        {"operators": [{**BASE, "operators": [A, B]}], "connections": A_TO_B_IN_G}),
    "a name nobody describes": (
        {"operators": [*_in("g", A, B), C], "connections": A_TO_B},
        {"operators": [C], "containers": [{**BASE, "operators": [A, B]}],
         "connections": A_TO_B_IN_G}),
    "a path whose last name nobody describes": (
        {"operators": [_op("viz", "COMP:base"), *_in("viz/g", A)]},
        {"operators": [{**_op("viz", "COMP:base"), "containers": [{**BASE, "operators": [A]}]}]}),
    "a path from a component only a parent names": (       # ("/viz" is not the file's name)
        {"operators": [_op("q", "COMP:base"), *_in("q", BASE), *_in("viz", BASE), *_in("/viz/g", A)]},
        {"operators": [{**_op("q", "COMP:base"), "operators": [BASE]}],
         "containers": [{**_op("viz", "COMP:base"), "operators": [{**BASE, "operators": [A]}]}]}),
    "a path beside another component of that name": (
        {"operators": [_op("p", "COMP:base"), _op("q", "COMP:base"), *_in("q", BASE), *_in("p/g", A)]},
        {"operators": [{**_op("p", "COMP:base"), "containers": [{**BASE, "operators": [A]}]},
                       {**_op("q", "COMP:base"), "operators": [BASE]}]}),
    "a chain": (
        {"operators": [_op("outer", "COMP:base"), *_in("outer", BASE), *_in("g", A)]},
        {"operators": [{**_op("outer", "COMP:base"), "operators": [
            {**BASE, "operators": [A]}]}]}),
    "a component inside another": (
        {"operators": [{**_op("outer", "COMP:base"), "operators": [C, BASE]}, *_in("g", A)]},
        {"operators": [{**_op("outer", "COMP:base"), "operators": [
            C, {**BASE, "operators": [A]}]}]}),
    "a component with a list of its own": (
        {"operators": [{**BASE, "operators": [C]}, *_in("g", A)]},
        {"operators": [{**BASE, "operators": [C, A]}]}),
    "a containers entry": (
        {"operators": _in("g", A, B), "containers": [{"name": "g", "operators": [C]}],
         "connections": A_TO_B},
        {"operators": [], "containers": [{"name": "g", "operators": [C, A, B]}],
         "connections": A_TO_B_IN_G}),
    "an operator and an entry, one component": (
        {"operators": [GEO, *_in("geo1", EXTRA)], "containers": [
            {"name": "geo1", "parent": "/project1", "operators": [IN1, SPHERE]}]},
        {"operators": [{**GEO, "operators": [IN1, SPHERE, EXTRA]}]}),
    "an operator and an entry in one component, its name written in two ways": (
        {"operators": [BASE, *_in("g", GEO)],
         "containers": _in("/project1/g", {"name": "geo1", "operators": [IN1, SPHERE]})},
        {"operators": [{**BASE, "operators": [{**GEO, "operators": [IN1, SPHERE]}]}]}),
    "the same, once by its name and once by its path, and a wire": (
        {"operators": [_op("x", "COMP:base"), *_in("x", BASE), *_in("g", GEO, EXTRA)],
         "containers": _in("x/g", {"name": "geo1", "operators": [IN1, SPHERE]}),
         "connections": [{"from": "extra", "to": "geo1"}]},
        {"operators": [{**_op("x", "COMP:base"), "operators": [{**BASE, "operators": [
            {**GEO, "operators": [IN1, SPHERE]}, EXTRA]}]}],
         "connections": [{"from": "x/g/extra", "to": "x/g/geo1"}]}),
    # a node is not inside itself (the note of ticket 175: a Geometry COMP came out
    # as an empty Base COMP with another one in it)
    "a component whose inside gives the component's own name": (
        {"operators": [GEO, C], "containers": _in("geo1", {"name": "geo1", "operators": [IN1, SPHERE]})},
        {"operators": [{**GEO, "operators": [IN1, SPHERE]}, C]}),
    "a component that gives its own name, its inside does not": (
        {"operators": _in("/project1/geo1", GEO), "containers": [{"name": "geo1", "operators": [IN1]}]},
        {"operators": [{**GEO, "operators": [IN1]}]}),
    "both give it": (
        {"operators": _in("geo1", GEO), "containers": _in("/geo1", {"name": "geo1", "operators": [IN1]})},
        {"operators": [{**GEO, "operators": [IN1]}]}),
    "a component that gives its own name, and what names it": (
        {"operators": [*_in("g", BASE, A, B)], "connections": A_TO_B},
        {"operators": [{**BASE, "operators": [A, B]}], "connections": A_TO_B_IN_G}),
    "a component that gives its own path": (
        {"operators": [_op("viz", "COMP:base"), *_in("viz/g", BASE), *_in("g", A)]},
        {"operators": [{**_op("viz", "COMP:base"), "operators": [{**BASE, "operators": [A]}]}]}),
    "a component elsewhere, its inside gives its own name": (
        {"operators": [_op("viz", "COMP:base"), *_in("viz", GEO)],
         "containers": _in("geo1", {"name": "geo1", "operators": [IN1]})},
        {"operators": [{**_op("viz", "COMP:base"), "operators": [{**GEO, "operators": [IN1]}]}]}),
    "a component another one lists, its inside gives its own name": (
        {"operators": [{**_op("viz", "COMP:base"), "operators": [GEO]}],
         "containers": _in("geo1", {"name": "geo1", "operators": [IN1]})},
        {"operators": [{**_op("viz", "COMP:base"), "operators": [{**GEO, "operators": [IN1]}]}]}),
    "a component in one of its name, told in two lists": (        # (both say the same place)
        {"operators": [BASE, *_in("g", BASE)], "containers": _in("g", {"name": "g", "operators": [A]})},
        {"operators": [{**BASE, "operators": [{**BASE, "operators": [A]}]}]}),
    "an operator that gives its own name": (
        {"operators": [*_in("a", A), B], "connections": A_TO_B},
        {"operators": [A, B], "connections": A_TO_B}),
    "a component told in two lists, its inside beside both": (
        {"operators": [BASE, *_in("g", A)], "containers": _in("g", _op("g", "COMP:base"))},
        {"operators": [{**BASE, "operators": [A]}]}),
    "a component told in two lists beside one of its name elsewhere": (        # (a random design)
        {"operators": [BASE, _op("r", "COMP:base")],
         "containers": [*_in("r", {"name": "g", "operators": [C]}),
                        *_in("g", {"name": "g", "operators": [A]})]},
        {"operators": [{**BASE, "operators": [A]}, {**_op("r", "COMP:base"), "containers": [
            {"name": "g", "operators": [C]}]}]}),
    "an operator, and two components of its name elsewhere": (      # (nobody can say which)
        {"operators": [BASE, _op("r", "COMP:base"), _op("q", "COMP:base")],
         "containers": [*_in("r", {"name": "g", "operators": [A]}),
                        *_in("q", {"name": "g", "operators": [C]})]},
        {"operators": [BASE, {**_op("r", "COMP:base"), "containers": [
            {"name": "g", "operators": [A]}]}, {**_op("q", "COMP:base"), "containers": [
                {"name": "g", "operators": [C]}]}]}),
    "an operator in a containers entry of its name": (                         # (another)
        {"operators": [*_in("a", A, B)], "containers": [{"name": "a", "operators": [C]}],
         "connections": [{"from": "a/a", "to": "a/b"}]},
        {"operators": [], "containers": [{"name": "a", "operators": [C, A, B]}],
         "connections": [{"from": "a/a", "to": "a/b"}]}),
    # (two of one name in one list are two)
    "a component nobody describes, operators of its name in two others": (
        {"operators": [{**BASE, "operators": [C]}, {**_op("h", "COMP:base"), "operators": [C]},
                       *_in("c", A)]},
        {"operators": [{**BASE, "operators": [C]}, {**_op("h", "COMP:base"), "operators": [C]}],
         "containers": [{**_op("c", "COMP:base"), "operators": [A]}]}),
    "an entry in one of its name": (
        {"operators": [], "containers": [{"name": "g", "operators": [C]},
                                         *_in("g", {"name": "g", "operators": [A]})]},
        {"operators": [], "containers": [{"name": "g", "operators": [C], "containers": [
            {"name": "g", "operators": [A]}]}]}),
    "an operator of the name of a component nobody describes": (
        {"operators": _in("a", A, B), "connections": A_TO_B},
        {"operators": [], "containers": [{**_op("a", "COMP:base"), "operators": [A, B]}],
         "connections": [{"from": "a/a", "to": "a/b"}]}),
    # an entry that says nothing but where it is: the inside of that component
    "an entry with a parent and no name": (
        {"operators": [GEO, C], "containers": _in("geo1", {
            "operators": [EXTRA, IN1], "connections": [{"from": "in1", "to": "extra"}]})},
        {"operators": [{**GEO, "operators": [EXTRA, IN1],
                        "connections": [{"from": "in1", "to": "extra"}]}, C]}),
    "the same beside a list of the component's own and a node that names it": (
        {"operators": [{**GEO, "operators": [IN1]}, *_in("geo1", EXTRA)], "containers": _in("geo1", {
            "operators": [SPHERE], "containers": [{"name": "deep", "operators": [SPHERE]}],
            "connections": [{"from": "in1", "to": "extra"}]}, {"operators": [_op("s2", "SOP:sphere")]})},
        {"operators": [{**GEO, "operators": [IN1, EXTRA, SPHERE, _op("s2", "SOP:sphere")],
                        "containers": [{"name": "deep", "operators": [SPHERE]}],
                        "connections": [{"from": "in1", "to": "extra"}]}]}),
    "the same, its wires listed at the top": (
        {"operators": [BASE], "containers": _in("g", {"operators": [A, B]}), "connections": A_TO_B},
        {"operators": [{**BASE, "operators": [A, B]}], "connections": A_TO_B_IN_G}),
    "the same for a component inside another, and a node that names what it lists": (
        {"operators": [{**_op("outer", "COMP:base"), "operators": [C, BASE]}, *_in("h", B)],
         "containers": _in("outer/g", {"operators": [A, _op("h", "COMP:base")]})},
        {"operators": [{**_op("outer", "COMP:base"), "operators": [C, {**BASE, "operators": [
            A, {**_op("h", "COMP:base"), "operators": [B]}]}]}]}),
    "the same for a component nobody describes": (
        {"operators": [C], "containers": _in("g", {"operators": [A, B], "connections": A_TO_B})},
        {"operators": [C], "containers": [{**BASE, "operators": [A, B], "connections": A_TO_B}]}),
    "the same beside a component of that name elsewhere": (                    # (a random design)
        {"operators": [BASE, _op("r", "COMP:base")],
         "containers": [*_in("r", {"name": "g", "operators": [A, C]}), *_in("g", {"operators": [A, B]})]},
        {"operators": [{**BASE, "operators": [A, B]}, {**_op("r", "COMP:base"), "containers": [
            {"name": "g", "operators": [A, C]}]}]}),
    "an entry with a parent and a type, and no name": (           # a component of its own
        {"operators": [BASE],
         "containers": _in("g", {"type": "base", "family": "COMP", "operators": [A]})},
        {"operators": [{**BASE, "containers": [{"type": "base", "family": "COMP",
                                                "operators": [A]}]}]}),
    # one name in two places is two nodes, whichever list they stand in
    "two components of one name, the first with the root as its parent": (
        {"operators": [BASE, *_in("/project1", _op("q", "COMP:base")), *_in("q", A)],
         "containers": _in("g", {"name": "q", "operators": [B]})},
        {"operators": [{**BASE, "containers": [{"name": "q", "operators": [B]}]},
                       {**_op("q", "COMP:base"), "operators": [A]}]}),
    "an entry beside a component of its name in another": (
        {"operators": [_op("q", "COMP:base"), *_in("q", BASE), *_in("q/g", A), *_in("g", B)],
         "containers": [BASE]},
        {"operators": [{**_op("q", "COMP:base"), "operators": [{**BASE, "operators": [A]}]}],
         "containers": [{**BASE, "operators": [B]}]}),
    "an operator and an entry of one name in two components": (
        {"operators": [_op("q", "COMP:base"), *_in("q", BASE), *_in("q/g", A), *_in("h/g", B)],
         "containers": [_op("h", "COMP:base"), *_in("h", BASE)]},
        {"operators": [{**_op("q", "COMP:base"), "operators": [{**BASE, "operators": [A]}]}],
         "containers": [{**_op("h", "COMP:base"), "containers": [{**BASE, "operators": [B]}]}]}),
    "an operator that holds nothing, and an entry of its name in a component": (
        {"operators": [A, BASE], "containers": _in("g", {"name": "a", "operators": [B]})},
        {"operators": [A, {**BASE, "containers": [{"name": "a", "operators": [B]}]}]}),
    "a component with parameters": (
        {"operators": [{**GEO, "parameters": {"instancing": "on"}}, *_in("geo1", IN1)]},
        {"operators": [{**GEO, "parameters": {"instancing": "on"}, "operators": [IN1]}]}),
    "the root": (
        {"operators": [*_in("/project1", A), *_in("project1", B)], "connections": A_TO_B},
        {"operators": [A, B], "connections": A_TO_B}),
    "a containers entry that names one": (
        {"operators": [BASE], "containers": _in("g", {"name": "inner", "operators": [A]})},
        {"operators": [{**BASE, "containers": [{"name": "inner", "operators": [A]}]}]}),
    "an operator's own inputs": (
        {"operators": [BASE, *_in("g", A, {**B, "inputs": ["a"]})]},
        {"operators": [{**BASE, "operators": [A, {**B, "inputs": ["a"]}]}]}),
    "wires in and out through its In and Out ops": (
        {"operators": [C, BASE, *_in("g", _op("in1", "TOP:in"), B, _op("out1", "TOP:out")),
                       _op("n1", "TOP:null")],
         "connections": [{"from": "c", "to": "g"}, {"from": "in1", "to": "b"},
                         {"from": "b", "to": "out1"}, {"from": "g", "to": "n1"}]},
        {"operators": [C, {**BASE, "operators": [_op("in1", "TOP:in"), B, _op("out1", "TOP:out")]},
                       _op("n1", "TOP:null")],
         "connections": [{"from": "c", "to": "g"}, {"from": "g/in1", "to": "g/b"},
                         {"from": "g/b", "to": "g/out1"}, {"from": "g", "to": "n1"}]}),
    "two components with nodes of one name, by their inputs": (      # (seen in ticket 217)
        {"operators": [BASE, _op("h", "COMP:base"), *_in("g", A, {**B, "inputs": ["a"]}),
                       *_in("h", A, {**B, "inputs": ["a"]})]},
        {"operators": [{**BASE, "operators": [A, {**B, "inputs": ["a"]}]},
                       {**_op("h", "COMP:base"), "operators": [A, {**B, "inputs": ["a"]}]}]}),
    "one of three components has both, and lists one itself": (
        {"operators": [{**BASE, "operators": [A]}, _op("h", "COMP:base"),
                       {**_op("q", "COMP:base"), "operators": [C]},
                       *_in("g", B), *_in("h", B), *_in("q", B)], "connections": A_TO_B},
        {"operators": [{**BASE, "operators": [A, B]}, {**_op("h", "COMP:base"), "operators": [B]},
                       {**_op("q", "COMP:base"), "operators": [C, B]}],
         "connections": A_TO_B_IN_G}),
    # (the open rest of ticket 235: the In ops of both got the wires of both)
    "two components of one name, each wired inside its own": (
        {"operators": [_op("x", "COMP:base"), _op("y", "COMP:base"),
                       *(node for name in "xy" for node in _in(name, A, {**M, "operators": IN_OUT}, B))],
         "connections": [{"from": f"{name}/{s}", "to": f"{name}/{t}"} for name in "xy"
                         for s, t in (("a", "m/in1"), ("m/out1", "b"))]},
        {"operators": [{**_op(name, "COMP:base"), "operators": [A, {**M, "operators": IN_OUT}, B]}
                       for name in "xy"],
         "connections": [{"from": f"{name}/{s}", "to": f"{name}/{t}"} for name in "xy"
                         for s, t in (("a", "m/in1"), ("m/out1", "b"))]}),
    # (review of December 2026, finding 85: every target got the wires of both)
    "nodes of one name at the top level and in a component": (
        {"operators": [A, B, BASE, *_in("g", A, B)], "connections": A_TO_B},
        {"operators": [A, B, {**BASE, "operators": [A, B]}], "connections": A_TO_B}),
    "nodes of one name in two components, their wires by path": (
        {"operators": [BASE, _op("h", "COMP:base"), *_in("g", A, B), *_in("h", A, B)],
         "connections": [{"from": "h/a", "to": "h/b"}, *A_TO_B_IN_G]},
        {"operators": [{**BASE, "operators": [A, B]},
                       {**_op("h", "COMP:base"), "operators": [A, B]}],
         "connections": [{"from": "h/a", "to": "h/b"}, *A_TO_B_IN_G]}),
    "a component in another of its name": (
        {"operators": [BASE, *_in("g", BASE, A, B), *_in("g/g", A, B)],
         "connections": [*A_TO_B_IN_G, {"from": "g/g/a", "to": "g/g/b"}]},
        {"operators": [{**BASE, "operators": [{**BASE, "operators": [A, B]}, A, B]}],
         "connections": [*A_TO_B_IN_G, {"from": "g/g/a", "to": "g/g/b"}]}),
    "one end by its path and one by its name": (
        {"operators": [BASE, _op("h", "COMP:base"), *_in("g", A, B, BASE), *_in("g/g", A), *_in("h", B)],
         "connections": [{"from": "g/a", "to": "b"}]},
        {"operators": [{**BASE, "operators": [A, B, {**BASE, "operators": [A]}]},
                       {**_op("h", "COMP:base"), "operators": [B]}],
         "connections": A_TO_B_IN_G}),
    "a name in two components and a path": (
        {"operators": [BASE, _op("h", "COMP:base"), *_in("g", A, B), *_in("h", A)],
         "connections": [{"from": "a", "to": "g/b"}]},
        {"operators": [{**BASE, "operators": [A, B]},
                       {**_op("h", "COMP:base"), "operators": [A]}],
         "connections": A_TO_B_IN_G}),
    # (range 21 of the review: refused as a wire over the edge. The end with its path settles the
    # other one, as in the rule of ticket 235; the one at the top level is out of its reach)
    "a source by its path, and the target's name at the top level too": (
        {"operators": [BASE, *_in("g", A, B), B], "connections": [{"from": "g/a", "to": "b"}]},
        {"operators": [{**BASE, "operators": [A, B]}, {**B}], "connections": A_TO_B_IN_G}),
    "a target by its path, and the source's name at the top level too": (
        {"operators": [BASE, *_in("g", A, B), A], "connections": [{"from": "a", "to": "g/b"}]},
        {"operators": [{**BASE, "operators": [A, B]}, {**A}], "connections": A_TO_B_IN_G}),
    "the same further in, and for a component of that name": (
        {"operators": [_op("x", "COMP:base"), *_in("x", BASE), {**M, "operators": IN_OUT},
                       *_in("x/g", A, {**M, "operators": IN_OUT}, B), B],
         "connections": [{"from": "x/g/a", "to": "m/in1"}, {"from": "m/out1", "to": "x/g/b"}]},
        {"operators": [{**_op("x", "COMP:base"), "operators": [
            {**BASE, "operators": [A, {**M, "operators": IN_OUT}, B]}]},
                       copy.deepcopy({**M, "operators": IN_OUT}), {**B}],
         "connections": [{"from": "x/g/a", "to": "x/g/m/in1"},
                         {"from": "x/g/m/out1", "to": "x/g/b"}]}),
    # (ticket 235's rule wrote these two inside "g")
    "through its Out op, to a name that is inside it too": (
        {"operators": [BASE, *_in("g", A, _op("out1", "TOP:out", inputs=["a"]), B), B],
         "connections": [{"from": "g/out1", "to": "b"}]},
        {"operators": [{**BASE, "operators": [A, _op("out1", "TOP:out", inputs=["a"]), B]}, {**B}],
         "connections": [{"from": "g/out1", "to": "b"}]}),
    "through its In op, from a name that is inside it too": (
        {"operators": [BASE, *_in("g", _op("in1", "TOP:in"), A, B), A],
         "connections": [{"from": "a", "to": "g/in1"}]},
        {"operators": [{**BASE, "operators": [_op("in1", "TOP:in"), A, B]}, {**A}],
         "connections": [{"from": "a", "to": "g/in1"}]}),
    # (refused: "the source 'project1' names no operator inside 'g'")
    "an input written from the root": (
        {"operators": [BASE, *_in("g", A, {**B, "inputs": ["/project1/a"]},
                                  _op("b2", "TOP:null", inputs=[{"src": "project1/a"}]))]},
        {"operators": [{**BASE, "operators": [A, {**B, "inputs": ["a"]},
                                              _op("b2", "TOP:null", inputs=[{"src": "a"}])]}]}),
    "an input by its path beside a component of its name": (
        {"operators": [BASE, *_in("g", A, {**B, "inputs": ["g/a"]}, BASE), *_in("g/g", A)]},
        {"operators": [{**BASE, "operators": [A, {**B, "inputs": ["a"]},
                                              {**BASE, "operators": [A]}]}]}),
    "a wire out of a component, both inside another": (
        {"operators": [_op("x", "COMP:base"), *_in("x", BASE, B),
                       *_in("x/g", A, _op("out1", "TOP:out")), _op("out1", "TOP:out")],
         "connections": [{"from": "a", "to": "x/g/out1"}, {"from": "g/out1", "to": "b"}]},
        {"operators": [{**_op("x", "COMP:base"), "operators": [
            {**BASE, "operators": [A, _op("out1", "TOP:out")]}, B]}, _op("out1", "TOP:out")],
         "connections": [{"from": "x/g/a", "to": "x/g/out1"}, {"from": "x/g/out1", "to": "x/b"}]}),
    "a path to one of two components of a name": (
        {"operators": [_op("x", "COMP:base"), _op("y", "COMP:base"), *_in("x", BASE),
                       *_in("y", BASE), *_in("x/g", A, B), *_in("y/g", C)],
         "connections": A_TO_B_IN_G},
        {"operators": [{**_op("x", "COMP:base"), "operators": [{**BASE, "operators": [A, B]}]},
                       {**_op("y", "COMP:base"), "operators": [{**BASE, "operators": [C]}]}],
         "connections": [{"from": "x/g/a", "to": "x/g/b"}]}),
    "a component an operator of the top level has the name of": (
        {"operators": [A, BASE, *_in("g", _op("a", "COMP:base")), *_in("a", B)]},
        {"operators": [A, {**BASE, "operators": [{**_op("a", "COMP:base"), "operators": [B]}]}]}),
    "a path that goes up and comes back": (                          # (ticket 204's "..")
        {"operators": [BASE, *_in("g", A, B, _op("b2", "TOP:null"))],
         "connections": [{"from": "../g/a", "to": "b"}, {"from": "a", "to": "../g/b2"}]},
        {"operators": [{**BASE, "operators": [A, B, _op("b2", "TOP:null")]}],
         "connections": [{"from": "g/a", "to": "g/b"}, {"from": "g/a", "to": "g/b2"}]}),
    "a source above two conversion operators of one name": (
        {"operators": [EXTRA, BASE, _op("h", "COMP:base"), *_in("g", TO_CHOP), *_in("h", TO_CHOP)],
         "connections": [{"from": "../extra", "to": "g/s"}, {"from": "../extra", "to": "h/s"}]},
        {"operators": [EXTRA, *({**_op(name, "COMP:base"), "operators": [TO_CHOP],
                                 "connections": [{"from": "../extra", "to": "s"}]}
                                for name in "gh")]}),
    "a source above, and two components of the name the target is given in": (
        {"operators": [_op("x", "COMP:base"), _op("y", "COMP:base"),
                       *(node for name in "xy" for node in (
                           *_in(name, EXTRA, BASE), *_in(f"{name}/g", TO_CHOP)))],
         "connections": [{"from": "../extra", "to": f"{name}/g/s"} for name in "xy"]},
        {"operators": [{**_op(name, "COMP:base"), "operators": [EXTRA, {
            **BASE, "operators": [TO_CHOP], "connections": [{"from": "../extra", "to": "s"}]}]}
                       for name in "xy"]}),
    # (ticket 231: the parent wire of a 3D scene; a .toe had both beside the component)
    "a parent wire between two components inside": (
        {"operators": [BASE, *_in("g", NULL, GEO)], "connections": [{"from": "n", "to": "geo1"}]},
        {"operators": [{**BASE, "operators": [NULL, GEO]}],
         "connections": [{"from": "g/n", "to": "g/geo1"}]}),
    "the same in the component's own inputs, its two names at the top level too": (
        {"operators": [BASE, NULL, GEO, *_in("g", NULL, {**GEO, "inputs": ["n"]})]},
        {"operators": [{**BASE, "operators": [NULL, {**GEO, "inputs": ["n"]}]}, NULL, GEO]}),
    "a component with a list of its own as the parent of one at the top level": (
        {"operators": [{**GEO, "operators": [SPHERE]}, _op("n", "COMP:geo"), *_in("geo1", EXTRA)],
         "connections": [{"from": "geo1", "to": "n"}]},
        {"operators": [{**GEO, "operators": [SPHERE, EXTRA]}, _op("n", "COMP:geo")],
         "connections": [{"from": "geo1", "to": "n"}]}),
    "a shader operator and its helper DAT": (
        {"operators": [BASE, *_in("g", _op("glsl1", "TOP:glsl", pixel_shader=SHADER),
                                  _op("log", "DAT:null"))],
         "connections": [{"from": "glsl1_info", "to": "log"}]},
        {"operators": [{**BASE, "operators": [_op("glsl1", "TOP:glsl", pixel_shader=SHADER),
                                              _op("log", "DAT:null")]}],
         "connections": [{"from": "g/glsl1_info", "to": "g/log"}]}),
    "a palette component and its wires": (          # (ticket 204's added line)
        {"operators": [BASE, *_in("g", A, {"name": "f", "palette": "bloom"}, B)],
         "connections": [{"from": "a", "to": "f"}, {"from": "g/f", "to": "g/b"}]},
        {"operators": [{**BASE, "operators": [A, {"name": "f", "palette": "bloom"}, B]}],
         "connections": [{"from": "g/a", "to": "g/f"}, {"from": "g/f", "to": "g/b"}]}),
    "rows of a table inside": (
        {"operators": [BASE, *_in("g", _op("t", "DAT:table"))], "table_data": {"t": [["x", "y"]]}},
        {"operators": [{**BASE, "operators": [_op("t", "DAT:table")]}],
         "table_data": {"t": [["x", "y"]]}}),
    "an expression listed apart": (
        {"operators": [BASE, *_in("g", A)],
         "expressions": [{"operator": "a", "param": "period", "expression": "absTime.seconds"}]},
        {"operators": [{**BASE, "operators": [A]}],
         "expressions": [{"operator": "g/a", "param": "period", "expression": "absTime.seconds"}]}),
}
EACH_PAIR = pytest.mark.parametrize("pair", with_kb(
    PAIRS, "a component with parameters", "an expression listed apart",
    "a palette component and its wires", "a source above two conversion operators of one name",
    "a source above, and two components of the name the target is given in"))
# how a "parent" is read is said: one nobody describes, one that is the node itself, one that is
# all an entry says of itself. So is a wire with an end that could be another node
READ_AS = ("the design describes no component", "its own name", 'and no "name"', "is read as the wire")
# what is built of each, below the top level (without the helper DATs)
TREES = {
    "a name": {"geo1": "COMP:geo", "geo1/in1": "SOP:in", "geo1/sphere1": "SOP:sphere", "c": "TOP:noise"},
    "a path whose last name nobody describes": {
        "viz": "COMP:base", "viz/g": "COMP:base", "viz/g/a": "TOP:noise"},
    "a chain": {"outer": "COMP:base", "outer/g": "COMP:base", "outer/g/a": "TOP:noise"},
    "a containers entry": {"g": "COMP:container", "g/c": "TOP:noise", "g/a": "TOP:noise",
                           "g/b": "TOP:null"},
    "an operator and an entry, one component": {
        "geo1": "COMP:geo", "geo1/in1": "SOP:in", "geo1/sphere1": "SOP:sphere",
        "geo1/extra": "SOP:null"},
    "the root": {"a": "TOP:noise", "b": "TOP:null"},
}


# ---------------------------------------------------------------------------
# The two designs are one, file for file (without the KB)
# ---------------------------------------------------------------------------
@BOTH
@EACH_PAIR
def test_it_is_the_design_that_lists_the_nodes_inside(tmp_path, pair, tox):
    named, nested = PAIRS[pair]
    top, one = run(tmp_path / "named", named, tox)
    _top, other = run(tmp_path / "nested", nested, tox)
    assert files_in(one.project_dir) == files_in(other.project_dir)
    assert one.wires_written == other.wires_written
    assert [w for w in one.build_warnings if not any(words in w for words in READ_AS)] \
        == other.build_warnings
    if pair in TREES:
        assert tree_of(top) == TREES[pair]


@pytest.mark.parametrize("pair", list(PAIRS))
def test_the_design_is_not_written_to_and_is_read_once(pair):
    design = copy.deepcopy(PAIRS[pair][0])
    before = copy.deepcopy(design)
    tree = reader.read(design)
    assert design == before
    assert reader.read(tree) is tree
    # the folded design holds nothing left to fold
    from core import parent_form
    again = parent_form.folded(tree.network)
    assert again.network is tree.network and not again.problems


@pytest.mark.parametrize("pair", list(PAIRS))
def test_a_design_without_the_form_comes_back_as_it_is(pair):
    design = copy.deepcopy(PAIRS[pair][1])
    assert reader.read(design).network is design


@BOTH
@EACH_PAIR
def test_the_layout_td_validate_judges_is_the_one_built(tmp_path, pair, tox):
    _top, b = run(tmp_path, PAIRS[pair][0], tox)
    assert node_layout.design_layout(copy.deepcopy(PAIRS[pair][0]), as_tox=tox) == b._placed


@EACH_PAIR
def test_td_validate_judges_the_wires_that_are_built(pair):
    """Each by the paths of its two ends: ``a`` is another operator in ``g`` than in ``h``."""
    named, nested = ({(c.source, c.target) for c in FormatConverter(registry=object())
                      .from_builder(copy.deepcopy(design)).connections} for design in PAIRS[pair])
    assert named >= nested      # an operator's own "inputs" are listed only at the top level


def _said(network):
    """{the path of a node: (its type, the paths of what is wired into it, in order)} of a
    design that lists its nodes inside."""
    kinds, wired = {}, {}

    def level(node, at):
        ops, wires, nested = reader.children(node)
        for w in wires:
            source, target = (at + tuple(w[end].split("/")) for end in ("from", "to"))
            wired.setdefault(target, []).append(source)
        for child in [*ops, *nested]:
            path = at + (child["name"],)
            kinds[path] = child["type"]
            for source in child.get("inputs", ()):
                wired.setdefault(path, []).append(at + tuple(source.split("/")))
            level(child, path)
    level(network, ())
    return {path: (kind, wired.pop(path, [])) for path, kind in kinds.items()}, wired


def _of_few_names(rnd):
    """A random design that uses five names again and again, at every depth: (its "parent"
    form, what it says). Each wire and each parent is written in one of the ways that name
    one place only."""
    kinds, wires = {}, []

    def level(at, depth):
        names = rnd.sample("abcgh", rnd.randint(2, 4))
        for name in names:
            kinds[at + (name,)] = "base" if depth and rnd.random() < 0.5 else "composite"
        plain = [n for n in names if kinds[at + (n,)] == "composite"]
        wires.extend((at + (source,), at + (target,)) for target in plain
                     for source in rnd.sample(plain, rnd.randint(0, len(plain)))
                     if source != target)
        for name in names:
            if kinds[at + (name,)] == "base":
                level(at + (name,), depth - 1)
    level((), 3)
    rnd.shuffle(wires)

    def ways(source, target):
        """Every way to write the wire that means these two."""
        one, two, up = "/".join(source), "/".join(target), len(target) - 1
        found = [(one, two)] + [("../" * up + one, two)] * bool(up)
        found += [(one, target[-1]), (source[-1], two)]     # one by its path, which settles both
        if sum(at + source[-1:] in kinds and at + target[-1:] in kinds
               for at in {path[:-1] for path in kinds}) == 1:
            found.append((source[-1], target[-1]))
        return found

    nodes = []
    in_its_name = {path[-1] for path in kinds if path[-2:-1] == path[-1:]}
    # (a file can have the name of any node that is no component of the top level)
    file = rnd.choice([n for n in "abcgh" if kinds.get((n,)) != "base"] + ["my_tox"])
    for path, kind in kinds.items():
        node = _op(path[-1], "COMP:base" if kind == "base" else "TOP:composite")
        if len(path) > 1:
            comps, home = [p for p, k in kinds.items() if k == "base"], "/".join(path[:-1])
            # (from the file "h", "/h/g" of a "g" in "g" is its own path where a node is an "h")
            own = path[-1] == path[-2] and any(p[-1] == file for p in kinds)
            node["parent"] = rnd.choice(
                [home, f"/project1/{home}"]
                + [path[-2]] * (sum(p[-1] == path[-2] for p in comps) == 1)
                + [f"/{file}/{home}"] * (not own and all(
                    p[-len(path):] != (file, *path[:-1]) for p in comps)))
        # (an entry g and an operator g with the parent g are one component)
        nodes.append((node, "containers" if kind == "base" and path[-1] not in in_its_name
                      and rnd.random() < 0.3 else "operators"))
    rnd.shuffle(nodes)
    design = {key: [n for n, at in nodes if at == key] for key in ("operators", "containers")}
    design["connections"] = [dict(zip(("from", "to"), rnd.choice(ways(*w)))) for w in wires]
    return design, {path: (kind, [s for s, t in wires if t == path])
                    for path, kind in kinds.items()}


@pytest.mark.parametrize("seed", range(5))
def test_random_designs_of_few_names_say_what_they_say_nested(seed):
    """(review of December 2026, finding 85, and what stood beside it)"""
    rnd = random.Random(seed)
    for _ in range(80):
        design, said = _of_few_names(rnd)
        tree = reader.read(design)
        assert not (tree.described_twice or tree.misplaced), design
        assert all("is read as the wire" in said for said in tree.remarks), design
        assert _said(tree.network) == (said, {}), design


def _holds_without_a_type(node):
    """An operator without a type has others inside, here or further in: the type check
    refuses it."""
    def inside(one):
        return [n for key in ("operators", "containers") for n in one.get(key) or []]
    return any(inside(n) and not (n.get("type") or n.get("external_tox"))
               or _holds_without_a_type(n) for n in inside(node))


@pytest.mark.parametrize("seed", range(4))
def test_no_operator_of_a_random_design_is_lost_or_put_elsewhere(seed):
    """Components, files and operators under four names, each in the list of a component or
    with a ``"parent"``: a path of one to three of the names, whatever is there. Every
    operator is once in the design as it is built, in a component at the path it gives, or
    the design is refused."""
    rnd, whole = random.Random(seed), 0

    def node(depth, count):
        kind = rnd.choice(("COMP:base", "COMP:base", "TOP:noise", "file", ""))
        one = {"name": rnd.choice("abcd"), "position": [next(count), 0]}
        if kind == "file":
            return {**one, "external_tox": "x.tox"}
        if kind:
            one = {**one, **_op(one["name"], kind)}
        if kind == "COMP:base" and depth:
            one["operators"] = [node(depth - 1, count) for _ in range(rnd.randint(0, 2))]
        return one

    for _ in range(400):
        count = itertools.count()
        design = {"operators": [node(2, count) for _ in range(rnd.randint(2, 5))]}
        for one in design["operators"]:
            if rnd.random() < 0.6:
                one["parent"] = "/".join(rnd.choices("abcd", k=rnd.randint(1, 3)))
        tree = reader.read(design)
        if tree.described_twice or tree.misplaced or _holds_without_a_type(tree.network):
            continue
        whole += 1
        found = [n for n in tree.walk() if not tree.made.get(id(n.raw))]
        assert sorted(n.raw["position"][0] for n in found) == list(range(next(count))), design
        for n in found:
            want = tuple(n.raw.get("parent", "").split("/"))
            if want[-1] and want[-1] != n.name:
                assert n.scope[-len(want):] == want, (n.rel_path, design)
    assert whole > 60


def test_a_node_is_named_by_the_place_the_caller_wrote_it_in():
    design = {"operators": [BASE, *_in("g", A, {"name": "x", "type": 5}), C]}
    tree = reader.read(design)
    assert {n.rel_path: tree.place_of(n) for n in tree.walk()} == {
        "g": "operators[0]", "g/a": "operators[1]", "g/x": "operators[2]", "c": "operators[3]"}
    assert tree.node_of(design["operators"][1]).rel_path == "g/a"


# ---------------------------------------------------------------------------
# A "parent" nobody can follow
# ---------------------------------------------------------------------------
OUT_OF_IT = {"operators": [BASE, *_in("g", A), B], "connections": A_TO_B}
INTO_IT = {"operators": [BASE, *_in("g", B), A], "connections": A_TO_B}
# label: (the design, what the sentence has to say)
REFUSED = {
    "a wire out of the component": (OUT_OF_IT, ["'g'", "Out op"]),
    "a wire into the component": (INTO_IT, ["'g'", "In op"]),
    "a wire out of the component from a palette component": (
        {"operators": [BASE, *_in("g", {"name": "f", "palette": "bloom"}), B],
         "connections": [{"from": "g/f", "to": "b"}]}, ["'g'", "Out op"]),
    "a wire into an operator beside the component, in its own inputs": (       # (ticket 285)
        {"operators": [BASE, *_in("g", A, B), {**B, "inputs": ["a"]}]},
        ["Connection 'a' -> 'b' takes its source from inside component 'g'", "Out op"]),
    "a wire into a component beside the component, in its own inputs": (       # (a parent wire)
        {"operators": [BASE, *_in("g", NULL, GEO), {**GEO, "inputs": ["n"]}]},
        ["Connection 'n' -> 'geo1' takes its source from inside component 'g'", "Out op"]),
    "a wire from above the component": (
        {**INTO_IT, "connections": [{"from": "../a", "to": "b"}]},
        ["Connection '../a' -> 'b' starts above component 'g'"]),
    "a wire to above the component": (
        {**OUT_OF_IT, "connections": [{"from": "a", "to": "../b"}]},
        ["Connection 'a' -> '../b' ends above component 'g'"]),
    # (the review's finding 99: written from the root, an end is the top level's)
    "a wire from the root, with its name inside too": (
        {"operators": [BASE, *_in("g", A, B), A], "connections": [{"from": "/project1/a", "to": "g/b"}]},
        ["'/project1/a' -> 'g/b'", "'g'", "In op"]),
    "a wire to the root, with its name inside too": (
        {"operators": [BASE, *_in("g", A, B), B], "connections": [{"from": "g/a", "to": "project1/b"}]},
        ["'g/a' -> 'project1/b'", "'g'", "Out op"]),
    "a wire from the root in an operator's own inputs, with its name inside too": (
        {"operators": [BASE, A, *_in("g", A, {**B, "inputs": ["/project1/a"]})]},
        ["Connection '/project1/a' -> 'b' starts above component 'g'"]),
    "a wire from the component to a node inside it": (
        {"operators": [BASE, *_in("g", B)], "connections": [{"from": "g", "to": "b"}]},
        ["Connection 'g' -> 'b' wires component 'g' into itself"]),
    "a parent that is no component": (
        {"operators": [C, *_in("c", A)]},
        ["'c' is a TOP:noise, not a component", "not be built: 'a', which names it"]),
    "a parent that is a file": (
        {"operators": [{"name": "e", "external_tox": "x.tox"}, *_in("e", A)]},
        ["operators[0] ('e')", "'x.tox'", "'a'"]),
    # (review of 24 December 2026: 'a' was in no file, behind SUCCESS)
    "a parent inside a component that is a file": (
        {"operators": [{"name": "e", "external_tox": "x.tox"}, *_in("e/g/h", A, B)]},
        ["operators[0] ('e')", "'x.tox'", "name a component inside it", "'a', 'b'"]),
    "a parent inside a palette component": (
        {"operators": [{"name": "e", "palette": "bloom"}, *_in("e/g", A)]},
        ["operators[0] ('e')", "'bloom'", "name a component inside it", "'a'"]),
    "a parent in a component, itself a file": (
        {"operators": [{**BASE, "operators": [{"name": "e", "external_tox": "x.tox"}]},
                       *_in("g/e", A)]},
        ["operators[0].operators[0] ('g/e')", "'x.tox'", "name it as", "'a'"]),
    "a path to an operator in a component": (
        {"operators": [{**BASE, "operators": [C]}, *_in("g/c", A)]},
        ["'g/c' is a TOP:noise, not a component", "not be built: 'a', which names it"]),
    "a path through an operator in a component": (
        {"operators": [{**BASE, "operators": [C]}, *_in("g/c/h", A)]},
        ["'g/c' is a TOP:noise, not a component", "'a', which names a component inside it"]),
    "a path through an operator": (
        {"operators": [C, *_in("c/h", A, B)]},
        ["'c' is a TOP:noise, not a component", "'a', 'b', which name a component inside it"]),
    "a name two components have": (
        {"operators": [{**_op("p", "COMP:base"), "operators": [BASE]},
                       {**_op("q", "COMP:base"), "operators": [BASE]}, *_in("g", A)]},
        ["operators[2] ('a')", "'p/g'", "'q/g'"]),
    # (one name nobody describes is a component made for it, and said; two are a guess)
    "a path of two names nobody describes": (
        {"operators": _in("/project1/v/w", A, B)},
        ["'a', 'b': the design describes no component 'v/w'", "no 'v' to hold it", "is a guess"]),
    "a path of two names nobody describes, below a component": (
        {"operators": [BASE, *_in("g/v/w", A), *_in("g/v", B)]},
        ["'a': the design describes no component 'g/v/w'", "no 'g/v' to hold it"]),
    "a path of two names nobody describes, one above a component": (
        {"operators": [BASE, *_in("v/g/w", A)]},
        ["'a': the design describes no component 'v/g/w'", "no 'v/g' to hold it"]),
    # (ticket 241's criterion: followed or refused, and never cut to its last name)
    "a path with a name in front that nobody describes": (
        {"operators": [GEO, *_in("/project1/viz/geo1", SPHERE, EXTRA)]},
        ["'sphere1', 'extra': the design has no component 'viz/geo1'",
         "\"parent\": \"/project1/viz/geo1\"", "'geo1' is at the top level", "describes no 'viz'"]),
    "a path to a component that stands elsewhere": (
        {"operators": [_op("p", "COMP:base"), BASE, *_in("p/g", A)]},
        ["'a': the design has no component 'p/g'", "'g' is at the top level, not in 'p'"]),
    "two that are inside each other": (
        {"operators": [*_in("h", BASE), *_in("g", _op("h", "COMP:base")), A]},
        ["'g' and 'h'", "inside each other"]),
    "two lists of what is in a component, one with its own name as the parent": (
        {"operators": [{**BASE, "operators": [C]}],
         "containers": _in("g", {"name": "g", "operators": [A]})},
        ["'g' is described twice", "both descriptions list what is inside it"]),
    "a component told in two lists, an operator of one name in both": (      # (how it was read is said)
        {"operators": [BASE, _op("r", "COMP:base"), *_in("g", A)],
         "containers": _in("r", {"name": "g", "operators": [C, A]})},
        ["'a' names 2 nodes inside 'r/g'", "'g' is described twice", "read as one component, in 'r'",
         '"parent": "/project1"']),
    "the same, two names that are one file": (
        {"operators": [BASE, _op("r", "COMP:base"), *_in("g", A)],
         "containers": _in("r", {"name": "g", "operators": [{**A, "name": "A"}]})},
        ["'A' and 'a' inside 'r/g' differ only in upper and lower case", "'g' is described twice",
         "read as one component, in 'r'"]),
    "a path from the root through an operator, the component further down": (
        {"operators": [C, {**V, "operators": [BASE]}, *_in("/c/g", A)]},
        ["'c' is a TOP:noise, not a component", "'a', which names a component inside it"]),
    "a path from the root through an operator inside a component": (     # (was built in "q/g")
        {"operators": [{**V, "operators": [C]}, {**Q, "operators": [BASE]}, *_in("/c/g", A)]},
        ["'a': the design describes no component 'c/g'", "no 'c' to hold it"]),
    # ("p/p" is in a "p" nobody describes, which is at the top level all the same)
    "a path from the root through a component made up for one of its name": (
        {"operators": [BASE, *_in("p/p", P), *_in("/p/g", A)]},
        ["'a': the design has no component 'p/g'", "Its 'g' is at the top level, not in 'p'"]),
    "the same, and the path ends in that name too": (           # (the file holds "p/p", not "p/p/p")
        {"operators": [*_in("p/p", P), *_in("/p/p/p", A)]},
        ["'a': the design has no component 'p/p/p'", "Write \"parent\": \"p/p\" if that one is meant"]),
    # (the path of a component itself, where "v/p" holds a TOP of its name: it is not in the "g" beside it)
    "a component whose own path from the root is an operator's": (
        {"operators": [{**V, "operators": [P]}, *_in("v/p", _op("g", "TOP:noise")), BASE,
                       *_in("/p/g", {**BASE, "operators": [A]})]},
        ["'g' is a TOP:noise, not a component", "'g', which names it as its \"parent\""]),
    "an entry whose own path from the root is an operator's": (
        {"operators": [{**V, "operators": [P]}, *_in("v/p", _op("g", "TOP:noise")), BASE],
         "containers": _in("/p/g", {"name": "g", "operators": [A]})},
        ["'g' is a TOP:noise, not a component", "'g', which names it as its \"parent\""]),
    "a path from the root that two components can have": (       # "/p" is the file, or "v/p"
        {"operators": [BASE, {**V, "operators": [{**P, "operators": [{**BASE}]}]}, *_in("/p/g", A)]},
        ["('a') names the parent '/p/g'", "2 components of that name: 'g', 'v/p/g'."]),
    # (were read as one "g" in "p", without a word: the entry lists a "g/p" too)
    "the same for an operator, with an entry of its name beside it": (
        {"operators": [P, *_in("/g/p", BASE)],
         "containers": _in("p", {"name": "g", "operators": [{**P}]})},
        ["('g') names the parent '/g/p'", "2 components of that name: 'p', 'p/g/p'."]),
    "an entry with no name, its parent a name two components have": (
        {"operators": [{**_op("p", "COMP:base"), "operators": [BASE]},
                       {**_op("q", "COMP:base"), "operators": [BASE]}],
         "containers": _in("g", {"operators": [A]})},
        ["containers[0]", "'p/g'", "'q/g'"]),
    "a value that is not text": (
        {"operators": [BASE, {**A, "parent": 5}]}, ["operators[1] ('a')", '"parent" is a number']),
}


@pytest.mark.parametrize("case", with_kb(
    REFUSED, "a wire out of the component from a palette component"))
def test_it_is_refused_before_a_file_is_written_in_both_modes(tmp_path, case):
    design, words = REFUSED[case]
    said = refusal(tmp_path / "toe", design, False)
    assert refusal(tmp_path / "tox", design, True) == said
    assert all(word in said for word in words), said


# A path names the component that stands at it. label: (what is beside "a", the "parent" of
# "a", where the component stands, what is said of the names in front)
CUT = {
    "nobody describes the first name": ([BASE], "v/g", "g", "it describes no 'v'"),
    "from the root": ([BASE], "/project1/v/g", "g", "it describes no 'v'"),
    "in front of a path that is right": (
        [{**P, "operators": [BASE]}], "v/p/g", "p/g", "it describes no 'v'"),
    "nobody describes the first two": ([BASE], "v/w/g", "g", "it describes no 'v/w'"),
    "nobody describes the second": ([P, BASE], "p/w/g", "g", "it describes no 'p/w'"),
    "the first stands beside it": ([P, BASE], "p/g", "g", "not in 'p'"),
    "the first two stand beside it": ([P, *_in("p", Q), BASE], "p/q/g", "g", "not in 'p/q'"),
    "it stands in another one": (
        [P, V, *_in("p", Q), *_in("q", BASE)], "v/q/g", "p/q/g", "not in 'v'"),
    "it stands in one that another one lists": (
        [{**P, "operators": [Q]}, V, *_in("q", BASE)], "v/q/g", "p/q/g", "not in 'v'"),
    "another node makes the first one up": (
        [BASE, *_in("v", C)], "v/g", "g", "it describes no 'v'"),
    "two have the first name": (
        [{**P, "operators": [{**V}]}, {**Q, "operators": [{**V}]}, BASE], "v/g", "g", "not in 'v'"),
    "a file has the first name": (
        [{"name": "v", "external_tox": "x.tox"}, BASE], "v/g", "g", "not in 'v'"),
    "a file has the first name, from the root": (
        [{"name": "v", "external_tox": "x.tox"}, BASE], "/v/g", "g", "not in 'v'"),
    "from the root, the first stands beside it": ([P, BASE], "/p/g", "g", "not in 'p'"),
}


def _missing_of(path, operators):
    """A Base COMP for each name of ``path`` the design has no component for."""
    names = path.split("/")
    there = {n["name"] for n in operators}
    return [{**_op(name, "COMP:base"), **({"parent": "/".join(names[:i])} if i else {})}
            for i, name in enumerate(names) if name not in there]


@BOTH
@pytest.mark.parametrize("case", list(CUT))
def test_a_path_is_followed_or_refused_and_both_ways_out_are_right(tmp_path, case, tox):
    """(review of 24 December 2026: ``"viz/geo1"`` without a ``viz`` was built in ``geo1``, and
    nobody was told.) The sentence says where the component stands. What it proposes is done
    here word by word."""
    beside, parent, stands, front = CUT[case]
    said = refusal(tmp_path / "refused", {"operators": [*beside, *_in(parent, A)]}, tox)
    want = parent.removeprefix("/project1").strip("/")
    assert f"'a': the design has no component '{want}' (\"parent\": \"{parent}\")" in said
    assert front in said, said

    one, = re.findall(r'Write "parent": "([^"]*)" if that one is meant', said)
    assert one == stands
    top, b = run(tmp_path / "as it stands", {"operators": [*beside, *_in(one, A)]}, tox)
    assert tree_of(top)[f"{stands}/a"] == "TOP:noise"

    if case.startswith("a file"):         # (nothing goes in there: one way out)
        assert said.endswith("if that one is meant."), said
        return
    moved = copy.deepcopy(beside)
    listed = re.findall(r"list '(\w+)' in '([^']*)'", said)
    if listed:
        (name, home), = listed
        holder, = [n for n in moved if any(c["name"] == name for c in n.get("operators", []))]
        node, = [c for c in holder["operators"] if c["name"] == name]
        holder["operators"].remove(node)
        next(n for n in moved if n["name"] == home)["operators"] = [node]
    else:
        (name, home), = re.findall(r"give '(\w+)' \"parent\": \"([^\"]*)\"", said)
        next(n for n in moved if n["name"] == name)["parent"] = home
    missing = _missing_of(home, beside) if "describes no" in front else []
    assert bool(missing) == ("describes no" in front) == (" to \"operators\"" in said), said
    top, b = run(tmp_path / "as it was meant", {"operators": [*missing, *moved, *_in(parent, A)]}, tox)
    at, = [path for path in tree_of(top) if path.split("/")[-1] == "a"]
    assert f"/{at}".endswith(f"/{want}/a") and f"/{at}".startswith(f"/{home}/")
    assert not [w for w in b.build_warnings if "parent" in w], b.build_warnings


# label: (what is beside "a", the "parent" of "a", the components it can mean, the names after them)
EITHER = {
    "the file, or a component of its name": (
        REFUSED["a path from the root that two components can have"][0]["operators"][:-1],
        "/p/g", ["g", "v/p/g"], ""),
    "a component nobody describes, in one of two": (
        [{**V, "operators": [P]}, {**Q, "operators": [{**P}]}], "/p/w", ["v/p", "q/p"], "/w"),
    "the same without the root": (
        [{**V, "operators": [P]}, {**Q, "operators": [{**P}]}], "p/w", ["v/p", "q/p"], "/w"),
}


@BOTH
@pytest.mark.parametrize("case", list(EITHER))
def test_each_component_a_path_can_mean_is_reached_by_the_path_that_is_proposed(tmp_path, case, tox):
    """(review of pull request 405: for ``"/p/w"`` the sentence proposed ``"v/p"``, and what
    followed it lost the ``w``)"""
    beside, parent, places, rest = EITHER[case]
    said = refusal(tmp_path / "refused", {"operators": [*beside, *_in(parent, A)]}, tox)
    paths = ", ".join(f"'{place}'" for place in places)
    assert f"the parent '{parent}'" in said and f": {paths}. " in said, said
    assert said.endswith(f'e.g. "parent": "{places[0]}{rest}".'), said
    for place in places:
        top, _ = run(tmp_path / place.replace("/", "_"),
                     {"operators": [*beside, *_in(place + rest, A)]}, tox)
        assert [p for p in tree_of(top) if p.split("/")[-1] == "a"] == [f"{place}{rest}/a"], said


# A path that goes up. label: (what is beside "a", the "parent" of "a", where the component stands)
UP = {
    "to the component beside it": ([BASE], "../g", "g"),
    "twice": ([BASE], "../../g", "g"),
    "to one in a component nobody describes": ([BASE], "../v/g", "g"),
    "to one that is not in the component given": ([V, BASE], "../v/g", "g"),
    "to one in another component": ([{**V, "operators": [BASE]}], "../v/g", "v/g"),
    "out of a component": ([V, BASE], "v/../g", "g"),
}


@BOTH
@pytest.mark.parametrize("case", list(UP))
def test_a_path_that_goes_up_is_told_where_the_component_stands_and_nothing_else(tmp_path, case, tox):
    """(the last read of pull request 258: ``"../g"`` was told to add ``..`` to "operators",
    which no build takes)"""
    beside, parent, stands = UP[case]
    said = refusal(tmp_path / "refused", {"operators": [*beside, *_in(parent, A)]}, tox)
    assert f"'a': the design has no component '{parent}' (\"parent\": \"{parent}\"). Its '" in said
    assert said.endswith(f"at the top level. Write \"parent\": \"{stands}\" if that one is meant."), said
    top, _ = run(tmp_path / "as it stands", {"operators": [*beside, *_in(stands, A)]}, tox)
    assert tree_of(top)[f"{stands}/a"] == "TOP:noise"


@BOTH
@pytest.mark.parametrize("parent", ["..", "../..", "g/..", "../zz", "../zz/g2"])
def test_a_path_that_goes_up_to_nothing_is_not_called_the_name_of_an_operator(tmp_path, parent, tox):
    """(``".."`` was answered with "Operator name '..' cannot contain '.'. ... Name it '__'")"""
    said = refusal(tmp_path / "refused", {"operators": [BASE, *_in(parent, A)]}, tox)
    assert f"'a': the design describes no component '{parent}' (\"parent\": \"{parent}\")" in said, said
    assert "'__'" not in said and "to \"operators\"" not in said, said
    # both ways out: the path without "..", and no "parent"
    assert "without '..'" in said and "take \"parent\" out" in said, said
    top, _ = run(tmp_path / "at the top", {"operators": [BASE, A]}, tox)
    assert tree_of(top)["a"] == "TOP:noise"


# The order of the list decides nothing. label: (the operators, where "a" is; None: refused)
ANY_ORDER = {
    "two that give the other's name before their own": (     # (was "p/q" or "q/p" by the order)
        [*_in("/q/p", P), *_in("/p/q", Q), *_in("p", A)], None),
    "three, each with the one it is in before its own name": (
        [*_in("/x/p", P), *_in("/p/q", Q), *_in("/q/v", V), *_in("v", A)], "p/q/v/a"),
    "paths from the root, each through the one before": (
        [{**V, "operators": [M]}, P, *_in("/m/p", Q), *_in("/m/p/q", BASE), *_in("/m/p/q/g", A)],
        "p/q/g/a"),
    "the same where the top level has no such component": (
        [{**V, "operators": [M]}, *_in("/m/p", Q), *_in("/m/p/q", BASE), *_in("g", A)],
        "v/m/p/q/g/a"),
    "its own path, through one that gives its own name": (
        [*_in("/p", P), *_in("/p/g", {**BASE, "operators": [A]}), BASE], "p/g/a"),
    # ("g/g" is in a "g" nobody describes, and not at the top level)
    "a path from the root to a name another one gives twice": (
        [{**V, "operators": [P]}, *_in("g/g", BASE), *_in("/p/g", A)], "v/p/g/a"),
}


@pytest.mark.parametrize("case", list(ANY_ORDER))
def test_the_order_of_the_list_decides_nothing(case):
    operators, place = ANY_ORDER[case]
    for order in itertools.permutations(operators):
        read = reader.read({"operators": [copy.deepcopy(node) for node in order]})
        at = [node.rel_path for node in read.walk() if node.name == "a"]
        said = " ".join(read.misplaced)
        assert ("inside each other" in said if place is None else (at, said) == ([place], "")), \
            ([node["name"] for node in order], at, said)


# "q" is the file's name in front of a path, though the design has that name elsewhere.
# label: (the operators, the entries, where every node is)
THE_FILE = {
    "an operator and an entry that write one path": (       # (were read as two)
        [P, *_in("/q/p", BASE)], _in("q/p", {"name": "g", "operators": [A]}), ["p", "p/g", "p/g/a"]),
    "an operator with the name and an entry without": (
        [{**V, "operators": [Q]}, P, *_in("/q/p", BASE), *_in("g", B)],
        _in("p", {"name": "g", "operators": [A]}), ["p", "p/g", "p/g/a", "p/g/b", "v", "v/q"]),
    # ("b" went into the entry, whose path is the shorter one, and both listed something)
    "a component listed inside a node with the name, and once more as an entry": (
        [{**V, "operators": [Q]}, *_in("/q/v", {**BASE, "operators": [{**P, "operators": [A]}]}),
         *_in("v/g/p", B)],
        _in("v/g", {"name": "p"}), ["v", "v/g", "v/g/p", "v/g/p/a", "v/g/p/b", "v/q"]),
}


@pytest.mark.parametrize("name", ["q", "project1"])
@pytest.mark.parametrize("case", list(THE_FILE))
def test_the_name_of_the_file_is_read_as_project1_is(case, name):
    """In whatever order the design lists its operators."""
    *lists, places = THE_FILE[case]
    operators, entries = [[{**node, "parent": re.sub("^(/?)q/", rf"\1{name}/", node["parent"])}
                           if "parent" in node else node for node in nodes] for nodes in lists]
    for order in itertools.permutations(operators):
        read = reader.read({"operators": list(order), "containers": entries})
        assert read.misplaced + read.described_twice == [], [node["name"] for node in order]
        assert sorted(node.rel_path for node in read.walk()) == places


def test_a_component_made_up_further_down_is_the_one_its_name_means():
    """``"q/p"`` makes a ``p`` up in ``v/q``, and the ``"p"`` of the entry is that one. None is made up
    at the top level, where ``"/q/p/g"`` could be a path of the file ``q``."""
    read = reader.read({"operators": [{**V, "operators": [Q]}, *_in("/q/p/g", B),
                                      *_in("q/p", {**BASE, "operators": [A]})],
                        "containers": _in("p", {"name": "g"})})
    assert read.misplaced + read.described_twice == []
    assert sorted(node.rel_path for node in read.walk()) == [
        "v", "v/q", "v/q/p", "v/q/p/g", "v/q/p/g/a", "v/q/p/g/b"]


BELOW = {       # label: (what stands beside "a", the "parent" of "a", what is said, once)
    "two inside each other": (
        [*_in("q", P), *_in("p", Q)], "p/q", "'p' and 'q' are inside each other"),
    "one in a path nobody describes": ([*_in("v/w", BASE)], "v/w/g", "no component 'v/w'"),
    "one in a path that goes up": ([*_in("..", BASE)], "g", "no component '..' "),
    "one that could be in two": (
        [{**P, "operators": [{**V}]}, {**Q, "operators": [{**V}]}, *_in("v", BASE)], "p/v/g",
        "2 components of that name"),
}


@pytest.mark.parametrize("case", list(BELOW))
def test_what_names_a_component_without_a_place_gets_no_second_sentence(tmp_path, case):
    """The path is the right one once the component has its place: to say "Its 'g' is at the
    top level" would lead away from that."""
    beside, parent, says = BELOW[case]
    problems = reader.read({"operators": [*beside, *_in(parent, A)]}).misplaced
    assert len(problems) == 1 and says in problems[0], problems


def test_what_an_entry_without_a_name_lists_is_not_called_built_where_it_is_refused():
    tree = reader.read({"operators": [BASE], "containers": [{"parent": "v/g", "operators": [A, B]}]})
    assert len(tree.misplaced) == 1 and "'a', 'b': the design has no component" in tree.misplaced[0]
    assert tree.remarks == []


# What a component gives of its type -> (the design that names it as the parent, the design
# that lists the node inside it). "h" is a component in another one.
NO_TYPE = {str(gives): ({"operators": [{"name": "h", **gives}, *_in("h", A)]},
                        {"operators": [{"name": "h", **gives, "operators": [A]}]})
           for gives in ({}, {"type": ""}, {"family": " "}, {"type": None, "family": None})}
NO_TYPE["one in another component"] = (
    {"operators": [{**BASE, "operators": [{"name": "h"}]}, *_in("g/h", A)]},
    {"operators": [{**BASE, "operators": [{"name": "h", "operators": [A]}]}]})


@BOTH
@pytest.mark.parametrize("case", list(NO_TYPE))
def test_a_parent_without_a_type_is_answered_as_in_the_nested_design(tmp_path, case, tox):
    """(review of 24 December 2026: it was built as a Base COMP, without a word)"""
    named, nested = (refusal(tmp_path / form, design, tox)
                     for form, design in zip(("named", "nested"), NO_TYPE[case]))
    assert named == nested


@pytest.mark.requires_kb
@pytest.mark.parametrize("case", [*NO_TYPE, "a family alone"])
def test_both_tools_say_what_type_a_parent_lacks(server, tmp_path, case):
    h = {"name": "h", "family": "COMP"}
    pair = NO_TYPE.get(case) or ({"operators": [h, *_in("h", A)]}, {"operators": [{**h, "operators": [A]}]})
    answers = []
    for design in pair:
        verdict = validate(server, design)
        assert verdict.get("valid") is not True, verdict
        said = [build(server, tmp_path / f"{len(answers)}{mode}", design, mode) for mode in ("toe", "tox")]
        assert said[0]["status"] == "ERROR" and said[0] == said[1], said
        answers.append((said_by(verdict), said[0]["message"]))
    assert answers[0] == answers[1]
    assert "no operator family" in answers[0][1] or "Operator missing 'type'" in answers[0][1], answers


@BOTH
def test_a_form_that_cannot_be_read_is_refused_and_not_built_flat(tmp_path, monkeypatch, tox):
    """A Python error in the reader left the operators at the top level, behind SUCCESS."""
    from core import parent_form

    def fails(self):
        raise KeyError("x")
    monkeypatch.setattr(parent_form._Fold, "fold", fails)
    said = refusal(tmp_path / "named", {"operators": [BASE, *_in("g", A, B), C]}, tox)
    assert "The \"parent\" of 'a', 'b' could not be read" in said, said
    run(tmp_path / "plain", {"operators": [BASE, C]}, tox)       # nothing to read in this one


@BOTH
@pytest.mark.parametrize("type_", [True, 5, ["base"], {"base": 1}], ids=str)
def test_a_parent_whose_type_is_no_text_is_answered_as_in_the_nested_design(tmp_path, type_, tox):
    """The refusal ended in "could not be read (TypeError: ...)"."""
    odd = {"name": "g", "type": type_}
    named = refusal(tmp_path / "named", {"operators": [odd, *_in("g", A)]}, tox)
    assert named == refusal(tmp_path / "nested", {"operators": [{**odd, "operators": [A]}]}, tox)


@pytest.mark.parametrize("wire", [("g/a", "b"), ("a", "g/b")], ids=["out", "in"])
def test_a_wire_over_the_edge_is_judged_as_in_the_nested_design(tmp_path, wire):
    """And quoted as the design writes it: ``a`` to ``b`` too."""
    named, bare = OUT_OF_IT if wire[0] == "g/a" else INTO_IT, (wire[0][-1], wire[1][-1])
    nested = {"operators": [{**BASE, "operators": [A if wire[0] == "g/a" else B]},
                            B if wire[0] == "g/a" else A]}
    ends = {"connections": [{"from": wire[0], "to": wire[1]}]}
    said = refusal(tmp_path / "nested", {**nested, **ends}, False)
    assert refusal(tmp_path / "by its path", {**named, **ends}, False) == said
    assert refusal(tmp_path / "by its name", named, False) == said.replace(
        "'%s' -> '%s'" % wire, "'%s' -> '%s'" % bare)


# ---------------------------------------------------------------------------
# A name without a path is never one inside a component the wire goes into or comes out of
# ---------------------------------------------------------------------------
IN1T, OUT1T, X = IN_OUT[0], _op("out1", "TOP:out"), _op("x", "COMP:base")


def _wired(*operators):
    return lambda ends: {"operators": list(operators),
                         "connections": [dict(zip(("from", "to"), ends))]}


# label: (the design in this form and nested, each for a wire; the wire as both forms refuse it;
#         what the sentence says of it here; the wire with the path, which both build)
TOO_DEEP = {
    "into a component": (
        _wired(A, BASE, *_in("g", IN1T)), _wired(A, {**BASE, "operators": [IN1T]}), ("a", "in1"),
        ["the target 'in1' names no operator at the top level. It is inside 'g'",
         "names it by its path: 'g/in1' (connections[0].to)"], ("a", "g/in1")),
    "out of a component": (
        _wired(B, BASE, *_in("g", OUT1T)), _wired(B, {**BASE, "operators": [OUT1T]}), ("out1", "b"),
        ["the source 'out1' names no operator at the top level. It is inside 'g'",
         "names it by its path: 'g/out1' (connections[0].from)"], ("g/out1", "b")),
    "out of one into another": (
        _wired(BASE, X, *_in("g", OUT1T), *_in("x", IN1T)),
        _wired({**BASE, "operators": [OUT1T]}, {**X, "operators": [IN1T]}), ("out1", "in1"),
        ["the source 'out1' and the target 'in1' name no operator at the top level. They are inside "
         "'g' and 'x'", "names them by their paths: 'g/out1' and 'x/in1' (connections[0])"],
        ("g/out1", "x/in1")),
    "into a component beside the source, which has its path": (
        _wired(X, *_in("x", A, BASE), *_in("x/g", IN1T)),
        _wired({**X, "operators": [A, {**BASE, "operators": [IN1T]}]}), ("x/a", "in1"),
        ["the target 'in1' names no operator at the top level. It is inside 'x/g'", "'x/g/in1'"],
        ("x/a", "x/g/in1")),
    "in an operator's own inputs": (
        lambda end: {"operators": [BASE, *_in("g", OUT1T), {**B, "inputs": [end]}]},
        lambda end: {"operators": [{**BASE, "operators": [OUT1T]}, {**B, "inputs": [end]}]}, "out1",
        ["the source 'out1' names no operator at the top level. It is inside 'g'",
         "names it by its path: 'g/out1' (operators[2].inputs[0])"], "g/out1"),
    "in the inputs of an operator inside": (
        lambda end: {"operators": [X, *_in("x", BASE, {**B, "inputs": [{"src": end}]}),
                                   *_in("x/g", OUT1T)]},
        lambda end: {"operators": [{**X, "operators": [{**BASE, "operators": [OUT1T]},
                                                       {**B, "inputs": [{"src": end}]}]}]}, "out1",
        ["the source 'out1' names no operator inside 'x'. It is inside 'x/g'",
         "names it by its path: 'x/g/out1' (operators[2].inputs[0])"], "g/out1"),
    "in the inputs, a name two components have": (
        lambda end: {"operators": [BASE, X, *_in("g", OUT1T), *_in("x", OUT1T), {**B, "inputs": [end]}]},
        lambda end: {"operators": [{**BASE, "operators": [OUT1T]}, {**X, "operators": [OUT1T]},
                                   {**B, "inputs": [end]}]}, "out1",
        ["'out1' -> 'b' could be the wire inside any of the parents ['g', 'x']: each holds 'out1'",
         "\"from\": \"g/out1\"", "(operators[4].inputs[0])"], "x/out1"),
}


@pytest.mark.parametrize("case", list(TOO_DEEP))
def test_a_name_inside_a_component_needs_its_path_in_both_forms(tmp_path, case):
    """(the independent check of 24 December 2026: this form built what the nested one refuses)"""
    named, nested, wire, words, by_path = TOO_DEEP[case]
    said = refusal(tmp_path / "toe", named(wire), False)
    assert refusal(tmp_path / "tox", named(wire), True) == said
    assert said.count("Connection") == 1 and all(word in said for word in words), said
    assert "names no operator" in refusal(tmp_path / "nested", nested(wire), False)
    for tox in (False, True):
        one, other = (files_in(run(tmp_path / f"{tox}{form}", design(by_path), tox)[1].project_dir)
                      for form, design in (("named", named), ("nested", nested)))
        assert one == other


@pytest.mark.requires_kb
def test_both_tools_say_the_path_a_wire_has_to_give(server, tmp_path):
    said = refused(server, tmp_path, joined(
        {f"k{i}_": named(wire) for i, (named, _n, wire, *_more) in enumerate(TOO_DEEP.values())}))
    said = re.sub(r"\bk\d_", "", said)
    for case, (*_more, words, _by_path) in TOO_DEEP.items():
        assert all(word.split("(")[0].strip() in said for word in words), (case, said)


# ---------------------------------------------------------------------------
# A wire more than one component can hold (ticket 235)
# ---------------------------------------------------------------------------
TWO = [BASE, _op("h", "COMP:base")]
# label: (the design, what the sentence says of it, the wire it proposes, the file with that wire)
SEVERAL = {
    "both ends by name": (
        {"operators": [*TWO, *_in("g", A, B), *_in("h", A, B)], "connections": [C_TO_D, *A_TO_B]},
        "parents ['g', 'h']: each holds both 'a' and 'b'", ("g/a", "g/b"), "g/b.n"),
    "one of the two listed by the components themselves": (
        {"operators": [{**BASE, "operators": [A]}, {**_op("h", "COMP:base"), "operators": [A]},
                       *_in("g", B), *_in("h", B)], "connections": [C_TO_D, *A_TO_B]},
        "parents ['g', 'h']: each holds both 'a' and 'b'", ("g/a", "g/b"), "g/b.n"),
    "made-up components": (
        {"operators": [_op("v", "COMP:base"), *_in("v/w", A, B), *_in("u", A, B)],
         "connections": [C_TO_D, *A_TO_B]},
        "parents ['u', 'v/w']: each holds both 'a' and 'b'", ("u/a", "u/b"), "u/b.n"),
    "into a component each of them has": (
        {"operators": [*TWO, *(node for name in "gh" for node in _in(
            name, A, {**M, "operators": IN_OUT}))],
         "connections": [C_TO_D, {"from": "a", "to": "m/in1"}]},
        "parents ['g', 'h']: each holds both 'a' and 'm/in1'", ("g/a", "g/m/in1"), None),
    "one end by its path, the other in two components beside it": (
        {"operators": [BASE, *_in("g", A, M, _op("k", "COMP:base")), *_in("m", IN_OUT[0]),
                       *_in("k", IN_OUT[0])], "connections": [C_TO_D, {"from": "g/a", "to": "in1"}]},
        "parents ['g/k', 'g/m']: each holds 'in1'", ("g/a", "g/k/in1"), None),
    "an Out op by its path, the other end beside it and beside its component": (
        {"operators": [B, BASE, *_in("g", _op("k", "COMP:base"), B),
                       *_in("g/k", _op("out1", "TOP:out"), B)],
         "connections": [C_TO_D, {"from": "g/k/out1", "to": "b"}]},
        "parents ['g', 'g/k']: each holds 'b'", ("g/k/out1", "g/b"), None),
    "a source above": (
        {"operators": [EXTRA, *TWO, *_in("g", TO_CHOP), *_in("h", TO_CHOP)],
         "connections": [C_TO_D, {"from": "../extra", "to": "s"}]},
        "parents ['g', 'h']: each holds 's'", ("../extra", "g/s"), None),
}
EACH_OF_SEVERAL = pytest.mark.parametrize("case", list(SEVERAL))


def _with_c_and_d(design, wires):
    return {**design, "operators": [*design["operators"], C, _op("d", "TOP:null")],
            "connections": wires}


@EACH_OF_SEVERAL
def test_a_wire_several_components_can_hold_is_refused_with_them(tmp_path, case):
    design, words, (source, target), _file = SEVERAL[case]
    design = _with_c_and_d(design, design["connections"])
    said = refusal(tmp_path / "toe", design, False)
    assert refusal(tmp_path / "tox", design, True) == said
    wire = design["connections"][1]
    assert f"Connection '{wire['from']}' -> '{wire['to']}' could be the wire" in said, said
    assert words in said and "(connections[1].to)" in said, said
    assert f'e.g. {{"from": "{source}", "to": "{target}"}}' in said, said


@BOTH
@pytest.mark.parametrize("case", with_kb(SEVERAL, "a source above"))
def test_the_wire_the_refusal_proposes_is_built(tmp_path, case, tox):
    design, _words, (source, target), file = SEVERAL[case]
    top, b = run(tmp_path, _with_c_and_d(design, [C_TO_D, {"from": source, "to": target}]), tox)
    assert b.wires_written == 2 + 2 * ("m/in1" in target)      # (with the m's own two)
    if file:
        assert inputs(top / file) == {0: "a"}


# An end with its path settles the other one, which could be another node: it is said
SETTLED = {"operators": [BASE, *_in("g", A, B), A, B]}
SETTLES = pytest.mark.parametrize("source, target, words", [
    ("g/a", "b", ["'g/a' -> 'b' is read as the wire inside 'g', to 'g/b'", "The 'b' at the top level",
                  "through an Out op of 'g'", "(connections[0].to)"]),
    ("a", "g/b", ["'a' -> 'g/b' is read as the wire inside 'g', from 'g/a'", "The 'a' at the top level",
                  "through an In op of 'g'", "(connections[0].from)"])], ids=["the target", "the source"])


@BOTH
@SETTLES
def test_a_wire_settled_by_the_end_with_its_path_is_said(tmp_path, source, target, words, tox):
    design = {**SETTLED, "connections": [{"from": source, "to": target}]}
    top, b = run(tmp_path, design, tox)
    assert inputs(top / "g" / "b.n") == {0: "a"} and b.wires_written == 1
    said = [w for w in b.build_warnings if "is read as the wire" in w]
    assert len(said) == 1 and all(word in said[0] for word in words), b.build_warnings


def test_a_wire_that_names_both_ends_is_not_remarked_on(tmp_path):
    for i, (source, target) in enumerate([("g/a", "g/b"), ("a", "b")]):
        design = {**SETTLED, "connections": [{"from": source, "to": target}]}
        assert run(tmp_path / str(i), design, True)[1].build_warnings == []


# ---------------------------------------------------------------------------
# A "parent" that is not where the node is built
# ---------------------------------------------------------------------------
REMARKED = {
    "a node listed inside another component": (
        {"operators": [{**BASE, "operators": _in("h", A)}, _op("h", "COMP:base")]},
        "g/a", ["'a' is listed inside 'g'", "'h'", "built where it is listed"]),
    "a node listed inside the component a longer path ends with": (
        {"operators": [{**BASE, "operators": _in("viz/g", A)}]},
        "g/a", ["'a' is listed inside 'g'", "'viz/g'", "built where it is listed"]),
    # one component or two: read as one, and the way to write two is said
    "a component told in two lists, the operator with its parent": (
        {"operators": [BASE, *_in("g", _op("c1", "COMP:base"))],
         "containers": [{"name": "c1", "operators": [A]}]},
        "g/c1/a", ["'c1' is described twice", "operators[1]", "containers[0]",
                   "read as one component", "'g'", '"parent": "/project1"']),
    "a component told in two lists, the entry with its parent": (
        {"operators": [BASE, _op("c1", "COMP:base")],
         "containers": _in("g", {"name": "c1", "operators": [A]})},
        "g/c1/a", ["'c1' is described twice", "operators[1]", "containers[0]",
                   "read as one component", "'g'", '"parent": "/project1"']),
    "a component that gives its own name": (
        {"operators": [BASE], "containers": _in("g", {"name": "g", "operators": [A]})},
        "g/a", ["'g' gives its own name", "built at the top level"]),
    "a component that gives its own path": (
        {"operators": [_op("viz", "COMP:base"), *_in("viz/g", BASE), *_in("g", A)]},
        "viz/g/a", ["'g' gives its own name", "'viz/g'", "built in 'viz'"]),
    "an operator that gives its own name": (
        {"operators": _in("/project1/a", A)}, "a", ["'a' gives its own name", "top level"]),
    # "/p/g": "/p" is the root where the top level has the "g", else the component "v/p" (review
    # of pull request 405: the first four were built in "v/q/g", "q/g", "v/p", and nobody was told)
    "a path from the root through a component, its last name in another one": (
        {"operators": [{**V, "operators": [{**P, "operators": [M]}, {**Q, "operators": [BASE]}]},
                       *_in("/p/g", A)]},
        "v/p/g/a", ["'a': the design describes no component 'v/p/g'", "a Base COMP is made for it"]),
    "the same, all in their places by a parent": (
        {"operators": [*_in("/p/g", A), *_in("q", BASE), *_in("p", M), *_in("v", P, Q), V]},
        "v/p/g/a", ["'a': the design describes no component 'v/p/g'", "a Base COMP is made for it"]),
    "the same, the other one at the top level": (
        {"operators": [{**V, "operators": [P]}, {**Q, "operators": [BASE]}, *_in("/p/g", A)]},
        "v/p/g/a", ["'a': the design describes no component 'v/p/g'", "a Base COMP is made for it"]),
    "a path from the root through a component to one of its name": (
        {"operators": [{**V, "operators": [P]}, *_in("/p/p", A)]},
        "v/p/p/a", ["'a': the design describes no component 'v/p/p'", "a Base COMP is made for it"]),
    "a component nobody describes, by its path from the root": (
        {"operators": [{**V, "operators": [P]}, *_in("/p/w", A)]},
        "v/p/w/a", ["'a': the design describes no component 'v/p/w'", "a Base COMP is made for it"]),
    "the same, and another operator gives its name alone": (
        {"operators": [{**V, "operators": [P]}, *_in("/p/w", A), *_in("w", B)]},
        "v/p/w/a", ["'a', 'b': the design describes no component 'v/p/w'", "a Base COMP is made"]),
    "a path from the root through a component made up for what it leads to": (
        {"operators": [BASE, *_in("p", {**BASE, "operators": [P]}), *_in("/p/g", A)]},
        "p/g/a", ["'g': the design describes no component 'p'", "a Base COMP is made for it"]),
    "a component that gives its own path from the root": (
        {"operators": [{**V, "operators": [P]}, *_in("/p/g", {**BASE, "operators": [A]})]},
        "v/p/g/a", ["'g' gives its own name", "'/p/g'", "built in 'p'"]),
    "a node listed elsewhere than its path from the root says": (
        {"operators": [{**V, "operators": [P, {**Q, "operators": [
            {**BASE, "operators": _in("/p/g", A)}]}]}]},
        "v/q/g/a", ["'a' is listed inside 'v/q/g'", "'/p/g'", "built where it is listed"]),
    "the same, and the top level has what it says": (
        {"operators": [{**V, "operators": [P]}, BASE, {**Q, "operators": [
            {**BASE, "operators": _in("/p/g", A)}]}]},
        "q/g/a", ["'a' is listed inside 'q/g'", "'/p/g'", "built where it is listed"]),
    "an entry with a parent and no name": (
        {"operators": [BASE], "containers": _in("g", {"operators": [A]})},
        "g/a", ["containers[0]", "'g'", 'no "name"', "in 'g' itself"]),
    "a component nobody describes": (           # the name may be written wrong
        {"operators": [GEO, *_in("geo", A)]},
        "geo/a", ["'a': the design describes no component 'geo'", "a Base COMP is made for it"]),
    "a component nobody describes, with the name of an operator": (
        {"operators": [{**BASE, "operators": [B]}, *_in("b", A)]},
        "b/a", ["'a': the design describes no component 'b'", "its 'g/b' is a TOP:null"]),
    "operators in a component with the name of one of them": (
        {"operators": _in("a", A, B)},
        "a/a", ["'a', 'b': the design describes no component 'a'", "its 'a' is a TOP:noise"]),
}


@BOTH
@pytest.mark.parametrize("case", list(REMARKED))
def test_a_parent_the_build_does_not_follow_is_said(tmp_path, case, tox):
    design, place, words = REMARKED[case]
    top, b = run(tmp_path, design, tox)
    assert tree_of(top)[place] == "TOP:noise"
    said = [w for w in b.build_warnings if "parent" in w]
    assert len(said) == 1 and all(word in said[0] for word in words), b.build_warnings


@pytest.mark.parametrize("key", ["operators", "containers"])
@pytest.mark.parametrize("beside", [[], [BASE]], ids=["alone", "a g at the top level"])
@pytest.mark.parametrize("parent", ["", "p/g", "v/p/g"], ids=["it lists a", "a in p/g", "a in v/p/g"])
def test_the_path_a_component_gives_for_itself_is_read_as_it_is_written(parent, beside, key):
    """``g`` with ``"parent": "/p/g"`` is in ``v/p``. A ``g`` of the top level is no reason to take
    the ``/p`` for the file's: another node can name the place this one gives, and no other."""
    design = {"operators": [{**V, "operators": [P]}, *beside, *(_in(parent, A) if parent else [])],
              "containers": []}
    design[key].extend(_in("/p/g", {**BASE, "operators": [] if parent else [A]}))
    read = reader.read(design)
    assert not read.misplaced, read.misplaced
    assert [node.rel_path for node in read.walk() if node.name == "a"] == ["v/p/g/a"]
    assert "it is built in 'p'" in read.remarks[0], read.remarks


@pytest.mark.parametrize("beside", [[], [BASE]], ids=["alone", "a g at the top level"])
def test_the_path_of_another_one_of_its_name_leads_into_that_one(beside):
    """``v/p/g`` is described: the ``g`` that gives ``"/p/g"`` is inside it, and not in the ``g`` of the
    top level, nor is the design refused for the two it could mean."""
    operators = [{**V, "operators": [{**P, "operators": [{**BASE}]}]}, *beside,
                 *_in("/p/g", {**BASE, "operators": [A]})]
    read = reader.read({"operators": operators})
    assert not read.misplaced, read.misplaced
    assert [node.rel_path for node in read.walk() if node.name == "a"] == ["v/p/g/g/a"]


@pytest.mark.parametrize("operators, places", [
    ([*_in("/p/p", _op("p", "TOP:noise")), *_in("/p/g", {**BASE, "operators": [A]})],
     ["g", "p", "p/g", "p/g/a", "p/p"]),
    ([*_in("/p/g", BASE), *_in("p/g", A)], ["g", "p", "p/g", "p/g/a"])],
    ids=["another own path", "a path to it"])
def test_the_component_made_up_for_a_nodes_own_path_holds_the_other_one(operators, places):
    """The same where nobody describes a ``p``: ``"/p/g"`` of the ``g`` makes one at the top level,
    and what the other node says is true there. The ``g`` beside it changes nothing."""
    read = reader.read({"operators": [*operators, BASE]})
    assert not read.misplaced, read.misplaced
    assert sorted(node.rel_path for node in read.walk()) == places


@pytest.mark.parametrize("parent", ["g", "/g", "/project1/g", "/my_tox/g", "/p/g"])
def test_a_parent_that_says_where_its_node_is_listed_gets_no_remark(parent):
    design = {"operators": [{**V, "operators": [P]}, {**BASE, "operators": _in(parent, A)}]}
    assert reader.read(design).remarks == []


@BOTH
def test_the_wires_inside_are_between_the_nodes_there(tmp_path, tox):
    top, b = run(tmp_path, PAIRS["wires in and out through its In and Out ops"][0], tox)
    assert inputs(top / "g" / "b.n") == {0: "in1"}
    assert inputs(top / "g" / "out1.n") == {0: "b"}
    assert inputs(top / "n1.n") == {0: "g/out1"}
    assert b.wires_written == 4


# ---------------------------------------------------------------------------
# Through the two tools, all of it in a few designs
# ---------------------------------------------------------------------------
def _all(side):
    """Every pair in one design. Those with a component made up for a parent go last: it
    stands after the ones the design lists, and gets the place after them."""
    pairs = sorted(enumerate(PAIRS), key=lambda one: bool(reader.read(PAIRS[one[1]][0]).made))
    return joined({f"k{i}_": PAIRS[pair][side] for i, pair in pairs})


@pytest.mark.requires_kb
def test_the_tools_call_it_valid_and_build_it_whole_in_both_modes(server, tmp_path):
    named = built(server, tmp_path / "named", _all(0))
    nested = built(server, tmp_path / "nested", _all(1))
    for mode, top in named.items():
        assert files_in(top) == files_in(nested[mode]), mode
        tree = tree_of(top)
        for i, pair in enumerate(PAIRS):
            for path, token in TREES.get(pair, {}).items():
                at = "/".join(f"k{i}_{step}" for step in path.split("/"))
                assert tree.get(at) == token, (mode, pair, path)


@pytest.mark.requires_kb
@pytest.mark.parametrize("what", ["the parent", "above", "the root", "out of", "beside", "into"])
def test_both_tools_refuse_it_in_the_same_sentences(server, tmp_path, what):
    def about(case):        # a build names three wires at a time, and none beside a parent
        return ("the parent" if not case.startswith("a wire") else
                next((words for words in ("above", "the root", "out of", "beside") if words in case),
                     "into"))
    cases = [case for case in REFUSED if about(case) == what]
    said = refused(server, tmp_path, joined(
        {f"k{i}_": REFUSED[case][0] for i, case in enumerate(cases)}))
    said = re.sub(r"\bk\d+_", "", said)
    for case in cases:
        words = [w for w in REFUSED[case][1] if not w.startswith("operators[")]   # moved
        assert words and all(word in said for word in words), (case, said)


@pytest.mark.requires_kb
def test_both_tools_refuse_a_wire_several_components_can_hold(server, tmp_path):
    said = refused(server, tmp_path, joined(
        {f"k{i}_": _with_c_and_d(SEVERAL[case][0], SEVERAL[case][0]["connections"])
         for i, case in enumerate(SEVERAL)}))
    said = re.sub(r"\bk\d_", "", said)
    for case, (_design, words, _wire, _file) in SEVERAL.items():
        assert words in said, (case, said)


@pytest.mark.requires_kb
def test_both_tools_say_that_a_parent_is_not_followed(server, tmp_path):
    design = joined({f"k{i}_": REMARKED[case][0] for i, case in enumerate(REMARKED)})
    verdict = validate(server, design)
    assert verdict.get("valid") is True, said_by(verdict)
    found = [w["message"] for w in verdict["warnings"] if w.get("location") == "parent"]
    assert len(found) == len(REMARKED), verdict["warnings"]
    for mode in ("toe", "tox"):
        answer = build(server, tmp_path / mode, design, mode)
        assert answer["status"] == "SUCCESS", answer
        assert [w for w in answer["warnings"] if "parent" in w] == found


@pytest.mark.requires_kb
@SETTLES
def test_both_tools_say_how_a_settled_wire_is_read(server, tmp_path, source, target, words):
    design = {**SETTLED, "connections": [{"from": source, "to": target}]}
    verdict = validate(server, design)
    assert verdict.get("valid") is True, said_by(verdict)
    found = [w["message"] for w in verdict["warnings"] if "is read as the wire" in w["message"]]
    assert len(found) == 1 and all(word in found[0] for word in words), verdict["warnings"]
    for mode in ("toe", "tox"):
        answer = build(server, tmp_path / mode, design, mode)
        assert answer["status"] == "SUCCESS", answer
        assert [w for w in answer["warnings"] if "is read as the wire" in w] == found


@pytest.mark.requires_kb
def test_the_mode_in_meta_changes_nothing(server):
    """td_validate read the form the ``.tox`` way unless the design said ``"mode": "toe"``.
    td_build_project takes the mode as an argument and never looked there."""
    said = [said_by(validate(server, {**OUT_OF_IT, "meta": {"mode": mode, "project_name": "p"}}))
            for mode in ("toe", "tox")]
    assert said[0] == said[1] and "Out op" in said[0][0]
