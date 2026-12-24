"""A script that closes or replaces a project with unsaved work (ticket 195, MCP API
1.26.0). Standard library only: no ``td`` and no ``mcp``.

``project.quit(force=True)`` throws unsaved changes away without asking, and of
``project.load()`` TouchDesigner's help does not say that it asks. The owner's rule: with
unsaved work the first call does not run, and its answer gives the last unsaved changes
and their number; the same call with ``unsaved_work_is_lost=true`` runs, and the statement
counts for that call only; with nothing unsaved it runs at once. The plain
``project.quit()`` never runs: with TouchDesigner's preference "Prompt to Save on Exit" it
opens a dialog, and a dialog a script opened blocks the bridge until somebody clicks it.

It is looked at twice:

- ``closings()`` before the script runs, by its text, so that nothing of it has happened
  when it is held back;
- ``Gate`` at the moment of the call, for what the text does not show (a project out of a
  list) and for what the script itself changed or saved before it.

A deterrent, not a wall, like the other guards: ``getattr(project, "quit")``, a text handed
to ``run()`` or a callback's own ``project.quit()`` is not seen."""

import ast
from typing import Any, Callable, NamedTuple, Optional

# The argument of the call that says the loss is known.
STATEMENT = "unsaved_work_is_lost"
# The name under which a script finds the ``Gate``.
GATE = "__closing_the_project__"
_METHODS = ("quit", "load")
# Edits that are kept to be named, and names of the Undo menu that are shown.
MOST_EDITS = 8
_MOST_STEPS = 5
_STEP_LENGTH = 60

PLAIN_QUIT = (
	"project.quit() without force=True can open TouchDesigner's \"save changes?\" dialog, and a "
	"dialog opened by a script blocks every later request until somebody clicks it. Use "
	"project.quit(force=True), which asks nothing; with nothing unsaved it runs at once."
)


class Edit(NamedTuple):
	"""One edit made with the live tools."""

	at: float              # time.monotonic()
	words: str             # the tool and what it worked on
	step: Optional[bool]   # whether it left a step in the Undo menu; None: not known


class Closing(NamedTuple):
	"""A place in a script that closes or replaces the project."""

	shown: str
	plain: bool        # a quit() that is allowed to ask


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


def _plain(call: ast.Call) -> bool:
	"""``quit()`` as written, or with a force and a crash that are written as off."""
	given = list(call.args) + [k.value for k in call.keywords]
	return not any(k.arg is None for k in call.keywords) and all(
		isinstance(value, ast.Constant) and not value.value for value in given)


def closings(tree) -> list:
	"""What in the script's text closes or replaces the project."""
	reads = _reads(tree)
	if not reads:
		return []
	names = _project_names(tree)
	calls = {id(node.func): node for node in ast.walk(tree) if isinstance(node, ast.Call)}
	out = []
	for node in reads:
		if _is_project(node.value, names):
			call = calls.get(id(node))
			out.append(Closing(f"project.{node.attr}()",
							   node.attr == "quit" and call is not None and _plain(call)))
	return out


def follow(tree) -> None:
	"""Have every ``.quit`` and ``.load`` the script reads go through the ``Gate``."""
	class Through(ast.NodeTransformer):
		def visit_Attribute(self, node):  # noqa: N802 - ast's name
			self.generic_visit(node)
			if node.attr not in _METHODS or not isinstance(node.ctx, ast.Load):
				return node
			return ast.fix_missing_locations(ast.copy_location(ast.Call(
				func=ast.Name(id=GATE, ctx=ast.Load()),
				args=[node.value, ast.Constant(node.attr)], keywords=[]), node))

	if _reads(tree):
		Through().visit(tree)


# --- at the moment of the call ----------------------------------------------------------

class Gate:
	"""``Gate(value, name)`` is ``value.name``; for the project it is a function that looks
	before it closes anything. ``look()`` gives what would be lost, in words, or None."""

	def __init__(self, project: Any, known: bool, look: Callable[[], Optional[str]]):
		self._project, self._known, self._look = project, known, look

	def __call__(self, value, name):
		method = getattr(value, name)
		if value is not self._project and type(value) is not type(self._project):
			return method

		def closing(*args, **kwargs):
			if name == "quit" and not any(args) and not any(kwargs.values()):
				raise ValueError(f"The script was stopped at project.quit(). {PLAIN_QUIT}")
			lost = None if self._known else self._look()
			if lost:
				raise ValueError(
					f"The script was stopped at project.{name}(...): the project has unsaved work "
					f"that would be lost. What it did before that is done. {lost}")
			return method(*args, **kwargs)
		return closing


def held_back(found: list, lost: str) -> str:
	"""The answer to a script that was not run."""
	return (f"The script was not run: it calls {found[0].shown.replace('()', '(...)')}, and the "
			f"project has unsaved work that would be lost. {lost}")


# --- what would be lost -----------------------------------------------------------------

def _ago(seconds: float) -> str:
	if seconds < 90:
		return f"{max(0, round(seconds))} s ago"
	if seconds < 5400:
		return f"{round(seconds / 60)} min ago"
	return f"{round(seconds / 3600)} h ago"


def in_words(known: bool, count: int, edits, steps: Optional[list], now: float) -> str:
	"""What is unsaved, for the assistant: ``count`` edits since the last save, the last ones
	of them (``edits``, oldest first), and the newest names of the Undo menu that are not the
	bridge's own (``steps``). ``known`` False: TouchDesigner does not say whether anything is."""
	said = [] if known else [
		"TouchDesigner does not say whether there are unsaved changes, so take it that there are."]
	since = "since the project was last saved or opened"
	if count:
		said.append(f"{count} edit{'' if count == 1 else 's'} went through these tools {since} (a "
					"script counts as one). " + ("The last ones" if count > len(edits) else "They are")
					+ ", newest first:")
		said[-1] += "".join(
			f"\n- {_ago(now - edit.at)}: {edit.words}"
			+ (" (left nothing in the Undo menu)" if edit.step is False else "")
			for edit in reversed(edits))
		said[-1] += "\nChanges made by hand or by another program are not in this list."
	else:
		said.append(f"None of it was made with these tools {since}: it was made by hand or by "
					"another program.")
	if steps:
		said.append("TouchDesigner's Undo menu names these steps besides, newest first; some can be "
					"older than the save: " + ", ".join(f'"{step}"' for step in steps) + ".")
	said.append(
		'To keep the work, call save_td_project(mode="increment") and then this again. To go on '
		f"without it, repeat the call with {STATEMENT}=true: that says you know this work is lost, "
		"and it counts for that call only.")
	return " ".join(said).replace(". \n", ".\n")


def steps_by_hand(stack: Optional[list], own_prefix: str) -> list:
	"""The newest names of the Undo menu that do not start with the bridge's own word."""
	names = [" ".join(str(name).split()) for name in stack or ()]
	return [name if len(name) <= _STEP_LENGTH else name[:_STEP_LENGTH - 3] + "..."
			for name in names if name and not name.startswith(own_prefix)][:_MOST_STEPS]
