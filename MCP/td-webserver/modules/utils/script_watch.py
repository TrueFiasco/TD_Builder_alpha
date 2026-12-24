"""What a script did that nobody says (ticket 227, MCP API 1.25.0).

A script can end an expression, leave a reference that finds nothing, call ``connect()``
without getting a wire, or work inside a component whose cooking is off or that is loaded
from a file at the next start. TouchDesigner says nothing about any of these, and the
error tools rightly answer "no error". ``Watch`` notes them while the script runs;
``Watch.report`` gives what is worth saying, or None.

**How.** ``Watch.follow`` changes the script's syntax tree in two places, both in place:

* what an attribute or an item is assigned to: ``X.par.tx = 5`` runs as
  ``watch.target(X.par, "tx").tx = 5``. ``target`` gives back ``X.par`` itself, or, where
  the assignment is worth a look, a stand-in that makes the same assignment and looks
  before and after it. ``X`` is evaluated once, as before.
* a few methods (``METHODS``) and ``op``: ``X.connect(Y)`` runs as
  ``watch.method(X.connect)(Y)``.

Anything that is not TouchDesigner's own object is given back untouched. What the watch
itself reads never raises into the script, and what the script raises comes out as it is.
After ``report`` the watch does nothing any more: a function the script leaves behind
(``run(f, delayFrames=1)``) calls through it for ever.

A parameter acts as its value: even ``if par`` evaluates it, and raises when its expression
does. So the watch compares what it was given with None and never asks for its truth.

**What it costs.** A mode takes 3 to 5 microseconds to read (2025.33550), all modes below
400 operators 60 ms. So only what the script assigns is read, each parameter once, and
after ``MOST_LOOKS`` changes the rest of the script runs unwatched (the report says so). Of
the operators it only asks for, as many are kept. The references of the project are read
only by a script that deletes or renames, and given up after ``MOST_SECONDS``: then nothing
is said about them.

**What it does not see.** Every change that is neither an assignment to an operator or its
parameters nor a call of ``METHODS``: ``setInputs``, ``loadTox``, ``store``, ``appendRow`` and
its like, ``t[0, 0] = ...`` on a table, ``appendCustomPage``. A changed DAT that a shader only
includes, without a ``main`` of its own. Operators a script reaches by ``children``,
``findChildren`` or ``ops`` and only reads; an item assigned through a name
(``p = X.par; p["tx"] = 5``); what a callback or a ``run(...)`` does later. A script that fails
gets no report.

Imports nothing from ``td``: the classes come in with ``Watch(td)``.
"""

import ast
import builtins
import time
from typing import Any, Callable, Dict, List, Optional

from utils.glsl import SHADER_SOURCE_PARS, op_type_of
from utils.td_errors import cooking_off_at, project_ops

WATCH = "__watched_by_the_component__"  # the name a script finds the watch under
MOST_LOOKS = 1000
MOST_SECONDS = 0.005
SHOWN = 5         # entries of one kind in an answer; the rest is counted
_TEXT_MAX = 80    # of an expression or a reference

METHODS = frozenset({"op", "create", "copy", "copyOPs", "destroy", "connect", "write", "clear"})
_INSIDE_ITSELF = frozenset({"create", "copy", "copyOPs"})   # methods that fill a component

# Reference parameters that find nothing without a word from TouchDesigner although the
# operator is in use (read on 2025.33550, ticket 227). It warns about the other ones, and
# the check after an edit shows those warnings.
SILENT_REFERENCES = {
	"renderTOP": ("geometry", "lights"),
	"geometryCOMP": ("material",),
	"feedbackTOP": ("top",),
	"compositeTOP": ("tops",),
	"chopexecuteDAT": ("chop",),
	"datexecuteDAT": ("dat",),
	"panelexecuteDAT": ("panels",),
	"parameterexecuteDAT": ("op",),
}
_REFERENCE_NAMES = frozenset(name for names in SILENT_REFERENCES.values() for name in names)
_NOTED_NAMES = _REFERENCE_NAMES | frozenset(SHADER_SOURCE_PARS)


def _cut(text: Any) -> str:
	text = " ".join(str(text).split())
	return text if len(text) <= _TEXT_MAX else text[:_TEXT_MAX].rstrip() + "..."


def _mode(par: Any) -> str:
	"""``"CONSTANT"``, ``"EXPRESSION"``, ``"BIND"`` or ``"EXPORT"``."""
	mode = par.mode
	return str(getattr(mode, "name", mode)).rsplit(".", 1)[-1].upper()


