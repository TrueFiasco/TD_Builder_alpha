"""A script that closes or replaces a project with unsaved work (ticket 195, MCP API
1.26.0). Standard library only: no ``td`` and no ``mcp``.

``project.quit(force=True)`` throws unsaved changes away without asking. The rule: with
unsaved work the first call does not run, and its answer gives the last unsaved changes
and their number; the same call with ``unsaved_work_is_lost=true`` runs, and the statement
counts for that call only; with nothing unsaved it runs at once.

A plain ``project.quit()`` can open TouchDesigner's "save changes?" dialog, and a dialog a
script opened blocks the bridge until somebody clicks it. So it is run as
``quit(force=True)``: by then it was looked whether anything would be lost.

``project.load()`` has no such form, and over unsaved work TouchDesigner asks in a window
"Confirm.." after the script has answered (read on 2025.33550, 2026-12-24). So the statement
does not cover a load: it waits until the work is saved (ticket 326, MCP API 1.27.0).

**What is unsaved** (``compare``). TouchDesigner has a list, ``project.modified``, that its
help does not mention. Read on 2025.33550 (2026-12-24): a save does not empty it, a project
nobody touched has 92 names in it, and an operator made by hand adds its own. So the
component keeps the list and the Undo menu as they were right after the last save it knows
of (``Saved``), and what came since is unsaved work. An edit made with the live tools counts
whatever the two say; a script counts as one unless it only reads (``utils/script_reads.py``).
After a save the component did not see, and before the first one, it is not known what was
done by hand: the answer says so, and that counts as unsaved. A change by hand that leaves
no Undo step and adds no component to the list is not seen at all.

**It is looked at twice:**

- ``before_it_runs()``, by the script's text, so that nothing of it has happened when it is
  held back. A script that changes something itself and does not save is held back too:
  what it did would be lost as well;
- ``Gate`` at the moment of the call, for what the text does not show (a project out of a
  list) and for a script that saves. While a script runs, TouchDesigner does not show what
  it changed, so ``follow()`` has each step that may change something say so to the
  ``Gate``. A save that worked takes that back.

A deterrent, not a wall, like the other guards: ``getattr(project, "quit")``, a text handed
to ``run()`` or a callback's own ``project.quit()`` is not seen."""

import ast
import sys
import types
from typing import Any, Callable, List, NamedTuple, Optional

from utils import script_reads

# The argument of the call that says the loss is known.
STATEMENT = "unsaved_work_is_lost"
# The name under which a script finds the ``Gate``.
GATE = "__closing_the_project__"
_METHODS = ("quit", "load")
_LOAD = "load"          # not covered by the statement
# For the answer of a script that failed after its load: ``Gate.loading``.
LOADS_NOW = (
	"\nThe script called project.load before that: TouchDesigner loads the project after this "
	"answer, closes and starts again as a new process. Call get_td_info then, to see what is open.")
# Edits that are kept to be named; names of the Undo menu and of new components shown.
MOST_EDITS = 8
_MOST_NAMES = 5
_NAME_LENGTH = 80       # of a path, a step or an edit in the answer


class Edit(NamedTuple):
	"""One edit made with the live tools."""

	at: float              # time.monotonic()
	words: str             # the tool and what it worked on
	step: Optional[bool]   # whether it left a step in the Undo menu; None: not known


class Saved(NamedTuple):
	"""The project right after a save the component made or saw a script make."""

	file: Any              # the file as it was then
	names: Optional[frozenset]   # project.modified; None: not readable, or no list
	stack: Optional[list]        # the Undo menu, newest first; None: not readable, or off


class Unsaved(NamedTuple):
	"""What closing the project now would lose."""

	sure: Optional[bool]   # True: something. False: nothing. None: not known
	count: int             # edits made with the live tools since the last save
	edits: list            # the last of them, oldest first
	names: list            # components new in TouchDesigner's list since the save
	steps: list            # names of the Undo menu that are not the bridge's, newest first
	since: bool            # whether ``steps`` are known to be younger than the save
	whole: bool            # whether what was done by hand since the save would be seen
	line: Optional[int] = None   # where the script itself may change something
	has_file: bool = True  # whether the project has been saved to a file at all
	tells: bool = True     # whether it shows after a save that nothing is unsaved


