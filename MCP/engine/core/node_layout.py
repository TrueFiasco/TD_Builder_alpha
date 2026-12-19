"""Where the offline builder puts each node, and which nodes would sit on top of each other.

The builder (``toe_builder_bridge.py``, ``tox_builder.py``) takes every placement number
from this module: the tile sizes it writes, the row an operator with no position goes in,
the place a container with no position goes, and where the helper DATs it docks under an
operator go. td_validate reads the same numbers to say, before a build, which nodes would
overlap (ticket 17). The build reports the same thing from the tiles it really wrote.

Measured on TouchDesigner 2025.33070 (ticket 18): a node tile is 130 wide and 90 high; the
docked helper DATs sit 120 below their operator, 160 apart, so two GLSL TOPs 150 apart get
helper DATs that overlap by 120 x 90.

Overlaps are ADVICE: they never fail validation and never stop a build. With no overlap
nothing is said, so an answer for a tidy design is the same as it was before this check.
"""
import math
import re
from typing import Callable, Dict, List, Optional, Tuple

# The tile the builder writes for an operator, a docked DAT and a component placeholder.
TILE_W, TILE_H = 130, 90
# The tile the builder writes for a container (a design container, or a COMP with children).
COMP_TILE_W, COMP_TILE_H = 200, 150
# An operator with no position goes in one row: its place in its list times this.
ROW_STEP = 150
# A container with no position goes here (so several of them stack).
CONTAINER_HOME = (0, 0)
# Docked helper DATs: this far below their operator, this far apart, in the order the
# docked_dats KB lists them (slot 0 straight under the operator).
DOCK_DROP = 120
DOCK_STEP = 160
# The slot of the Info DAT the builder adds to a GLSL op that has no docked_dats entry.
INFO_FALLBACK_SLOT = 1

# How many overlapping groups one advisory names, and how many names a big group shows.
_MOST_GROUPS = 5
_MOST_NAMES = 3


def row_position(idx: int) -> list:
    """Where an operator with no position goes: its place in its list, in one row."""
    return [idx * ROW_STEP, 0]


def docked_position(host_position, slot: int) -> list:
    """Where the builder puts docked helper number ``slot`` of an operator at ``host_position``."""
    x, y = host_position or [0, 0]
    return [x + DOCK_STEP * slot, y - DOCK_DROP]


def read_position(op: dict, default) -> Tuple[list, bool]:
    """([x, y] of a node, whether its position was readable). A design may write [x, y],
    {"x", "y"}, or the {"tile": [x, y, ...]} that td_convert gives; no position, or one
    that is not [x, y], takes ``default`` (the builder warns about the second)."""
    pos = op.get("position")
    if pos is None:
        return list(default), True
    if isinstance(pos, dict):
        got = pos.get("tile") if "tile" in pos else [pos.get("x"), pos.get("y")]
        if got is None:         # td_convert's {"tile": null, "viewport": ...}
            return list(default), True
    else:
        got = pos
    if isinstance(got, (list, tuple)):
        try:                       # "100" is a number somebody quoted
            got = [float(v) if isinstance(v, str) else v for v in got]
            got = [int(v) if isinstance(v, float) and v.is_integer() else v for v in got]
        except ValueError:
            pass
    if isinstance(got, (list, tuple)) and len(got) >= 2 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            for v in got[:2]):
        return list(got[:2]), True
    return list(default), False


# --------------------------------------------------------------------------------------
# A placement: {scope: {name: (x, y, w, h, docked_to or None)}}, nodes in the order they
# were placed. ``scope`` is the container's path below the root ("" = the top level).
# --------------------------------------------------------------------------------------

Tile = Tuple[float, float, float, float, Optional[str]]