def loaded_from_file(container: Any) -> Optional[Dict[str, str]]:
	"""The nearest component, ``container`` or one above it, that TouchDesigner loads from
	a file when the project starts: ``{"path", "file"}`` with the file's name alone. An
	edit inside it is gone then, unless the file is written. None without one."""
	try:
		while container is not None:
			pars = getattr(container, "par", None)
			file = getattr(pars, "externaltox", None)
			if file is not None:
				file = str(file.eval() or "").strip()
				on = getattr(pars, "enableexternaltox", None)
				if file and (on is None or on.eval()):
					return {"path": str(container.path),
							"file": file.replace("\\", "/").rsplit("/", 1)[-1]}
			container = container.parent()
	except Exception:  # noqa: BLE001 - a word less, never a broken edit
		pass
	return None


def _finds_nothing(op: Any, name: str) -> Optional[Dict[str, str]]:
	"""``{"path", "parameter", "value"}`` when ``op``'s reference ``name`` is written out,
	is not what a new operator has, and no operator answers to it."""
	par = op.par[name]
	if par is None or _mode(par) != "CONSTANT":
		return None
	said = str(par.val or "").strip()
	if not said or getattr(par, "isDefault", False) is True or par.evalOPs():
		return None
	return {"path": str(op.path), "parameter": name, "value": _cut(said)}


def dead_references(td: Any) -> Optional[Dict[tuple, Dict[str, str]]]:
	"""Every reference of ``SILENT_REFERENCES`` in the project that finds nothing, by the
	operator's id and the parameter; one that cannot be read is left out. None when the
	project cannot be walked, or not within ``MOST_SECONDS``. Never raises."""
	found, begun = {}, time.perf_counter()
	try:
		for op in project_ops(getattr(td, "root", None)):
			if time.perf_counter() - begun > MOST_SECONDS:
				return None
			for name in SILENT_REFERENCES.get(op_type_of(op), ()):
				try:
					dead = _finds_nothing(op, name)
				except Exception:  # noqa: BLE001
					continue
				if dead:
					found[op.id, name] = dead
	except Exception:  # noqa: BLE001 - a word less, never a broken edit
		return None
	return found if time.perf_counter() - begun <= MOST_SECONDS else None


def newly_dead(td: Any, before: Optional[dict]) -> List[Dict[str, str]]:
	"""Those that find nothing now and are not in ``before``, a ``dead_references`` from
	before the edit. Nothing without one."""
	now = dead_references(td) if before is not None else None
	return [found for key, found in (now or {}).items() if key not in before]


def dead_after_writing(op: Any, names: Any) -> List[Dict[str, str]]:
	"""Those of ``op``'s references among ``names``, just written, that find nothing."""
	dead = []
	try:
		for name in SILENT_REFERENCES.get(op_type_of(op), ()):
			found = _finds_nothing(op, name) if name in names else None
			if found:
				dead.append(found)
	except Exception:  # noqa: BLE001
		pass
	return dead


def container_of(op: Any, method: str = "") -> Any:
	"""The component an edit of ``op``, or a call of its ``method``, changes something in.
	None for a method that is no edit of the network, and when it cannot be read."""
	try:
		if method in _INSIDE_ITSELF and not op_type_of(op).endswith("DAT"):
			return op
		return op.parent() if not method or method in METHODS - {"op"} else None
	except Exception:  # noqa: BLE001
		return None


def in_an_edit(container: Any, dead: list) -> Optional[Dict[str, Any]]:
	"""What an edit tool's answer says of its own edit, in the form of ``Watch.report``:
	the references that find nothing since, and the file ``container`` is loaded from."""
	file = loaded_from_file(container)
	return shown({"deadReferences": dead, "loadedFromFile": [file] if file else []}) or None


def shown(found: Dict[str, list]) -> Dict[str, Any]:
	"""``found`` without the empty kinds, each cut to ``SHOWN`` entries; ``more`` counts what
	was left out of a kind."""
	said: Dict[str, Any] = {}
	for kind, entries in found.items():
		if entries:
			said[kind] = list(entries[:SHOWN])
			if len(entries) > SHOWN:
				said.setdefault("more", {})[kind] = len(entries) - SHOWN
	return said


