"""WebServer DAT callbacks — embedded inside mcp_webserver_base.tox as the
``mcp_webserver_script`` DAT (the WebServer DAT's Callbacks DAT).

This on-disk file is the CANONICAL SOURCE for that DAT's text;
``build_standalone_tox.py`` copies it verbatim, with no file sync.

It asks THIS component's own bootstrap DAT for the controller, through
``op('import_modules').module`` rather than ``import``, so two webserver
components in one TouchDesigner process (an older one and this one) never pick
up each other's bootstrap or controller by module name.
"""

import json
import traceback

_boot = op("import_modules").module.setup()  # noqa: F821 — TouchDesigner builtin
_controller = _boot["controller"]


def onServerStart(webServerDAT):
	print(f"[MCP] HTTP server started on port {webServerDAT.par.port.eval()}")
	return


def onServerStop(webServerDAT):
	print("[MCP] HTTP server stopped")
	return


def onHTTPRequest(webServerDAT, request, response):
	try:
		return _controller.onHTTPRequest(webServerDAT, request, response)
	except Exception as e:  # noqa: BLE001 — always answer
		print(f"[MCP] error handling request: {e}")
		traceback.print_exc()
	response["statusCode"] = 500
	response["statusReason"] = "Internal Server Error"
	response["headers"] = {"Content-Type": "application/json"}
	response["data"] = json.dumps(
		{"success": False, "data": None, "error": "the API controller raised; see the textport"}
	)
	return response
