"""The ten operators with two or more docked DATs, as TouchDesigner 2025.33550 gave them back
on 26 December 2026 (ticket 337), and stand-ins for them. Shared by the tests of the offline
build (``engine/test_docked_dats_placed.py``) and of the live side
(``unit/test_docked_dats_one_rule.py``)."""
import re
import types
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Reading:
    optype: str                     # what TouchDesigner calls it
    # (suffix, OPType, shown, the parameter of the operator that names it), in the order of
    # ``op.docked`` of an operator made live
    docked: tuple
    row: tuple                      # the order they are placed in
    made: tuple = (130, 90)         # the tile of the operator and of its DATs, made live
    # where create() puts them, in steps from the operator; left out: as ``row``
    touchdesigner: dict = field(default_factory=dict)


_INFO = ("_info", "infoDAT", True, None)
_PIXEL = ("_pixel", "textDAT", True, "pixeldat")
_COMPUTE = ("_compute", "textDAT", True, "computedat")
_TOP = (("_compute", "textDAT", False, "computedat"), _PIXEL, _INFO)

TEN = {
    "TOP:glsl": Reading("glslTOP", _TOP, ("_pixel", "_info", "_compute")),
    "TOP:glslmulti": Reading("glslmultiTOP", _TOP, ("_pixel", "_info", "_compute")),
    "MAT:glsl": Reading("glslMAT", (_INFO, ("_pixel", "textDAT", True, "pdat"),
                                    ("_vertex", "textDAT", True, "vdat")),
                        ("_vertex", "_pixel", "_info")),
    "COMP:glsl": Reading("glslCOMP", (_PIXEL, _INFO), ("_pixel", "_info"), made=(160, 130)),
    "POP:glsl": Reading("glslPOP", (_COMPUTE, _INFO), ("_compute", "_info")),
    "POP:glsladv": Reading("glsladvancedPOP", (_COMPUTE, _INFO), ("_compute", "_info")),
    "POP:glslcopy": Reading(
        "glslcopyPOP", (("_primCompute", "textDAT", False, "primcomputedat"),
                        ("_vertCompute", "textDAT", False, "vertcomputedat"),
                        ("_ptCompute", "textDAT", True, "ptcomputedat"), _INFO),
        ("_ptCompute", "_info", "_vertCompute", "_primCompute"),
        touchdesigner={"_info": -1, "_ptCompute": 0, "_vertCompute": 1, "_primCompute": 2}),
    "POP:dmxout": Reading(
        "dmxoutPOP", (("_routingtable", "tableDAT", False, "routingtable"),
                      ("_dmxmap", "dmxmapDAT", False, None)), ("_dmxmap", "_routingtable")),
    "TOP:blobtrack": Reading(
        "blobtrackTOP", (("_blobs", "infoDAT", False, None),
                         ("_callbacks", "textDAT", False, "callbacks")),
        ("_callbacks", "_blobs")),
    "COMP:engine": Reading(
        "engineCOMP", (("_info1", "infoCHOP", False, None), ("_info2", "infoDAT", False, None),
                       ("_callbacks", "textDAT", False, "callbacks")),
        ("_callbacks", "_info2", "_info1"), made=(160, 130),
        touchdesigner={"_callbacks": -1, "_info2": 0, "_info1": 1}),
}


class Par:
    """A parameter that holds an operator, a word or nothing."""

    def __init__(self, value):
        self.val = value

    def eval(self):
        return self.val


