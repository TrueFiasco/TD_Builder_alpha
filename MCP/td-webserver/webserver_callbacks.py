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
	# The controller makes the listen address follow the local-only lock
	# (TD_BUILDER_LIVE_LOCAL_ONLY) and says who can reach the server. Setting the
	# address restarts the server, so this runs a second time with nothing left to
	# change. The 503 stand-in of a failed boot has no such method.
	said = ""
	hook = getattr(_controller, "onServerStart", None)
	if hook is not None:
		try:
			said = hook(webServerDAT) or ""
		except Exception as e:  # noqa: BLE001 — the server must still start
			said = f"the local-only check failed: {e}"
	port = webServerDAT.par.port.eval()
	print(f"[MCP] HTTP server started on port {port}" + (f": {said}" if said else ""))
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
