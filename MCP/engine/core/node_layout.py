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

They agree only if this module reads a node the way the builder does (ticket 65), so it
takes three things from the builder's own rules and nothing from a second copy:
  * the operator's token: ``builder_type`` is ``core/op_types.resolve``, the function the
    builder writes the first line of a ``.n`` file with. ``"glsl_top"`` with no family is
    ``TOP:glsl`` there, and gets the three helper DATs of a GLSL TOP;
  * the helper DATs of a token: ``load_docked_specs`` is the builder's loader too
    (KB/docked_dats.json, else the built-in table), looked up by the exact token;
  * the level a node is on, and the order of a level: ``core/design.read``, which puts an
    operator that names a ``"parent"`` inside that component, as if the design listed it
    there. The ``.tox`` builder writes operators before containers
    (``design_layout(..., as_tox=True)``), the ``.toe`` builder after them.

Measured on TouchDesigner 2025.33070 (ticket 18): a node tile is 130 wide and 90 high; the
docked helper DATs sit 120 below their operator, 160 apart, so two GLSL TOPs 150 apart get
helper DATs that overlap by 120 x 90. That is their own tile and 30 (``DOCK_GAP``): the DATs
TouchDesigner docks to a component it makes are 160 x 130 like the component, and sit 160
below it, 190 apart (2025.33550, ticket 337). Their order is ``dock_rank``.

Overlaps are ADVICE: they never fail validation and never stop a build. With no overlap
nothing is said.
"""
import heapq
import importlib
import importlib.util
import logging
import math
import re
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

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
# Docked helper DATs lie in one row under their operator, in the order of ``dock_rank``,
# with this much free above and between them (``docked_places``). A DAT is a plain tile in a
# built file, so there it is DOCK_DROP below its operator and DOCK_STEP from the next.
# The webserver component places by the same rule, in its own copy (modules/utils/docked.py
# of MCP/td-webserver, held to this one by tests/unit/test_docked_dats_one_rule.py).
DOCK_GAP = 30
DOCK_DROP = TILE_H + DOCK_GAP
DOCK_STEP = TILE_W + DOCK_GAP
# The kinds of helper in the order they are placed: the text a person writes, any other
# DAT (1), a table, and last what only tells about the operator.
DOCK_KINDS = {"DAT:text": 0, "DAT:table": 2, "DAT:info": 3, "CHOP:info": 4}
# The parameters that point at a shader DAT, in the order of the stages.
DOCK_STAGES = ("vdat", "vertexdat", "pdat", "pixeldat", "gdat", "computedat",
               "ptcomputedat", "vertcomputedat", "primcomputedat")
# The place in the row of the Info DAT the builder adds to a GLSL op that has no
# docked_dats entry: it is the only one.
INFO_FALLBACK_SLOT = 0
# The operators with "glsl" in their type that TouchDesigner makes without an Info DAT.
NO_INFO_DAT = frozenset(("POP:glslselect",))
# The tiles of the nodes every build writes above the design: /project1 and /perform of a
# .toe, and the root component of a .tox.
PROJECT_TILE = (0, 0, 500, 400)
PERFORM_TILE = (-200, 40, 160, 130)
TOX_ROOT_TILE = (0, 0, COMP_TILE_W, COMP_TILE_H)
# The top level of a design is written in this container of a .toe.
PROJECT_ROOT = "project1"

# The helper DATs each operator creates and docks when it is made in TouchDesigner, for the
# case KB/docked_dats.json cannot be read (``load_docked_specs``): the GLSL TOP only.
#   suffix/dat  : the docked op, named <host><suffix> to match TD
#   family      : its family where it is no DAT (``helper_token``)
#   host_param  : host parameter that points at the child (host.pixeldat = child)
#   child_param : child parameter that points back at the host (info.op = host)
#   params      : the values TouchDesigner makes a child with that holds no text
#   file_*/extension/stub : file-backing for content DATs; file_dir None = fileless
BUILT_IN_DOCKED_DATS = {
    "TOP:glsl": [
        {"suffix": "_pixel", "dat": "text", "host_param": "pixeldat",
         "file_dir": "shaders", "file_ext": "glsl", "extension": "frag", "flags": "viewer 1",
         "content": "pixel",
         "stub": "out vec4 fragColor;\nvoid main()\n{\n\tfragColor = vec4(0.0, 0.0, 0.0, 1.0);\n}\n"},
        {"suffix": "_info", "dat": "info", "child_param": "op",
         "file_dir": None, "flags": "viewer 1"},
        {"suffix": "_compute", "dat": "text", "host_param": "computedat",
         "file_dir": "shaders", "file_ext": "glsl", "extension": "comp",
         "flags": "viewer 1 showDocked off", "content": "compute",
         "stub": "layout (local_size_x = 8, local_size_y = 8) in;\nvoid main()\n{\n}\n"},
    ],
}

# How many overlapping groups one advisory names, and how many names a big group shows.
_MOST_GROUPS = 5
_MOST_NAMES = 3
# How many steps that clear docked DATs it names; a longer row gets one for all of it
# (``clearing_steps``).
_MOST_STEPS = 5
_ROW_NAMES = 12             # a row of more operators is named by its first and its last


def tile_line(x, y, w=TILE_W, h=TILE_H) -> str:
    """The ``tile`` line of a node file: where the node sits and how big its tile is."""
    return f"tile {x} {y} {w} {h}"


def _sibling(name: str):
    """Engine core module ``name``, however this module was loaded: inside its package
    (``core.node_layout``, or ``td_builder_core.node_layout`` when the builder had to load
    the package by file because another ``core`` is in the way), or alone by file as the
    live client loads it (``td_builder_node_layout``), where there is no package to import
    from."""
    if __package__:
        return importlib.import_module(f".{name}", __package__)
    # Alone by file: the folder this file is in, loaded as the package the builder's own
    # fallback uses, so a sibling keeps its relative imports and exists once.
    alias = "td_builder_core"
    if alias not in sys.modules:
        folder = Path(__file__).resolve().parent
        spec = importlib.util.spec_from_file_location(
            alias, str(folder / "__init__.py"), submodule_search_locations=[str(folder)])
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[alias] = pkg
        try:
            spec.loader.exec_module(pkg)
        except BaseException:
            sys.modules.pop(alias, None)
            raise
    return importlib.import_module(f"{alias}.{name}")


def row_position(idx: int) -> list:
    """Fallback place of an operator the layout did not see (a direct builder call): its
    place in its list, in one row. ``auto_positions`` places every node of a design."""
    return [idx * ROW_STEP, 0]


def dock_rank(kind: str, link: Optional[str], hidden: bool, in_use: bool, name: str) -> tuple:
    """What orders the helper DATs of one operator, the smallest straight under it: the DAT
    of the shader stage that runs, then the ones TouchDesigner shows, then the hidden ones.
    Within each, the text a person writes comes before a table and an Info DAT comes last,
    and shaders follow the order of their stages.

    ``kind`` is the token ("DAT:text"), ``link`` the parameter of the operator that names
    the DAT, ``hidden`` that its ``showDocked`` is off, ``in_use`` that it is the
    shader the operator's Mode runs. Nothing here depends on the order of ``op.docked``,
    which a built file and an operator made live do not have in common (ticket 337).

    It is the order TouchDesigner's own ``create()`` gives the ten operators with two or
    more helpers, read in 2025.33550. Two of them it puts to the LEFT of the operator, where
    the operator before it has its own: the Info DAT of a GLSL Copy POP and the callbacks
    DAT of an Engine COMP. Here they take their place in the row."""
    stage = DOCK_STAGES.index(link) if link in DOCK_STAGES else len(DOCK_STAGES)
    return not in_use, bool(hidden), DOCK_KINDS.get(kind, 1), stage, str(name)


def docked_places(host_position, sizes) -> List[list]:
    """[x, y] of each docked helper of an operator at ``host_position``, for their sizes
    [(width, height), ...] in the order they are placed: one row, the first one straight
    under the operator, ``DOCK_GAP`` free above each and between them. ``y`` is the lower
    edge of a tile, so it is the height of the DAT that counts, not the operator's."""
    x, y = host_position or [0, 0]
    out = []
    for w, h in sizes:
        out.append([x, y - h - DOCK_GAP])
        x += w + DOCK_GAP
    return out


