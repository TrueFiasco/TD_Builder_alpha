"""Where the offline builder puts each node, and which nodes would sit on top of each other.

The builder (``toe_builder_bridge.py``, ``tox_builder.py``) takes every placement number
from this module: the tile sizes it writes, where a node with no position goes, and where
the helper DATs it docks under an operator go. td_validate reads the same numbers to say,
before a build, which nodes would overlap (ticket 17). The build reports the same thing from
the tiles it really wrote.

A node with no position is placed for you (ticket 19, ``auto_positions``): data flows left
to right in columns by signal flow (longest wiring path from the sources), each branch gets
its own row, an operator with docked helper DATs gets room for them, nodes with no wires
share one row below, and everything in a container is laid out by the same rules. A
position the design gives is never changed; nodes placed for you go below the ones it gives.
The builder and td_validate both read the result from ``auto_positions``, so they agree.

Measured on TouchDesigner 2025.33070 (ticket 18): a node tile is 130 wide and 90 high; the
docked helper DATs sit 120 below their operator, 160 apart, so two GLSL TOPs 150 apart get
helper DATs that overlap by 120 x 90.

Overlaps are ADVICE: they never fail validation and never stop a build. With no overlap
nothing is said, so an answer for a tidy design is the same as it was before this check.
"""
import heapq
import math
import re
from typing import Callable, Dict, List, Optional, Tuple

# The tile the builder writes for an operator, a docked DAT and a component placeholder.
TILE_W, TILE_H = 130, 90
# The tile the builder writes for a container (a design container, or a COMP with children).
COMP_TILE_W, COMP_TILE_H = 200, 150
# Columns of nodes placed for you start this far apart (a plain 130-wide tile plus 20).
ROW_STEP = 150
# Fallback place of a container the layout did not see (a direct builder call).
CONTAINER_HOME = (0, 0)
# The space between two columns, and between the bottom of one row and the top of the
# next (so plain rows are ROW_STEP apart, the same step as plain columns).
COL_GAP = ROW_STEP - TILE_W
ROW_GAP = ROW_STEP - TILE_H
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
    """Fallback place of an operator the layout did not see (a direct builder call): its
    place in its list, in one row. ``auto_positions`` places every node of a design."""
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


# --------------------------------------------------------------------------------------
# Automatic layout (ticket 19): where a node with no position goes
# --------------------------------------------------------------------------------------

_FAMILIES = ("TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP")
_SOURCE_KEYS = ("from", "source")
_TARGET_KEYS = ("to", "target")


def given_position(node) -> Optional[list]:
    """[x, y] the design gives a node, or None when it gives none it can be read as (such a
    node is placed for you)."""
    if not isinstance(node, dict) or node.get("position") is None:
        return None
    got, readable = read_position(node, (None, None))
    if not readable or got[0] is None:
        return None
    return got


def type_key(node: dict) -> str:
    """"FAMILY:type" of a design node, read the way td_validate and the builder read it:
    an explicit family (any case), the "TOP:glsl" colon form, or the "glslTOP" form."""
    family = str(node.get("family") or "").strip()
    kind = str(node.get("type") or "").strip()
    if ":" in kind:
        pre, post = kind.split(":", 1)
        if not family or pre.strip().upper() == family.upper():
            family, kind = pre.strip(), post.strip()
    for fam in _FAMILIES:
        if kind.endswith(fam) and len(kind) > len(fam) and family.upper() in ("", fam):
            family, kind = fam, kind[:-len(fam)].strip()
            break
    return f"{family.upper()}:{kind}"


def docked_slots(op: dict, op_type: str, docked_specs: dict) -> List[int]:
    """The slots the builder docks helper DATs in for ``op`` (a design that points the
    operator at its own DAT gets no helper for that role)."""
    specs = _specs_for(op_type, docked_specs)
    if specs:
        return [slot for slot, spec in enumerate(specs)
                if not (spec.get("host_param") and _sets_param(op, spec.get("host_param")))]
    if "glsl" in op_type.lower():
        return [INFO_FALLBACK_SLOT]
    return []


def _footprint(node: dict, as_container: bool, docked_specs: dict):
    """(tile width, tile height, the last docked slot or -1) of a node."""
    if node.get("palette"):
        return TILE_W, TILE_H, -1
    if as_container:
        return COMP_TILE_W, COMP_TILE_H, -1
    if (node.get("external_tox") or node.get("externaltox")) and \
            str(node.get("family") or "").upper() != "COMP":
        return TILE_W, TILE_H, -1
    slots = docked_slots(node, type_key(node), docked_specs)
    return TILE_W, TILE_H, (max(slots) if slots else -1)


def _advance(w, last_slot) -> float:
    """How far the next column starts after a node: its tile and a gap, and when it has
    docked helpers, DOCK_STEP per helper slot (the helpers' row is that wide)."""
    step = max(ROW_STEP, w + COL_GAP)
    if last_slot >= 0:
        step = max(step, DOCK_STEP * (last_slot + 1))
    return step


