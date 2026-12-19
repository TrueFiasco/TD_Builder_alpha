"""Largest request the TouchDesigner MCP WebServer DAT will act on (ticket 36).
Pure policy: standard library only, no ``td`` and no ``mcp``, so a test loads it
by file path.

A request whose body is over the limit is refused by the controller before
anything else looks at it: no JSON is parsed, no route runs, no script runs. The
answer is HTTP 413 and names the size and the limit.

The default, 8 MiB, is the size the official TouchDesigner MCP server uses. The
largest request TD Builder's tools sent in 22,675 recorded live calls (every
session transcript on the development machine, 2026-12-19) was a 7,663-byte
``execute_python_script``; the limit is about a thousand times that.
``TD_BUILDER_LIVE_MAX_REQUEST_BYTES`` in TouchDesigner's environment changes it
(read on every request; a value that is not a whole number above 0 is ignored).

What the Web Server DAT does before the callback (measured on TouchDesigner
2025.33550, 2026-12-19): it reads the whole request on one of its own threads
(``maxthreads``, default 16), then hands it to the callback on the main thread,
where requests are handled one at a time, in arrival order. A request that
arrives while ``maxthreads`` are taken waits in a queue of ``maxqueued``
(default 100); beyond that the connection is closed with no HTTP answer. So the
limit cannot stop the DAT reading a huge body; it stops TouchDesigner's main
thread from parsing it and acting on it.
"""

import json
import os
from typing import Any, Optional

MAX_REQUEST_ENV = "TD_BUILDER_LIVE_MAX_REQUEST_BYTES"
DEFAULT_MAX_REQUEST_BYTES = 8 * 1024 * 1024


def max_request_bytes() -> int:
	"""The limit in bytes (read on every call)."""
	raw = os.environ.get(MAX_REQUEST_ENV, "").strip()
	if raw.isdigit() and int(raw) > 0:
		return int(raw)
	return DEFAULT_MAX_REQUEST_BYTES


def _size(value: Any) -> int:
	if value is None:
		return 0
	if isinstance(value, (bytes, bytearray)):
		return len(value)
	if isinstance(value, str):
		return len(value.encode("utf-8", errors="replace"))
	if isinstance(value, (dict, list)):
		try:
			return len(json.dumps(value).encode("utf-8"))
		except (TypeError, ValueError):
			return 0
	return 0


def request_bytes(request: Any) -> int:
	"""The size of a request's body as TouchDesigner hands it to the callback
	(``data``, or ``body``; the larger if both are there). Never raises."""
	if not isinstance(request, dict):
		return 0
	try:
		return max(_size(request.get("data")), _size(request.get("body")))
	except Exception:  # noqa: BLE001 - a size check must not break a request
		return 0


def refusal(request: Any) -> Optional[str]:
	"""Why this request is refused for its size, or None when it is within the
	limit."""
	size = request_bytes(request)
	limit = max_request_bytes()
	if size <= limit:
		return None
	return (
		f"Request refused: its body is {size:,} bytes, over the {limit:,}-byte limit "
		f"of this TouchDesigner MCP webserver. Nothing was run. Send less (a script "
		f"that reads a file from disk instead of carrying the data), or raise the "
		f"limit with {MAX_REQUEST_ENV} in TouchDesigner's environment."
	)