def docked_position(host_position, slot: int) -> list:
    """Where the builder puts the helper at place ``slot`` in the row of an operator at
    ``host_position`` (``docked_places``, each helper a plain tile)."""
    return docked_places(host_position, [(TILE_W, TILE_H)] * (slot + 1))[-1]


def dock_row(docked, beside=None) -> Dict[int, int]:
    """{slot: place in the row} for the answer of ``docked_children``. Only the helpers
    that are there count, so the row has no empty place: one the design points elsewhere,
    or leaves out, is not in ``docked``, and one that is a node of the design's own
    (``beside``: the names on the operator's level) stands where the design puts it."""
    docked = dict(docked)
    here = [slot for slot, name in docked.items() if name not in (beside or ())]
    return {slot: here.index(slot) if slot in here else len(here) for slot in docked}


NOTE = "COMP:annotate"      # the one operator that is laid round others, and sized for it


class Frame(tuple):
    """The tile of an Annotate COMP. It is there to lie round other nodes, so it is in no
    overlap (ticket 282); in everything else it is a ``Tile`` like any other."""


# No note is wider or higher than this in a built file; a size beyond it is none.
LARGEST_SIZE = 10 ** 9


def _is_number(v) -> bool:
    """``v`` is a finite number. A whole number of 400 digits is valid JSON and more than a
    float holds, so nothing can be reckoned with it: it is none."""
    try:
        return (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v))
    except OverflowError:
        return False


def _plain_number(v):
    """``v`` as a number ("100" is a number somebody quoted), or ``v`` when it is none."""
    try:
        v = float(v) if isinstance(v, str) else v
    except ValueError:
        return v
    return int(v) if isinstance(v, float) and v.is_integer() else v


def tile_size(op: dict, token: str, default: tuple) -> tuple:
    """(width, height) of the tile the builder writes for a node: ``default``, and for an
    Annotate COMP the size its position gives (ticket 282): [x, y, width, height], that in
    "tile", or {"x", "y", "w", "h"} ("width" and "height" too). What is no size (a text, 0,
    less, or more than ``LARGEST_SIZE``) leaves it at ``default``. Any other operator keeps
    the tile the layout counts on: td_convert hands over the size of every node."""
    if token != NOTE:
        return default
    pos = op.get("position")
    if isinstance(pos, dict) and "tile" not in pos:
        got = [pos.get("w", pos.get("width")), pos.get("h", pos.get("height"))]
    else:
        pos = pos.get("tile") if isinstance(pos, dict) else pos
        got = list(pos[2:4]) if isinstance(pos, (list, tuple)) else []
    got = [_plain_number(v) for v in got]
    if len(got) == 2 and all(_is_number(v) and 0 < v <= LARGEST_SIZE for v in got):
        return tuple(got)
    return default