# --- by the text ----------------------------------------------------------------------

def _is_project(node, names) -> bool:
	return (isinstance(node, ast.Name) and node.id in names) or (
		isinstance(node, ast.Attribute) and node.attr == "project")


def _project_names(tree) -> set:
	"""The names the script gives the project, ``project`` itself among them."""
	names = {"project"}
	given = []
	for node in ast.walk(tree):
		if isinstance(node, ast.ImportFrom) and node.module == "td":
			names.update(a.asname for a in node.names if a.name == "project" and a.asname)
		elif isinstance(node, ast.Assign):
			given += [(target, node.value) for target in node.targets]
		elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)):
			given.append((node.target, node.value))
	given = [(t.id, value) for t, value in given
			 if isinstance(t, ast.Name) and isinstance(value, (ast.Name, ast.Attribute))]
	found = True
	while found:
		found = {name for name, value in given if name not in names and _is_project(value, names)}
		names |= found
	return names


def _reads(tree) -> list:
	"""The places that read a ``.quit`` or a ``.load`` of anything."""
	return [node for node in ast.walk(tree) if isinstance(node, ast.Attribute)
			and node.attr in _METHODS and isinstance(node.ctx, ast.Load)]


def closings(tree) -> list:
	"""What in the script's text closes or replaces the project, as "project.quit"."""
	reads = _reads(tree)
	names = _project_names(tree) if reads else ()
	return [f"project.{node.attr}" for node in reads if _is_project(node.value, names)]


def before_it_runs(tree, is_save: Callable, look: Callable[[], "Unsaved"],
				   now: float, known: bool = False) -> Optional[str]:
	"""Why the script is not run, by its text, or None. ``known``: the call has the statement.
	A script that saves is judged at the moment of the call: what it changes can be in that
	save."""
	closing = closings(tree)
	loads = f"project.{_LOAD}" in closing
	if not (loads if known else closing) or any(is_save(node) for node in ast.walk(tree)):
		return None
	lost = look()
	if script_reads.is_long(tree):
		line = 1
	else:
		names = _project_names(tree)
		line = script_reads.Reader(
			tree, lambda function: function.attr in _METHODS and _is_project(function.value, names)
		).first_change()
	if line is not None:
		lost = lost._replace(sure=lost.sure or None, line=line)
	if lost.sure is False:
		return None
	return (f"The script was not run: it calls {f'project.{_LOAD}' if loads else closing[0]}(...), "
			f"and {_what(lost)}. {in_words(lost, now, begun=False, loads=loads)}")


def follow(tree, is_save: Callable) -> None:
	"""In a script that closes or saves: have every ``.quit`` and ``.load`` it reads go through
	the ``Gate``, and each step that may change something tell the ``Gate`` first."""
	def tell(line: int, stays: bool) -> ast.stmt:
		return ast.Expr(ast.Call(
			func=ast.Attribute(ast.Name(GATE, ast.Load()), "changes", ast.Load()),
			args=[ast.Constant(line), ast.Constant(stays)], keywords=[]))

	class Through(ast.NodeTransformer):
		def visit_Attribute(self, node):  # noqa: N802 - ast's name
			self.generic_visit(node)
			if node.attr not in _METHODS or not isinstance(node.ctx, ast.Load):
				return node
			return ast.fix_missing_locations(ast.copy_location(ast.Call(
				func=ast.Name(id=GATE, ctx=ast.Load()),
				args=[node.value, ast.Constant(node.attr)], keywords=[]), node))

	closing = _reads(tree)
	if script_reads.is_long(tree):
		# One mark for all of it, and no save takes it away: it is held back at the call.
		first = sum(isinstance(statement, ast.ImportFrom) and statement.module == "__future__"
					or statement is tree.body[0] and isinstance(statement, ast.Expr)
					for statement in tree.body)      # these have to stand at the top
		tree.body.insert(min(first, len(tree.body) - 1), ast.fix_missing_locations(
			ast.copy_location(tell(1, True), tree.body[0])))
	elif closing or any(is_save(node) for node in ast.walk(tree)):
		# What a ``.quit`` or ``.load`` belongs to is seen at the call.
		script_reads.mark_changes(tree, script_reads.Reader(
			tree, lambda function: function.attr in _METHODS, is_save), is_save, tell)
	if closing:
		Through().visit(tree)


