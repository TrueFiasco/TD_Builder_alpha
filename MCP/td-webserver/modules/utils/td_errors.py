"""Shared helpers for the live error tools (get_cook_errors, get_error_summary,
get_td_node_errors).

Like ``utils.glsl`` this imports nothing from ``td``: it takes operators as
arguments and only reads documented attributes, so the unit tests can drive it
with plain stand-ins.

* ``split_messages`` keeps the lines of one error together. ``op.errors()`` and
  ``op.warnings()`` return one string; an error such as a failed parameter
  expression spans several lines, and only its LAST line ends with the
  ``(<op path>)`` that says where it is.
* ``is_interface_path`` tells TouchDesigner's own interface (``/ui``, ``/sys``)
  from the project, so the error tools can answer for the project by default;
  ``component_path`` names the webserver component, which the tools leave alone.
* ``engine_status`` reads what TouchDesigner offers about an Engine COMP: the
  Info CHOP docked to it (``<name>_info1``). In TouchDesigner 2025.33070 its
  channels are engine_launching, engine_running, engine_none, engine_error,
  component_loading, component_loaded, component_unloading, component_none,
  component_error and crash_reload_count; ``engine_error`` and
  ``component_error`` are the ones read here. ``initialize_fail`` (named on the
  Engine COMP page of older help) is not there any more; it is still read when
  present, for older builds. Errors of single operators INSIDE the loaded
  component live in another process and are not visible from here.
* ``script_errors`` reads failed Python callbacks. When a callback (onCook of a
  Script CHOP/DAT, an Execute DAT callback) raises, ``errors()`` and
  ``warnings()`` stay empty on the operator and on the DAT; the traceback is
  only in ``scriptErrors()`` of the DAT that holds the callback, once as
  "Error:" and once more as "Warning:". It is the DAT's last failure and goes
  away when the callback next runs cleanly or the DAT's text is edited.
"""

from typing import Any, Dict, List, Optional, Tuple

# TouchDesigner's own interface networks: not part of what the user builds.
INTERFACE_ROOTS = ("/ui", "/sys")

# Info CHOP channels of an Engine COMP that mean "something is wrong" when 1.
# initialize_fail is not among the channels of 2025.33070; it is kept for older
# builds and simply skipped where the Info CHOP has no such channel.
ENGINE_ERROR_CHANNELS = ("initialize_fail", "engine_error", "component_error")

ENGINE_BLIND_NOTE = (
	"Errors of single operators inside an Engine COMP's loaded component run in "
	"another process and are not visible to these tools. Open the component's "
	".tox (its File parameter) in TouchDesigner to see them, or check that its "
	"outputs carry the values you expect."
)


def _path_suffix(line: str) -> Optional[Tuple[str, str]]:
	"""``"message (/a/b)"`` -> ``("message", "/a/b")``; None when the line does not
	end with an operator path in brackets."""
	if "(" not in line or not line.endswith(")"):
		return None
	msg_part, path_part = line.rsplit("(", 1)
	candidate = path_part[:-1].strip()
	if not candidate.startswith("/"):
		return None
	return msg_part.strip(), candidate


def split_messages(text: str) -> List[Tuple[str, Optional[str]]]:
	"""Split the text of ``op.errors()``/``op.warnings()`` into ``(message, path)``.

	A line that ends with ``(<op path>)`` closes an error; the lines before it
	that did not close an earlier one belong to it, joined with newlines. Lines
	after the last closed error stay one message each, with no path (a recursive
	read can drop the path of a one-line message).
	"""
	out: List[Tuple[str, Optional[str]]] = []
	pending: List[str] = []
	for raw in (text or "").splitlines():
		line = raw.strip()
		if not line:
			continue
		found = _path_suffix(line)
		if found is None:
			pending.append(line)
			continue
		message, path = found
		out.append(("\n".join(pending + [message]) if message else "\n".join(pending), path))
		pending = []
	out.extend((line, None) for line in pending)
	return out


def is_interface_path(path: Any) -> bool:
	"""True for TouchDesigner's own interface: ``/ui``, ``/sys`` and below."""
	p = str(path or "")
	return any(p == root or p.startswith(root + "/") for root in INTERFACE_ROOTS)


def component_path(host: Any) -> Optional[str]:
	"""Path of the webserver component ``host`` (``td.parent()`` in a request), or
	None if it cannot be told. The root is never treated as the component."""
	path = getattr(host, "path", None)
	if not isinstance(path, str) or not path.startswith("/") or path == "/":
		return None
	return path.rstrip("/")


def is_engine_comp(op: Any) -> bool:
	return str(getattr(op, "OPType", "") or "") == "engineCOMP"