def placed_by_node_xy(op: dict) -> bool:
    """The node gives its place as ``nodeX`` and ``nodeY``, the words of TouchDesigner's own
    Python, which name the same corner: two numbers, and no ``position`` (ticket 250)."""
    return op.get("position") is None and all(
        isinstance(op.get(key), (int, float)) and not isinstance(op.get(key), bool)
        and math.isfinite(op[key]) for key in ("nodeX", "nodeY"))


def stated_position(op: dict):
    """What a node gives for its place, as it gives it, or None: ``position``, else
    ``nodeX`` and ``nodeY`` (``placed_by_node_xy``)."""
    return [op["nodeX"], op["nodeY"]] if placed_by_node_xy(op) else op.get("position")


def read_position(op: dict, default) -> Tuple[list, bool]:
    """([x, y] of a node, whether its position was readable). A design may write [x, y],
    {"x", "y"}, or the {"tile": [x, y, ...]} that td_convert gives, or ``nodeX`` and
    ``nodeY`` beside the name (``stated_position``); no position, or one that is not
    [x, y], takes ``default`` (the builder warns about the second)."""
    pos = stated_position(op)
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
    if isinstance(got, (list, tuple)) and len(got) >= 2 and all(map(_is_number, got[:2])):
        return list(got[:2]), True
    return list(default), False


def position_problem(name, pos, placed=None) -> str:
    """The sentence for a position ``read_position`` cannot read: the build's warning, with
    ``placed`` the place the node took, and td_validate's, without (ticket 251). The
    example holds the design's own two numbers when its text has them, and never a place
    that would lose the one meant."""
    numbers = re.findall(r"-?\d+(?:\.\d+)?", pos) if isinstance(pos, str) else []
    example = f"[{numbers[0]}, {numbers[1]}]" if len(numbers) == 2 else "[x, y], two numbers"
    where = f"was placed at {list(placed)}" if placed is not None else "is placed for you"
    return (f"'{name}': position {str(pos)[:60]!r} is not [x, y], so the node {where}. "
            f"Write \"position\": {example}.")


def position_findings(tree) -> List[str]:
    """td_validate's sentence for each node of a builder design (``design.read``) whose
    position cannot be read, in the build's words (``position_problem``): advice, never an
    error."""
    try:
        return [position_problem(node.name, node.raw.get("position"))
                for node in tree.walk()
                if isinstance(node.raw, dict) and not read_position(node.raw, (0, 0))[1]]
    except Exception:  # noqa: BLE001 -- an advisory must never break validation
        return []


# --------------------------------------------------------------------------------------
# A placement: {scope: {name: (x, y, w, h, docked_to or None)}}, nodes in the order they
# were placed. ``scope`` is the container's path below the root ("" = the top level).
# --------------------------------------------------------------------------------------

Tile = Tuple[float, float, float, float, Optional[str]]


def helper_token(spec: dict) -> str:
    """What the helper of the docked_dats entry ``spec`` is written as, the first line of
    its ``.n`` file: ``DAT:text``, ``DAT:table``, ``DAT:info``, ``DAT:dmxmap``. A helper is
    a DAT whatever family its operator has (ticket 280: the map of a DMX Out POP was
    written as ``POP:dmxmap``, a type that does not exist), but for the one whose entry
    names a ``family``: the status of an Engine COMP is an Info CHOP."""
    return f"{spec.get('family') or 'DAT'}:{spec.get('dat')}"


def info_fallback(op_type: str) -> bool:
    """An operator the docked_dats table does not list gets one docked Info DAT when its
    type holds "glsl": where a shader's errors are read, for a build that cannot read the
    table. Not a GLSL Select POP, which has no shader of its own: TouchDesigner makes it
    without a helper (ticket 280)."""
    return "glsl" in str(op_type or "").lower() and op_type not in NO_INFO_DAT


def own_kind_only(spec: dict) -> bool:
    """The helper of the docked_dats entry ``spec`` holds no text of the design and is no
    Info DAT (the map of a DMX Out POP, the status of an Engine COMP): only an operator of
    its own kind is that helper. For every other one the design's DAT of the helper's
    name is the helper, whatever kind of DAT it is (tickets 160 and 167)."""
    return helper_token(spec) not in ("DAT:text", "DAT:table", "DAT:info")


def link_value(given):
    """What a design gives a link parameter, for a reader that asks which DAT it names: the
    name, whichever of the three ways the design writes one value (plain, ``{"raw": X}``,
    or ``{"value": X}`` with ``"mode": "constant"`` or without, as td_convert has it).

    An expression comes back as the object it was given as, and so does an empty
    ``{"value": ""}``: td_convert writes a link a person emptied that way, and the build
    leaves it empty."""
    values = _sibling("param_values")
    if isinstance(given, dict) and not values.is_raw(given):
        try:
            text, expr, _promoted = values.value_and_expr("", "", given)
        except ValueError:      # a form no build writes: the design is refused for it
            return given
        return text if not expr and isinstance(text, str) and text.strip() else given
    return values.plain(given)


