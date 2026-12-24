"""Which operator a text in a parameter finds, and the warning when it finds none (ticket 219).

A parameter that takes an operator (a Geometry COMP's ``material``, a Select TOP's ``top``,
a GLSL TOP's ``pixeldat``: 1,327 parameters in the KB) holds a text, and TouchDesigner looks
the operator up from where the parameter's operator stands. A text that finds nothing gives
no error and no warning there: ``"material": "../mat1"`` on a Geometry COMP beside ``mat1``
renders in the default grey. Read on TouchDesigner 2025.33550 (24 December 2026, 25 cases;
``op('...')`` in an expression follows the same rule):

  ``mat1``        is looked up in the network the operator stands in
  ``../mat1``     goes one network up from there
  ``./mat1``      is inside the operator itself (a component's own child)
  ``/a/b``        is looked up from TouchDesigner's root

It is the same for a component and for an operator without an inside. ``finds`` is that
rule; ``text_for`` gives the text that finds a given operator. Two dots alone (``..``,
``../..``) are not among the 25: TouchDesigner's help says that ``op('..')`` is the parent of
the component and ``me.op('..')`` the operator's own, so no text given here ends in them
without ``./`` in front.

``findings`` reads a design as the builder writes it (``design_parts.settle`` asks it, so
td_validate and both builders say the same sentence) and gives one warning for each
parameter whose text finds no operator of the built file, with the text that finds the one
operator of that name when the design has exactly one. A warning, never a refusal: a name
may point at something the user adds later. Nothing is said where the design cannot tell:

  - an expression, or a text the build writes as one (``param_values.is_expression``),
    but for the one name below;
  - a pattern or several names in one text (``*``, ``?``, ``[...]``, ``^``, a space); the
    names of a list are judged one by one (``names_as_text``, ticket 251);
  - a text that leaves a ``.tox`` (its parent is the user's project) or that leaves the
    top level when the kind of file is not known, unless the design has an operator of
    the name it ends in beside the one that asks: then ``leaves`` says so and gives the
    bare name (ticket 234; ``..`` alone, the parent, names none). In a ``.toe`` the root
    holds only ``project1``, the ``perform`` window the build writes and TouchDesigner's
    own ``local``, ``sys`` and ``ui``, whose insides are not judged;
  - the inside of a component that something else fills (``wires.filled_elsewhere``: a
    palette component, an external .tox, a clone), or of one that lists no children (a new
    Geometry COMP holds a ``torus1`` of TouchDesigner's own);
  - a name a Replicator COMP may give a copy, in the network it puts them in (``_copies``);
  - a parameter that takes a file or a name as well (``NOT_ONLY_AN_OPERATOR``);
  - a parameter the KB does not give the type ``op``, and every parameter when there is no
    KB (``menu_index.installed`` is empty then);
  - a parameter that names a helper DAT and holds a space or a bracket: ``design_parts``
    has a sentence of its own for it (``Parts.link_texts``, ticket 270), and one value gets
    one sentence.

``/project1/ctrl`` is the one name that is judged in an expression, a uniform and the script
of a DAT too, unless the built file is a .toe (ticket 283): there it finds the design's
``ctrl``, in a ``.tox`` it finds nothing, or an operator of the project that loads it
(``right_in_a_toe_only``). It has to be written out whole and used as the name of an operator
(``python_names.texts``), and the design has to have an operator there, or a component whose
inside it does not write. What is advised has the form the text is used in (``_instead``).

A parameter given in two spellings is judged by the one a build writes, the last
(``design.value_of``, ticket 211).

The helper DATs the build docks are operators of the built file (``node_layout.docked_paths``,
which knows the name a link parameter gives one).
"""
from __future__ import annotations

import re
from typing import Iterable, Iterator, List, Optional, Sequence, Tuple

from . import custom_pars as _custom_pars
from . import design as _design
from . import menu_index as _menu_index
from . import node_layout as _layout
from . import param_names as _param_names
from . import param_values as _values
from . import python_names as _python
from . import wires as _wires

Path = Tuple[str, ...]

# What TouchDesigner's root holds in a .toe the builder writes: the project, the perform
# window the build writes beside it, and TouchDesigner's own three.
TOE_ROOT = "project1"
ROOT_CHILDREN = ("local", "perform", "project1", "sys", "ui")

# Parameters the KB gives the type ``op`` that take something else as well, by the label
# TouchDesigner gives them: the L-System SOP's "Image File", the Texture SOP's "Camera Name".
NOT_ONLY_AN_OPERATOR = frozenset({("SOP:lsystem", "colormap"), ("SOP:texture", "camera")})