def _endpoint(value, scope: tuple, local: set) -> Optional[tuple]:
    """A wire end as a path from the top: a bare name is a node of this scope; a path whose
    first part names a node here goes into that node; any other path is from the top."""
    if not isinstance(value, str):
        return None
    parts = [p for p in value.strip().strip("/").split("/") if p and p != "."]
    if not parts or ".." in parts:
        return None
    if parts[0] in local:
        return scope + tuple(parts)
    if parts[0] == "project1" and len(parts) > 1:
        parts = parts[1:]
    return tuple(parts)


def _first(d: dict, keys):
    for k in keys:
        if d.get(k) is not None:
            return d.get(k)
    return None


def _ordered_nodes(ops, nested):
    """(name, node, is_container) of a scope in builder order: operators, then containers."""
    from . import wires as _wires
    out = []
    for idx, op in enumerate(ops):
        if isinstance(op, dict):
            out.append((str(op.get("name", f"op{idx}")), op, _wires.is_comp_with_children(op)))
    for c in nested:
        if isinstance(c, dict):
            out.append((str(c.get("name", "container")), c, not c.get("palette")))
    return out


def auto_positions(design: dict, docked_specs: Optional[dict] = None
                   ) -> Dict[str, Dict[str, list]]:
    """{scope: {name: [x, y]}} for every node of ``design`` that has no position. Scopes are
    as in ``design_layout`` ("" = the top level, "outer/inner" below it). Deterministic: the
    same design always gives the same places, by wiring and list order only."""
    from . import wires as _wires
    docked_specs = docked_specs or {}
    if not isinstance(design, dict):
        return {}
    if isinstance(design.get("network_design"), dict):
        design = design["network_design"]
    scopes: Dict[tuple, list] = {}          # scope -> [(name, node, is_container)]
    edges: Dict[tuple, list] = {}           # scope -> [(from name, to name)]
    raw: List[Tuple[tuple, tuple]] = []

    def wire(a, b):
        if a and b:
            raw.append((a, b))

    def walk(ops, conns, nested, scope):
        nodes = _ordered_nodes(ops if isinstance(ops, list) else [],
                               nested if isinstance(nested, list) else [])
        scopes[scope] = nodes
        local = {n for n, _, _ in nodes}
        for conn in conns if isinstance(conns, list) else []:
            if isinstance(conn, dict):
                wire(_endpoint(_first(conn, _SOURCE_KEYS), scope, local),
                     _endpoint(_first(conn, _TARGET_KEYS), scope, local))
        for name, node, is_container in nodes:
            items = node.get("inputs")
            for item in items if isinstance(items, list) else []:
                src = item if isinstance(item, str) else (
                    _first(item, ("src",) + _SOURCE_KEYS) if isinstance(item, dict) else None)
                wire(_endpoint(src, scope, local), scope + (name,))
            if is_container:
                inner_ops, inner_conns, inner_nested = _wires.scope_parts(node)
                walk(inner_ops, inner_conns, inner_nested, scope + (name,))

    walk(design.get("operators") or [], design.get("connections") or [],
         design.get("containers") or [], ())
    for a, b in raw:
        k = 0
        while k < len(a) and k < len(b) and a[k] == b[k]:
            k += 1
        if k < len(a) and k < len(b) and a[:k] in scopes:
            edges.setdefault(a[:k], []).append((a[k], b[k]))

    out: Dict[str, Dict[str, list]] = {}
    for scope, nodes in scopes.items():
        placed = _place_scope(nodes, edges.get(scope, []), docked_specs)
        if placed:
            out["/".join(scope)] = placed
    return out


