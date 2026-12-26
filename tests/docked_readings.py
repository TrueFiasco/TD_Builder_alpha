"""The ten operators with two or more docked DATs, as TouchDesigner 2025.33550 gave them back
on 26 December 2026 (ticket 337), and stand-ins for them. Shared by the tests of the offline
build (``engine/test_docked_dats_placed.py``) and of the live side
(``unit/test_docked_dats_one_rule.py``)."""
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
