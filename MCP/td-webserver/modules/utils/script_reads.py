"""What in a script only reads, by its text (ticket 195, MCP API 1.26.0). Standard library
only: no ``td`` and no ``mcp``.

While a script runs, nothing in TouchDesigner says that it changed something: its Undo step
is still open, and ``project.modified`` tells only a new component. Afterwards a script that
only read and one that changed what cannot be undone both leave nothing in the Undo menu. So
``utils/unsaved_work.py`` asks the text.

It is a list of what is known to read, and everything else counts as a change: an assignment
to anything but the script's own names, and every call that is not in ``FUNCTIONS`` or
``METHODS``. A script that only reads in an unusual way is taken for one that changes. The other
way round it is wrong where a text cannot show it: an attribute, an operator or an index that
does something in an extension's own class, and ``import`` of a DAT whose code does something.
"""

import ast
from typing import Any, Callable, Dict, List, Optional

# Built-in functions, and ``op``/``ops``, that change nothing. Not those that run a text
# (exec, eval) or a function they are given (map, filter, iter).
FUNCTIONS = frozenset(
	"abs all any ascii bin bool bytes chr complex dict dir divmod enumerate float format "
	"frozenset getattr hasattr hash hex id int isinstance issubclass len list max min next "
	"oct op ops ord pow print range repr reversed round set slice sorted str sum tuple type "
	"zip".split())
# Methods with a meaning of their own that change nothing, whatever they are asked of: of
# operators and parameters (looked up in TouchDesigner's help, 2025.33550), of texts, of
# dictionaries, of ``os.path``.
METHODS = frozenset(
	"cell cells chan chans col cols errors eval evalOPs findChildren numpyArray op ops parent "
	"pars row rows sample scriptErrors warnings "
	"endswith format join lower lstrip replace rsplit rstrip split splitlines startswith strip upper "
	"count get index items keys values "
	"abspath basename dirname exists getmtime getsize isdir isfile normpath".split())
# Methods that change a list, a set or a dictionary: reading, when it is the script's own.
_OF_ITS_OWN = frozenset(
	"add append clear discard extend insert pop remove setdefault sort update".split())
# Modules of Python of which every function only reads, or changes only what it is given.
_MODULES = frozenset(("json", "math", "time"))
_PATHS = frozenset(("os", "os.path"))
# Arguments of the functions above that are functions themselves.
_FUNCTION_ARGUMENTS = frozenset(
	"cls default key object_hook object_pairs_hook parse_constant parse_float parse_int".split())
# What is behind these names is the project's own code, whatever its methods are called.
_PROJECT_CODE = frozenset(("ext", "extensions", "iop", "mod", "module"))
# What a new list, text or number comes from.
MOST_LINES = 1000    # of a script that is read; one look takes 0.1 to 0.3 ms a line
_NEW = (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple, ast.ListComp,
		ast.DictComp, ast.SetComp, ast.GeneratorExp, ast.BinOp)
_MAKES_NEW = frozenset(
	"abs bool bytes dict float frozenset int len list range repr round set sorted str sum "
	"tuple".split())
_BLOCKS = ("body", "orelse", "finalbody", "handlers", "cases")
_FUNCTIONS_OF_A_SCRIPT = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_OWN = object()      # what a name is given to by ``def`` and ``class``


def own_nodes(statement: ast.stmt) -> List[ast.AST]:
	"""The statement and what is in it, without the statements in it."""
	found = [statement]
	for name, value in ast.iter_fields(statement):
		if name in _BLOCKS:
			continue
		for part in value if isinstance(value, list) else [value]:
			if isinstance(part, ast.AST):
				found.extend(ast.walk(part))
	return found