def engine_status(engine: Any) -> Dict[str, Any]:
	"""What the Engine COMP's docked Info CHOP says.

	Returns ``{"path", "status_read", "raised"}``: ``status_read`` is False when no
	docked Info CHOP (or none of its channels) could be read; ``raised`` lists the
	error channels that are 1. Never raises.
	"""
	result = {"path": str(getattr(engine, "path", "")), "status_read": False, "raised": []}
	try:
		info = next(
			(d for d in (getattr(engine, "docked", None) or [])
			 if str(getattr(d, "OPType", "")) == "infoCHOP"),
			None,
		)
		if info is None:
			return result
		for name in ENGINE_ERROR_CHANNELS:
			chan = info.chan(name)
			if chan is None:
				continue
			result["status_read"] = True
			if float(chan.eval()) >= 0.5:
				result["raised"].append(name)
	except Exception:  # noqa: BLE001 - a status read must never break an error tool
		pass
	return result


def engine_message(status: Dict[str, Any]) -> str:
	"""The error text for an Engine COMP whose Info CHOP raised an error channel."""
	raised = ", ".join(f"{name}=1" for name in status.get("raised") or [])
	return (
		f"Engine COMP: TouchEngine reports {raised} (its docked Info CHOP). The "
		"component did not load or stopped; check its File parameter and open the "
		".tox in TouchDesigner to see the cause."
	)


def find_engine_comps(scope: Any, td_module: Any) -> List[Any]:
	"""Every Engine COMP at or under ``scope``. Never raises."""
	found: List[Any] = []
	try:
		if is_engine_comp(scope):
			found.append(scope)
		comp_type = getattr(td_module, "COMP", None)
		if comp_type is not None and hasattr(scope, "findChildren"):
			found.extend(c for c in scope.findChildren(type=comp_type) if is_engine_comp(c))
	except Exception:  # noqa: BLE001
		pass
	return found


# --- failed Python callbacks (scriptErrors) ---------------------------------------

_SCRIPT_PREFIXES = ("Error:", "Warning:")


def split_script_errors(text: str) -> List[Tuple[str, Optional[str]]]:
	"""Split the text of ``scriptErrors()`` into ``(traceback, dat path)``, once
	each: TouchDesigner gives every failure twice, as "Error:" and as "Warning:",
	and the closing line holds only the path in brackets."""
	out: List[Tuple[str, Optional[str]]] = []
	for message, path in split_messages(text):
		first, _, rest = message.partition("\n")
		for prefix in _SCRIPT_PREFIXES:
			if first.startswith(prefix):
				first = first[len(prefix):].strip()
				break
		message = "\n".join(part for part in (first, rest) if part)
		if message and (message, path) not in out:
			out.append((message, path))
	return out


def last_line(message: str) -> str:
	"""The exception line of a traceback (its last non-empty line)."""
	lines = [ln.strip() for ln in str(message or "").splitlines() if ln.strip()]
	return lines[-1] if lines else ""


def _script_entries(holder: Any, recurse: bool, td_module: Any) -> List[Dict[str, Any]]:
	try:
		text = holder.scriptErrors(recurse=recurse) or ""
	except Exception:  # noqa: BLE001 - older builds, stand-ins without the method
		return []
	entries = []
	for message, path in split_script_errors(str(text)):
		dat_path = path or str(getattr(holder, "path", ""))
		dat = None
		try:
			dat = td_module.op(dat_path) if path else holder
		except Exception:  # noqa: BLE001
			dat = None
		dock = getattr(dat, "dock", None) if dat is not None else None
		entries.append({
			"dat": dat_path,
			"docked_to": (str(getattr(dock, "path", "")) or None) if dock is not None else None,
			"type": str(getattr(dat, "OPType", "") or "") if dat is not None else "",
			"message": message,
		})
	return entries


def script_errors(scope: Any, td_module: Any, recurse: bool = True) -> List[Dict[str, Any]]:
	"""Failed Python callbacks at or under ``scope``, and in the callback DATs
	docked to ``scope`` (asked for a Script CHOP, its callbacks DAT is where the
	traceback is). One entry per DAT and traceback: ``{"dat", "docked_to",
	"type", "message"}``. Never raises."""
	found: List[Dict[str, Any]] = []
	seen = set()
	holders = [(scope, recurse)]
	try:
		holders += [(d, False) for d in (getattr(scope, "docked", None) or [])]
	except Exception:  # noqa: BLE001
		pass
	for holder, rec in holders:
		for entry in _script_entries(holder, rec, td_module):
			key = (entry["dat"], entry["message"])
			if key not in seen:
				seen.add(key)
				found.append(entry)
	return found


def script_error_text(entry: Dict[str, Any]) -> str:
	"""The message an error tool shows for a failed callback."""
	where = f" (callback of {entry['docked_to']})" if entry.get("docked_to") else ""
	return f"Python callback failed{where}:\n{entry.get('message', '')}"


def repeats_script_error(source: Any, message: Any, entries: List[Dict[str, Any]]) -> bool:
	"""True when an Error DAT row (or another record) at ``source`` says what a
	failed callback in ``entries`` already says: same DAT or docked operator, and
	the row holds the traceback's exception line or is part of the traceback."""
	text = " ".join(str(message or "").split())
	if not text:
		return False
	for entry in entries:
		if str(source or "") not in (entry.get("dat"), entry.get("docked_to")):
			continue
		full = " ".join(str(entry.get("message") or "").split())
		tail = last_line(entry.get("message"))
		if (tail and tail in text) or text in full:
			return True
	return False
