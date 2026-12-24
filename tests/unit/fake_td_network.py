"""A stand-in for a TouchDesigner network that a script can work in: operators that are
made, renamed, wired and deleted, parameters with modes, references by name.

Unlike ``fake_td_tree`` (a tree the error tools read) it does what a script tells it, the way
TouchDesigner 2025.33550 was measured to (readings of 24 December 2026, tickets 223, 227):

* a plain value given to a parameter that follows an expression makes its mode CONSTANT;
  the text stays in ``.expr``
* ``connect()`` with something it cannot take, a component or another family, raises and
  leaves the wires as they were. No call was seen that makes no wire and says nothing
* a Composite and a Switch TOP have one empty input after the last wire and no other: an
  input after that is an ``IndexError``, a second wire from the same operator is a wire, and
  a disconnect closes the gap
* the wire from a component has the component as its ``owner``; ``inputs`` of the operator it
  goes to holds the Out operator inside
* a new operator's parameter can follow an expression from the start (162 of 11,080 do)
* a parameter of a deleted operator raises when it is read
* ``evalOPs()`` of a reference that finds nothing is an empty list

Not measured, on the safe side: a parameter acts as its value, so every use of it as one, its
truth value too, evaluates it, and raises when its expression does (``BROKEN``).

``network()`` gives the module that stands for ``td``. ``reads`` counts what is asked of
parameters, so a test can say that nothing was read.
"""
from __future__ import annotations

import enum
import fnmatch
import itertools
import types


class ParMode(enum.Enum):
    CONSTANT = 0
    EXPRESSION = 1
    EXPORT = 2
    BIND = 3


class tdError(Exception):  # noqa: N801 - TouchDesigner's name
    pass


class tdAttributeError(tdError, AttributeError):  # noqa: N801
    pass


BROKEN = "1/0"      # in an expression: it raises when it is evaluated
MANY_INPUTS = ("compositeTOP", "switchTOP")


class Par:
    def __init__(self, owner, name, default=""):
        self.owner, self.name, self.default = owner, name, default
        self._val, self._expr, self._bind, self._mode = default, "", "", ParMode.CONSTANT
        self._own = ""
        if str(default).startswith("me."):      # some parameters follow one from the start
            self._val, self._own, self.expr = 0, default, default

    @property
    def mode(self):
        if not self.owner.valid:
            raise tdError("Invalid Par object.")
        self.owner._td.reads += 1
        return self._mode

    @mode.setter
    def mode(self, mode):
        self._mode = mode

    @property
    def val(self):
        return self._val

    @val.setter
    def val(self, value):
        self._val, self._mode = value, ParMode.CONSTANT

    @property
    def expr(self):
        return self._expr

    @expr.setter
    def expr(self, text):
        self._expr, self._mode = text, ParMode.EXPRESSION

    @property
    def bindExpr(self):  # noqa: N802
        return self._bind

    @bindExpr.setter
    def bindExpr(self, text):  # noqa: N802
        self._bind, self._mode = text, ParMode.BIND

    @property
    def isDefault(self):  # noqa: N802
        if self._own:
            return self._mode is ParMode.EXPRESSION and self._expr == self._own
        return self._mode is ParMode.CONSTANT and self._val == self.default

    def evalOPs(self):  # noqa: N802
        around = self.owner.parent()
        found = []
        for name in str(self._val).split():
            if isinstance(self._val, OP):
                return [self._val]
            if name.startswith("/"):
                found += [o for o in [self.owner._td.op(name)] if o]
            else:
                found += [o for o in around.children if fnmatch.fnmatchcase(o.name, name)]
        return found

    def eval(self):
        if self._mode is ParMode.EXPRESSION and BROKEN in self._expr:
            raise ZeroDivisionError("division by zero")
        if self.name in OPERATOR_PARS:
            return next(iter(self.evalOPs()), None)
        return self._val

    def __iadd__(self, more):
        return self.eval() + more

    def __bool__(self):
        return bool(self.eval())

    def __eq__(self, other):
        return self.eval() == other

    __hash__ = object.__hash__


class ParCollection:
    def __init__(self, owner, **defaults):
        object.__setattr__(self, "owner", owner)
        object.__setattr__(self, "_all", {n: Par(owner, n, d) for n, d in defaults.items()})

    def __getattr__(self, name):
        try:
            return self._all[name]
        except KeyError:
            raise tdAttributeError(f"'td.ParCollection' object has no attribute '{name}'") from None

    def __setattr__(self, name, value):
        getattr(self, name).val = value

    def __getitem__(self, name):
        return self._all.get(name)

    def __setitem__(self, name, value):
        setattr(self, name, value)


class Connector:
    def __init__(self, owner, is_input, index=0):
        self.owner, self.isInput, self.index, self.connections = owner, is_input, index, []
        self.inside = None      # of a component: the In or Out operator behind it

    @property
    def family(self):
        return (self.inside or self.owner).family

    def connect(self, target):
        if not isinstance(target, Connector):
            if not isinstance(target, OP) or target.isCOMP and self.isInput:
                raise tdError("Invalid number or type of arguments. See help for details.")
            target = (target.outputConnectors if self.isInput else target.inputConnectors)[0]
        if self.family != target.family:
            raise tdError("Invalid number or type of arguments. See help for details.")
        into, out = (self, target) if self.isInput else (target, self)
        into._take_off()
        into.connections.append(out)
        out.connections.append(into)
        into.owner.keep_one_empty_input()

    def _take_off(self):
        for other in self.connections:
            other.connections.remove(self)
        self.connections.clear()

    def disconnect(self):
        self._take_off()
        self.owner.keep_one_empty_input()