class Reader:
	"""Tells what in ``tree`` only reads. What closes the project (``closes``, asked with the
	function that is called) and what saves it (``is_save``, asked with the call) is judged
	elsewhere, and is no change here."""

	def __init__(self, tree: ast.AST, closes: Callable[[ast.AST], bool] = lambda function: False,
				 is_save: Callable[[ast.AST], bool] = lambda call: False):
		self._tree, self._closes, self._is_save = tree, closes, is_save
		self._bound: Dict[str, list] = {}
		for node in ast.walk(tree):
			self._bind(node)
		self._its_own = {name for name, given in self._bound.items() if all(map(self._new, given))}

	def _bind(self, node: ast.AST) -> None:
		"""Every name the script gives to something, with what it gives it to: the expression,
		``_OWN``, the name of a module, or None where it is not written there (an argument, a
		loop)."""
		if isinstance(node, ast.Assign):
			for target in node.targets:
				self._bind_target(target, node.value)
		elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
			self._bind_target(node.target, node.value)
		elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
			self._bind_target(node.target, None)
		elif isinstance(node, ast.withitem) and node.optional_vars is not None:
			self._bind_target(node.optional_vars, None)
		elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
			self._name(node.name, None if node.decorator_list else _OWN)
		elif isinstance(node, ast.arg):
			self._name(node.arg, None)
		elif isinstance(node, (ast.Import, ast.ImportFrom)):
			for alias in node.names:
				# ``from td import op`` gives the name what it has already.
				if getattr(node, "module", None) != "td" or alias.asname:
					self._name((alias.asname or alias.name).split(".")[0],
							   alias.name if isinstance(node, ast.Import) else None)
		elif isinstance(node, ast.ExceptHandler) and node.name:
			self._name(node.name, None)
		elif type(node).__name__ in ("MatchAs", "MatchStar", "MatchMapping"):
			self._name(getattr(node, "name", None) or getattr(node, "rest", None) or "", None)

	def _bind_target(self, target: ast.AST, value: Any) -> None:
		if isinstance(target, ast.Name):
			self._name(target.id, value)
		elif isinstance(target, (ast.Tuple, ast.List)):
			values = value.elts if isinstance(value, (ast.Tuple, ast.List)) else []
			paired = len(values) == len(target.elts) and not any(
				isinstance(part, ast.Starred) for part in [*values, *target.elts])
			for n, part in enumerate(target.elts):
				self._bind_target(part, values[n] if paired else None)
		elif isinstance(target, ast.Starred):
			self._bind_target(target.value, None)

	def _name(self, name: str, value: Any) -> None:
		self._bound.setdefault(name, []).append(value)

	def _new(self, value: Any) -> bool:
		"""Whether ``value`` is a new list, text or number, that nothing in the project holds."""
		if isinstance(value, ast.IfExp):
			return self._new(value.body) and self._new(value.orelse)
		return isinstance(value, _NEW) or (
			isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
			and value.func.id in _MAKES_NEW and value.func.id not in self._bound)

	def changes(self, node: ast.AST) -> bool:
		"""Whether this one node, without what is in it, may change something."""
		if isinstance(node, ast.Call):
			return not self._is_save(node) and not self._only_reads(node)
		if isinstance(node, ast.Attribute):
			return not isinstance(node.ctx, ast.Load)
		if isinstance(node, ast.Subscript):
			return not isinstance(node.ctx, ast.Load) and not self._is_its_own(node.value)
		if isinstance(node, ast.AugAssign):
			return isinstance(node.target, ast.Name) and not self._is_its_own(node.target)
		if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
			return bool(node.decorator_list)
		if isinstance(node, ast.ImportFrom):     # ``*`` can give any name another meaning
			return node.module != "td" and any(alias.name == "*" for alias in node.names)
		return isinstance(node, (ast.Await, ast.AsyncFor, ast.AsyncWith, ast.AsyncFunctionDef))

	def _is_its_own(self, node: ast.AST) -> bool:
		return isinstance(node, ast.Name) and node.id in self._its_own

	def _only_reads(self, call: ast.Call) -> bool:
		return self._reads_when_called(call.func) and all(
			isinstance(word.value, (ast.Lambda, ast.Constant))
			or self._reads_when_called(word.value)
			for word in call.keywords if word.arg in _FUNCTION_ARGUMENTS)

	def _reads_when_called(self, func: ast.AST) -> bool:
		if isinstance(func, ast.Name):
			given = self._bound.get(func.id)
			if not given:
				return func.id in FUNCTIONS
			# A function of the script itself: what is in it is looked at where it stands.
			return all(value is _OWN or isinstance(value, ast.Attribute) and self._closes(value)
					   for value in given)
		if not isinstance(func, ast.Attribute):
			return False
		if self._closes(func) or func.attr in _OF_ITS_OWN and self._is_its_own(func.value):
			return True
		root = func.value
		while isinstance(root, ast.Attribute):
			root = root.value
		if isinstance(root, ast.Name) and root.id in self._bound:
			modules = [value for value in self._bound[root.id] if isinstance(value, str)]
			if modules:
				return all(module in _MODULES or module in _PATHS and func.attr in METHODS
						   for module in modules) and len(modules) == len(self._bound[root.id])
		return func.attr in METHODS and not any(
			getattr(part, "attr", getattr(part, "id", None)) in _PROJECT_CODE
			for part in ast.walk(func.value))

	def first_change(self) -> Optional[int]:
		"""The line of the first thing in the whole script that may change something."""
		return min((node.lineno for node in ast.walk(self._tree) if self.changes(node)),
				   default=None)

	def calls_a_function_of_the_script(self, node: ast.AST) -> bool:
		return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
				and node.func.id in self._bound)