class _Assigned:
	"""Stands for a parameter, a parameter collection or a DAT in one assignment. ``+=``
	reads before it writes, so reading goes through as well."""

	__slots__ = ("_it", "_watch")

	def __init__(self, it: Any, watch: "Watch"):
		object.__setattr__(self, "_it", it)
		object.__setattr__(self, "_watch", watch)

	def __getattr__(self, name: str) -> Any:
		return getattr(self._it, name)

	def __getitem__(self, key: Any) -> Any:
		return self._it[key]

	def __setattr__(self, name: str, value: Any) -> None:
		done = self._watch._before(self._it, name)
		setattr(self._it, name, value)
		done()

	def __setitem__(self, key: Any, value: Any) -> None:
		done = self._watch._before(self._it, key)
		self._it[key] = value
		done()


def _nothing() -> None:
	pass


class Watch:
	def __init__(self, td: Any):
		self._td = td
		kinds = {}
		for name in ("OP", "Par", "ParCollection", "Connector"):
			kind = getattr(td, name, None)
			kinds[name] = kind if isinstance(kind, type) else ()
		self._op, self._par = kinds["OP"], kinds["Par"]
		self._pars, self._connector = kinds["ParCollection"], kinds["Connector"]
		self._assigned = tuple(kind for kind in (self._pars, self._par, self._op) if kind)
		self._called = tuple(kind for kind in (self._op, self._connector) if kind)
		self._forget()
		self._open = True

	def _forget(self) -> None:
		self._open = False
		self._changes = 0        # the script's, that were looked at
		self._unwatched = False  # there were more
		# By the operator's id, or by that and the parameter's name.
		self._seen: Dict[int, Any] = {}          # operators the script asked for or changed
		self._inside: Dict[int, Any] = {}        # components with a change inside
		self._ended: Dict[tuple, tuple] = {}     # parameters: (the parameter, its mode, its text)
		self._meant: set = set()                 # parameters whose mode the script sets
		self._references: Dict[tuple, Any] = {}  # the operators of references it wrote
		self._shader_ops: Dict[int, Any] = {}    # GLSL operators given another shader DAT
		self._texts: Dict[int, Any] = {}         # DATs whose text is another one now
		self._switched: Dict[int, Any] = {}      # components whose cooking the script sets
		self._no_wire: List[dict] = []
		self._removes = False
		self._dead_before: Optional[dict] = None

	# -- the script's text ------------------------------------------------------------
	def follow(self, tree: ast.Module) -> None:
		"""Have the script's assignments and the ``METHODS`` go through this watch. The
		script has to find it under ``WATCH``."""
		for node in ast.walk(tree):   # gives a node's children before it is changed here
			if isinstance(node, ast.Call):
				func = node.func
				if isinstance(func, ast.Attribute) and func.attr in METHODS:
					self._removes = self._removes or func.attr == "destroy"
					node.func = self._through("method", func)
				elif isinstance(func, ast.Name) and func.id in ("op", "setattr"):
					node.func = self._through("method", func)
			elif isinstance(node, ast.Assign):
				for target in node.targets:
					self._follow_target(target)
			elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
				self._follow_target(node.target)

	def _follow_target(self, target: ast.AST) -> None:
		if isinstance(target, (ast.Tuple, ast.List)):
			for part in target.elts:
				self._follow_target(part)
		elif isinstance(target, ast.Starred):
			self._follow_target(target.value)
		elif isinstance(target, ast.Attribute):
			self._removes = self._removes or target.attr == "name"
			target.value = self._through("target", target.value, target.attr)
		elif (isinstance(target, ast.Subscript) and isinstance(target.value, ast.Attribute)
				and target.value.attr == "par"):   # not every list and dict of a loop
			target.value = self._through("items", target.value)

	@staticmethod
	def _through(method: str, value: ast.expr, *words: str) -> ast.Call:
		call = ast.Call(
			func=ast.Attribute(value=ast.Name(id=WATCH, ctx=ast.Load()), attr=method, ctx=ast.Load()),
			args=[value, *(ast.Constant(value=word) for word in words)], keywords=[])
		for new in (call, call.func, call.func.value, *call.args[1:]):
			ast.copy_location(new, value)
		return call

	# -- while the script runs ----------------------------------------------------------
	def start(self) -> None:
		"""Right before the script: what found nothing already, for a script that deletes
		or renames."""
		if self._removes:
			self._dead_before = dead_references(self._td)

	def target(self, it: Any, name: str) -> Any:
		"""What the script assigns ``name`` of: ``it``, or its stand-in."""
		if not isinstance(it, self._assigned) or not self._may_look():
			return it
		given = self._quietly(self._target, it, name)
		return it if given is None else given   # not ``or``: see the parameter that raises

	def items(self, it: Any) -> Any:
		"""The same for ``it[...] =``: only a parameter collection is looked at."""
		if self._pars and isinstance(it, self._pars) and self._may_look():
			self._quietly(self._changed, it.owner)
			return _Assigned(it, self)
		return it

	def _may_look(self) -> bool:
		"""Asked once for each change of the script."""
		if not self._open:
			return False
		if self._changes >= MOST_LOOKS:
			self._unwatched = True
			return False
		self._changes += 1
		return True

	def _target(self, it: Any, name: str) -> Any:
		if self._pars and isinstance(it, self._pars):
			self._changed(it.owner)
			return _Assigned(it, self)
		if self._par and isinstance(it, self._par):
			self._changed(it.owner)
			if name == "val":
				return _Assigned(it, self)
			if name in ("mode", "expr", "bindExpr", "bindMaster"):
				self._meant.add((it.owner.id, it.name))
			return it
		self._changed(it)
		if name == "allowCooking":
			self._switched[it.id] = it
		return _Assigned(it, self) if name == "text" and op_type_of(it).endswith("DAT") else it

	def _before(self, it: Any, name: Any) -> Callable[[], None]:
		"""Look before the assignment. Gives what is left to do after it."""
		if not self._open:
			return _nothing
		return self._quietly(self._look_before, it, name) or _nothing

	def _look_before(self, it: Any, name: Any) -> Optional[Callable[[], None]]:
		if self._op and isinstance(it, self._op):
			text = it.text
			return lambda: self._quietly(self._text_changed, it, text)
		par = it if self._par and isinstance(it, self._par) else it[name]
		if par is None:
			return None
		owner, name = par.owner, par.name
		key = (owner.id, name)
		if name in _NOTED_NAMES:
			if name in SILENT_REFERENCES.get(op_type_of(owner), ()):
				self._references[key] = owner
			elif name in SHADER_SOURCE_PARS and "glsl" in op_type_of(owner).lower():
				self._shader_ops[owner.id] = owner
		if key not in self._ended:
			mode = _mode(par)
			if mode != "CONSTANT" and getattr(par, "isDefault", False) is True:
				mode = "CONSTANT"   # what a new operator follows, like the rate of a CHOP
			self._ended[key] = (par, mode, par.expr if mode == "EXPRESSION"
								else par.bindExpr if mode == "BIND" else "")
		return None

	def _text_changed(self, dat: Any, before: str) -> None:
		"""A shader's text has a ``main``, now or before: the DATs of a project that hold
		Python or data cost no walk to find out who reads them."""
		text = dat.text
		if text != before and ("main" in text or "main" in before):
			self._texts[dat.id] = dat

	def method(self, called: Any) -> Any:
		"""``called`` itself, or a function that calls it and notes what came of it."""
		if not self._open:
			return called
		try:
			if called is self._td.op:   # first: an attribute of it is an operator's shortcut
				return self._noted(called, None, "op") or called
			of = getattr(called, "__self__", None)
			if isinstance(of, self._called):
				return self._noted(called, of, called.__name__) or called
		except Exception:  # noqa: BLE001 - an object with ideas of its own about attributes
			return called
		if called is builtins.setattr:
			return lambda *args: called(*(
				(self.target(args[0], args[1]), *args[1:]) if len(args) == 3 else args))
		return called

	def _noted(self, called: Any, of: Any, name: str) -> Optional[Callable]:
		if name not in METHODS or name != "op" and not self._may_look():
			return None

		def calls(*args, **kwargs):
			done = self._quietly(self._before_call, name, of, args) if self._open else None
			given = called(*args, **kwargs)
			if done is not None:
				self._quietly(done, given)
			return given
		return calls

	def _before_call(self, name: str, of: Any, args: tuple) -> Optional[Callable[[Any], None]]:
		if name == "op":
			return self._asked_for
		if name == "connect":
			if not isinstance(of, self._connector):   # a method of an operator, not of an input
				return None
			self._changed(of.owner)
			return self._before_connect(of, args[0]) if args else None
		if name in ("write", "clear") or name == "copy" and op_type_of(of).endswith("DAT"):
			if not op_type_of(of).endswith("DAT"):
				return None
			self._changed(of)
			text = of.text
			return lambda _given: self._text_changed(of, text)
		if name == "destroy":
			self._changed(of)
			return None
		self._inside[of.id] = of      # create, copy, copyOPs
		return self._asked_for

	def _asked_for(self, given: Any) -> None:
		if self._op and isinstance(given, self._op) and len(self._seen) < MOST_LOOKS:
			self._seen[given.id] = given

	def _changed(self, op: Any) -> None:
		self._seen[op.id] = op
		around = op.parent()
		if around is not None:
			self._inside[around.id] = around

	@staticmethod
	def _wired_to(connector: Any) -> List[str]:
		return [str(wire.owner.path) for wire in connector.connections]

	def _before_connect(self, connector: Any, to: Any) -> Callable[[Any], None]:
		"""For ``connector.connect(to)``: what notes afterwards that it made no wire. In
		2025.33550 no such call was seen: what ``connect`` does not take, it raises about. Nor
		was a wire seen at another input than the one named; if there is one, it is no missing
		wire, so the wires from the one operator to the other are counted at all inputs, before
		and after. All inputs are read only where there is such a wire already, or none at the
		input named. Of a component, ``inputs`` holds the Out operator inside."""
		given = to if isinstance(to, self._connector) else None
		other = to if given is None else given.owner
		into = connector if connector.isInput else given    # None: the input was not named
		source, operator = ((other, connector.owner) if connector.isInput
							else (connector.owner, other))
		name = str(source.path)

		def count() -> int:
			return sum(self._wired_to(one).count(name) for one in operator.inputConnectors)
		had = count() if source.isCOMP or source in operator.inputs else 0
		before = self._wired_to(connector)

		def connected(_given: Any) -> None:
			wires = self._wired_to(connector)
			if (name in self._wired_to(into) if into is not None else str(other.path) in wires):
				return
			if wires and wires != before or count() > had:
				return
			self._no_wire.append({"from": str(connector.owner.path), "to": str(other.path)})
		return connected

	@staticmethod
	def _quietly(look: Callable, *args) -> Any:
		try:
			return look(*args)
		except Exception:  # noqa: BLE001 - a word less in the answer, never a broken script
			return None

	# -- afterwards ------------------------------------------------------------------
	def close(self) -> None:
		"""The script has ended. What it left behind runs unwatched, and the watch holds no
		operator any more."""
		self._forget()

	def report(self, shaders: Callable[[list, list], dict]) -> Optional[Dict[str, Any]]:
		"""What is worth saying, by kind; None when there is nothing. ``shaders`` reads the
		compile states: it gets the GLSL operators that were given another shader DAT and
		the DATs whose text is another one now."""
		self._open = False
		said: Dict[str, Any] = {}
		if self._shader_ops or self._texts:
			said.update(self._quietly(shaders, self._there(self._shader_ops),
									  self._there(self._texts)) or {})
		said.update(shown({kind: self._quietly(find) or [] for kind, find in (
			("cookingOff", self._cooking_off),
			("endedExpressions", self._ended_expressions),
			("noWire", lambda: self._no_wire),
			("deadReferences", self._dead_references),
			("loadedFromFile", self._loaded_from_file),
		)}))
		if self._unwatched:
			said["lookedAt"] = MOST_LOOKS   # the changes after that were not
		self._forget()
		return said or None

	@staticmethod
	def _there(ops: Dict[int, Any]) -> list:
		return [op for op in ops.values() if getattr(op, "valid", True)]

	def _cooking_off(self) -> list:
		"""The components with cooking off that the script worked at or in, without those it
		switched itself."""
		off, asked = [], set()
		switched = {str(op.path) for op in self._there(self._switched)}
		for op in self._there(self._seen):
			around = op if getattr(op, "isCOMP", False) else op.parent()
			if around is None or around.id in asked:
				continue
			asked.add(around.id)
			where = cooking_off_at(around)
			if where and where not in off and where not in switched:
				off.append(where)
		return off

	def _ended_expressions(self) -> list:
		"""The parameters that followed an expression, a bind or an export before the script
		and hold a plain value now. Not one whose mode or text the script set itself."""
		ended = []
		for key, (par, mode, text) in self._ended.items():
			if mode == "CONSTANT" or key in self._meant:
				continue
			try:
				if _mode(par) == "CONSTANT":
					ended.append({"path": str(par.owner.path), "parameter": str(par.name),
								  "was": mode.lower(), "text": _cut(text or "")})
			except Exception:  # noqa: BLE001 - the operator is gone
				continue
		return ended

	def _dead_references(self) -> list:
		"""References that find nothing since this script: those it wrote, and, when it
		deleted or renamed something, those of the project that found something before."""
		dead = newly_dead(self._td, self._dead_before)
		for (_id, name), op in self._references.items():
			if getattr(op, "valid", True):
				dead += [found for found in dead_after_writing(op, (name,)) if found not in dead]
		return dead

	def _loaded_from_file(self) -> list:
		files = {}
		for container in self._there(self._inside):
			found = loaded_from_file(container)
			if found:
				files[found["path"]] = found
		return list(files.values())
