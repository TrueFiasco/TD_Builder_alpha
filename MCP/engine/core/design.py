"""One reading of a builder design: the nodes td_validate checks are the nodes the build writes.

A design is what td_validate checks and td_build_project builds: operators, containers and
wires as JSON. One node can be spelled several ways, and every part of the product that
walks a design has to read the spellings the same way, or td_validate checks a node the
build never writes and misses one it does. This module is that one reading; the builder
(``toe_builder_bridge.py``, ``tox_builder.py``), td_validate (``format_converter.py``) and
the rule modules they share (``wires``, ``node_layout``, ``item_lists``, ``custom_pars``,
``glsl_uniforms``) ask it instead of reading the design's keys themselves.

The spellings, and the rule for each:

  the children of a node                                              ``children``
      ``"operators"``, else ``"network": {"operators": ...}``, else ``"children"``: the
      first of the three that holds anything, never two of them together. Its wires and
      its nested containers likewise (``"connections"`` / ``"containers"``, on the node or
      under ``"network"``).
  a component with children                               ``is_comp_with_children``
      an operator that is a component (``is_comp_type``: the token the builder writes
      for it is ``COMP:...``, however the design spells the type) and lists children is
      written as a container, with those children inside it; an ``external_tox``
      placeholder is not.
  the ``"parent"`` form                                           ``parent_groups``
      a top-level operator that names a ``"parent"`` sits inside that parent in a
      ``.tox`` build (the parent is the operator of that name, or a container made up
      for it). The ``.toe`` builder does not read ``"parent"``.
  the parameters of a node                                        ``merged_params``
      ``"params"``, ``"parameters"`` over it, then the node's own ``"expressions"`` and
      the expressions listed apart from it (``listed_expressions``: a list at design
      level or on a container). An expression is kept beside the constant value of
      the same name.
  the operator's token                                                    ``token``
      ``core/op_types.resolve``: the first line of the node's ``.n`` file.
  a component's connectors                                        ``connector_key``
      its In ops and its Out ops in TouchDesigner's order: the constant ``connectorder``
      parameter (of the merged parameters), then the name in natural order.

``read(design)`` does all of it once and gives the nodes as a tree, in the order the
builder writes them (``Design.walk``). Nothing here writes to the design: a parameter set
is a copy, and reading or building a design leaves it as it was passed in.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterator, List, Optional, Tuple

from . import op_types as _op_types

# The container the top level of a design is written in, in a .toe.
PROJECT_ROOT = "project1"

# Type names the builder has always written as a container when the node lists children,
# whatever family the token resolver finds for them ("window" with no family resolves to
# a TOP). Every other spelling of a component is found by its token (``is_comp_type``).
COMP_TYPES = ("container", "panel", "geo", "geometry", "base", "light", "camera",
              "null_comp", "window", "widget", "field", "button", "slider", "list")

# The keys a node's parameters are read from, in the order they are merged.
PARAM_KEYS = ("params", "parameters", "expressions")
# The keys a node's children can be listed under.
CHILD_KEYS = ("operators", "network", "children")


# --------------------------------------------------------------------------------------
# The child rule
# --------------------------------------------------------------------------------------

def network_of(design: dict) -> dict:
    """The design itself, taken out of the ``{"network_design": {...}}`` wrapper some
    callers pass."""
    if isinstance(design, dict) and isinstance(design.get("network_design"), dict):
        return design["network_design"]
    return design


def children(node: dict) -> Tuple[list, list, list]:
    """(operators, connections, nested containers) of a container, as the builder reads
    them: ``"operators"``, else ``"network": {"operators"}``, else ``"children"``."""
    net = node.get("network", {}) or {}
    ops = node.get("operators", []) or net.get("operators", []) or node.get("children", [])
    conns = node.get("connections", []) or net.get("connections", [])
    nested = node.get("containers", []) or net.get("containers", [])
    return ops or [], conns or [], nested or []


def is_comp_type(op) -> bool:
    """The operator is a component: the token the builder writes for it is ``COMP:...``.

    The token resolver (``core/op_types.resolve``) reads every spelling a design can use:
    ``"base"`` with ``"family": "COMP"``, ``"COMP:base"``, ``"baseCOMP"``, ``"basecomp"``,
    an alias such as ``"geometry"``. The names in ``COMP_TYPES`` and a stated family COMP
    count too, whatever token they get. The container the node is written in plays no
    part: the resolver guesses a family from it only for a type nothing else places, and
    never guesses COMP."""
    if not isinstance(op, dict):
        return False
    kind = op.get("type", "null")
    family = op.get("family")
    lowered = str(kind).lower()
    if (lowered in COMP_TYPES or lowered.startswith("comp:")
            or (family and str(family).upper() == "COMP")):
        return True
    try:
        return _op_types.resolve(kind, "", family).startswith("COMP:")
    except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
        return False


def is_comp_with_children(op) -> bool:
    """A component (``is_comp_type``) that lists children of its own: the builder writes
    it as a container, with the children inside it, unless it is an external_tox
    placeholder. An operator that is not a component is written alone, and what it lists
    under a child key is not written."""
    if not isinstance(op, dict):
        return False
    has_children = op.get("children", []) or op.get("operators", []) or op.get("network", {})
    return bool(has_children and not (op.get("external_tox") or op.get("externaltox"))
                and is_comp_type(op))


# --------------------------------------------------------------------------------------
# The "parent" form (the .tox builder)
# --------------------------------------------------------------------------------------

def parent_name(value) -> str:
    """The parent an operator names: the last part of what it writes
    (``"/project1/geo1"`` is ``geo1``)."""
    return str(value).lstrip("/").split("/")[-1]


def uses_parent_form(design) -> bool:
    """A top-level operator of ``design`` names a ``"parent"``: the form only the ``.tox``
    builder reads (it puts the operator inside that parent)."""
    design = network_of(design)
    if not isinstance(design, dict):
        return False
    ops = design.get("operators")
    return isinstance(ops, list) and any(isinstance(op, dict) and op.get("parent") for op in ops)


def parent_groups(network: dict):
    """The top-level operators of a design as the ``.tox`` builder groups them:
    ({parent name: [the operators that name it]}, [the operators that name none],
    {name: operator} of the second list)."""
    parents: Dict[str, list] = {}
    root, named = [], {}
    ops = network.get("operators") or []
    for op in ops if isinstance(ops, list) else []:
        if not isinstance(op, dict):
            continue
        parent = op.get("parent")
        if parent:
            parents.setdefault(parent_name(parent), []).append(op)
        else:
            root.append(op)
            named[op.get("name")] = op
    return parents, root, named


# --------------------------------------------------------------------------------------
# Parameters
# --------------------------------------------------------------------------------------

def merged_params(node: dict, listed: Optional[dict] = None) -> dict:
    """The parameters an operator or container asks for, as a copy: ``params`` (td_convert's
    and td_validate's spelling), ``parameters`` over it, with its own ``expressions``
    ({"sx": "op('null1')['scale']"}) and the ones listed elsewhere in the design
    (``listed``, this node's share of ``listed_expressions``) merged in. An expression is
    kept beside an existing constant value: {"expr": ..., "value": ...}.

    Raises ValueError, with the sentence the build fails with, when one of the keys holds
    something that is not an object of parameter names."""
    out: Dict[str, Any] = {}
    for key in PARAM_KEYS + ("listed",):
        got = listed if key == "listed" else node.get(key)
        if not got or (key == "expressions" and isinstance(got, (list, tuple))):
            continue      # a list was read by listed_expressions
        if not isinstance(got, dict):
            raise ValueError(
                f"'{node.get('name')}': \"{key}\" must be an object of parameter names, e.g. "
                + ('{"tx": "absTime.seconds"}' if key == "expressions" else '{"period": 2}')
                + f"; got {type(got).__name__}.")
        if key not in ("expressions", "listed"):
            out.update(got)
            continue
        for pname, expr in got.items():
            old = out.get(pname, 0)
            # an existing constant value is kept beside the expression
            out[pname] = (dict(old, expr=expr) if isinstance(old, dict)
                          else {"expr": expr, "value": old})
    return out


def listed_expressions(network: dict, roots=(PROJECT_ROOT,)) -> Tuple[Dict[int, dict], List[str]]:
    """Every expression listed apart from its operator, handed to that operator:
    ({id(node): {parameter: expression}}, [one sentence per entry that had no effect]).

    The list may stand at design level or on a container. An entry is what the designer
    expert writes, {"operator": "viz/level1", "param": "opacity", "expression": "..."}, or
    {"parameter": "viz/level1/opacity", "expression": "..."}; at design level an object
    {"viz/level1/opacity": "..."} is read the same. ``roots`` are the names the top level
    may be called in a path (``project1``, the name of the built file). ``merged_params``
    merges a node's share like the node's own ``expressions``."""
    by_node: Dict[int, dict] = {}
    problems: List[str] = []
    at: Dict[str, dict] = {}
    lists = [("", network.get("expressions"))]
    by_parent: Dict[str, list] = {}   # name -> its operators in the flat "parent" form

    def walk(nodes, scope):
        for n in nodes or []:
            if not isinstance(n, dict) or not n.get("name"):
                continue
            parent = str(n.get("parent") or "").strip("/") if not scope else ""
            path = "/".join(p for p in (scope, parent, str(n["name"]).strip("/")) if p)
            at[path] = n
            if parent:
                by_parent.setdefault(str(n["name"]), []).append(n)
            if isinstance(n.get("expressions"), (list, tuple)):
                lists.append((path, n["expressions"]))
            ops, _, nested = children(n)
            walk(list(ops) + list(nested), path)

    walk(list(network.get("operators") or []) + list(network.get("containers") or []), "")

    def find(scope, path):
        segs = [p for p in str(path).split("/") if p]
        whole = "/".join(segs)
        if scope and f"{scope}/{whole}" in at:
            return at[f"{scope}/{whole}"]
        # the full path, with or without the project's own root in front; a list on a
        # container speaks of that container only
        for full in (whole, "/".join(segs[1:]) if segs and segs[0] in roots else ""):
            if full in at and (not scope or f"{full}/".startswith(f"{scope}/")):
                return at[full]
        flat = by_parent.get(whole, []) if not scope else []
        return flat[0] if len(flat) == 1 else None

    for scope, entries in lists:
        if isinstance(entries, dict):      # design level {"viz/level1/opacity": "..."}
            entries = [{"parameter": k, "expression": v} for k, v in entries.items()]
        for e in entries or []:
            node = par = expr = None
            if isinstance(e, dict):
                expr = e.get("expression") or e.get("expr")
                par, path = e.get("param") or e.get("parameter"), e.get("operator") or e.get("op")
                if isinstance(par, str) and not path:
                    path, par = par.rpartition("/")[::2]
                node = find(scope, path) if path else at.get(scope)
            if node is None or not isinstance(par, str) or not par or not isinstance(expr, str):
                problems.append(
                    f"expression {str(e)[:160]} had no effect: "
                    + ("no operator of the design has that path."
                       if isinstance(e, dict) and par and isinstance(expr, str) else
                       "it cannot be read.")
                    + ' Write {"operator": "viz/level1", "param": "opacity", "expression": "..."}.')
                continue
            by_node.setdefault(id(node), {})[par] = expr
    return by_node, problems


# --------------------------------------------------------------------------------------
# The operator token
# --------------------------------------------------------------------------------------

def token(node: dict, container_path: str = PROJECT_ROOT, as_container: bool = False) -> str:
    """The token the builder writes for a node in the container at ``container_path``
    (``core/op_types.resolve``): its ``type`` and ``family``, the type ``"container"`` for
    a node written as a container that gives none, ``"null"`` for an operator that gives
    none. Quiet. Raises what the resolver raises on a type it cannot read (a type that is
    not text); ``Node.token`` gives "" for such a node."""
    return _op_types.resolve(node.get("type", "container" if as_container else "null"),
                             container_path, node.get("family"))


def base_type(node: dict, container_path: str = PROJECT_ROOT) -> str:
    """The part of a node's token after the family (``"in"`` for an In TOP however the
    design spells it), or "" when its type cannot be read."""
    try:
        return token(node, container_path).partition(":")[2]
    except Exception:  # noqa: BLE001 -- a type that is not text
        return ""


# --------------------------------------------------------------------------------------
# Connector order
# --------------------------------------------------------------------------------------

def whole_number(value) -> Tuple[Optional[int], bool]:
    """(number, ok): a whole number 0 or more, as an int, a whole float or a digit string."""
    if value is None:
        return None, True
    if isinstance(value, bool):
        return None, False
    if isinstance(value, int):
        return (value, True) if value >= 0 else (None, False)
    if isinstance(value, float):
        return (int(value), True) if value.is_integer() and value >= 0 else (None, False)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip()), True
    return None, False


def natural_key(name) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(name))]


def connector_key(op: dict, listed: Optional[dict] = None, name=None) -> tuple:
    """Where an In / Out op sits among its component's connectors: its constant
    ``connectorder`` parameter (0 when not set, or set by an expression), then its name
    in natural order. The parameter is read from the merged set (``merged_params``), the
    one the builder writes; ``name`` stands in for a node that gives none."""
    try:
        params = merged_params(op, listed)
    except ValueError:
        params = {}
    order = params.get("connectorder", 0)
    if isinstance(order, dict):
        order = order.get("value", 0) if not (order.get("expr") or order.get("expression")) else 0
    n, ok = whole_number(order)
    if not ok:
        try:
            n = float(order)
        except (TypeError, ValueError):
            n = 0
    return (n or 0, natural_key(op.get("name", "") if name is None else name))


def connectors(component: dict, listed: Optional[Dict[int, dict]] = None):
    """The In ops and the Out ops directly inside a component the design defines, each in
    connector order: ([{"name", "family", "node"}, ...], [...]). An In / Out op is an
    ordinary operator whose token is ``<FAMILY>:in`` / ``<FAMILY>:out``, however the
    design spells its type; a component, a palette or an external .tox inside it is not
    one. ``listed`` is the whole map ``listed_expressions`` gives."""
    name = str(component.get("name", "container"))
    ops = children(component)[0]
    ins, outs = [], []
    for idx, o in enumerate(ops if isinstance(ops, list) else []):
        if (not isinstance(o, dict) or is_comp_with_children(o) or o.get("palette")
                or o.get("external_tox") or o.get("externaltox")):
            continue
        try:
            family, _, base = _op_types.resolve(
                str(o.get("type", "null")), name, o.get("family")).partition(":")
        except Exception:  # noqa: BLE001 -- a type the resolver cannot read is no connector
            continue
        if base in ("in", "out"):
            (ins if base == "in" else outs).append(
                {"name": o.get("name", f"op{idx}"), "family": family, "node": o})

    def key(entry):
        return connector_key(entry["node"], (listed or {}).get(id(entry["node"])),
                             entry["name"])
    return sorted(ins, key=key), sorted(outs, key=key)


# --------------------------------------------------------------------------------------
# The node tree
# --------------------------------------------------------------------------------------

class Node:
    """One node of a design as the builder writes it.

    ``raw``         the design's own object for it (never written to; ``{}`` for a parent
                    container made up for a ``"parent"`` nobody defines)
    ``name``        its name, as text (when it gives none: ``op<index>``, or ``container``
                    for a node the container writer writes)
    ``scope``       the names of the containers above it, below the root: ``()`` at the top
    ``index``       its place in the list it stands in
    ``kind``        ``"operator"`` (listed among operators), ``"container"`` (listed among
                    containers) or ``"parent"`` (made up for the ``"parent"`` form)
    ``holds``       it is written as a container with children inside it
    ``parent_form`` it is a parent some top-level operator names (the ``.tox`` reading)
    ``operators`` / ``containers``   its children, in the order they are written
    ``connections`` the wires listed in it
    """
    __slots__ = ("design", "raw", "name", "scope", "index", "kind", "holds", "parent_form",
                 "operators", "containers", "connections", "_token")

    def __init__(self, design, raw, name, scope, index, kind, holds, parent_form=False):
        self.design = design
        self.raw = raw
        self.name = str(name)
        self.scope = tuple(scope)
        self.index = index
        self.kind = kind
        self.holds = holds
        self.parent_form = parent_form   # a parent some operator names (.tox reading)
        self.operators: List[Node] = []
        self.containers: List[Node] = []
        self.connections: list = []
        self._token = None

    def __repr__(self):
        return f"<Node {self.path} {self.kind}{' +children' if self.holds else ''}>"

    @property
    def path(self) -> str:
        """Its path from the root the design is written in: ``project1/outer/name``."""
        return "/".join((self.design.root,) + self.scope + (self.name,))

    @property
    def rel_path(self) -> str:
        """Its path below the root: ``outer/name``."""
        return "/".join(self.scope + (self.name,))

    @property
    def container_path(self) -> str:
        """The path of the container it is written in."""
        return "/".join((self.design.root,) + self.scope)

    @property
    def is_container(self) -> bool:
        """It is written by the container writer: a design container, an operator that
        is a component with children, or a parent of the ``"parent"`` form."""
        return (self.kind != "operator" or self.parent_form
                or is_comp_with_children(self.raw))

    @property
    def is_palette(self) -> bool:
        return bool(self.raw.get("palette"))

    @property
    def is_external(self) -> bool:
        return bool(self.raw.get("external_tox") or self.raw.get("externaltox"))

    @property
    def listed(self) -> dict:
        """Its share of the expressions listed apart from the nodes."""
        return self.design.listed.get(id(self.raw)) or {}

    @property
    def params(self) -> dict:
        """Its merged parameters (``merged_params``), a fresh copy each time. Raises
        ValueError when a parameter key does not hold an object."""
        return merged_params(self.raw, self.listed)

    def params_or_none(self) -> Optional[dict]:
        """``params``, or None when a parameter key does not hold an object (the build
        refuses such a design; a check that only gives advice skips the node)."""
        try:
            return self.params
        except ValueError:
            return None

    @property
    def token(self) -> str:
        """The token the builder writes for it, or "" when its type cannot be read."""
        if self._token is None:
            try:
                if self.kind == "parent":
                    self._token = "COMP:base"
                elif self.parent_form:     # the .tox builder: a base COMP unless it says
                    self._token = _op_types.resolve(
                        self.raw.get("type", "base"), self.container_path,
                        self.raw.get("family", "COMP"))
                else:
                    self._token = token(self.raw, self.container_path, self.is_container)
            except Exception:  # noqa: BLE001 -- a type that is not text; the build names it
                self._token = ""
        return self._token

    @property
    def family(self) -> str:
        """The family of its token (``"TOP"``), or ""."""
        return self.token.partition(":")[0]

    @property
    def base(self) -> str:
        """Its token without the family (``"glsl"``), or ""."""
        return self.token.partition(":")[2]

    def children(self) -> List["Node"]:
        """Its children in the order they are written: operators, then containers."""
        return self.operators + self.containers

    def walk(self) -> Iterator["Node"]:
        """The node, then everything inside it, in the order the builder writes them."""
        yield self
        for child in self.children():
            yield from child.walk()


class Design:
    """A design read once (``read``).

    ``network``   the design object (out of its ``network_design`` wrapper)
    ``root``      the path its top level is written in
    ``as_tox``    read as the ``.tox`` builder reads it (the ``"parent"`` form)
    ``top``       the top-level nodes, in the order they are written
    ``connections``  the wires listed at the top level
    ``listed``    {id(node object): {parameter: expression}} (``listed_expressions``)
    ``problems``  one sentence per listed expression that had no effect
    """

    def __init__(self, network, root, as_tox):
        self.network = network
        self.root = root
        self.as_tox = as_tox
        self.top: List[Node] = []
        self.connections: list = []
        self.listed: Dict[int, dict] = {}
        self.problems: List[str] = []
        self._order: List[Node] = []
        self._by_id: Dict[int, Node] = {}

    def walk(self) -> Iterator[Node]:
        """Every node, in the order the builder writes them. A ``.toe``: each container
        with everything in it, then the operators. A ``.tox``: the parents some operator
        names, the other operators, the children inside their parents, the containers."""
        return iter(self._order)

    def in_design_order(self) -> Iterator[Node]:
        """Every node, the top-level operators before the top-level containers (the order
        a design lists them, and the order td_validate reports in); below the top level,
        and for the ``.tox`` reading, the same as ``walk``."""
        if self.as_tox:
            return iter(self._order)
        tops = ([n for n in self.top if n.kind == "operator"]
                + [n for n in self.top if n.kind != "operator"])
        return (node for top in tops for node in top.walk())

    def node_of(self, raw) -> Optional[Node]:
        """The node read from this object of the design, or None."""
        return self._by_id.get(id(raw))

    def scopes(self) -> Dict[tuple, List[Node]]:
        """{scope: its nodes in the order they are written}; ``()`` is the top level."""
        out: Dict[tuple, List[Node]] = {}
        for node in self._order:
            out.setdefault(node.scope, []).append(node)
        return out


def read(design, *, as_tox: bool = False, root: str = PROJECT_ROOT, roots=None) -> Design:
    """Read ``design`` once. ``as_tox`` reads it as the ``.tox`` builder does: an operator
    that names a ``"parent"`` sits inside that parent, and operators are written before
    containers. ``root`` is the path the top level is written in; ``roots`` are the names
    a listed expression may call the top level (``project1`` and ``root`` when left out).
    Anything that is not an object is left out, as every reader of a design skips it."""
    network = network_of(design)
    out = Design(network if isinstance(network, dict) else {}, root, as_tox)
    if not isinstance(network, dict):
        return out
    try:
        out.listed, out.problems = listed_expressions(
            network, tuple(roots) if roots else tuple({PROJECT_ROOT, root.split("/")[0]}))
    except Exception:  # noqa: BLE001 -- lists that cannot be walked; the build names them
        out.listed, out.problems = {}, []

    def remember(node):
        out._by_id.setdefault(id(node.raw), node)
        return node

    def make(raw, scope, index, kind):
        """The node of ``raw`` and, when it is written as a container, its tree."""
        # the container writer names a node "container", the operator writer op<index>
        as_container = kind == "container" or is_comp_with_children(raw)
        default = "container" if as_container else f"op{index}"
        holds = as_container and not raw.get("palette")
        node = remember(Node(out, raw, raw.get("name", default), scope, index, kind, holds))
        if holds:
            fill(node, *children(raw))
        return node

    def fill(node, ops, conns, nested):
        inner = node.scope + (node.name,)
        node.connections = conns if isinstance(conns, list) else []
        for idx, op in enumerate(ops if isinstance(ops, list) else []):
            if isinstance(op, dict):
                node.operators.append(make(op, inner, idx, "operator"))
        for idx, c in enumerate(nested if isinstance(nested, list) else []):
            if isinstance(c, dict):
                node.containers.append(make(c, inner, idx, "container"))

    def listed_under(key):
        got = network.get(key)
        return got if isinstance(got, list) else []

    conns = network.get("connections")
    out.connections = conns if isinstance(conns, list) else []
    if as_tox:
        parents, root_ops, named = parent_groups(network)
        made: Dict[str, Node] = {}
        late: List[Node] = []
        for parent, members in parents.items():        # each parent's own node file
            raw = named.get(parent)
            node = remember(Node(out, raw if raw is not None else {}, parent, (), len(made),
                                 "operator" if raw is not None else "parent", True, True))
            made[parent] = node
            out.top.append(node)
            out._order.append(node)
        for idx, op in enumerate(root_ops):            # the other top-level operators
            if op.get("name") not in parents:
                node = make(op, (), idx, "operator")
                out.top.append(node)
                out._order.extend(node.walk())
        for parent, members in parents.items():        # the children, inside their parents
            node = made[parent]
            for idx, op in enumerate(members):
                child = make(op, (parent,), idx, "operator")
                node.operators.append(child)
                out._order.extend(child.walk())
        for idx, c in enumerate(listed_under("containers")):
            if isinstance(c, dict):
                late.append(make(c, (), idx, "container"))
        for node in late:
            out.top.append(node)
            out._order.extend(node.walk())
        return out
    for idx, c in enumerate(listed_under("containers")):
        if isinstance(c, dict):
            out.top.append(make(c, (), idx, "container"))
    for idx, op in enumerate(listed_under("operators")):
        if isinstance(op, dict):
            out.top.append(make(op, (), idx, "operator"))
    for node in out.top:
        out._order.extend(node.walk())
    return out
