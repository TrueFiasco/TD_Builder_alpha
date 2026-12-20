"""Session Handlers for the live TouchDesigner MCP surface (D3 / W6a).

HTTP endpoint handlers for the two session-management tools added by D3:

  * ``saveProject``      POST /api/td/server/save            — ``mode="checkpoint"``
    (default): a dialog-proof copy of the last-saved .toe (the shared
    ``_snapshot_toe`` primitive); ``mode="increment"``: save unsaved work to the
    next free numbered file (the one ``project.save(path)`` in the webserver).
  * ``getMutationStatus`` GET  /api/td/server/mutation_status — the post-timeout
    reconciliation surface (last committed mutation seq + snapshot/restore-point
    staleness), so a client that timed out can learn what actually committed.

Registered dynamically via ``register_route`` (the same pattern as
``feedback_handlers``) — the static handler module (``generated_handlers.py``,
hand-maintained) and the ``openapi.yaml`` routing source are deliberately NOT
touched. The operationIds are the handler ``__name__``s below;
``MCP/live_tool_risk.json`` classifies them.
"""

import json

from mcp.services.api_service import api_service
from utils.logging import log_message
from utils.types import LogLevel, Result


# Export handler operation IDs for registration parity with feedback_handlers.
__all__ = [
    "saveProject",
    "getMutationStatus",
]


def saveProject(**kwargs) -> Result:
    """Handler for POST /api/td/server/save.

    One optional body field, ``mode``: ``"checkpoint"`` (default) or
    ``"increment"``. No path argument: the target is server-chosen either way (a
    caller-supplied path would invite overwrite/validation surface). Delegates to
    the service, which fail-fast JSON-errors on any failure and attempts only saves
    that cannot raise a TD modal.
    """
    body = kwargs.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = {}
    if not isinstance(body, dict):
        body = {}
    mode = body.get("mode") or "checkpoint"
    log_message(f"saveProject (save_td_project, mode={mode}) called", LogLevel.DEBUG)
    return api_service.save_project(mode=mode)


def getMutationStatus(**kwargs) -> Result:
    """Handler for GET /api/td/server/mutation_status.

    Pure state read — returns the mutation-seq receipt, last mutation, dirty flag,
    and the explicit/implicit snapshot metadata for post-timeout reconciliation.
    """
    log_message("getMutationStatus (get_mutation_status) called", LogLevel.DEBUG)
    return api_service.get_mutation_status(script_id=kwargs.get("script_id"))


# Route mapping for the OpenAPI router (dynamic registration; see api_controller).
SESSION_ROUTES = {
    ("POST", "/api/td/server/save"): saveProject,
    ("GET", "/api/td/server/mutation_status"): getMutationStatus,
}


def get_session_routes():
    """Return the route mapping for the D3 session endpoints."""
    return SESSION_ROUTES
