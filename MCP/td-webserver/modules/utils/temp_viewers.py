"""The Op Viewer TOPs a capture makes for itself (ticket 192, MCP API 1.20.0). No ``td``
and no ``mcp``, so a test hands it stand-ins.

A picture of an operator's viewer takes two requests: the first makes an Op Viewer TOP
beside the operator, the second, a frame later, reads its picture and removes it. This
list remembers the viewers in between, so that

- the second request works only on a viewer the first one made (``find``);
- one that nobody came back for does not stay in the project. ``remove_idle`` runs at the
  start of a capture and takes out those not used for ``IDLE_SECONDS``: a younger one may
  belong to a capture that is still going on. ``remove_all`` runs before a numbered save.

The list is as old as the component's modules. A viewer from before a reload or a restart
is not on it; the next capture of the same operator removes it by its name.
"""

import time
from typing import Any, Optional

from utils.logging import log_message
from utils.serialization import exception_words
from utils.types import LogLevel

IDLE_SECONDS = 60.0

now = time.monotonic
_viewers: dict = {}  # the path it was given out under -> (the node, when it was last used)


def remember(viewer: Any) -> str:
	"""Put a viewer on the list, or note that it is used again; returns its handle."""
	handle = str(viewer.path)
	_viewers[handle] = (viewer, now())
	return handle


def find(handle: Any) -> Optional[Any]:
	"""The viewer a handle was given out for, while it exists; None for anything else."""
	viewer, _used = _viewers.get(str(handle), (None, 0.0))
	return viewer if getattr(viewer, "valid", False) else None


def remove(viewer: Any) -> None:
	"""Take a viewer out of the project and off the list. One that cannot be removed is
	logged and stays on the list for the next try; nothing is raised, because the capture
	it was made for has its answer."""
	try:
		if getattr(viewer, "valid", False):
			viewer.destroy()
	except Exception as e:  # noqa: BLE001
		log_message(
			f"The temporary viewer {_path_of(viewer)} could not be removed: "
			f"{exception_words(e)}", LogLevel.WARNING)
	for handle in [h for h, (kept, _used) in _viewers.items() if not getattr(kept, "valid", False)]:
		del _viewers[handle]


def remove_idle() -> None:
	"""Remove the viewers nobody used for a minute."""
	oldest = now() - IDLE_SECONDS
	for viewer, used in list(_viewers.values()):
		if used < oldest:
			remove(viewer)


def remove_all() -> None:
	"""Remove every viewer on the list."""
	for viewer, _used in list(_viewers.values()):
		remove(viewer)


def _path_of(viewer: Any) -> str:
	try:
		return str(viewer.path)
	except Exception:  # noqa: BLE001 - a node that is gone raises for its path
		return "?"
