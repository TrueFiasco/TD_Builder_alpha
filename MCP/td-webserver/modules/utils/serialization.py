"""
TouchDesigner MCP Web Server Serialization Utilities
Provides JSON serialization functionality for objects
"""

import enum
import itertools
import json
import types
from typing import Any, Iterator, Optional

# How much of ONE value is read (ticket 189): a script's result, a method's return value,
# the value of one parameter. Reading runs on TouchDesigner's main thread, so it has to
# end whatever the value is: a generator without an end, an object whose parts lead back
# to it. The numbers are far above what a session sees of an answer (24 KB unless
# TD_ANSWER_MAX_BYTES says otherwise), so a plain result is not cut by them.
MAX_VALUES = 100_000  # every number, text, list, object ... counts as one
MAX_TEXT = 1_000_000  # characters of text in all
MAX_DEPTH = 50  # levels of lists and objects inside each other

# Python writes a whole number of up to 4,300 digits as text (and reads one back), which
# is a little over 14,000 bits; a longer one raises, here and in the client.
_MAX_INT_BITS = 14_000
# The entry of a dict that was cut: it says how many are missing.
_NOT_READ = "<not read>"
# A place inside a value is named in at most this many characters.
_PLACE_CHARS = 200
# Given by their text, never by their attributes: code, and an exception, whose attributes
# leave out what it says.
_BY_THEIR_TEXT = (
	type,
	types.ModuleType,
	types.FunctionType,
	types.MethodType,
	types.BuiltinFunctionType,
	BaseException,
)


def json_body(kwargs: dict) -> dict:
	"""A handler's ``body`` keyword as a dict: JSON text is parsed; anything that
	is not a JSON object (or does not parse) gives ``{}``."""
	body = kwargs.get("body")
	if isinstance(body, str):
		try:
			body = json.loads(body)
		except ValueError:
			body = {}
	return body if isinstance(body, dict) else {}


def cut_middle(text: str, cap: int) -> tuple:
	"""``(text, None)`` when it fits; else its start and end with a note between
	them, and the original length."""
	total = len(text)
	if total <= cap:
		return text, None
	tail = cap // 8
	head = cap - tail
	note = f"\n[... {total - cap} of {total} characters left out here ...]\n"
	return text[:head] + note + text[total - tail :], total


def exception_words(error: BaseException) -> str:
	"""``ZeroDivisionError: division by zero``; the type alone when the exception has
	no text, or its text cannot be made."""
	name = type(error).__name__
	try:
		said = str(error)
	except BaseException:  # noqa: BLE001
		said = ""
	return f"{name}: {said}" if said else name


