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
from typing import List, Tuple

# The calls that look an operator up by its path: op('x'), parent().ops('x*'), mod('x').go().
LOOKUPS = frozenset({"op", "opex", "ops", "mod"})
KEPT = "kept"       # the text goes on as a text: a name, a list, a default, a comparison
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
    compared with anything but a ``.path``, and one that stands alone (a docstring, a DAT that
    holds JSON). The text ``run`` is given is a script itself and read as one, unless it runs
    from another operator (``fromOP``). ``expression``: the source is the expression of a
    parameter."""
    try:
        with warnings.catch_warnings():         # '\d' in the text of a person's script
            warnings.simplefilter("ignore")
            tree = ast.parse(source.strip() if expression else source,
                             mode="eval" if expression else "exec")
        found: List[Tuple[int, int, List[Tuple[str, str]]]] = []
        _read(tree.body if expression else tree, VALUE if expression else _NOT_A_NAME,
              found, _depth)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    return [one for _line, _column, some in sorted(found, key=lambda f: f[:2]) for one in some]


def _is_text(node) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _read(node: ast.AST, use: str, found: list, depth: int) -> None:
    """Add the texts in ``node`` to ``found``. ``use``: what the source does with the value of
    ``node``; whatever only chooses or holds texts (a list, ``a if b else c``) hands it on."""
    if _is_text(node):
        if use:
            found.append((node.lineno, node.col_offset, [(node.value, use)]))
        return
    if isinstance(node, ast.Call):
        name = getattr(node.func, "id", getattr(node.func, "attr", ""))
        args = node.args
        if name == "run" and args and _is_text(args[0]):
            if depth < _NESTED and not any(k.arg == "fromOP" for k in node.keywords):
                found.append((args[0].lineno, args[0].col_offset,
                              texts(args[0].value, _depth=depth + 1)))
            args = args[1:]
        uses = [(a, name if name in LOOKUPS else _NOT_A_NAME) for a in args]
        uses += [(node.func, _NOT_A_NAME)] + [(k.value, _NOT_A_NAME) for k in node.keywords]
    elif isinstance(node, ast.Compare):
        sides = [node.left, *node.comparators]
        path = any(isinstance(s, ast.Attribute) and s.attr == "path" for s in sides)
        uses = [(s, KEPT if path else _NOT_A_NAME) for s in sides]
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
        # what is given a name, looped over or given back is kept; the rest is not a name
        kept = [getattr(node, "iter", None)]
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr,
                             ast.Return, ast.Yield)):
            kept.append(node.value)
        elif isinstance(node, ast.Lambda):
            kept.append(node.body)
        elif isinstance(node, ast.arguments):
            kept += [*node.defaults, *node.kw_defaults]
        uses = [(child, KEPT if any(child is k for k in kept) else _NOT_A_NAME)
                for child in ast.iter_child_nodes(node)]
    for child, its_use in uses:
        _read(child, its_use, found, depth)