def host(token, name="h1", *, order=None, size=None, without=(), mode=None):
    """A stand-in for the operator ``token``. ``order`` turns ``op.docked`` round (a built
    file gives another one), ``size`` is the tile of the operator and its DATs, ``without``
    the suffixes of DATs that are not there."""
    was = TEN[token]
    w, h = size or was.made
    made = types.SimpleNamespace(
        name=name, path=f"/project1/{name}", OPType=was.optype, nodeX=0, nodeY=0,
        nodeWidth=w, nodeHeight=h, dock=None, valid=True, par=types.SimpleNamespace())
    if token.startswith("TOP:glsl"):
        made.par.mode = Par(mode or "vertexpixel")
    made.docked = []
    for suffix, optype, shown, link in was.docked:
        there = suffix not in without
        dat = types.SimpleNamespace(
            name=name + suffix, path=f"/project1/{name}{suffix}", OPType=optype, nodeX=7,
            nodeY=7, nodeWidth=w, nodeHeight=h, showDocked=shown, dock=made, valid=True,
            docked=[])
        if there:
            made.docked.append(dat)
        if link:
            setattr(made.par, link, Par(dat if there else None))
    if order is not None:
        made.docked = [made.docked[i] for i in order]
    return made


def tiles(*hosts) -> dict:
    """{name: (x, y, width, height, docked to)} of the operators and their DATs."""
    out = {}
    for one in hosts:
        out[one.name] = (one.nodeX, one.nodeY, one.nodeWidth, one.nodeHeight, None)
        for d in one.docked:
            out[d.name] = (d.nodeX, d.nodeY, d.nodeWidth, d.nodeHeight, one.name)
    return out


# Three rows on which the advice failed when it was followed word by word (the independent read
# of pull request 426, and the live reading): (kind, name, x), "n" is a Null TOP, "g" a GLSL TOP
# with all its helper DATs, "p" one that has a pixel shader only and no compute DAT.
ROWS = {
    "one between each two": [("g", "g1", 0), ("n", "n1", 150), ("g", "g2", 300), ("n", "n2", 450),
                             ("g", "g3", 600), ("n", "n3", 750)],
    "one where the second goes": [("g", "g1", 0), ("g", "g2", 150), ("n", "n1", 480)],
    "eight": [("g", f"g{i}", 150 * (i - 1)) for i in range(1, 9)],
    "pixel shaders only": [("p", "p1", 0), ("p", "p2", 150), ("n", "n1", 300), ("p", "p3", 450)],
    "a compute DAT here and there": [("p", "p1", 0), ("g", "g1", 150), ("p", "p2", 300)],
    "eight pixel shaders": [("p", f"p{i}", 150 * (i - 1)) for i in range(1, 9)],
}

_STEP = re.compile(
    r"'(?P<one>[^']+)' (?P<by>\d+) to the right of '(?P<left>[^']+)'"
    r"|the row \((?P<row>[^)]+)\) each (?P<each>\d+) to the right of the one before"
    r"|every operator to the right of '(?P<last>[^']+)' (?P<on>\d+) further right")


def follow(at: dict, said: str) -> dict:
    """Where the operators ``at`` {name: x} stand for somebody who does what the overlap advice
    ``said`` says, word by word and in its order. Words this does not know fail."""
    at = dict(at)
    (steps,) = re.findall(r"What clears them[^:]*: (.*?); or another row\.", said)
    rest = _STEP.sub("", steps).replace(", ", "")
    assert not rest, rest
    for m in _STEP.finditer(steps):
        if m["one"]:
            at[m["one"]] = at[m["left"]] + int(m["by"])
        elif m["row"]:
            row = re.findall(r"'([^']+)'", m["row"])
            if "..." in m["row"]:
                names = sorted(at, key=at.get)
                row = names[names.index(row[0]):names.index(row[-1]) + 1]
                assert f": {len(row)} operators in the order they stand" in m["row"]
            for left, right in zip(row, row[1:]):
                at[right] = at[left] + int(m["each"])
        else:
            x = at[m["last"]]
            at = {n: v + int(m["on"]) if v > x else v for n, v in at.items()}
    return at


def moved(tiles_: dict, at: dict) -> dict:
    """The tiles with their operators at ``at``; a docked DAT goes with its operator."""
    return {n: (t[0] + at[t[4] or n] - tiles_[t[4] or n][0], *t[1:]) for n, t in tiles_.items()}
