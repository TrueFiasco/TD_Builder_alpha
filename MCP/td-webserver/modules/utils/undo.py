"""One undo step per live edit (MCP API 1.9.0). Standard library only: no ``td`` and
no ``mcp``, so a test loads it by file path and hands it a stand-in ``ui``.

A script that reaches TouchDesigner through the Web Server DAT runs with
``ui.undo.state`` off, so by default nothing an agent does lands on the undo stack
and the artist cannot press Ctrl+Z on it. ``step()`` wraps one edit (a node tool,
``exec_node_method`` or ``execute_python_script``) in
``ui.undo.startBlock(name)`` ... ``ui.undo.endBlock()``, so the whole edit becomes
one entry in TouchDesigner's Edit > Undo, named after the tool and its target
(``TD Builder: create_td_node /project1/noise1``). The block is closed in a
``finally``: a failing edit never leaves one open, and what ran before the failure
is the step.

On by default. ``TD_BUILDER_LIVE_UNDO=0`` (or ``false``/``no``/``off``) in
TouchDesigner's own environment switches it off; it is read on every edit, like
``TD_BUILDER_LIVE_READONLY`` and ``TD_BUILDER_LIVE_LOCAL_ONLY``.

``step()`` yields a report that goes into the edit's answer as ``undo``:
``{"step": <name>, "recorded": True}`` when the edit is on the undo stack, or
``{"step": <name or None>, "recorded": False, "why": <code>}`` when it is not.
``recorded`` is read from the undo stack itself (a new entry is on top), so an edit
that changed nothing TouchDesigner can undo (a script that only reads) says so
instead of promising a step. ``None`` means the stack could not be read.

Measured on TouchDesigner 2025.33070 (2026-12-18, through the Web Server DAT):
- ``ui.undo.undoStack`` lists the newest entry first. An open block already shows
  on top under its name; a block that closes with nothing undoable in it leaves no
  entry and does not clear the redo stack.
- Blocks nest: a block the script opens and closes itself folds into the agent's
  block, and what the script does after its own ``endBlock()`` is still in the
  agent's step (one Ctrl+Z takes all of it back). A block the script leaves open
  is closed with the agent's; the next edit is a step of its own.
- A block whose only change is one ``destroy()`` shows as TouchDesigner's own
  entry, "Delete Node", not under the block's name. So ``step`` in the report is
  the name TouchDesigner gives the new entry, read from the stack.
- Creating 100 nodes inside a block costs no measurable time over creating them
  outside one; reading the stack costs about a microsecond.
"""

import contextlib
import os
from typing import Any, Iterator, Optional

UNDO_ENV = "TD_BUILDER_LIVE_UNDO"
_FALSY = {"0", "false", "no", "off"}

# Every step the bridge makes starts with this, so the artist can tell the agent's
# edits from their own in Edit > Undo.
STEP_PREFIX = "TD Builder: "
NAME_MAX = 100
SCRIPT_EXCERPT_MAX = 48

# Why an edit is not on the undo stack (the answer's ``undo.why``).
WHY_OFF = "off"                    # TD_BUILDER_LIVE_UNDO switches it off
WHY_TD_OFF = "touchdesigner_off"   # ui.undo.globalState is False
WHY_NO_UNDO = "no_undo"            # this TouchDesigner gives no ui.undo
WHY_NOTHING = "nothing_to_undo"    # the block closed with no entry: nothing undoable changed
WHY_ERROR = "error"                # startBlock/endBlock raised; ``error`` says what


def undo_enabled() -> bool:
	"""True unless the setting switches undo steps off (read on every call)."""
	return os.environ.get(UNDO_ENV, "").strip().lower() not in _FALSY


def step_name(tool: str, target: Any = "") -> str:
	"""``TD Builder: <tool> <target>`` on one line, at most ``NAME_MAX`` characters."""
	text = " ".join(str(target or "").split())
	name = f"{STEP_PREFIX}{tool}" + (f" {text}" if text else "")
	if len(name) > NAME_MAX:
		name = name[: NAME_MAX - 3] + "..."
	return name


