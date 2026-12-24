"""The names a piece of Python of a design writes out: an expression, or the script of a DAT.

``texts`` gives them as TouchDesigner's own Python reads the source, with Python's parser. Read
as plain text, a comment or a docstring that speaks of ``/project1/ctrl`` would count as a
script that asks for it (ticket 263). Nothing is run, and a source the parser does not take
(GLSL, a table, a line that is not finished) names nothing.
"""
from __future__ import annotations

import ast
import warnings
from typing import List

_NESTED = 3     # run("run(...)"): how deep a script inside a script is read


def texts(source: str, *, expression: bool = False, _depth: int = 0) -> List[str]:
    """Every text ``source`` writes out whole, in the order it stands there.

    Left out: a text that stands alone in a script (a docstring), and one that is only a
    part of a longer one (``'/project1/deck' + str(i)``, ``f'/project1/deck{i}'``): what
    it names is not known. The text ``run`` is given is a script itself, and read as one.
    ``expression``: the source is the expression of a parameter, where a text alone is what
    the parameter gets."""
    try:
        with warnings.catch_warnings():         # '\d' in the text of a person's script
            warnings.simplefilter("ignore")
            tree = ast.parse(source.strip() if expression else source,
                             mode="eval" if expression else "exec")
        nodes = sorted((n for n in ast.walk(tree) if hasattr(n, "lineno")),
                       key=lambda n: (n.lineno, n.col_offset))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    parts, scripts = set(), set()
    for node in nodes:
        if isinstance(node, ast.Expr):
            parts.add(id(node.value))
        elif isinstance(node, ast.JoinedStr):
            parts.update(id(value) for value in node.values)
        elif isinstance(node, ast.BinOp):
            parts.update((id(node.left), id(node.right)))
        elif isinstance(node, ast.Call) and node.args \
                and getattr(node.func, "id", getattr(node.func, "attr", "")) == "run":
            scripts.add(id(node.args[0]))
    out: List[str] = []
    for node in nodes:
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)) \
                or id(node) in parts:
            continue
        if id(node) in scripts:
            out += texts(node.value, _depth=_depth + 1) if _depth < _NESTED else []
        else:
            out.append(node.value)
    return out