def no_link(name: str, spec: dict, given, beside=None, anywhere=None) -> bool:
    """The value ``given`` of the link parameter of the helper ``spec`` is no link: it is
    the usual name of that helper of the operator ``name`` (``"timer1_callbacks"`` on
    ``timer1``), and the design has no node of that name.

    The build then docks the helper as it does when the parameter is left out (ticket 280:
    the line was written and the DAT was not made). The three ways to write one value do
    one thing here. ``{"raw": X}`` asks that X is written as it is, and it is: the line is
    the design's own. It does not ask that the operator is left without its helper.

    ``beside`` are the names of the design's nodes on the operator's level, ``anywhere``
    the names of all its nodes. A node of that name on the operator's level is the DAT
    the link means. One on another level is what the design means as well, though
    TouchDesigner does not find it from there: the link stays as it is, no helper is
    docked beside the design's own, and the check of names (core/op_paths.py) says which
    path finds it. Whoever asks whether a design brings its own DAT for a helper asks
    here."""
    usual = f"{name}{spec.get('suffix', '')}"
    if not name or link_value(given) != usual:
        return False
    return not (beside and usual in beside) and not (anywhere and usual in anywhere)


def _specs_for(op_type: str, docked_specs: dict):
    """The docked_dats entry of the token ``FAMILY:type``, by the exact token: the builder
    looks up the token it writes (``builder_type``), so a second, looser match here would
    count helpers the build does not write."""
    if not op_type or not docked_specs:
        return None
    return docked_specs.get(op_type) or None


# --------------------------------------------------------------------------------------
# Automatic layout (ticket 19): where a node with no position goes
# --------------------------------------------------------------------------------------

_FAMILIES = ("TOP", "CHOP", "SOP", "DAT", "MAT", "COMP", "POP")
_SOURCE_KEYS = ("from", "source")
_TARGET_KEYS = ("to", "target")


def given_position(node) -> Optional[list]:
    """[x, y] the design gives a node, or None when it gives none it can be read as (such a
    node is placed for you)."""
    if not isinstance(node, dict) or stated_position(node) is None:
        return None
    got, readable = read_position(node, (None, None))
    if not readable or got[0] is None:
        return None
    return got


def type_key(node: dict, container_path: str = "") -> str:
    """"FAMILY:type" of a design node as it is spelled (``split_family``): the reading the
    name checks of td_validate use. It is not the token the builder writes: for that, and
    so for anything about docked helpers, use ``builder_type``."""
    return ":".join(split_family(node))


def builder_type(node: dict, container_path: str = PROJECT_ROOT) -> str:
    """The token the builder writes for a design node in the container at
    ``container_path``: ``core/op_types.resolve`` with the node's ``type`` (``"null"``
    when it gives none) and ``family``, exactly what ``_write_operator`` asks. Quiet, and
    it never raises: a node it cannot read falls back to ``type_key``."""
    try:
        return _sibling("op_types").resolve(
            node.get("type", "null"), container_path, node.get("family"))
    except Exception:  # noqa: BLE001 -- the build names such a node; the layout only places it
        return type_key(node)


def split_family(node: dict) -> Tuple[str, str]:
    """(FAMILY, type) of a design node, read the way td_validate and the builder read it:
    an explicit family (any case), the "TOP:glsl" colon form, or the "glslTOP" form. A word
    of the builder's alias table that comes with its family is the operator the builder
    writes for it (``core/op_types.type_judged``, ticket 215)."""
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
    family = family.upper()
    return family, _sibling("op_types").type_judged(kind, family)


def docked_children(op: dict, name: str, op_type: str, docked_specs: dict,
                    listed: Optional[dict] = None, beside=None, *,
                    anywhere=None, tree=None) -> List[Tuple[int, str]]:
    """(slot, name) of each helper DAT the builder docks to ``op``, which is called
    ``name``, in the order they are placed (``dock_rank``). ``slot`` is the helper's number
    in the docked_dats entry; ``dock_row`` gives its place. A helper is called
    ``<name><suffix>``.

    A design that sets a helper's link parameter (``pixeldat``, ``callbacks`` ...) points
    the operator at a DAT of its own, and the builder docks none for that role. Unless
    the operator also carries the text for it (``pixel_shader`` beside ``pixeldat``):
    then the text belongs in the DAT the link names, and the builder docks the helper
    under that name and puts the text in it (ticket 78).

    A link that is the helper's own name (``"callbacks": "timer1_callbacks"`` on
    ``timer1``) points at no DAT of the design when the design has no node of that name:
    it is no link, and the builder docks the helper as it does when the parameter is left
    out (``no_link``).

    ``beside`` are the names of the design's nodes on the operator's level, ``anywhere``
    the names of all its nodes; left out, the design is taken to have no node of a
    helper's name. The text an operator carries
    for a helper goes in the design's own DAT of the helper's name when there is one
    (core/design_parts.py: the DAT takes it), so none is docked then. ``listed`` is the
    node's share of the expressions listed apart from their operators.

    ``tree`` is the design (``design.read``): with it the DAT of a shader stage that the
    operator does not run and the design does not mention is left out, as a build leaves it
    out (core/unused_stages.py, ticket 337). Without it every helper is named."""
    specs = _specs_for(op_type, docked_specs)
    if not specs:
        return [(INFO_FALLBACK_SLOT, f"{name}_info")] if info_fallback(op_type) else []
    parts, design = _sibling("design_parts"), _sibling("design")
    names, values = _sibling("param_names"), _sibling("param_values")
    try:
        params = design.merged_params(op, listed)
    except ValueError:      # a parameter key that is not an object: the build refuses it
        params = {}
    codes = names.codes_given(params, op_type)
    has_pixel = any(s.get("role") == "pixel" for s in specs)
    in_callbacks = parts.script_in_callbacks(op_type, docked_specs)
    stages = _sibling("unused_stages")
    unused = stages.left_out(
        op, name, op_type, specs, params, codes, beside, tree) if tree is not None else ()
    out = []
    for slot, spec in enumerate(specs):
        if slot in unused:
            continue
        link_par = spec.get("host_param")
        given = design.value_of(params, link_par, codes) if link_par else None
        if no_link(name, spec, given, beside, anywhere):
            given = None                # the helper's own name, and no node of it
        link = link_value(given)
        usual = f"{name}{spec.get('suffix', '')}"
        carries = spec.get("dat") in ("text", "table") and parts.is_text(
            parts.docked_text(op, spec.get("role", ""), not has_pixel, in_callbacks)[1])
        child = link if link else usual
        if (link or values.is_raw(given)) and not (carries and parts.plain_name(link)):
            continue                    # the link is the design's own business
        if carries and beside is not None and child in beside:
            continue                    # the design's DAT of that name takes the text
        out.append((slot, child))
    runs = parts.runs_compute(name, op, specs, params, codes, beside or ()) \
        if len(out) > 1 else False
    flags = stages.flags(op, name, op_type, specs, params, codes, beside)

    def rank(entry):
        spec = specs[entry[0]]
        return dock_rank(helper_token(spec), spec.get("host_param"),
                         "showDocked off" in flags[entry[0]],
                         runs and spec.get("role") == "compute", spec.get("suffix", ""))

    return sorted(out, key=rank)