def _is_import(text: str) -> bool:
	return text.startswith("import ") or (text.startswith("from ") and " import " in text)


def script_excerpt(script: Any) -> str:
	"""The script's first line of code (blank lines, comments and imports skipped;
	an import when there is nothing else), cut to ``SCRIPT_EXCERPT_MAX``
	characters: the part of the step name that tells two scripts apart in
	Edit > Undo."""
	if not isinstance(script, str):
		return ""
	code = [t for t in (line.strip() for line in script.splitlines()) if t and not t.startswith("#")]
	if not code:
		return ""
	text = next((t for t in code if not _is_import(t)), code[0])
	if len(text) > SCRIPT_EXCERPT_MAX:
		text = text[: SCRIPT_EXCERPT_MAX - 3] + "..."
	return f"({text})"


def _stack(undo: Any) -> Optional[list]:
	"""The undo stack as a list of names, or None when it cannot be read."""
	try:
		stack = undo.undoStack
	except Exception:  # noqa: BLE001 - a report must never fail the edit
		return None
	if isinstance(stack, (list, tuple)):
		return list(stack)
	return None


def names(ui: Any) -> Optional[list]:
	"""What the Undo menu holds, newest first, whoever made it; None when it cannot be read."""
	return _stack(getattr(ui, "undo", None))


def _new_entry(before: Optional[list], after: Optional[list]) -> Optional[str]:
	"""The name of the entry the block left on top of the stack, "" when it left
	none, None when either read failed. A new entry makes the stack longer, or, on
	a full stack that drops its oldest entry, keeps its length and changes its
	contents; a shorter stack means something was undone, not added. Nothing else
	runs on TouchDesigner's main thread while a request is served, so a new entry
	is this edit's."""
	if before is None or after is None:
		return None
	if not after or after == before or len(after) < len(before):
		return ""
	return str(after[0])


@contextlib.contextmanager
def step(ui: Any, tool: str, target: Any = "") -> Iterator[dict]:
	"""Run the ``with`` body as one undo step named after ``tool`` and ``target``.

	Never raises on its own account: a failure to open or close the block is
	reported in the yielded dict, and an exception raised by the body passes
	through unchanged after the block is closed.
	"""
	if not undo_enabled():
		yield {"step": None, "recorded": False, "why": WHY_OFF}
		return
	name = step_name(tool, target)
	report = {"step": name, "recorded": None}
	undo = getattr(ui, "undo", None)
	if undo is None or not callable(getattr(undo, "startBlock", None)):
		report.update(recorded=False, why=WHY_NO_UNDO)
		yield report
		return
	try:
		td_off = getattr(undo, "globalState", True) is False
	except Exception:  # noqa: BLE001 - unreadable: go on and try the block
		td_off = False
	if td_off:
		report.update(recorded=False, why=WHY_TD_OFF)
		yield report
		return
	before = _stack(undo)
	try:
		undo.startBlock(name)
	except Exception as e:  # noqa: BLE001 - the edit goes on without a step
		report.update(recorded=False, why=WHY_ERROR, error=f"startBlock: {e}")
		yield report
		return
	try:
		yield report
	finally:
		closed = True
		try:
			undo.endBlock()
		except Exception as e:  # noqa: BLE001 - never mask the edit's own outcome
			closed = False
			report.update(why=WHY_ERROR, error=f"endBlock: {e}")
		entry = _new_entry(before, _stack(undo))
		if entry is None:
			report["recorded"] = None
		elif entry:
			# The name Edit > Undo shows: ours, or TouchDesigner's own for an edit
			# that is a single delete ("Delete Node").
			report["step"] = entry
			report["recorded"] = True
		else:
			report["recorded"] = False
			if closed:
				report["why"] = WHY_NOTHING


def failure_note(report: Optional[dict]) -> str:
	"""A sentence for the error answer of an edit that failed part way: what ran
	before the failure is one undo step. Empty when nothing was recorded."""
	if not isinstance(report, dict) or report.get("recorded") is not True:
		return ""
	return (
		f"\nWhat ran before the error is one undo step in TouchDesigner, "
		f"'{report.get('step')}': Ctrl+Z there takes it back."
	)