# A pattern or several names: TouchDesigner's pattern matching, a list of names.
_PATTERN = re.compile(r"[*?\[\]^\s]")
_NO_TEXT = ('""', "''")


# --------------------------------------------------------------------------------------
# The rule
# --------------------------------------------------------------------------------------

def finds(at: Sequence[str], text: str) -> Optional[Path]:
    """The operator ``text`` points at when it is the value of a parameter of the operator
    at ``at``: both as names from TouchDesigner's root, the operator's own name last
    (``("project1", "geo1")``). None for a text that goes above the root."""
    if text.startswith("/"):
        place: List[str] = []
    elif text == "." or text.startswith("./"):
        place = list(at)                      # the operator itself
    else:
        place = list(at[:-1])                 # the network it stands in
    for name in text.split("/"):
        if name in ("", "."):
            continue
        if name == "..":
            if not place:
                return None
            place.pop()
        else:
            place.append(name)
    return tuple(place)


def text_for(at: Sequence[str], target: Sequence[str]) -> str:
    """The shortest text that finds ``target`` from a parameter of the operator at ``at``
    (``finds(at, text_for(at, target)) == target``): ``./`` and the rest for what is inside
    the operator itself, else the way up from its network and down to the target. For a
    component around it the way up begins at the operator (``./../..``): that is read one way
    only."""
    at, target = tuple(at), tuple(target)
    if target[:len(at)] == at and len(target) > len(at):
        return "./" + "/".join(target[len(at):])
    if at[:len(target)] == target and len(at) > len(target):
        return "/".join(["."] + [".."] * (len(at) - len(target)))
    network = at[:-1]
    same = 0
    while same < min(len(network), len(target)) and network[same] == target[same]:
        same += 1
    return "../" * (len(network) - same) + "/".join(target[same:])


def not_found(operator: str, param: str, text: str, fix: Optional[str] = None,
              same_name: int = 0) -> str:
    """The warning for one parameter whose text finds no operator. ``fix``: the text that
    finds the one operator of the name the text ends in; ``same_name``: how many the
    design has when that is more than one."""
    name = text.rstrip("/").split("/")[-1]
    head = (f"'{operator}': \"{param}\" is '{text}', which finds no operator: TouchDesigner "
            f"looks a name up in the network '{operator}' stands in, '../' goes one network "
            f"up from there and './' is '{operator}' itself.")
    if fix:
        return f"{head} Write '{fix}' for the '{name}' of the design."
    if same_name > 1:
        return f"{head} The design has {same_name} operators named '{name}': write the path of the one meant."
    return f"{head} The design has no operator named '{name}'."


# --------------------------------------------------------------------------------------
# A design
# --------------------------------------------------------------------------------------

def leaves(operator: str, param: str, text: str, fix: str) -> str:
    """The warning for a text that leaves the component a design builds (a ``.tox``, or a
    design whose kind of file is not known) while the design has an operator of the name
    it ends in beside ``operator``: ``fix`` finds that one (ticket 234)."""
    name = fix.split("/")[-1]
    return (f"'{operator}': \"{param}\" is '{text}', which leaves the component this design "
            f"builds: TouchDesigner looks a name up in the network '{operator}' stands in, and "
            f"'../' goes one network up from there. Write '{fix}' for the '{name}' beside "
            f"'{operator}'; leave it only if the one meant is outside the component.")


_NAMED_AT_MOST = 5      # names one sentence gives of a text that holds more of them


def right_in_a_toe_only(operator: str, where: str, found: Sequence[Tuple[str, str]]) -> str:
    """The warning for names that begin at the project of a .toe (ticket 283). ``where``:
    what of ``operator`` holds them (``"top"``, ``the script in "content"``). ``found``: each
    path with what finds the same operator in a .toe and in a .tox."""
    def listed(items: List[str]) -> str:
        if len(found) > _NAMED_AT_MOST:
            items = items + [f"{len(found) - _NAMED_AT_MOST} more"]
        return ", ".join(items[:-1]) + (" and " if len(items) > 1 else "") + items[-1]

    shown, one = found[:_NAMED_AT_MOST], len(found) == 1
    better = found[0][1] if one else listed([f"{fix} for '{path}'" for path, fix in shown])
    return (f"'{operator}': {where} names {listed([repr(path) for path, _fix in shown])}, which "
            f"{'is' if one else 'are'} right in a .toe only. A .tox holds one component of the "
            f"project's name, which stands wherever it is loaded, so there "
            f"{'the path finds' if one else 'the paths find'} nothing, or an operator of the "
            f"project that loads it. Write {better}, which {'finds' if one else 'find'} the "
            f"design's own in both; keep a path only where that project's operator is meant.")