def docked_slots(op: dict, op_type: str, docked_specs: dict,
                 listed: Optional[dict] = None, name: Optional[str] = None,
                 beside=None, anywhere=None, tree=None) -> List[int]:
    """The slots of the helper DATs that stand in the row of ``op`` (``docked_children``): as
    many places as the layout leaves room for. One the design has as a node of its own, or a
    build leaves out (``tree``), takes none, as in ``dock_row``. ``name`` is the operator's
    name where it is not its ``"name"``, ``beside`` the names of the nodes on its level,
    ``anywhere`` those of all nodes of the design."""
    name = str(op.get("name") or "") if name is None else name
    return [slot for slot, child in docked_children(op, name, op_type, docked_specs, listed,
                                                    beside, anywhere=anywhere, tree=tree)
            if child not in (beside or ())]


def _tox_placeholder(node: dict) -> bool:
    """An external .tox the builder writes as a base COMP placeholder."""
    return bool(node.get("external_tox") or node.get("externaltox")) and \
        str(node.get("family") or "").upper() != "COMP"


def _footprint(node: dict, as_container: bool, docked_specs: dict, type_of, path: str,
               listed: Optional[dict] = None, name: Optional[str] = None, beside=None,
               anywhere=None, tree=None):
    """(tile width, tile height, how many docked helpers stand under it) of a node in the
    container at ``path``. ``listed`` is the whole map of listed expressions; ``name`` is the
    node's name, ``beside`` are the names on its level, ``anywhere`` those of the whole design
    and ``tree`` is the design (``docked_slots``)."""
    if node.get("palette"):
        return TILE_W, TILE_H, 0
    if as_container:
        return (*tile_size(node, type_of(node, path) or "", (COMP_TILE_W, COMP_TILE_H)), 0)
    if _tox_placeholder(node):
        return TILE_W, TILE_H, 0
    token = type_of(node, path) or ""
    slots = docked_slots(node, token, docked_specs, (listed or {}).get(id(node)),
                         name, beside, anywhere, tree)
    return (*tile_size(node, token, (TILE_W, TILE_H)), len(slots))


def _path(root: str, scope) -> str:
    """The path a scope is written in: ``root`` for the top level, ``root/outer/inner``
    below it. ``scope`` is the tuple or the "outer/inner" text the layout keys by."""
    below = "/".join(scope) if isinstance(scope, tuple) else scope
    return f"{root}/{below}" if below else root


def _advance(w, helpers) -> float:
    """How far the next column starts after a node: its tile and a gap, and when it has
    docked helpers, DOCK_STEP for each (their row is that wide)."""
    return max(ROW_STEP, w + COL_GAP, DOCK_STEP * helpers)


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
    """(name, node, is_container) of a scope in builder order: operators, then containers.
    A node that gives no name has the one its writer gives it: ``container`` for a
    component with children, ``op<index>`` for any other operator."""
    _design = _sibling("design")
    out = []
    for idx, op in enumerate(ops):
        if isinstance(op, dict):
            comp = _design.is_comp_with_children(op)
            out.append((str(op.get("name", "container" if comp else f"op{idx}")), op, comp))
    for c in nested:
        if isinstance(c, dict):         # (one that loads its inside from a file is no container)
            loads = c.get("palette") or c.get("external_tox") or c.get("externaltox")
            out.append((str(c.get("name", "container")), c, not loads))
    return out