class ValueReader:
	"""Turns one value into data JSON can carry, and always ends.

	Numbers, texts, lists and dicts come out as they are. A Python object comes out as
	its attributes, and once: where it comes again the answer names the place that shows
	it, so an extension whose helpers point back to it is as long as its helpers. Code (a
	module, a class, a function) is given by its text and so is an enum member
	(``ParMode.EXPRESSION``), an operator by path, name and type, a parameter by its
	value. Past a limit (above) the answer says how much is missing.

	Whatever a value raises while it is read (its text cannot be made) leaves here: the
	caller says that the value could not be read.

	``td`` is the ``td`` module, for its types ``OP`` and ``Par``.
	"""

	def __init__(self, td=None):
		self._td = td
		self._values = 0
		self._text = 0
		self._inside = {}  # id of each list or dict being read now -> its place
		self._shown = {}  # id of each object read -> (the object, its place)

	def read(self, value: Any) -> Any:
		return self._read(value, None, 0)

	@staticmethod
	def steps_of(value: Any) -> Optional[Iterator]:
		"""An iterator over ``value``, or None when it cannot be stepped through. Some
		types say so only at the first step, which is why that one is tried here; a
		generator is an iterator itself, and what it raises is its own fault."""
		try:
			steps = iter(value)
			return steps if steps is value else itertools.chain([next(steps)], steps)
		except StopIteration:
			return iter(())
		except TypeError:
			return None

	def read_steps(self, steps: Iterator) -> dict:
		"""What an iterator gives: a dict, each item under its name, or its number."""
		out = {}
		for item in steps:
			full = self._full()
			if full:
				out[_NOT_READ] = f"there is more; {full}"
				break
			name = str(item.name) if hasattr(item, "name") else f"item_{len(out)}"
			out[name] = self._read(item, (None, name), 1)
		return out

	def is_a(self, value: Any, name: str) -> bool:
		"""Whether ``value`` is one of TouchDesigner's own ``name`` (``OP``, ``Par``).
		Only ever by type: ``td.op(value)`` finds an unrelated operator for a dict."""
		kind = getattr(self._td, name, None)
		return isinstance(kind, type) and isinstance(value, kind)

	# --- one value -----------------------------------------------------------------

	def _read(self, value, place, depth):
		self._values += 1
		if value is None or isinstance(value, (bool, float)):
			return value
		if isinstance(value, int):
			bits = value.bit_length()
			if bits <= _MAX_INT_BITS:
				return value
			return f"<int of {bits:,} bits, too long to write out>"
		if isinstance(value, str):
			return self._words(value)
		if isinstance(value, (list, tuple, set, frozenset, dict)):
			return self._container(value, place, depth)
		if isinstance(value, enum.Enum):
			return self._words(str(value))
		if isinstance(value, _BY_THEIR_TEXT):
			if depth == 0 and isinstance(value, types.ModuleType):
				names = {k: v for k, v in vars(value).items() if not k.startswith("__")}
				return self._entries(names, place, depth)
			return self._words(repr(value))
		if self.is_a(value, "OP"):
			if not getattr(value, "valid", True):
				return self._words(str(value))
			self._values += 3
			return {
				"path": self._words(value.path),
				"name": self._words(value.name),
				"opType": self._words(value.OPType),
			}
		if self.is_a(value, "Par"):
			return self._evaluated(value, place, depth)
		if type(value).__module__.split(".")[0] == "numpy":
			if hasattr(value, "shape") and getattr(value, "ndim", 0) > 0:
				return f"<ndarray shape={tuple(value.shape)} dtype={value.dtype}>"
			if hasattr(value, "item"):
				return self._again(value.item(), value, place, depth)
		if id(value) in self._shown:
			where = _place(self._shown[id(value)][1])
			return self._note(f"<{type(value).__name__}, already shown at {where}>")
		attributes = getattr(value, "__dict__", None)
		if isinstance(attributes, dict):
			return self._object(value, attributes, place, depth)
		# What is left is not Python's own: a channel, a page, a cell, a parameter group.
		if (callable(value) or not hasattr(value, "name")) and callable(
			getattr(value, "eval", None)
		):
			return self._evaluated(value, place, depth)
		return self._words(str(value))

	def _evaluated(self, holder, place, depth):
		"""A parameter (or what evaluates like one) is given by its value."""
		try:
			value = holder.eval()
		except Exception as error:
			return f"<Error: {error}>"
		if self.is_a(value, "OP"):
			return self._words(value.path)
		return self._again(value, holder, place, depth)

	def _again(self, value, holder, place, depth):
		"""The value ``holder`` stands for, one level further down, so that something
		that only ever gives another of its kind ends too."""
		if depth >= MAX_DEPTH:
			return self._note(f"<{type(holder).__name__}, not read: {self._too_deep()}>")
		return self._read(value, place, depth + 1)

	def _object(self, value, attributes, place, depth):
		if not attributes:
			return self._words(str(value))
		if depth >= MAX_DEPTH:
			return self._note(f"<{type(value).__name__}, not read: {self._too_deep()}>")
		# The object is kept with its place, so its id cannot pass to another one.
		self._shown[id(value)] = (value, place)
		return self._entries(dict(attributes), place, depth)

	def _container(self, value, place, depth):
		kind = type(value).__name__
		if id(value) in self._inside:
			return self._note(f"<{kind}, already shown at {_place(self._inside[id(value)])}>")
		if depth >= MAX_DEPTH and value:
			return self._note(f"<{kind}, not read: {self._too_deep()}>")
		self._inside[id(value)] = place
		try:
			if isinstance(value, dict):
				return self._entries(value, place, depth)
			return self._items(value, place, depth)
		finally:
			del self._inside[id(value)]

	def _items(self, items, place, depth):
		out = []
		for number, item in enumerate(items):
			full = self._full()
			if full:
				total = len(items)
				out.append(f"<{total - number:,} of {total:,} not read; {full}>")
				break
			out.append(self._read(item, (place, number), depth + 1))
		return out

	def _entries(self, entries, place, depth):
		out = {}
		for number, (key, item) in enumerate(entries.items()):
			full = self._full()
			if full:
				total = len(entries)
				out[_NOT_READ] = f"{total - number:,} of {total:,}; {full}"
				break
			key = self._words(str(key))
			out[key] = self._read(item, (place, key), depth + 1)
		return out

	# --- the limits ----------------------------------------------------------------

	def _full(self) -> Optional[str]:
		"""Why nothing more is read; None while there is room."""
		if self._values >= MAX_VALUES:
			return f"the limit is {MAX_VALUES:,} values"
		if self._text >= MAX_TEXT:
			return f"the limit is {MAX_TEXT:,} characters of text"
		return None

	@staticmethod
	def _too_deep() -> str:
		return f"more than {MAX_DEPTH} levels down"

	def _words(self, text: str) -> str:
		"""``text``, or its start and end when it does not fit any more."""
		room = max(MAX_TEXT - self._text, 0)
		self._text += len(text)
		return cut_middle(text, room)[0]

	def _note(self, text: str) -> str:
		self._text += len(text)
		return text


def _place(place) -> str:
	"""``main.player``, ``rows[3]``: where a value stands in the one being read."""
	steps = []
	while place is not None:
		place, step = place
		steps.append(f"[{step}]" if isinstance(step, int) else f".{step}")
	return "".join(reversed(steps)).lstrip(".")[:_PLACE_CHARS] or "the top"


def read_value(value: Any, td=None) -> Any:
	"""One value as data JSON can carry (``ValueReader``), for a place that shows values
	beside others: one that cannot be read says so and leaves the others alone."""
	try:
		return ValueReader(td).read(value)
	except Exception as error:
		return f"<{type(value).__name__}, could not be read ({exception_words(error)})>"


def safe_serialize(obj: Any, _inside: Optional[set] = None) -> Any:
	"""An answer of this component, ready for ``json.dumps``. Its own lists and dicts go
	through whole, however long they are; anything else in it is read as ``read_value``
	reads it, so this ends too, whatever a tool put into its answer."""
	if obj is None or isinstance(obj, (int, float, str)):
		return obj
	if not isinstance(obj, (dict, list, tuple)):
		return read_value(obj)
	inside = set() if _inside is None else _inside
	if id(obj) in inside:
		return f"<{type(obj).__name__}, already shown above>"
	inside.add(id(obj))
	try:
		if isinstance(obj, dict):
			return {str(k): safe_serialize(v, inside) for k, v in obj.items()}
		return [safe_serialize(item, inside) for item in obj]
	finally:
		inside.discard(id(obj))