def kb_index():
    """The KB's parameter records (``menu_index.installed``): empty without a KB."""
    return _menu_index.installed()


def takes_an_operator(index, token: str, code: str) -> bool:
    """The KB gives parameter ``code`` of the operator written as ``token`` the type ``op``
    (an old name leads to the current one), and it takes nothing else."""
    if (token, code) in NOT_ONLY_AN_OPERATOR:
        return False
    found = index.find(token, code)
    return bool(found) and found.menu.get("type") == "op"


def names_as_text(token: str, code: str, value, index=None) -> Optional[str]:
    """A list of operator names for a parameter that takes operators, as TouchDesigner
    writes several in one: the names with a space between (``["a", "b"]`` -> ``"a b"``).
    More than one name only where the KB says the parameter takes several
    (``MenuIndex.takes_several``): a Select TOP's "top" takes one TOP. None for anything
    else, which stays as it is given (ticket 251). ``index``: the KB's parameter records
    (``kb_index()`` when left out)."""
    if not isinstance(value, (list, tuple)) or not value or not all(
            isinstance(v, str) and v.strip() and not _PATTERN.search(v.strip())
            for v in value):
        return None
    index = kb_index() if index is None else index
    if not takes_an_operator(index, token, code) or (
            len(value) > 1 and not index.takes_several(token, code)):
        return None
    return " ".join(v.strip() for v in value)


def _judged_text(owner: str, code: str, value) -> Optional[str]:
    """The text a parameter's value is written as, or None for one nothing can judge: an
    expression, a text the build writes as one, a number, nothing, a pattern."""
    try:
        value, expr, promote = _values.value_and_expr(owner, code, value)
    except ValueError:
        return None                       # a value no build writes; another check names it
    if expr or not isinstance(value, str):
        return None
    if promote and _values.is_expression(value, code):
        return None
    text = value.strip()
    if not text or text in _NO_TEXT or _PATTERN.search(text):
        return None
    return text


def _expressions(name: str, value) -> Iterator[str]:
    """Every text in one value of a design that the build writes as an expression: the value
    itself, ``{"expr": ...}``, one component of a list, one item of a list of points or of
    uniforms (whose ``expr`` may be a list or an object of components)."""
    if isinstance(value, str):
        if _values.is_expression(value, name) or _values.is_extension(name):
            yield value
    elif isinstance(value, (list, tuple)):
        for one in value:
            yield from _expressions(name, one)
    elif _values.is_raw(value):
        if _values.is_extension(name):      # its text is Python whichever way it is given
            yield str(value[_values.RAW])
    elif isinstance(value, dict):
        given, inner = value.get("expr") or value.get("expression"), value.get("value")
        mode = str(value.get("mode") or "").lower()
        if not given and mode in ("expression", "expr"):
            given = inner
        if given:
            each = given.values() if isinstance(given, dict) else \
                given if isinstance(given, (list, tuple)) else [given]
            yield from (text for text in each if isinstance(text, str))
        elif mode != "constant":
            yield from _expressions(name, inner)
        for key, one in value.items():
            if key not in ("expr", "expression", "value", "mode"):
                yield from _expressions(name, one)


def _names_given(node, code: str, value, index) -> List[str]:
    """The names a parameter that takes operators is given as a plain text, or as a list."""
    joined = names_as_text(node.token, code, value, index)
    if joined is not None:
        return joined.split(" ")
    try:
        value, expr, promote = _values.value_and_expr(node.rel_path, code, value)
    except ValueError:
        return []
    if expr or not isinstance(value, str) or (promote and _values.is_expression(value, code)):
        return []
    return value.split()