def auto_positions(design: dict, docked_specs: Optional[dict] = None,
                   type_of: Optional[Callable[[dict, str], str]] = None,
                   root: str = PROJECT_ROOT,
                   listed: Optional[dict] = None, tree=None) -> Dict[str, Dict[str, list]]:
    """{scope: {name: [x, y]}} for every node of ``design`` that has no position. Scopes are
    as in ``design_layout`` ("" = the top level, "outer/inner" below it). Deterministic: the
    same design always gives the same places, by wiring and list order only.

    ``type_of(node, container path)`` gives a node's token (``builder_type`` when left
    out); ``docked_specs`` is the docked_dats KB (``load_docked_specs()`` when left out);
    ``root`` is the path the top level is written in; ``listed`` is the map of the
    expressions the design lists apart from their operators. Left out, the design is read
    here (core/design.py ``read``); a caller that has read it passes the network it is
    built from, that map and the design as read (``tree``), which says what DATs a build
    leaves out (``docked_children``)."""
    _design = _sibling("design")
    type_of = type_of or builder_type
    docked_specs = load_docked_specs() if docked_specs is None else docked_specs
    if not isinstance(design, dict):
        return {}
    design = _design.network_of(design)
    if listed is None:
        tree = _design.read(design, root=root)
        design, listed = tree.network, tree.listed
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
                inner_ops, inner_conns, inner_nested = _design.children(node)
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
    anywhere = {name for nodes in scopes.values() for name, _node, _is_container in nodes}
    for scope, nodes in scopes.items():
        placed = _place_scope(nodes, edges.get(scope, []), docked_specs, type_of,
                              _path(root, scope), listed, anywhere, tree)
        if placed:
            out["/".join(scope)] = placed
    return out


def _place_scope(nodes, edges, docked_specs, type_of, path,
                 listed: Optional[dict] = None, anywhere=None, tree=None) -> Dict[str, list]:
    """Places for the nodes of one scope (written in the container at ``path``) that have
    no position. ``anywhere`` are the names of the nodes of all scopes, ``tree`` is the
    design as read."""
    fixed, autos, size = [], [], {}
    beside = {name for name, _node, _is_container in nodes}
    for name, node, is_container in nodes:
        if name in size:
            continue                              # a second node of the same name
        size[name] = _footprint(node, is_container, docked_specs, type_of, path, listed,
                                name, beside, anywhere, tree)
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
        w, _, helpers = size[n]
        return _advance(w, helpers)

    width: Dict[int, float] = {}
    for n in lane:
        a = adv(n)
        width[rank[n]] = max(width.get(rank[n], a), a)
    col_x: Dict[int, float] = {}
    x = 0
    for c in range(max((rank[n] for n in lane), default=-1) + 1):
        col_x[c] = x
        x += width.get(c, ROW_STEP)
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
        below = DOCK_DROP if any(size[n][2] for n in row) else 0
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
        low = min(p[1] - (DOCK_DROP if size[n][2] else 0) for n, p in fixed)
        high = max(p[1] + size[n][1] for n, p in placed.items())
        dx, dy = left, low - ROW_GAP - high
        placed = {n: [_tidy(p[0] + dx), _tidy(p[1] + dy)] for n, p in placed.items()}
    return placed


def _tidy(v):
    return int(v) if isinstance(v, float) and v.is_integer() else v


def design_layout(design: dict, type_of: Optional[Callable[[dict, str], str]] = None,
                  docked_specs: Optional[dict] = None, *, as_tox: bool = False,
                  root: str = PROJECT_ROOT) -> Dict[str, Dict[str, Tile]]:
    """Every tile the builder will write for ``design``, by scope and in the order it
    writes them, docked helpers included, nodes with no position where ``auto_positions``
    puts them.

    ``type_of(node, container path)`` gives a node's token and is ``builder_type`` when
    left out: the token the builder writes, which is what decides the docked helpers.
    ``docked_specs`` is the docked_dats KB, keyed by token (``load_docked_specs()`` when
    left out). ``as_tox`` gives the order of the ``.tox`` builder: the operators before the
    containers. ``root`` is the path the top level is written in (the family of a type that
    names none can come from the name of the container it is in).

    The nodes, their order and their levels are the ones core/design.py reads
    (``read(design).walk()``): what the builder writes, in the order it writes. A design
    that was read already (``design.Design``) is taken as it is."""
    _design = _sibling("design")
    type_of = type_of or builder_type
    docked_specs = load_docked_specs() if docked_specs is None else docked_specs
    placed: Dict[str, Dict[str, Tile]] = {}

    def put(scope, name, pos, size, dock=None):
        placed.setdefault(scope, {})[str(name)] = (pos[0], pos[1], size[0], size[1], dock)

    def put_own(node, pos, size):       # an operator of the design, which may be a note
        token = "" if node.raw.get("palette") else type_of(
            node.raw, _path(root, node.scope)) or ""
        put("/".join(node.scope), node.name, pos, tile_size(node.raw, token, size))
        if token == NOTE:
            tiles = placed["/".join(node.scope)]
            tiles[node.name] = Frame(tiles[node.name])

    if not isinstance(design, (dict, _design.Design)):
        return placed
    tree = _design.read(design, as_tox=as_tox, root=root)
    root = tree.root
    auto = auto_positions(tree.network, docked_specs, type_of, root, tree.listed, tree)
    beside = {"/".join(scope): {n.name for n in nodes}
              for scope, nodes in tree.scopes().items()}
    anywhere = set().union(*beside.values())
    for node in tree.walk():
        op, name, scope = node.raw, node.name, "/".join(node.scope)
        planned = auto.get(scope, {}).get(name)
        if node.is_container:                   # written by the container writer
            put_own(node, read_position(op, planned or CONTAINER_HOME)[0],
                    (TILE_W, TILE_H) if op.get("palette") else (COMP_TILE_W, COMP_TILE_H))
        else:
            pos, _ = read_position(op, planned or row_position(node.index))
            if not op.get("palette"):
                op_type = type_of(op, _path(root, node.scope)) or ""
                if not _tox_placeholder(op):    # (that one is written as a base COMP)
                    # the helper DATs the builder docks, written before the operator
                    here = placed.setdefault(scope, {})
                    docked = docked_children(op, name, op_type, docked_specs, node.listed,
                                             beside.get(scope), anywhere=anywhere, tree=tree)
                    row = dock_row(docked, beside.get(scope))
                    for slot, child in sorted(docked):      # in the order they are written
                        if child not in here:   # else the design wrote that DAT itself
                            put(scope, child, docked_position(pos, row[slot]),
                                (TILE_W, TILE_H), name)
            put_own(node, pos, (TILE_W, TILE_H))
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


