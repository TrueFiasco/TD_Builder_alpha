"""Where the docked DATs of an operator go (ticket 337, MCP API 1.28.0).

The rule of the offline build, ``MCP/engine/core/node_layout.py`` (``dock_rank``,
``docked_places``), in a copy of its own: the engine cannot be imported inside
TouchDesigner. ``tests/unit/test_docked_dats_one_rule.py`` holds the two to each other for
every operator that docks a DAT.

``op.docked`` is no order to go by: a built file and an operator made live give it
differently. So the DATs are ordered by what they are. ``nodeY`` is the lower edge of a
tile, and the DATs docked to a component made in TouchDesigner are 160 x 130 like the
component, so the drop and the step are read from each DAT's own tile.

No ``td`` import: the operators come from the caller, and an attribute that cannot be read
counts as TouchDesigner's usual one.
"""

import re

from utils.glsl import unused_shader_pars

TILE_W, TILE_H = 130, 90
DOCK_GAP = 30
DOCK_KINDS = {"DAT:text": 0, "DAT:table": 2, "DAT:info": 3, "CHOP:info": 4}
DOCK_STAGES = ("vdat", "vertexdat", "pdat", "pixeldat", "gdat", "computedat",
               "ptcomputedat", "vertcomputedat", "primcomputedat")


def dock_rank(kind, link, hidden, in_use, name) -> tuple:
    """The engine's ``node_layout.dock_rank``: the shader that runs, the shown ones, the
    hidden ones; text first, Info DAT last."""
    stage = DOCK_STAGES.index(link) if link in DOCK_STAGES else len(DOCK_STAGES)
    return not in_use, bool(hidden), DOCK_KINDS.get(kind, 1), stage, str(name)


def docked_places(host_position, sizes) -> list:
    """The engine's ``node_layout.docked_places``: one row, ``DOCK_GAP`` free above each
    DAT and between them."""
    x, y = host_position
    out = []
    for w, h in sizes:
        out.append([x, y - h - DOCK_GAP])
        x += w + DOCK_GAP
    return out


def _read(op, name, default):
    try:
        value = getattr(op, name)
    except Exception:  # noqa: BLE001 - an operator that cannot say it
        return default
    return default if value is None else value


def _kind(child) -> str:
    """``textDAT`` as the engine writes it: ``DAT:text``."""
    found = re.fullmatch(r"(.+?)(TOP|CHOP|SOP|DAT|MAT|COMP|POP)", str(_read(child, "OPType", "")))
    return f"{found.group(2)}:{found.group(1)}" if found else ""


def _links(host) -> dict:
    """{path of a DAT: the shader parameter of ``host`` that names it}."""
    pars, out = _read(host, "par", None), {}
    for name in DOCK_STAGES:
        try:
            dat = getattr(pars, name).eval()
            out.setdefault(str(dat.path), name)
        except Exception:  # noqa: BLE001 - no such parameter, or it names nothing
            continue
    return out


def shown(child) -> bool:
    """The network editor shows this docked DAT."""
    return bool(_read(child, "showDocked", True))


def size(child) -> tuple:
    """(width, height) of its tile; a plain one where it cannot be read."""
    got = []
    for name, usual in (("nodeWidth", TILE_W), ("nodeHeight", TILE_H)):
        value = _read(child, name, usual)
        got.append(value if isinstance(value, (int, float)) and value > 0 else usual)
    return tuple(got)


def in_order(host) -> list:
    """The docked operators of ``host`` in the order they are placed."""
    children = list(_read(host, "docked", ()))
    if len(children) < 2:
        return children
    links = _links(host)
    # Only an operator with two kinds of stage has a shader that does not run.
    try:
        not_run = unused_shader_pars(host)
    except Exception:  # noqa: BLE001
        not_run = []

    def rank(child):
        link = links.get(str(_read(child, "path", "")))
        return dock_rank(_kind(child), link, not shown(child),
                         bool(not_run and link and link not in not_run), _read(child, "name", ""))

    return sorted(children, key=rank)


def place(host, x, y):
    """Position an operator AND its docked DATs as a group: the DATs in one row under it, the
    one a person edits first. TouchDesigner has no group move of its own."""
    children = in_order(host)
    host.nodeX, host.nodeY = x, y
    for child, (cx, cy) in zip(children, docked_places((x, y), [size(c) for c in children])):
        child.nodeX, child.nodeY = cx, cy
    return host


def places(host) -> list:
    """What ``create_td_node`` answers about the docked DATs: each with the place and the
    size read back, in the order they are placed."""
    return [{"name": str(_read(c, "name", "")), "type": str(_read(c, "OPType", "")),
             "nodeX": _read(c, "nodeX", None), "nodeY": _read(c, "nodeY", None),
             "w": size(c)[0], "h": size(c)[1], "shown": shown(c)} for c in in_order(host)]
