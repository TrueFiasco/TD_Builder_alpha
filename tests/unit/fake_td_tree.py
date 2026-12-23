"""A small stand-in for a TouchDesigner project: operators in a tree, with the few
things the live error tools read from them.

``Tree`` is what the webserver's modules see as ``td`` (``op``, ``root``, ``DAT``,
``COMP``); ``Tree.add`` makes an operator. An operator's ``errors`` / ``warnings`` /
``scriptErrors`` text is given the way TouchDesigner writes it, ``(<path>)`` at the
end of each entry included; asked with ``recurse=True`` an operator answers with its
own text and that of everything below it, as TouchDesigner does.

Used by test_one_error_collector.py (ticket 61): one network, read by five tools.
"""
from __future__ import annotations


class Chan:
    def __init__(self, value):
        self._value = value

    def eval(self):
        return self._value


class Par:
    """A parameter: ``eval()`` gives the operator it points at, else its text."""

    def __init__(self, val="", target=None):
        self.val, self._target = val, target

    def eval(self):
        return self._target if self._target is not None else self.val


class _Pars:
    pass


class Op:
    valid = True

    def __init__(self, tree, path, op_type, *, errors="", warnings="", script="",
                 text="", chans=None, rows=None, dock=None):
        self._tree = tree
        self.path, self.OPType = path, op_type
        self.name = path.rsplit("/", 1)[-1]
        self._errors, self._warnings, self._script = errors, warnings, script
        self.text = text
        self._chans = dict(chans or {})
        self._rows = [list(r) for r in rows] if rows is not None else None
        self.children, self.docked = [], []
        self.dock = dock
        if dock is not None:
            dock.docked.append(self)
        self.par = _Pars()
        self.nodeX = self.nodeY = 0
        self.cooked = 0
        self.asked = []          # every errors()/warnings()/scriptErrors() call

    def __repr__(self):
        return f"<{self.OPType} {self.path}>"

    # -- the tree ---------------------------------------------------------------
    def parent(self):
        if self.path == "/":
            return None
        return self._tree.op(self.path.rsplit("/", 1)[0] or "/")

    def op(self, name):
        return next((c for c in self.children if c.name == name), None)

    def _below(self):
        for child in self.children:
            yield child
            yield from child._below()

    def findChildren(self, type=None, depth=None, maxDepth=None, **_kw):  # noqa: A002, N802, N803
        found = list(self.children) if 1 in (depth, maxDepth) else list(self._below())
        if type is not None:
            found = [o for o in found if o.OPType.endswith(type.family)]
        return found

    # -- what the error tools read -------------------------------------------------
    def _text(self, own, recurse, what):
        self.asked.append((what, recurse))
        parts = [getattr(self, own)]
        if recurse:
            parts += [getattr(o, own) for o in self._below()]
        return "\n".join(p.strip("\n") for p in parts if p)

    def errors(self, recurse=False):
        return self._text("_errors", recurse, "errors")

    def warnings(self, recurse=False):
        return self._text("_warnings", recurse, "warnings")

    def scriptErrors(self, recurse=False):  # noqa: N802 - TouchDesigner's name
        return self._text("_script", recurse, "scriptErrors")

    def cook(self, force=False):
        self.cooked += 1

    def chan(self, name):
        return Chan(self._chans[name]) if name in self._chans else None

    # -- a table DAT (the Error DAT) ---------------------------------------------
    @property
    def numRows(self):  # noqa: N802
        return len(self._rows or [])

    def __getitem__(self, key):
        row, col = key
        if isinstance(col, str):
            col = self._rows[0].index(col)
        return self._rows[row][col]


class _Family:
    def __init__(self, family):
        self.family = family


class Tree:
    """Stands in for the ``td`` module."""

    DAT = _Family("DAT")
    COMP = _Family("COMP")

    def __init__(self):
        self._ops = {}
        self.root = Op(self, "/", "rootCOMP")
        self._ops["/"] = self.root

    def op(self, path):
        return self._ops.get(str(path)) if path is not None else None

    def add(self, path, op_type, **kw) -> Op:
        made = Op(self, path, op_type, **kw)
        self._ops[path] = made
        made.parent().children.append(made)
        return made

    def delete(self, path):
        gone = self._ops.pop(path)
        gone.valid = False
        gone.parent_was = path.rsplit("/", 1)[0] or "/"
        self._ops[gone.parent_was].children.remove(gone)