def _from_the_project(nodes, texts, index, judged, of_the_design) -> Tuple[List[str], set]:
    """One warning (``right_in_a_toe_only``) for each parameter, set of uniforms and script
    of a design that names one of its operators from a .toe's project, and {(id(a node),
    parameter, name)} of the names in parameters they speak of. ``of_the_design(names, here)`` is
    ``_of_the_project`` for this design. A palette component's parameters are not written."""
    out: List[str] = []
    spoken: set = set()

    def begins(value) -> bool:        # a quick look, before anything is read as Python
        return value is not None and f"/{TOE_ROOT}/" in str(value)

    def say(node, where: str, names: Iterable[Tuple[str, str]], here: Path) -> List[str]:
        found = of_the_design(names, here)
        if found:
            out.append(right_in_a_toe_only(node.rel_path, where, found))
        return [name for name, _instead_of_it in found]

    def plain(names: Iterable[str]) -> List[Tuple[str, str]]:
        return [(name, "") for name in names]

    def in_python(node, name: str, value, here: Path, takes: bool = False) -> None:
        # an expression that only gives a text names an operator where one is taken
        say(node, f'the expression of "{name}"', (
            (text, use) for source in _expressions(name, value)
            for text, use in _python.texts(source, expression=True)
            if takes or use != _python.VALUE), here)

    for node in nodes:
        if node.is_palette:
            continue
        here = ("",) + node.scope + (node.name,)
        params = node.params_or_none() or {}
        own = _custom_pars.operator_defaults(node.raw)
        for name, default in own.items():
            if name not in params and begins(default):
                say(node, f'the default of "{name}"', plain(default.split()), here)
        if begins(node.raw.get("uniforms")):
            in_python(node, "uniforms", node.raw["uniforms"], here)
        if not node.token or not any(begins(value) for value in params.values()):
            continue
        codes = _param_names.codes_given(params, node.token)
        declared = _custom_pars.declared_names(node.raw)
        # given in two spellings: the last counts (design.value_of, ticket 211)
        for code, given in {codes.get(g, str(g).lower()): g for g in params}.items():
            value = _design.value_of(params, code, codes)
            if not begins(value):
                continue
            takes = given in own if given in declared else (
                (id(node.raw), code) not in judged
                and takes_an_operator(index, node.token, code))
            names = plain(_names_given(node, code, value, index)) if takes else []
            found = say(node, f'"{given}"', names, here)
            spoken.update((id(node.raw), code, name) for name in found)
            # a text of a component's own parameter is written as it is, never as Python
            if not found and not (given in declared and isinstance(value, str)):
                in_python(node, str(given), value, here, takes)
    for text in texts:
        if text.kind == "text" and begins(text.value):
            say(text.node, f'the script in "{text.field}"', _python.texts(text.value),
                ("",) + tuple(text.dat.split("/")[1:]))
    return out, spoken


def _instead(name: str, use: str, here: Path, target: Path) -> str:
    """What to write for ``name``, which finds ``target`` in a .toe: what finds it from
    ``here`` in any kind of file, in the form the text is used in (``python_names.texts``;
    ``""`` for the value of a parameter). A call keeps its name. A text that has a name or is
    compared stays a text, the operator's own ``.path``, with the ``/`` it ends in: the script
    may go on from there (``op(AT + 'b')``). A component around the asker is ``parent(2)`` in
    Python."""
    text = text_for(here, target)
    if not use:
        return f"'{text}'"
    up = len(here) - len(target) if here[:len(target)] == target else 0
    found = f"parent({up if up > 1 else ''})" if up else f"op('{text}')"
    if use not in _python.LOOKUPS:
        return found + (".path + '/'" if name.endswith("/") else ".path")
    if not up:
        return f"{use}('{text}')"
    return found if use in ("op", "opex") else f"{use}({found}.path)"


def _of_the_project(names: Iterable[Tuple[str, str]], here: Path, top: Path, there: set,
                    unknown: set) -> List[Tuple[str, str]]:
    """[(name, what to write instead)] for each of ``names``, given with what it is used for,
    that begins at a .toe's project and leads to an operator of the design."""
    out: dict = {}
    for name, use in names:
        target = finds((TOE_ROOT,), name) if name.startswith(f"/{TOE_ROOT}/") else None
        if not target or target[0] != TOE_ROOT or _PATTERN.search(name):
            continue
        place = target[1:]
        if place in there or any(place[:k] in unknown for k in range(1, len(place))):
            out.setdefault(name, {})[_instead(name, use, here, top + place)] = True
    return [(name, " or ".join(instead)) for name, instead in out.items()]


