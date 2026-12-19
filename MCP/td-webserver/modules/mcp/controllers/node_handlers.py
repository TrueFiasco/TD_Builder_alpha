"""Node handlers added after the OpenAPI schema (MCP API 1.12.0).

  * ``wireNode``  POST /api/nodes/wire — connect or disconnect one input of a node
    (ticket 39; the ``wire_td_node`` tool).

Registered dynamically via ``register_route``, like ``feedback_handlers`` and
``session_handlers``; ``openapi.yaml`` and ``generated_handlers.py`` are not
touched. The operationId is the handler's ``__name__``; ``MCP/live_tool_risk.json``
classifies it.
"""

import json

from mcp.services.api_service import api_service
from utils.logging import log_message
from utils.types import LogLevel, Result

__all__ = ["wireNode"]


def _body(kwargs) -> dict:
    body = kwargs.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            body = {}
    return body if isinstance(body, dict) else {}


def wireNode(**kwargs) -> Result:
    """Handler for POST /api/nodes/wire.

    Body: ``nodePath`` (required), ``inputIndex`` (0), ``sourcePath`` (for
    connect), ``outputIndex`` (0), ``action`` ("connect" or "disconnect").
    """
    body = _body(kwargs)
    node_path = body.get("nodePath")
    if not node_path:
        return {"success": False, "error": "Missing required parameter: nodePath"}
    log_message(f"wireNode (wire_td_node) called on {node_path}", LogLevel.DEBUG)
    return api_service.wire_node(
        node_path,
        input_index=body.get("inputIndex", 0),
        source_path=body.get("sourcePath"),
        output_index=body.get("outputIndex", 0),
        action=body.get("action") or "connect",
    )


NODE_ROUTES = {
    ("POST", "/api/nodes/wire"): wireNode,
}


def get_node_routes():
    """Return the route mapping for the node endpoints added after the schema."""
    return NODE_ROUTES
