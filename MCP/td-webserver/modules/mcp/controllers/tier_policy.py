"""D3 (W6a) read-only authorization tiering — pure policy, no TD/mcp deps.

Split out of ``api_controller`` so the decision logic is unit-testable OFFLINE:
``api_controller`` imports the live ``mcp`` package (which collides with the
installed MCP SDK under test), so the policy lives here where a CI test can load
it by file path with zero heavy imports (stdlib only).

Contract:
  * DEFAULT (env flag unset) -> the caller never even consults this (no-op);
    the server is byte-identical to today.
  * READ-ONLY MODE (``TD_BUILDER_LIVE_READONLY`` truthy) -> allow ONLY the
    ``READ_ONLY`` class; ``WRITE_CHECKPOINT`` and ``DESTRUCTIVE`` are denied, and
    any unmatched/unclassified operationId FAILS CLOSED (denied). The flag is read
    PER-REQUEST so a live 403 matrix needs no TD restart between legs.

The canonical operationId->class map is ``MCP/live_tool_risk.json`` (single source
of truth; the client annotations are CI-locked to it). The standalone .tox carries a copy
of it since MCP API 1.26.0 (ticket 196): before that the component on its own found no
list, and with the mode on it refused every request.
"""

import json
import os
from pathlib import Path

READONLY_ENV = "TD_BUILDER_LIVE_READONLY"
RISK_FILE_ENV = "TD_LIVE_TOOL_RISK_FILE"  # test/robustness override for the map path
_TRUTHY = {"1", "true", "yes", "on"}


def read_only_enabled() -> bool:
    """True iff read-only mode is opted in (read PER-REQUEST)."""
    return os.environ.get(READONLY_ENV, "").strip().lower() in _TRUTHY


def tier_map_path() -> Path:
    """Locate MCP/live_tool_risk.json. Honors TD_LIVE_TOOL_RISK_FILE, else resolves
    it relative to this module (.../MCP/td-webserver/modules/mcp/controllers/ ->
    .../MCP/live_tool_risk.json)."""
    env = os.environ.get(RISK_FILE_ENV)
    if env and env.strip():
        return Path(env.strip())
    return Path(__file__).resolve().parents[4] / "live_tool_risk.json"


def load_tier_map(embedded: "str | None" = None) -> "tuple[dict, str | None]":
    """Load {operationId: class} from live_tool_risk.json: the file the environment names,
    else ``embedded`` (its text from the .tox), else the file on disk. NEVER raises: on any
    failure returns ({}, error-detail) (with the flag OFF that changes nothing; with
    the flag ON an empty map means every route fails closed — the correct posture
    for a misconfigured observe-only deployment). The second element is None on
    success, else a one-line reason that distinguishes MISSING from MALFORMED so the
    caller's boot warning can say which."""
    named = (os.environ.get(RISK_FILE_ENV) or "").strip()
    text = None if named else embedded
    path = tier_map_path() if text is None else "the copy embedded in the .tox"
    try:
        raw = json.loads(path.read_text(encoding="utf-8") if text is None else text)
        return (
            {op_id: entry["class"] for op_id, entry in raw.get("operations", {}).items()},
            None,
        )
    except FileNotFoundError:
        return {}, f"risk file not found: {path}"
    except Exception as e:  # noqa: BLE001 — tiering must never block boot
        return {}, f"risk file unreadable/malformed ({path}): {e.__class__.__name__}: {e}"


def missing_list(reason: str) -> str:
    """What is wrong and what to do when there is no map, for the textport and the 403."""
    return (
        f"The list of the live tools that only read is missing ({reason}), so read-only mode "
        f"refuses every request. Set {RISK_FILE_ENV} in TouchDesigner's environment to the "
        "MCP/live_tool_risk.json of a TD Builder folder and restart TouchDesigner, or use the "
        "current mcp_webserver_base.tox, which carries the list."
    )


def read_only_denial(tier_map: dict, op_id, missing: "str | None" = None) -> "str | None":
    """Return a denial reason when read-only mode blocks ``op_id``, else None. With no map
    at all the reason is ``missing_list(missing)``.

    Callers gate on ``read_only_enabled()`` first (default no-op). Here: ONLY the
    ``READ_ONLY`` class is allowed; everything else — ``WRITE_CHECKPOINT``,
    ``DESTRUCTIVE``, an unmatched route (``op_id is None``), or an unclassified
    operationId — fails CLOSED.
    """
    if tier_map.get(op_id) == "READ_ONLY":
        return None
    if not tier_map and missing:
        return f"Forbidden: read-only mode ({READONLY_ENV}). {missing_list(missing)}"
    return (
        f"Forbidden: read-only mode ({READONLY_ENV}) allows only READ_ONLY live "
        f"tools; {op_id or 'unmatched route'} is "
        f"{tier_map.get(op_id) or 'unclassified'} and is blocked."
    )