def findings(tree, *, toe: Optional[bool] = None, index=None,
             docked: Optional[Iterable[str]] = None, judged=(), texts=()) -> List[str]:
    """One warning for each parameter of the design read as ``tree`` (``design.read``)
    whose text finds no operator of the built file (``not_found``), and, unless that is a
    .toe, for each parameter, expression and script that names one from ``/project1``.

    ``toe``: True for a .toe, False for a .tox, None when not known (td_validate with no
    ``meta.mode``): a text that leaves the top level is judged in a .toe only. ``index``:
    the KB's parameter records (``kb_index()`` when left out). ``docked``: the
    helper DATs the build docks, as paths below the top level (``node_layout.docked_paths``
    of the design when left out). ``judged``: {(id(a node of the design), parameter)} that
    another check speaks of already. ``texts``: the texts of its DATs
    (``design_parts.Parts.texts``). Advice only: a design this cannot read gives none."""
    index = kb_index() if index is None else index
    nodes = list(tree.walk())
    if docked is None:
        docked = _layout.docked_paths(tree.network, as_tox=tree.as_tox)
    there = {n.scope + (n.name,) for n in nodes} | {tuple(p.split("/")) for p in docked}
    # what the design does not write the inside of: TouchDesigner's or a file's
    unknown = {n.scope + (n.name,) for n in nodes
               if _wires.filled_elsewhere(n.raw, n.listed)
               or (_design.is_comp_type(n.raw) and not n.holds)}
    by_name = {}
    for place in there:
        by_name.setdefault(place[-1], []).append(place)
    top = (TOE_ROOT,) if toe else ("",)       # a .tox's own name in the user's project is unknown
    copies = _copies(nodes, top)
    out, spoken = ([], set()) if toe else _from_the_project(
        nodes, texts, index, judged,
        lambda names, here: _of_the_project(names, here, top, there, unknown))
    for node in nodes:
        params = node.params_or_none()
        if not params or not node.token:
            continue
        codes = _param_names.codes_given(params, node.token)
        here = top + node.scope + (node.name,)
        last = {}         # given in two spellings: the last counts (design.value_of, ticket 211)
        for given in params:
            last[codes.get(given, str(given).lower())] = given
        for code, given in last.items():
            if not takes_an_operator(index, node.token, code) \
                    or (id(node.raw), code) in judged:
                continue
            value = _design.value_of(params, code, codes)
            # a list of names is written as the names with a space between: each is judged
            joined = names_as_text(node.token, code, value, index)
            each = [_judged_text(node.rel_path, code, v)
                    for v in (joined.split(" ") if joined is not None else [value])]
            for text in each:
                if text is None or (id(node.raw), code, text) in spoken:
                    continue
                target = finds(here, text)
                if target is None:
                    continue
                if not toe and target[:len(top)] != top:          # it leaves the component
                    beside = node.scope + target[-1:]
                    if target and target[-1] != node.name and beside in there:
                        out.append(leaves(node.rel_path, str(given), text,
                                          fix=text_for(here, top + beside)))
                    continue
                if not _finds_nothing(target, top, toe, there, unknown, copies):
                    continue
                name = target[-1]
                same = by_name.get(name, [])
                fix = text_for(here, top + same[0]) if len(same) == 1 else None
                out.append(not_found(node.rel_path, str(given), text, fix=fix,
                                     same_name=len(same)))
    return out


def _copies(nodes, top: Path) -> List[Tuple[Optional[Path], str]]:
    """(the network, from the root, what a name in it begins with) of the copies each
    Replicator COMP makes when the project runs (ticket 290). The network is None when the
    design cannot tell it, and the beginning "" when it cannot tell the names.

    ``destination`` starts at "..", the network the Replicator stands in, and ``opprefix`` at
    "item"; TouchDesigner puts the prefix before every name it takes from the table. How it
    reads another ``destination`` was not measured, so what either reading finds counts:
    from the Replicator's network, as in any parameter, or from inside it, as for ".."."""
    out: List[Tuple[Optional[Path], str]] = []
    for node in nodes:
        if node.token != "COMP:replicator":
            continue
        params = node.params_or_none() or {}
        codes = _param_names.codes_given(params, node.token)

        def text(code: str, start: str) -> Optional[str]:
            value = _design.value_of(params, code, codes)
            return start if value is None else _judged_text(node.rel_path, code, value)

        named = text("namefromtable", "rowindex") and text("opprefix", "item") or ""
        at, where = top + node.scope + (node.name,), text("destination", "..")
        networks = {None} if where is None else \
            {finds(at, where), finds(at + ("",), where)} - {None}
        out.extend((network, named) for network in networks)
    return out


def _finds_nothing(target: Path, top: Path, toe: Optional[bool], there: set,
                   unknown: set, copies: Sequence[Tuple[Optional[Path], str]] = ()) -> bool:
    """The built file holds no operator at ``target`` (names from the root), as far as
    the design can tell."""
    if target[:len(top)] != top:              # the text leaves the top level
        if not toe:
            return False                      # a .tox's parent, or the kind of file not known
        return bool(target) and target[0] not in ROOT_CHILDREN
    place = target[len(top):]
    if not place or place in there:
        return False
    # inside something whose inside the design does not write: nobody can tell
    if any(place[:k] in unknown for k in range(1, len(place))):
        return False
    # a copy a Replicator COMP makes, or something inside one
    return not any(
        network in (None, target[:k]) and target[k].startswith(named)
        for k in range(len(top), len(target)) if target[len(top):k + 1] not in there
        for network, named in copies)