def _group_of(name: str, tiles: Dict[str, Tile]) -> str:
    """The operator ``name`` moves with: the one it is docked to, or itself."""
    host = tiles[name][4]
    return host if host in tiles else name


def _across(left: List[Tile], right: List[Tile], at: float) -> Optional[float]:
    """The operator of the ``right`` tiles stands ``at`` to the right of the one of the
    ``left`` tiles (each the operator first, then its docked DATs), and belongs there. None
    when nothing of the one lies on the other and it is not to the left of it in one line,
    else how far to the right it has to stand, with ``DOCK_GAP`` free."""
    need, touched = 0, False
    for a in left:
        for b in right:
            if min(a[1] + a[3], b[1] + b[3]) > max(a[1], b[1]):
                ends, begins = a[0] + a[2] - left[0][0], b[0] - right[0][0]
                need = max(need, ends - begins)
                touched = touched or (at <= 0 and a is left[0] and b is right[0]) \
                    or (begins + at < ends and a[0] - left[0][0] < begins + at + b[2])
    return need + DOCK_GAP if touched else None


def _steps_of(hosts: List[str], group: Dict[str, List[Tile]]
              ) -> Tuple[List[str], Dict[str, float]]:
    """(the steps that clear these operators in one round, where each stands then), from left
    to right. They keep their order; one that is clear of those before it stays."""
    at = {n: group[n][0][0] for n in hosts}
    if len(hosts) > _MOST_STEPS + 1:
        # A step for each would be long: one distance, wide enough for any two of them.
        far = DOCK_GAP + max(t[0] + t[2] - group[n][0][0] for n in hosts for t in group[n]) \
            - min(t[0] - group[n][0][0] for n in hosts for t in group[n])
        names = [f"'{n}'" for n in hosts]
        if len(hosts) > _ROW_NAMES:
            names[_MOST_NAMES:] = [f"... '{hosts[-1]}': {len(hosts)} operators in the order they stand"]
        return ([f"the row ({', '.join(names)}) each {_num(far)} to the right of the one before"],
                {n: at[hosts[0]] + far * i for i, n in enumerate(hosts)})
    steps = []
    for i, right in enumerate(hosts):
        step, moved = None, True
        while moved:                # a move is always to the right, so this ends
            moved = False
            for left in hosts[:i]:
                need = _across(group[left], group[right], at[right] - at[left])
                if need is not None and at[left] + need > at[right]:
                    at[right], moved = at[left] + need, True
                    step = f"'{right}' {_num(need)} to the right of '{left}'"
        if step:
            steps.append(step)
    return steps, at


def _rows(groups: List[List[str]], tiles: Dict[str, Tile]) -> List[List[str]]:
    """The operators that lie on each other, themselves or with their docked DATs, from left to
    right: ``groups`` holds tiles, and two operators can meet in more than one of them. A DAT
    on its own operator is in none: no distance cures that."""
    first: Dict[str, str] = {}

    def find(n):
        while first.setdefault(n, n) != n:
            first[n] = first[first[n]]
            n = first[n]
        return n

    for g in groups:
        for n in g:
            first[find(_group_of(n, tiles))] = find(_group_of(g[0], tiles))
    rows: Dict[str, List[str]] = {}
    for host in list(first):
        rows.setdefault(find(host), []).append(host)
    return [sorted(row, key=lambda n: (tiles[n][0], -tiles[n][1]))
            for row in rows.values() if len(row) > 1]


def _band(hosts, group: Dict[str, List[Tile]]) -> Tuple[float, float]:
    """The lowest and the highest edge of these operators and their docked DATs."""
    return (min(t[1] for n in hosts for t in group[n]),
            max(t[1] + t[3] for n in hosts for t in group[n]))


def _with_those_between(hosts: List[str], rows: Dict[str, List[str]],
                        group: Dict[str, List[Tile]]) -> List[str]:
    """``hosts`` and every operator that stands between the first and the last of them, in
    their way when they move; with one of another row (``rows``: {operator: its row}) that
    whole row. A row too long to name each of them takes all that stand between, so that its
    first and its last say which. From left to right."""
    found = set(hosts)
    while True:
        low, high = _band(found, group)
        start = min(group[n][0][0] for n in found)
        end = max(group[n][0][0] for n in found)
        more = {n for n in group.keys() - found if start <= group[n][0][0] <= end
                and (len(found) > _ROW_NAMES
                     or any(t[1] < high and t[1] + t[3] > low for t in group[n]))}
        if not more:
            return sorted((n for n in group if n in found),
                          key=lambda n: (group[n][0][0], -group[n][0][1]))
        found |= more.union(*(rows.get(n, ()) for n in more))