def is_long(tree: ast.Module) -> bool:
	"""Whether the script has more than ``MOST_LINES`` lines. Then it is not read: it counts
	as one that changes something, from its first line on."""
	return bool(tree.body) and tree.body[-1].end_lineno > MOST_LINES


def only_reads(tree: ast.Module) -> bool:
	"""Whether nothing in the script may change anything."""
	return not is_long(tree) and Reader(tree).first_change() is None


def mark_changes(tree: ast.AST, reader: Reader, is_save: Callable[[ast.AST], bool],
				 mark: Callable[[int, bool], ast.stmt]) -> None:
	"""Put ``mark(line, stays)`` before each statement that may change something, where it
	stands, so what runs is told and not what is written. ``stays``: a save in the same
	statement, or in the loop or ``with`` it heads, may come before the change, and does not
	take the mark away. Nor does any save that of a generator, which is worked off later."""
	saves = [node for node in ast.walk(tree) if is_save(node)]
	saves_in_a_function = any(is_save(node) for function in ast.walk(tree)
							  if isinstance(function, _FUNCTIONS_OF_A_SCRIPT)
							  for node in ast.walk(function))

	def before(statement: ast.stmt) -> list:
		nodes = own_nodes(statement)
		changing = [node for node in nodes if reader.changes(node)]
		if not changing:
			return []
		here = [node for node in nodes if is_save(node)]
		# What a save is given is worked out before it saves.
		given = {id(node) for save in here for node in ast.walk(save)}
		later = any(id(node) not in given for node in changing)
		saving = bool(here) or saves_in_a_function and any(
			map(reader.calls_a_function_of_the_script, nodes))
		if isinstance(statement, (ast.For, ast.While, ast.With)):
			saving = saving or any(map(is_save, ast.walk(statement)))
		if any(isinstance(node, ast.GeneratorExp) and any(map(reader.changes, ast.walk(node)))
			   for node in nodes):
			saving = saving or bool(saves)
		return [ast.fix_missing_locations(
			ast.copy_location(mark(changing[0].lineno, later and saving), statement))]

	for node in list(ast.walk(tree)):
		for name in _BLOCKS[:3]:
			block = getattr(node, name, None)
			if isinstance(block, list):    # the body of a lambda or an ``a if b else c`` is none
				setattr(node, name, [step for statement in block
									 for step in (*before(statement), statement)])