# --- what is unsaved ----------------------------------------------------------------------

def names_of(modified) -> Optional[frozenset]:
	"""``project.modified`` as a set of paths; None when it is no list."""
	if isinstance(modified, (list, tuple, set, frozenset)):
		return frozenset(str(name) for name in modified)
	return None


def _new_steps(before: list, now: list) -> Optional[list]:
	"""The entries of the Undo menu ``now`` (newest first) that came after ``before``; None
	when it was changed in another way (something was undone)."""
	for new in range(len(now) + 1):
		kept = now[new:]
		if kept == before[:len(kept)] and (kept or not before):
			# A full menu drops its oldest entries; a shorter one was undone.
			return now[:new] if len(now) >= len(before) else None
	return None


def _by_hand(stack, own_prefix: str) -> list:
	"""The names in ``stack`` that do not start with the bridge's own word, short."""
	names = [" ".join(str(name).split()) for name in stack or ()]
	return [_short(name) for name in names if name and not name.startswith(own_prefix)]


def compare(saved: Optional[Saved], file, count: int, edits: list, modified, stack,
			own_prefix: str, has_file: bool = True) -> Unsaved:
	"""What is unsaved: ``saved`` against the project as it is now (its ``file``, its
	``project.modified``, its Undo menu) and the edits counted since the last save."""
	exact = saved is not None and file is not None and saved.file == file
	names = names_of(modified)
	added, new, undone = [], None, False
	if exact:
		if names is not None and saved.names is not None:
			added = sorted(names - saved.names)
		if stack is not None and saved.stack is not None:
			new = _new_steps(saved.stack, stack)
			undone = new is None
	steps = _by_hand(stack if new is None else new, own_prefix)
	since = new is not None
	whole = exact and since and names is not None and saved.names is not None
	if (modified is True or added or undone or (since and steps)
			or any(edit.step is not False for edit in edits)):
		sure = True
	elif count:
		sure = None                   # they left no step in the Undo menu, and may have
	elif modified is False or names == frozenset() or whole:
		sure = False
	else:
		sure = None
	return Unsaved(sure, count, edits, added, steps[:_MOST_NAMES], since, whole, has_file=has_file,
				   tells=isinstance(modified, bool) or names is not None and stack is not None)


# --- at the moment of the call ----------------------------------------------------------

class Gate:
	"""One script on its way to closing the project. ``Gate(value, name)`` is ``value.name``;
	for the project it is a function that looks before it closes anything. ``look()`` gives an
	``Unsaved``."""

	def __init__(self, project: Any, known: bool, look: Callable[[], Unsaved], clock: Callable):
		self._project, self._known, self._look, self._clock = project, known, look, clock
		self._line: Optional[int] = None      # where the script changed something, since its save
		self._stays = False                   # a change that a save does not take away
		self._saved = False
		self.loading = False                  # a load was called; it happens after the answer

	def changes(self, line: int, stays: bool = False) -> None:
		"""The script is about to do something at ``line`` that may be a change."""
		if self._line is None:
			self._line = line
		self._stays = self._stays or stays

	def saved(self) -> None:
		"""A save of the script worked."""
		self._saved = True
		if not self._stays:
			self._line = None

	def nothing_since_a_save(self) -> bool:
		return self._saved and self._line is None

	def __call__(self, value, name):
		method = getattr(value, name)
		if value is not self._project and type(value) is not type(self._project):
			if not isinstance(value, types.ModuleType):      # json.load
				self.changes(sys._getframe(1).f_lineno)
			return method

		def closing(*args, **kwargs):
			covered = self._known and name != _LOAD
			lost = None if covered or self.nothing_since_a_save() else self._look()
			if lost is not None and self._line is not None:
				lost = lost._replace(sure=lost.sure or None, line=self._line)
			if lost is not None and lost.sure is not False:
				raise ValueError(
					f"The script was stopped at project.{name}(...): {_what(lost)}. What it did "
					"before that is done. "
					+ in_words(lost, self._clock(), begun=True, loads=name == _LOAD))
			if name == "quit" and not any(args) and not any(kwargs.values()):
				return method(force=True)
			done = method(*args, **kwargs)
			self.loading = self.loading or name == _LOAD
			return done
		return closing


