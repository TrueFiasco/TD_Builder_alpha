"""The names a piece of Python of a design writes out: an expression, or the script of a DAT.

``texts`` gives them as TouchDesigner's own Python reads the source, with Python's parser, each
with what the source uses it for. Read as plain text, a comment or a docstring that speaks of
``/project1/ctrl`` would count as a script that asks for it (ticket 263), and an OSC address
or a line of JSON as the path of an operator (ticket 283). Nothing is run, and a source the
parser does not take (GLSL, a table, a line that is not finished) names nothing.
"""
from __future__ import annotations

import ast
import warnings
from typing import Dict, Iterator, List, Set, Tuple

# The calls that look an operator up by its path: op('x'), parent().ops('x*'), mod('x').go().
LOOKUPS = frozenset({"op", "opex", "ops", "mod"})
KEPT = "kept"       # a text that is looked up by a name it has, or is compared with a .path
VALUE = "value"     # the whole expression is this text: what the parameter gets
_NOT_A_NAME = ""    # an argument of another call, a key, a part of a longer text, a docstring

_NESTED = 3         # run("run(...)"): how deep a script inside a script is read


def texts(source: str, *, expression: bool = False, _depth: int = 0) -> List[Tuple[str, str]]:
    """[(text, what it is used for)] of every text ``source`` writes out whole and may name an
    operator with, in the order it stands there. The use is one of ``LOOKUPS`` (the text is an
    argument of that call), ``KEPT``, or ``VALUE``.

    Left out, since the source does not say that they name an operator or which one:
    a part of a longer text (``'/project1/deck' + str(i)``, ``f'/project1/deck{i}'``), an
    argument of any other call (``sendOSC('/project1/ctrl', [1])``), a key, a text that is
    compared with anything but a ``.path``, one that stands alone (a docstring, a DAT that
    holds JSON), and one that only has a name (``_looked_up``). The text ``run`` is given is a script itself and read as one, unless it runs
    from another operator (``fromOP``). ``expression``: the source is the expression of a
    parameter."""
    try:
        with warnings.catch_warnings():         # '\d' in the text of a person's script
            warnings.simplefilter("ignore")
            tree = ast.parse(source.strip() if expression else source,
                             mode="eval" if expression else "exec")
        found: List[Tuple[int, int, List[Tuple[str, str]]]] = []
        _read(tree.body if expression else tree, VALUE if expression else _NOT_A_NAME,
              found, _looked_up(tree), _depth)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    return [one for _line, _column, some in sorted(found, key=lambda f: f[:2]) for one in some]


def _is_text(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _called(node: ast.AST) -> str:
    """The last name of ``x``, ``self.x`` and ``op('y').x``, or ""."""
    return getattr(node, "id", getattr(node, "attr", ""))


def _compares_a_path(node: ast.Compare) -> bool:
    return any(isinstance(side, ast.Attribute) and side.attr == "path"
               for side in (node.left, *node.comparators))


def _given_names(node: ast.AST) -> Iterator[Tuple[List[ast.AST], ast.AST]]:
    """(what gets it, the value) for each value ``node`` gives a name to, one by one."""
    if isinstance(node, ast.Assign):
        yield node.targets, node.value
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and node.value:
        yield [node.target], node.value
    elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
        yield [node.target], node.iter
    elif isinstance(node, ast.arguments):
        some = [*node.posonlyargs, *node.args]
        for arg, value in [*zip(some[len(some) - len(node.defaults):], node.defaults),
                           *zip(node.kwonlyargs, node.kw_defaults)]:
            if value:
                yield [ast.Name(arg.arg)], value


def _looked_up(tree: ast.AST) -> Set[int]:
    """The ids of the values in ``tree`` that go on as the path of an operator. A name stands
    for its value: ``AT = '/project1/ctrl'`` is a path where the same source looks ``AT`` up
    (``op(AT)``, ``AT == o.path``, ``op(p) for p in AT``) or gives it to a parameter, and an
    address where it sends to it. What is given back (``return``) counts as a path. Names are
    matched across the whole source, whatever their scope and the order of the lines."""
    kept: Set[int] = set()
    used: Set[str] = set()
    waiting: Dict[str, List[ast.AST]] = {}      # the values each name was given
    todo: List[ast.AST] = []                    # what is looked up, still to be read

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _called(node.func) in LOOKUPS:
            for arg in node.args:
                todo.append(arg)
        elif isinstance(node, ast.Compare) and _compares_a_path(node):
            todo.append(node)
        elif isinstance(node, (ast.Return, ast.Yield, ast.Lambda)):
            kept.add(id(node.body if isinstance(node, ast.Lambda) else node.value))
        for targets, value in _given_names(node):
            for target in (t for one in targets for t in getattr(one, "elts", [one])):
                waiting.setdefault(_called(target), []).append(value)
                if isinstance(target, ast.Attribute) and _called(target.value) == "par":
                    kept.add(id(value))
                    todo.append(value)
    while todo:                     # at = FIRST; op(at): FIRST is looked up as well
        for name in {_called(node) for node in ast.walk(todo.pop())} - used - {""}:
            used.add(name)
            for value in waiting.get(name, ()):
                if id(value) not in kept:
                    kept.add(id(value))
                    todo.append(value)
    return kept


def _read(node: ast.AST, use: str, found: list, kept: Set[int], depth: int) -> None:
    """Add the texts in ``node`` to ``found``. ``use``: what the source does with the value of
    ``node``; whatever only chooses or holds texts (a list, ``a if b else c``) hands it on.
    ``kept``: the values that are looked up by the name they have (``_looked_up``)."""
    if _is_text(node):
        if use:
            found.append((node.lineno, node.col_offset, [(node.value, use)]))
        return
    if isinstance(node, ast.Call):
        name = _called(node.func)
        args = node.args
        if name == "run" and args and _is_text(args[0]):
            if depth < _NESTED and not any(k.arg == "fromOP" for k in node.keywords):
                found.append((args[0].lineno, args[0].col_offset,
                              texts(args[0].value, _depth=depth + 1)))
            args = args[1:]
        uses = [(a, name if name in LOOKUPS else _NOT_A_NAME) for a in args]
        uses += [(node.func, _NOT_A_NAME)] + [(k.value, _NOT_A_NAME) for k in node.keywords]
    elif isinstance(node, ast.Compare):
        its_use = KEPT if _compares_a_path(node) else _NOT_A_NAME
        uses = [(side, its_use) for side in (node.left, *node.comparators)]
    elif isinstance(node, ast.BinOp):           # a list and more is a list, a text and more not
        whole = isinstance(node.op, ast.Add)
        uses = [(s, use if whole and isinstance(s, (ast.List, ast.Tuple)) else _NOT_A_NAME)
                for s in (node.left, node.right)]
    elif isinstance(node, ast.IfExp):
        uses = [(node.test, _NOT_A_NAME), (node.body, use), (node.orelse, use)]
    elif isinstance(node, ast.Subscript):       # one of a list; what is asked for is a key
        uses = [(node.value, use), (node.slice, _NOT_A_NAME)]
    elif isinstance(node, ast.Dict):
        uses = [(k, _NOT_A_NAME) for k in node.keys if k] + [(v, use) for v in node.values]
    elif isinstance(node, (ast.BoolOp, ast.List, ast.Tuple, ast.Set, ast.Starred)):
        uses = [(child, use) for child in ast.iter_child_nodes(node)]
    else:
        uses = [(child, KEPT if id(child) in kept else _NOT_A_NAME)
                for child in ast.iter_child_nodes(node)]
    for child, its_use in uses:
        _read(child, its_use, found, kept, depth)