OPERATOR_PARS = {"geometry", "lights", "material", "top", "tops", "chop", "dat", "panels",
                 "op", "pixeldat", "computedat", "pdat", "vdat"}
PARS = {
    "renderTOP": {"geometry": "*", "lights": "*", "camera": "cam1"},
    "geometryCOMP": {"material": "", "tx": 0.0, "externaltox": "", "enableexternaltox": True},
    "baseCOMP": {"externaltox": "", "enableexternaltox": True, "Speed": 1.0},
    "feedbackTOP": {"top": ""},
    "compositeTOP": {"tops": ""},
    "chopexecuteDAT": {"chop": ""},
    "datexecuteDAT": {"dat": ""},
    "panelexecuteDAT": {"panels": ".."},
    "parameterexecuteDAT": {"op": ""},
    "selectTOP": {"top": ""},
    "noiseTOP": {"period": 1.0, "amp": 0.5, "seed": 1.0},
    "noiseCHOP": {"rate": "me.time.rate", "period": 1.0},
    "glslTOP": {"pixeldat": "", "computedat": "", "mode": "vertexpixel"},
    "textDAT": {"file": ""},
}


class OP:
    _ids = itertools.count(1)

    def __init__(self, td, around, op_type, name):
        self._td, self._around, self.OPType, self.name = td, around, op_type, name
        self.id, self.valid, self.children, self.docked = next(self._ids), True, [], []
        self.par = ParCollection(self, **PARS.get(op_type, {}))
        self.family = next(f for f in ("COMP", "TOP", "CHOP", "SOP", "DAT", "MAT", "POP")
                           if op_type.endswith(f))
        self.isCOMP = self.family == "COMP"
        self.allowCooking, self.text, self.storage, self.dock = True, "", {}, None
        self.nodeX = self.nodeY = 0
        self.inputConnectors = [Connector(self, True, n)
                                for n in range(1 if op_type in MANY_INPUTS else 2)]
        self.outputConnectors = [Connector(self, False)]
        self.cooked = 0

    @property
    def path(self):
        if self._around is None:
            return "/"
        return self._around.path.rstrip("/") + "/" + self.name

    def parent(self, *_):
        return self._around

    def op(self, path):
        if str(path).startswith("/"):
            return self._td.op(path)
        at = self
        for step in str(path).split("/"):
            at = at.parent() if step == ".." else next(
                (o for o in at.children if o.name == step), None)
            if at is None:
                return None
        return at

    def create(self, op_type, name=None):
        op_type = getattr(op_type, "__name__", op_type)
        taken = {o.name for o in self.children}
        stem = (name or op_type.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")).rstrip("0123456789")
        if name is None or name in taken:
            name = next(f"{stem}{n}" for n in itertools.count(1) if f"{stem}{n}" not in taken)
        made = OP(self._td, self, op_type, name)
        self.children.append(made)
        return made

    def copy(self, other, name=None):
        if self.family == "DAT":
            self.text = other.text
            return None
        made = self.create(other.OPType, name or other.name)
        made.text = other.text
        return made

    def destroy(self):
        for gone in [self, *self.findChildren()]:
            gone.valid = False
        self._around.children.remove(self)

    def write(self, *texts):
        self.text += "".join(texts)

    def clear(self):
        self.text = ""

    @property
    def inputs(self):
        return [wire.inside or wire.owner for c in self.inputConnectors for wire in c.connections]

    def keep_one_empty_input(self):
        if self.OPType in MANY_INPUTS:
            wired = [c for c in self.inputConnectors if c.connections]
            self.inputConnectors[:] = wired + [Connector(self, True)]
            for index, connector in enumerate(self.inputConnectors):
                connector.index = index

    def findChildren(self, type=None, depth=None, maxDepth=None, **_):  # noqa: A002, N802, N803
        found = []
        for child in self.children:
            found.append(child)
            if 1 not in (depth, maxDepth):
                found += child.findChildren()
        return [o for o in found if type is None or o.isCOMP]

    def cook(self, force=False):
        self.cooked += 1

    def pars(self, *_):
        return list(self.par._all.values())

    def errors(self, recurse=False):
        return ""

    warnings = scriptErrors = errors


class COMP(OP):
    """Only a name to ask for components by."""


def network() -> types.ModuleType:
    td = types.ModuleType("td")
    td.reads = 0
    root = OP(td, None, "baseCOMP", "")

    class OPShortcut:
        """``op``: called with a path it gives an operator, and ``op.Clock`` is a shortcut."""

        def __call__(self, path):
            return find(path)

        def __getattr__(self, name):
            raise tdError(f"There is no global OP Shortcut named {name}")

    def find(path):
        path = str(path)
        if path == "/":
            return root
        return root.op(path.strip("/")) if path.startswith("/") else None

    td.root, td.op = root, OPShortcut()
    td.OP, td.Par, td.ParCollection, td.Connector, td.COMP = OP, Par, ParCollection, Connector, COMP
    td.ParMode, td.parent = ParMode, lambda *a: None
    td.ui = types.SimpleNamespace()
    td.project = types.SimpleNamespace(folder="C:/show", name="show.4.toe")
    for name in ("ops", "absTime", "app", "iop", "ipar", "ext", "mod", "families", "monitors",
                 "licenses", "sysinfo"):
        setattr(td, name, object())
    td.__all__ = ["ParMode"]
    root.create("baseCOMP", "project1")
    return td