def _alnum(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _specs_for(op_type: str, docked_specs: dict):
    """The docked_dats entry of ``FAMILY:type``, read the way the builder grounds a type
    (family in capitals, type by its letters and digits)."""
    if not op_type or not docked_specs:
        return None
    if op_type in docked_specs:
        return docked_specs[op_type]
    fam, _, short = op_type.partition(":")
    want = (fam.upper(), _alnum(short))
    for key, specs in docked_specs.items():
        kf, _, ks = key.partition(":")
        if (kf.upper(), _alnum(ks)) == want:
            return specs
    return None


def _sets_param(op: dict, param: str) -> bool:
    """The design gives ``param`` a value (the builder then docks no helper for it)."""
    for key in ("params", "parameters", "expressions"):
        got = op.get(key)
        if isinstance(got, dict) and got.get(param):
            return True
    return False


def design_layout(design: dict, type_of: Callable[[dict], str],
                  docked_specs: Optional[dict] = None) -> Dict[str, Dict[str, Tile]]:
    """Every tile the .toe builder will write for ``design``, by scope, docked helpers
    included. ``type_of(node)`` gives a node's "FAMILY:type"; ``docked_specs`` is the
    docked_dats KB (KB/docked_dats.json), keyed by "FAMILY:type"."""
    from . import wires as _wires
    docked_specs = docked_specs or {}
    placed: Dict[str, Dict[str, Tile]] = {}

    def put(scope, name, pos, size, dock=None):
        placed.setdefault(scope, {})[str(name)] = (pos[0], pos[1], size[0], size[1], dock)

    def child_scope(scope, name):
        return f"{scope}/{name}" if scope else str(name)

    def container(node, scope):
        name = node.get("name", "container")
        pos, _ = read_position(node, CONTAINER_HOME)
        if node.get("palette"):
            put(scope, name, pos, (TILE_W, TILE_H))
            return
        put(scope, name, pos, (COMP_TILE_W, COMP_TILE_H))
        inner = child_scope(scope, name)
        ops, _, nested = _wires.scope_parts(node)
        for idx, op in enumerate(ops):
            if isinstance(op, dict):
                operator(op, inner, idx)
        for n in nested:
            if isinstance(n, dict):
                container(n, inner)

    def operator(op, scope, idx):
        name = op.get("name", f"op{idx}")
        pos, _ = read_position(op, row_position(idx))
        if _wires.is_comp_with_children(op):
            container(op, scope)
            return
        if op.get("palette"):
            put(scope, name, pos, (TILE_W, TILE_H))
            return
        op_type = type_of(op) or ""
        if (op.get("external_tox") or op.get("externaltox")) and \
                str(op.get("family") or "").upper() != "COMP":
            put(scope, name, pos, (TILE_W, TILE_H))
            return                              # written as a base COMP
        docks(op, name, op_type, scope, pos)
        put(scope, name, pos, (TILE_W, TILE_H))  # the builder writes the operator after them

    def docks(op, name, op_type, scope, pos):
        here = placed.setdefault(scope, {})
        specs = _specs_for(op_type, docked_specs)
        if specs:
            for slot, spec in enumerate(specs):
                child = f"{name}{spec.get('suffix', '')}"
                if child in here:
                    continue                    # the design wrote that DAT itself
                hp = spec.get("host_param")
                if hp and _sets_param(op, hp):
                    continue                    # the design points the operator elsewhere
                put(scope, child, docked_position(pos, slot), (TILE_W, TILE_H), str(name))
        elif "glsl" in op_type.lower():
            child = f"{name}_info"
            if child not in here:
                put(scope, child, docked_position(pos, INFO_FALLBACK_SLOT),
                    (TILE_W, TILE_H), str(name))

    if not isinstance(design, dict):
        return placed
    design = design.get("network_design", design) if isinstance(
        design.get("network_design"), dict) else design
    for c in design.get("containers") or []:
        if isinstance(c, dict):
            container(c, "")
    for idx, op in enumerate(design.get("operators") or []):
        if isinstance(op, dict):
            operator(op, "", idx)
    return placed


# --------------------------------------------------------------------------------------
# Overlaps
# --------------------------------------------------------------------------------------

def _overlap(a: Tile, b: Tile) -> bool:
    return (min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > 0
            and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > 0)


def overlap_groups(tiles: Dict[str, Tile]) -> List[List[str]]:
    """Nodes whose tiles share any area, as groups (a group holds every node joined to
    another by an overlap), in placing order. Touching edges are not an overlap."""
    names = list(tiles)
    order = {n: i for i, n in enumerate(names)}
    parent = list(range(len(names)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[max(ri, rj)] = min(ri, rj)

    # Nodes on the very same tile are joined at once (the "all at 0, 0" case stays linear).
    same: Dict[tuple, int] = {}
    distinct = []
    for i, n in enumerate(names):
        key = tuple(tiles[n][:4])
        if key in same:
            join(same[key], i)
        else:
            same[key] = i
            distinct.append(i)
    # Distinct tiles: sweep along x, comparing only tiles that can still reach.
    distinct.sort(key=lambda i: tiles[names[i]][0])
    for a_pos, i in enumerate(distinct):
        a = tiles[names[i]]
        for j in distinct[a_pos + 1:]:
            b = tiles[names[j]]
            if b[0] >= a[0] + a[2]:
                break
            if a[2] > 0 and a[3] > 0 and b[2] > 0 and b[3] > 0 and _overlap(a, b):
                join(i, j)
    groups: Dict[int, List[str]] = {}
    for i, n in enumerate(names):
        groups.setdefault(find(i), []).append(n)
    found = [g for g in groups.values() if len(g) > 1]
    found.sort(key=lambda g: order[g[0]])
    return found


def _num(v) -> str:
    return str(int(v)) if float(v).is_integer() else str(v)


def _named(name: str, tile: Tile) -> str:
    return f"'{name}' (docked to {tile[4]})" if tile[4] else f"'{name}'"


def overlap_advisories(placed: Dict[str, Dict[str, Tile]]) -> List[str]:
    """One line per container with overlapping nodes; none when nothing overlaps."""
    lines = []
    for scope, tiles in placed.items():
        groups = overlap_groups(tiles)
        if not groups:
            continue
        parts = []
        for g in groups[:_MOST_GROUPS]:
            if len(g) == 2:
                parts.append(f"{_named(g[0], tiles[g[0]])} and {_named(g[1], tiles[g[1]])}")
            else:
                first = tiles[g[0]]
                shown = ", ".join(f"'{n}'" for n in g[:_MOST_NAMES])
                more = f" and {len(g) - _MOST_NAMES} more" if len(g) > _MOST_NAMES else ""
                parts.append(f"{len(g)} nodes around ({_num(first[0])}, {_num(first[1])}): "
                             f"{shown}{more}")
        if len(groups) > _MOST_GROUPS:
            parts.append(f"and {len(groups) - _MOST_GROUPS} more")
        where = f"in '{scope}'" if scope else "at the top level"
        docked = any(tiles[n][4] for g in groups for n in g)
        hint = (f"Docked DATs sit {DOCK_DROP} below their operator, {DOCK_STEP} apart: leave "
                f"{DOCK_STEP} across per docked DAT before the next operator, or use another row."
                if docked else
                f"A tile is {TILE_W} x {TILE_H}; nodes with no position go in one row "
                f"{ROW_STEP} apart and containers at [{CONTAINER_HOME[0]}, {CONTAINER_HOME[1]}]: "
                f"give each its own \"position\".")
        count = f"{len(groups)} overlap{'s' if len(groups) != 1 else ''}"
        lines.append(f"Advisory, the build goes ahead: nodes would sit on top of each other "
                     f"{where} ({count}): {'; '.join(parts)}. {hint}")
    return lines


def design_layout_findings(design: dict, type_of: Callable[[dict], str],
                           docked_specs: Optional[dict] = None) -> List[str]:
    """td_validate's overlap advisories for a builder design (empty when nothing overlaps).
    Advice only: a design this cannot read is left to the other checks, never refused here."""
    try:
        return overlap_advisories(design_layout(design, type_of, docked_specs))
    except Exception:  # noqa: BLE001 -- an advisory must never break validation
        return []


# --------------------------------------------------------------------------------------
# What the builder really wrote
# --------------------------------------------------------------------------------------

def tile_from_node_file(content: str) -> Optional[Tile]:
    """(x, y, w, h, docked_to) from the text of a .n file the builder writes, or None."""
    tile = dock = None
    for line in content.splitlines():
        if line.startswith("tile ") and tile is None:
            bits = line.split()
            try:
                tile = tuple(float(v) for v in bits[1:5])
            except ValueError:
                return None
        elif line.startswith("dock "):
            dock = line[5:].strip() or None
    if tile is None or len(tile) != 4:
        return None
    return (*[int(v) if v.is_integer() else v for v in tile], dock)


def load_docked_specs(path=None) -> dict:
    """KB/docked_dats.json (cached), or {} when it cannot be read (no helpers counted)."""
    global _DOCKED_CACHE
    if path is None and _DOCKED_CACHE is not None:
        return _DOCKED_CACHE
    import json
    try:
        where = path
        if where is None:
            from paths import KB_DOCKED_DATS as where  # lazy: no import-time repo dependency
        with open(where, "r", encoding="utf-8") as f:
            got = json.load(f)
    except Exception:
        got = {}
    got = got if isinstance(got, dict) else {}
    if path is None:
        _DOCKED_CACHE = got
    return got


_DOCKED_CACHE = None
