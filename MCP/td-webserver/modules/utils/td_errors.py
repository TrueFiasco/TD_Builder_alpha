"""Shared helpers for the live error tools (get_cook_errors, get_error_summary,
get_td_node_errors).

Like ``utils.glsl`` this imports nothing from ``td``: it takes operators as
arguments and only reads documented attributes, so the unit tests can drive it
with plain stand-ins.

* ``split_messages`` keeps the lines of one error together. ``op.errors()`` and
  ``op.warnings()`` return one string; an error such as a failed parameter
  expression spans several lines, and only its LAST line ends with the
  ``(<op path>)`` that says where it is. Splitting by line kept only that last
  line beside its operator.
* ``is_interface_path`` tells TouchDesigner's own interface (``/ui``, ``/sys``)
  from the project, so the error tools can answer for the project by default.
* ``engine_status`` reads what TouchDesigner offers about an Engine COMP: the
  Info CHOP docked to it (``<name>_info1``) has the channels ``initialize_fail``,
  ``engine_error`` and ``component_error`` (Engine COMP page of TouchDesigner's
  own help). Errors of single operators INSIDE the loaded component live in
  another process and are not visible from here.
"""

from typing import Any, Dict, List, Optional, Tuple

# TouchDesigner's own interface networks: not part of what the user builds.
INTERFACE_ROOTS = ("/ui", "/sys")

# Info CHOP channels of an Engine COMP that mean "something is wrong" when 1.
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
	after the last closed error stay one message each, with no path (as before:
	a recursive read can drop the path of a one-line message).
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