def clearing_steps(tiles: Dict[str, Tile], groups: List[List[str]]) -> List[str]:
    """What clears the ``overlap_groups`` of a container, when it is done once and in this
    order: "'glsl2' 480 to the right of 'glsl1'"; nothing where no docked DAT is in one, since
    there any other place will do. The operators keep the order they stand in: one that stands
    between two of them moves too, and what stands further right makes room first where it
    would be in the way. A long row is one step with one distance for all of it. Each step
    counts on the ones before it. Up to ``_MOST_STEPS`` are named; the last words count the
    places left out. The numbers are read from the tiles, hidden DATs included: a click on the
    operator shows them."""
    if not any(tiles[n][4] for g in groups for n in g):
        return []
    group: Dict[str, List[Tile]] = {}       # an operator's tile first, then its DATs'
    for n in sorted(tiles, key=lambda n: _group_of(n, tiles) != n):
        group.setdefault(_group_of(n, tiles), []).append(tiles[n])
    rows = {n: row for row in _rows(groups, tiles) for n in row}
    steps: List[str] = []
    done: set = set()
    named = left_out = 0
    for host, row in rows.items():
        if host in done:
            continue
        if named == _MOST_STEPS:
            done.update(row)
            left_out += 1
            continue
        hosts = _with_those_between(row, rows, group)
        done.update(hosts)
        own, at = _steps_of(hosts, group)
        if named and named + len(own) > _MOST_STEPS:
            left_out += 1
            continue
        named += len(own)
        go = {n: at[n] - group[n][0][0] for n in hosts}
        last, moved = hosts[-1], max(go.values())
        end = max(t[0] + t[2] + go[n] for n in hosts for t in group[n])
        low, high = _band(hosts, group)
        after = [n for n in group if n not in go and group[n][0][0] > group[last][0][0]]
        if moved > 0 and any(t[0] < end and t[1] < high and t[1] + t[3] > low
                             for n in after for t in group[n]):
            steps.append(f"every operator to the right of '{last}' {_num(moved)} further right")
            go.update(dict.fromkeys(after, moved))
        steps += own
        for n, by in go.items():
            group[n] = [(t[0] + by, *t[1:]) for t in group[n]]
    if left_out:
        steps.append(f"and the same at {left_out} more place{'s' if left_out != 1 else ''}")
    return steps


def clearing_words(tiles: Dict[str, Tile], groups: List[List[str]], where: str = "") -> str:
    """``clearing_steps`` as a sentence, or "". The build, td_validate and the live client all
    say this one; ``where`` names the container."""
    steps = clearing_steps(tiles, groups)
    order = ", in this order" if len(steps) > 1 else ""
    return f"What clears them{where}{order}: {', '.join(steps)}; or another row." if steps else ""


def overlap_advisories(placed: Dict[str, Dict[str, Tile]]) -> List[str]:
    """One line per container with overlapping nodes; none when nothing overlaps. A note
    (``Frame``) overlaps nothing."""
    lines = []
    for scope, tiles in placed.items():
        tiles = {name: tile for name, tile in tiles.items() if not isinstance(tile, Frame)}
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
        clears = clearing_words(tiles, groups)
        hint = (f"Docked DATs, hidden ones too, sit {DOCK_DROP} below their operator, "
                f"{DOCK_STEP} apart. {clears}"
                if clears else
                f"A tile is {TILE_W} x {TILE_H} ({COMP_TILE_W} x {COMP_TILE_H} for a container): "
                f"give each its own \"position\", or leave \"position\" out and the builder "
                f"places the node for you.")
        count = f"{len(groups)} overlap{'s' if len(groups) != 1 else ''}"
        lines.append(f"Advisory, the build goes ahead: nodes would sit on top of each other "
                     f"{where} ({count}): {'; '.join(parts)}. {hint}")
    return lines


def docked_paths(design: dict, *, as_tox: bool = False) -> Dict[str, str]:
    """{path: its operator's name} of the helper DATs the builder docks for ``design``,
    the path below the top level (``g_pixel``, ``c/g_pixel``): what ``design_layout``
    places with a host (it takes the same). Empty for a design it cannot read, which the
    other checks name."""
    try:
        return {f"{scope}/{name}" if scope else name: tile[4]
                for scope, tiles in design_layout(design, as_tox=as_tox).items()
                for name, tile in tiles.items() if tile[4]}
    except Exception:  # noqa: BLE001
        return {}


def design_layout_findings(design: dict, type_of: Optional[Callable[[dict, str], str]] = None,
                           docked_specs: Optional[dict] = None, *, as_tox: bool = False,
                           root: str = PROJECT_ROOT) -> List[str]:
    """td_validate's overlap advisories for a builder design (empty when nothing overlaps);
    the arguments are ``design_layout``'s. Advice only: a design this cannot read is left
    to the other checks, never refused here."""
    try:
        return overlap_advisories(design_layout(design, type_of, docked_specs,
                                                as_tox=as_tox, root=root))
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
    got = (*[int(v) if v.is_integer() else v for v in tile], dock)
    return Frame(got) if content.split("\n", 1)[0].strip() == NOTE else got


def load_docked_specs(path=None) -> dict:
    """The docked-DAT specs of every operator, keyed by token (``TOP:glsl``): the file
    KB/docked_dats.json (cached), or ``BUILT_IN_DOCKED_DATS`` when it cannot be read. The
    builder docks by this same answer (``toe_builder_bridge._load_docked_dats``), so the
    helpers the layout leaves room for are the helpers the build writes."""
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
        if not isinstance(got, dict):
            raise ValueError("not an object keyed by operator token")
    except Exception as e:
        logger.warning("docked_dats.json not loaded (%s); using built-in fallback", e)
        got = BUILT_IN_DOCKED_DATS
    if path is None:
        _DOCKED_CACHE = got
    return got


_DOCKED_CACHE = None