def _what(lost: Unsaved) -> str:
	return ("the project has unsaved work, which would be lost" if lost.sure
			else "the project can have unsaved work, which would be lost")


# --- in words ---------------------------------------------------------------------------

def _ago(seconds: float) -> str:
	if seconds < 90:
		return f"{max(0, round(seconds))} s ago"
	if seconds < 5400:
		return f"{round(seconds / 60)} min ago"
	return f"{round(seconds / 3600)} h ago"


def _short(name: str) -> str:
	"""At most ``_NAME_LENGTH`` characters, cut in the middle: the end of a path tells it from
	the others."""
	kept = _NAME_LENGTH - 3
	return name if len(name) <= _NAME_LENGTH else name[:kept // 2] + "..." + name[-(kept - kept // 2):]


def _listed(names: list) -> str:
	shown = ", ".join(map(_short, names[:_MOST_NAMES]))
	more = len(names) - _MOST_NAMES
	return shown + (f" and {more} more" if more > 0 else "")


def in_words(lost: Unsaved, now: float, begun: bool, loads: bool = False) -> str:
	"""What is unsaved and the ways on, for the assistant. ``begun``: the script has run up to
	the call that closes, so it is not to be called again as it is. ``loads``: it is a load."""
	since = "since the project was last saved or opened"
	said = []
	if lost.count:
		said.append(
			f"{lost.count} edit{'' if lost.count == 1 else 's'} went through these tools {since} (a "
			f"script counts as one, and not when it only reads). {'The last ones' if lost.count > len(lost.edits) else 'They are'}"
			", newest first:" + "".join(
				f"\n- {_ago(now - edit.at)}: {_short(edit.words)}"
				+ (" (left nothing in the Undo menu)" if edit.step is False else "")
				for edit in reversed(lost.edits)) + "\n")
	else:
		said.append(f"No edit went through these tools {since}. ")
	if lost.names:
		said.append(f"Changed since the save by TouchDesigner's own list: {_listed(lost.names)}. ")
	if lost.steps:
		said.append(
			"The Undo menu also has these steps, which do not carry these tools' name, newest first"
			+ (", all since the save: " if lost.since else "; some can be older than the save: ")
			+ ", ".join(f'"{step}"' for step in lost.steps) + ". ")
	if lost.line is not None:
		said.append(f"At line {lost.line} the script itself does something that may be a change. ")
	if not lost.whole:
		said.append("What was changed by hand or by another program since then is not known here. ")
	save = ('call save_td_project(mode="increment")' if lost.has_file else
			"run a script with project.save('<full path of a new .toe>'), since this project has no "
			"file yet")
	if loads:
		if not lost.tells:
			said.append("Whether anything is unsaved does not show here after a save either. Save and "
						"load in one script: project.save('<full path of a new .toe>'), and "
						"project.load(...) in the line after it")
		elif begun:
			said.append(f"To keep the work, {save}, and load in a call of its own")
		elif lost.line is not None:
			said.append(f"To keep the work, call the script without the load, {save}, and load in a "
						"call of its own")
		else:
			said.append(f"To keep the work, {save}, and then repeat this call")
		said.append(f". {STATEMENT} does not cover project.load: over unsaved work TouchDesigner asks "
					"in a window of its own, and no call is answered until someone clicks it. To go "
					"on without the work, save all the same: the save is a new file, and the one "
					"before it stays as it was.")
		return "".join(said)
	if begun:
		said.append(f"To keep the work, {save}, and close in a call of its own. To go on without it, "
					f"close in a call of its own with {STATEMENT}=true")
	elif lost.line is not None:
		said.append("To keep the work, call the script without the closing, "
					f"{save}, and close in a call of its own. To go on without it, repeat this call "
					f"with {STATEMENT}=true")
	else:
		said.append(f"To keep the work, {save}, and then repeat this call. To go on without it, "
					f"repeat it with {STATEMENT}=true")
	said.append(": that says you know this work is lost, and it counts for that call only.")
	return "".join(said)