def _place_scope(nodes, edges, docked_specs) -> Dict[str, list]:
    """Places for the nodes of one scope that have no position."""
    fixed, autos, size = [], [], {}
    for name, node, is_container in nodes:
        if name in size:
            continue                              # a second node of the same name
        size[name] = _footprint(node, is_container, docked_specs)
        pos = given_position(node)
        if pos is None:
            autos.append(name)
        else:
            fixed.append((name, pos))
    if not autos:
        return {}
    order = {n: i for i, n in enumerate(autos)}
    succ: Dict[str, list] = {n: [] for n in autos}
    indeg = {n: 0 for n in autos}
    for a, b in edges:
        if a in order and b in order and a != b and b not in succ[a]:
            succ[a].append(b)
            indeg[b] += 1
    for n in autos:
        succ[n].sort(key=order.get)

    # Feedback loops: walk from the sources first, and drop each wire that closes a loop.
    dag: Dict[str, list] = {n: [] for n in autos}
    state: Dict[str, int] = {}
    for root in [n for n in autos if indeg[n] == 0] + autos:
        if root in state:
            continue
        state[root] = 1
        stack = [(root, iter(succ[root]))]
        while stack:
            u, it = stack[-1]
            for v in it:
                seen = state.get(v, 0)
                if seen == 1:
                    continue                      # closes a loop
                dag[u].append(v)
                if seen == 0:
                    state[v] = 1
                    stack.append((v, iter(succ[v])))
                    break
            else:
                state[u] = 2
                stack.pop()

    # Columns: the longest wiring path from a source.
    into = {n: 0 for n in autos}
    for u in autos:
        for v in dag[u]:
            into[v] += 1
    has_input = {n for n in autos if into[n]}
    rank = {n: 0 for n in autos}
    ready = [(order[n], n) for n in autos if into[n] == 0]
    heapq.heapify(ready)
    while ready:
        _, u = heapq.heappop(ready)
        for v in dag[u]:
            rank[v] = max(rank[v], rank[u] + 1)
            into[v] -= 1
            if into[v] == 0:
                heapq.heappush(ready, (order[v], v))

    # Rows: a node continues the row of its first input; each further branch gets a new
    # row, next to the row it branches from. Nodes with no wires share one row below.
    wired = {n for n in autos if dag[n]} | {v for n in autos for v in dag[n]}
    lane: Dict[str, int] = {}
    passed = set()
    lanes = 0
    for root in autos:
        if root in lane or root not in wired or root in has_input:
            continue
        lane[root] = lanes
        lanes += 1
        stack = [(root, iter(dag[root]))]
        while stack:
            u, it = stack[-1]
            for v in it:
                if v in lane:
                    continue
                if u in passed:
                    lane[v] = lanes
                    lanes += 1
                else:
                    lane[v] = lane[u]
                    passed.add(u)
                stack.append((v, iter(dag[v])))
                break
            else:
                stack.pop()

    def adv(n):
        w, _, last = size[n]
        return _advance(w, last)

    col_x: Dict[int, float] = {}
    x = 0
    for c in range(max((rank[n] for n in lane), default=-1) + 1):
        col_x[c] = x
        x += max((adv(n) for n in lane if rank[n] == c), default=ROW_STEP)
    rows: List[List[str]] = [[] for _ in range(lanes)]
    for n in autos:
        if n in lane:
            rows[lane[n]].append(n)
    loose = [n for n in autos if n not in lane]
    if loose:
        rows.append(loose)

    placed: Dict[str, list] = {}
    y = None
    below = 0
    for i, row in enumerate(rows):
        top = max(size[n][1] for n in row)
        y = 0 if y is None else y - below - ROW_GAP - top
        below = DOCK_DROP if any(size[n][2] >= 0 for n in row) else 0
        if i < lanes:
            for n in row:
                placed[n] = [col_x[rank[n]], y]
        else:
            x = 0
            for n in row:
                placed[n] = [x, y]
                x += adv(n)

    if fixed:                                     # below every node the design placed
        left = min(p[0] for _, p in fixed)
        low = min(p[1] - (DOCK_DROP if size[n][2] >= 0 else 0) for n, p in fixed)
        high = max(p[1] + size[n][1] for n, p in placed.items())
        dx, dy = left, low - ROW_GAP - high
        placed = {n: [_tidy(p[0] + dx), _tidy(p[1] + dy)] for n, p in placed.items()}
    return placed


def _tidy(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def with_parent_groups(network: dict) -> dict:
    """The .tox builder's ``"parent": "geo1"`` form as containers: each named parent holds
    the operators that name it (and the wires between them), so ``auto_positions`` lays
    them out inside it. A network without the form comes back as it is."""
    ops = network.get("operators") or []
    groups: Dict[str, list] = {}
    root = []
    for op in ops if isinstance(ops, list) else []:
        parent = op.get("parent") if isinstance(op, dict) else None
        if parent:
            groups.setdefault(str(parent).lstrip("/").split("/")[-1], []).append(op)
        else:
            root.append(op)
    if not groups:
        return network
    conns = [c for c in network.get("connections") or [] if isinstance(c, dict)]

    def inside(members):
        names = {str(m.get("name")) for m in members}
        return [c for c in conns if str(_first(c, _SOURCE_KEYS)) in names
                and str(_first(c, _TARGET_KEYS)) in names]

    out_ops, seen = [], set()
    for op in root:
        name = str(op.get("name")) if isinstance(op, dict) else None
        if name in groups:
            seen.add(name)
            op = dict(op, family="COMP", type=op.get("type") or "base",
                      operators=groups[name], connections=inside(groups[name]))
            op.pop("network", None)
            op.pop("children", None)
        out_ops.append(op)
    extra = [{"name": p, "operators": m, "connections": inside(m)}
             for p, m in groups.items() if p not in seen]
    return dict(network, operators=out_ops,
                containers=list(network.get("containers") or []) + extra)


def design_layout(design: dict, type_of: Callable[[dict], str],
                  docked_specs: Optional[dict] = None) -> Dict[str, Dict[str, Tile]]:
    """Every tile the .toe builder will write for ``design``, by scope, docked helpers
    included, nodes with no position where ``auto_positions`` puts them. ``type_of(node)`` gives a node's "FAMILY:type"; ``docked_specs`` is the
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
        pos, _ = read_position(node, auto.get(scope, {}).get(str(name), CONTAINER_HOME))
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
        pos, _ = read_position(op, auto.get(scope, {}).get(str(name), row_position(idx)))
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
    auto = auto_positions(design, docked_specs)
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
                f"A tile is {TILE_W} x {TILE_H} ({COMP_TILE_W} x {COMP_TILE_H} for a container): "
                f"give each its own \"position\", or leave \"position\" out and the builder "
                f"places the node for you.")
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
