"""The network editor follows the agent (ticket 50, MCP API 1.13.0). Standard
library only: no ``td`` and no ``mcp``, so a test loads it by file path and hands
it stand-ins.

The owner asked on 2026-12-18 for "a way that i can turn on follow agent that's
off by default". The switch is the ``Follow Agent`` toggle (``Followagent``) on the
webserver component, off when the component is dragged in. It is read on every
edit, so flipping it needs no restart.

- **Off** (or a component without the toggle): ``follow()`` returns None before it
  looks at ``ui`` or at the edited node. Nothing about the editor is read or
  changed: no pane, no view, no selection, no colour.
- **On**: after an edit, the network editor that is already open shows the node the
  agent created or changed: its ``owner`` is set to the node's network when it
  shows another one, then its ``x``/``y`` are set to the node's centre; the zoom is
  not set (a network the editor enters shows at the zoom TouchDesigner keeps for
  it). The pane is the current pane when it is a network editor, else the first
  open network editor. No pane is ever opened. Nothing is selected (the
  selection and the current operator stay as they were) and no colour is set.
  It runs once per request, after the agent's undo step has closed: a script that
  touches many nodes moves the view once, at the end.

Navigating the network editor is not an undo step in TouchDesigner and the edit
counter is the agent's only; ``follow()`` opens no undo block.

Not ``NetworkEditor.home(zoom=False, op=node)``: measured on 2025.33550 it centres
the node but halves the zoom on each call (0.385 -> 0.192), and ``zoom=True`` zooms
onto the one node (3.3). Setting ``x``/``y`` keeps the zoom and is read back at
once (the editor draws it next frame). But when the owner changes, TouchDesigner
puts back the view it keeps for the network it enters on the next frame, over the
``x``/``y`` just set (measured: the editor ended at the network's stored centre and
zoom 1.31). So after an owner change the centre is set again one frame later,
through ``run(..., delayFrames=1)``; the zoom stays the network's own.
"""

from typing import Any, Callable, Iterable, Optional, Union

FOLLOW_PAR = "Followagent"
FOLLOW_LABEL = "Follow Agent"

# Why the editor did not move (the answer's ``follow.why``).
WHY_NO_EDITOR = "no_network_editor"   # no network editor pane is open
WHY_NOTHING = "nothing_to_show"       # the edit left no node to show (a read-only script)
WHY_ERROR = "error"                   # TouchDesigner refused; ``error`` says what


def switch_state(host: Any) -> str:
	"""``"on"``, ``"off"``, or ``"absent"`` when the component has no toggle (one
	built before MCP API 1.13.0 running newer code from disk). Never raises."""
	try:
		par = getattr(getattr(host, "par", None), FOLLOW_PAR, None)
	except Exception:  # noqa: BLE001
		par = None
	if par is None:
		return "absent"
	try:
		value = par.eval()
		# Only a real on (a toggle evaluates to True): anything else, a stand-in
		# or an unexpected value included, is off.
		return "on" if isinstance(value, (bool, int)) and value else "off"
	except Exception:  # noqa: BLE001 - an unreadable switch is off
		return "off"


def _is_network_editor(pane: Any) -> bool:
	return str(getattr(pane, "type", "")).upper().endswith("NETWORKEDITOR")


def find_editor(ui: Any) -> Optional[Any]:
	"""The network editor to move: the current pane when it is one, else the first
	one open. None when no network editor is open (none is ever opened)."""
	panes = getattr(ui, "panes", None)
	if panes is None:
		return None
	current = getattr(panes, "current", None)
	if current is not None and _is_network_editor(current):
		return current
	for pane in list(panes):
		if _is_network_editor(pane):
			return pane
	return None


def _again_next_frame(run: Optional[Callable], pane: Any, x: float, y: float) -> bool:
	"""Set the pane's centre once more one frame later; False when it cannot."""
	if run is None:
		return False
	name = str(getattr(pane, "name", ""))
	if not name:
		return False
	run(f"_p = ui.panes[{name!r}]\nif _p is not None:\n\t_p.x, _p.y = {x!r}, {y!r}",
		delayFrames=1)
	return True


def show(ui: Any, node: Any, run: Optional[Callable] = None) -> dict:
	"""Move a network editor to ``node``. Returns the report; never raises."""
	try:
		pane = find_editor(ui)
		if pane is None:
			return {"moved": False, "why": WHY_NO_EDITOR}
		network = node.parent()
		entered = (network is not None
				   and getattr(pane.owner, "path", None) != getattr(network, "path", None))
		if entered:
			pane.owner = network
		x, y = node_centre(node)
		pane.x, pane.y = x, y
		report = {"moved": True, "node": str(node.path), "pane": str(getattr(pane, "name", "?")),
				  "network": str(getattr(network, "path", "?"))}
		if entered:
			report["centred_next_frame"] = _again_next_frame(run, pane, x, y)
		return report
	except Exception as e:  # noqa: BLE001 - following must never fail the edit
		return {"moved": False, "why": WHY_ERROR, "error": str(e)}


def node_centre(node: Any) -> tuple:
	"""The centre of a node's tile in network units (``nodeCenterX``/``Y``, else the
	corner plus half the tile)."""
	try:
		return float(node.nodeCenterX), float(node.nodeCenterY)
	except Exception:  # noqa: BLE001
		w = float(getattr(node, "nodeWidth", 130) or 130)
		h = float(getattr(node, "nodeHeight", 90) or 90)
		return float(node.nodeX) + w / 2, float(node.nodeY) + h / 2


def follow(host: Any, ui: Any, target: Union[Any, Callable[[], Any], None],
		   run: Optional[Callable] = None) -> Optional[dict]:
	"""After an edit: None when the switch is not on (nothing read or changed);
	else the report of moving the editor to ``target`` (a node, or a function that
	finds it, called only when the switch is on). ``run`` is TouchDesigner's
	``run`` (a delayed script), used only when the editor enters another network."""
	if switch_state(host) != "on":
		return None
	try:
		node = target() if callable(target) else target
	except Exception:  # noqa: BLE001
		node = None
	if node is None or not getattr(node, "valid", True):
		return {"moved": False, "why": WHY_NOTHING}
	return show(ui, node, run)


def max_id(roots: Iterable[Any]) -> int:
	"""The highest operator id under ``roots`` (TouchDesigner numbers new
	operators upward). 0 when there are none."""
	best = 0
	for root in roots:
		for o in [root] + list(root.findChildren()):
			try:
				best = max(best, int(o.id))
			except Exception:  # noqa: BLE001
				continue
	return best


def newest_created(roots: Iterable[Any], before_id: int) -> Optional[Any]:
	"""The operator created last (highest id above ``before_id``) under ``roots``,
	skipping docked helpers (a GLSL op's ``_info`` DAT) when their host is new too.
	None when nothing was created."""
	new = []
	for root in roots:
		for o in [root] + list(root.findChildren()):
			try:
				if int(o.id) > before_id:
					new.append(o)
			except Exception:  # noqa: BLE001
				continue
	if not new:
		return None
	hosts = [o for o in new if getattr(o, "dock", None) is None]
	return max(hosts or new, key=lambda o: int(o.id))
