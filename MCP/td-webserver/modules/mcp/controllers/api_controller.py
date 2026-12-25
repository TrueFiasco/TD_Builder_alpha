"""
OpenAPI schema based API controller for TouchDesigner MCP Web Server

This controller uses the OpenAPIRouter to route requests based on the OpenAPI schema,
and converts between API models and internal data structures.
"""

import json
import time
import traceback
from typing import Any, Optional, Protocol

import mcp
from mcp.controllers.generated_handlers import *
from mcp.controllers.openapi_router import OpenAPIRouter
from mcp.controllers.tier_policy import (
	load_tier_map,
	missing_list,
	read_only_denial,
	read_only_enabled,
)
from utils import auth, net_policy, request_limit
from utils.error_handling import ErrorCategory
from utils.logging import log_message
from utils.serialization import exception_words, safe_serialize
from utils.types import LogLevel, Result

# Routes reachable WITHOUT a token. Exactly one: the server-identity/health probe
# (no node/project/exec capability) so "is TD up + what version" stays graceful
# for a tokenless client. Every other route requires the Bearer token.
PUBLIC_ROUTES = {("GET", "/api/td/server/td")}
# What a caller without the token is told when that route fails.
_SEE_THE_TEXTPORT = "TouchDesigner could not answer; see the textport."
# How long the lock answers nobody after it moved the server, when nothing says that the
# server has started again.
_MOVE_SECONDS = 1.0


# Keys of a failed result passed through to the client beside the error text:
# every key a service puts beside it (tests/unit/test_bridge_component_protected.py
# fails on one left out). Since MCP API 1.13.1 also a refused or not-made wire's
# families, inputs read back and undo report, update_node's ``failed`` list and a
# refused node filter. Since 1.17.0 the number of the rule that judged menu values,
# when update_node wrote nothing. Since 1.20.0 the legal form of a name that a node
# cannot have.
_ERROR_DETAIL_KEYS = (
	"existing", "protected", "legalName",
	"sourceFamily", "targetFamily", "inputs", "undo",
	"failed", "filter", "menuRule",
)


def _one_line(text: Any, most: int = 200) -> str:
	"""What a request says of itself (method, path, address), for one line on the textport: a
	line break in it could write lines of its own there."""
	text = str(text)
	shown = "".join(c if c.isprintable() else ascii(c)[1:-1] for c in text[:most])
	return shown + ("..." if len(text) > most else "")


class ApiServiceProtocol(Protocol):
	"""Protocol defining the API service interface"""

	def call_node_method(
		self,
		node_path: str,
		method_name: str,
		args: list[Any] = None,
		kwargs: dict[str, Any] = None,
	) -> Result: ...

	def create_node(
		self,
		parent_path: str,
		node_type: str,
		node_name: Optional[str] = None,
		parameters: Optional[dict[str, Any]] = None,
		node_x: Optional[int] = None,
		node_y: Optional[int] = None,
		menu_hints: Optional[dict] = None,
		menu_raw: Optional[list] = None,
	) -> Result: ...

	def delete_node(self, node_path: str) -> Result: ...

	def exec_script(self, script: str) -> Result: ...

	def get_td_info(self) -> Result: ...

	def get_nodes(
		self,
		parent_path: str,
		pattern: Optional[str] = None,
		include_properties: bool = False,
		limit: Optional[int] = None,
	) -> Result: ...

	def get_module_help(self, module_name: str) -> Result: ...

	def get_node_detail(self, node_path: str) -> Result: ...

	def get_node_errors(self, node_path: str) -> Result: ...

	def get_td_python_class_details(self, class_name: str, mode: str = "own") -> Result: ...

	def get_td_python_classes(self) -> Result: ...

	def update_node(
		self,
		node_path: str,
		properties: dict[str, Any],
		menu_hints: Optional[dict] = None,
		menu_raw: Optional[list] = None,
	) -> Result: ...


class RequestProcessor:
	"""
	Responsible for processing and normalizing HTTP requests from different sources

	This class helps achieve separation of concerns by isolating request processing logic
	from the controller class, improving maintainability and testability.
	"""

	@staticmethod
	def normalize_request(
		request: dict[str, Any],
	) -> tuple[str, str, dict[str, Any], str]:
		"""
		Normalize request object to handle different request formats

		Args:
		    request: Request object that might be in different formats

		Returns:
		    Tuple containing (method, path, query_params, body)
		"""
		method = ""
		path = ""
		query_params = {}
		body = ""

		try:
			method = RequestProcessor._extract_method(request)

			path, uri_query_params = RequestProcessor._extract_path_and_query(request)
			query_params.update(uri_query_params)

			if "query" in request and isinstance(request["query"], dict):
				query_params.update(request["query"])

			if "pars" in request and isinstance(request["pars"], dict):
				log_message(
					f"Found 'pars' in request: {request['pars']}", LogLevel.DEBUG
				)
				query_params.update(request["pars"])

			body = RequestProcessor._extract_body(request)

		except Exception as e:
			log_message(f"Error during request normalization: {str(e)}", LogLevel.ERROR)
			log_message(traceback.format_exc(), LogLevel.DEBUG)

		return method, path, query_params, body

	@staticmethod
	def method_and_path(request: dict[str, Any]) -> tuple[str, str]:
		"""Method and path of a request; its body and its query are not looked at."""
		return (
			RequestProcessor._extract_method(request),
			RequestProcessor._extract_path_and_query(request)[0],
		)

	@staticmethod
	def _extract_method(request: dict[str, Any]) -> str:
		"""Extract HTTP method from request"""
		if "method" in request and isinstance(request["method"], str):
			return request["method"].upper()
		return ""

	@staticmethod
	def _extract_path_and_query(request: dict[str, Any]) -> tuple[str, dict[str, Any]]:
		"""Extract path and query parameters from request"""
		path = ""
		query_params = {}

		uri = request.get("uri", {})

		if isinstance(uri, dict):
			path = uri.get("path", "")
			uri_query = uri.get("query", {})
			if isinstance(uri_query, dict):
				query_params.update(uri_query)
		elif isinstance(uri, str):
			path = uri

		return path, query_params

	@staticmethod
	def _extract_body(request: dict[str, Any]) -> str:
		"""Extract body content from request"""
		body = ""

		body_content = request.get("body", "")

		if isinstance(body_content, (str, bytes)):
			body = (
				body_content
				if isinstance(body_content, str)
				else body_content.decode("utf-8", errors="replace")
			)
		elif isinstance(body_content, dict):
			body = json.dumps(body_content)

		if not body and "data" in request:
			data = request.get("data", "")
			if isinstance(data, bytes):
				body = data.decode("utf-8", errors="replace") if data else ""
			elif isinstance(data, str):
				body = data
			elif isinstance(data, dict):
				body = json.dumps(data)

		return body


class IController(Protocol):
	"""
	Controller interface for handling HTTP requests

	All controllers should implement this interface to ensure consistency across
	different controller implementations. This enforces a unified approach to
	request handling throughout the application.
	"""

	def onHTTPRequest(
		self, webServerDAT: Any, request: dict[str, Any], response: dict[str, Any]
	) -> dict[str, Any]:
		"""
		Process an HTTP request from TouchDesigner WebServerDAT

		Args:
		    webServerDAT: Reference to the WebServerDAT object
		    request: Dictionary containing request information
		    response: Dictionary for storing response information

		Returns:
		    Updated response dictionary
		"""
		...


class APIControllerOpenAPI(IController):
	"""
	API controller that uses OpenAPI schema for routing and model conversion

	Implements the IController interface for consistency with other controllers.
	"""

	def __init__(self, service: Optional[ApiServiceProtocol] = None):
		"""
		Initialize the controller with a service implementation

		Args:
		    service: Service implementation (uses default if None)
		"""
		if service is None:
			from mcp.services.api_service import api_service

			self._service = api_service
		else:
			self._service = service

		# Materialize the shared secret at boot (disk-loaded module → runs before
		# the first request), so the very first authenticated call does not 401
		# on a not-yet-created token file. See utils/auth.py.
		try:
			auth.get_expected_token()
		except Exception as e:  # noqa: BLE001 — never let auth init block boot
			log_message(f"Token init at boot failed: {e}", LogLevel.ERROR)

		# Local-only lock (utils/net_policy.py): has the Web Server DAT's listen
		# address been checked against it yet? Set by onServerStart, or by the
		# first request when the callbacks DAT is too old to call onServerStart.
		self._bind_checked = False
		# When the lock moved the server (time.monotonic()); None: not, or it started again.
		self._moved_at: Optional[float] = None

		self.router = OpenAPIRouter()
		self.register_handlers()

		# D3 tiering policy map (operationId -> class). Loaded once at boot; the
		# per-request flag decides whether it is consulted. Empty map + flag unset =
		# no-op (today's behavior). An empty map means the risk file is missing
		# (partial install) OR malformed — the load error says which (R4), so
		# read-only mode's fail-closed isn't a silent mystery.
		self._tier_map, self._tier_map_error = load_tier_map(
			getattr(mcp, "live_tool_risk_text", None))
		if not self._tier_map:
			self._tier_map_error = self._tier_map_error or "file loaded but contains no operations"
			log_message(
				f"{missing_list(self._tier_map_error)} With the mode off nothing changes.",
				LogLevel.WARNING,
			)

	def _normalize_request(
		self, request: dict[str, Any]
	) -> tuple[str, str, dict[str, Any], str]:
		"""
		Normalize request object to handle different request formats

		Args:
		    request: Request object that might be in different formats

		Returns:
		    Tuple containing (method, path, query_params, body)
		"""
		return RequestProcessor.normalize_request(request)

	def onHTTPRequest(
		self, webServerDAT: Any, request: dict[str, Any], response: dict[str, Any]
	) -> dict[str, Any]:
		"""
		Handle HTTP request from TouchDesigner WebServer DAT

		Implements IController interface for consistent handling across controllers.

		Args:
		    webServerDAT: Reference to the WebServerDAT object
		    request: Dictionary containing request information
		    response: Dictionary for storing response information

		Returns:
		    Updated response dictionary
		"""

		if "headers" not in response:
			response["headers"] = {}

		# CORS: intentionally NO Access-Control-Allow-Origin. Dropping the former
		# wildcard means a browser cannot read cross-origin responses or complete
		# a preflight for the Authorization header — the cross-origin browser
		# vector is rejected. Non-browser clients (httpx) are unaffected; CORS is
		# browser-enforced, and requests still carry the Bearer token.
		response["headers"]["Content-Type"] = "application/json"

		# Local-only lock (opt-in: TD_BUILDER_LIVE_LOCAL_ONLY, utils/net_policy.py).
		# With the variable unset nothing here refuses anything. With it set, the
		# server answers only while it listens on this computer's own address, and
		# only a caller on this machine. This stands BEFORE the token check and
		# before the health route: 403, whatever token is sent.
		if not self._bind_checked:
			self._follow_lock(webServerDAT, announce=True)
		if net_policy.local_only_enabled():
			denial, hint = net_policy.bind_denial(webServerDAT, moving=self._is_moving()) or (
				self._local_only_denial(request), net_policy.DENIAL_HINT)
			if denial is not None:
				client = request.get("clientAddress", "?") if isinstance(request, dict) else "?"
				log_message(
					f"403 local-only lock refused a request from {_one_line(client)}",
					LogLevel.WARNING,
				)
				response["statusCode"] = 403
				response["statusReason"] = "Forbidden"
				response["data"] = json.dumps(
					{
						"success": False,
						"data": None,
						"error": denial,
						"hint": hint,
						"errorCategory": str(ErrorCategory.PERMISSION),
					}
				)
				return response

		authorized = False
		try:
			# Who asks, and for what: the body waits until the token is checked (ticket 200).
			method, path = RequestProcessor.method_and_path(request)
			if method == "OPTIONS":
				response["statusCode"] = 200
				response["statusReason"] = "OK"
				response["data"] = "{}"
				return response

			# Shared-secret auth — fail closed BEFORE routing. This is the control
			# that is always on: unless the local-only lock above is set, the port
			# is open to the network and the token is all that stands between a
			# LAN peer and the exec route. Inside this try, so any extract/compare
			# exception is caught below and becomes a 500 (still denied). Exactly
			# one route (PUBLIC_ROUTES) is reachable tokenless for a graceful "is
			# TD up".
			try:
				authorized = auth.token_matches(auth.token_from_request(request))
			except Exception:  # noqa: BLE001 - fail closed; the public route still answers
				authorized = False
			if (method, path) not in PUBLIC_ROUTES and not authorized:
				log_message(
					f"401 unauthorized {_one_line(method)} {_one_line(path)} from "
					f"{_one_line(request.get('clientAddress', '?'))}",
					LogLevel.WARNING,
				)
				response["statusCode"] = 401
				response["statusReason"] = "Unauthorized"
				response["data"] = json.dumps(
					{
						"success": False,
						"data": None,
						"error": "Unauthorized: missing or invalid "
						"'Authorization: Bearer <token>' header.",
						"hint": (
							f"The MCP client and TouchDesigner share a secret in "
							f"{auth.token_place()}. On the same machine the client reads it "
							f"automatically (restart the client if it started before "
							f"TouchDesigner). For a remote client, copy that file's "
							f"value and set the {auth.TOKEN_ENV} env var in the MCP "
							f"client config."
						),
						"errorCategory": str(ErrorCategory.PERMISSION),
					}
				)
				return response

			# Size limit (ticket 36, utils/request_limit.py): a body over the limit is
			# refused before it is decoded, parsed or routed, so no script runs.
			# TouchDesigner has already read it; its main thread does nothing more.
			too_big = request_limit.refusal(request)
			if too_big is not None:
				log_message(
					f"413 refused a {request_limit.request_bytes(request)}-byte request",
					LogLevel.WARNING,
				)
				response["statusCode"] = 413
				response["statusReason"] = "Payload Too Large"
				response["data"] = json.dumps(
					{
						"success": False,
						"data": None,
						"error": too_big,
						"limitBytes": request_limit.max_request_bytes(),
						"errorCategory": str(ErrorCategory.VALIDATION),
					}
				)
				return response

			# D3 authorization tiering (opt-in). Runs AFTER auth and BEFORE routing;
			# default (flag unset) is a no-op — byte-identical to today. An EARLY
			# RETURN is the only way to emit a real 4xx here (the success/error paths
			# below both coerce to HTTP 200).
			readonly_denial = self._read_only_denial(method, path, authorized)
			if readonly_denial is not None:
				log_message(
					f"403 read-only mode blocked {_one_line(method)} {_one_line(path)} from "
					f"{_one_line(request.get('clientAddress', '?'))}",
					LogLevel.WARNING,
				)
				response["statusCode"] = 403
				response["statusReason"] = "Forbidden"
				response["data"] = json.dumps(
					{
						"success": False,
						"data": None,
						"error": readonly_denial,
						"errorCategory": str(ErrorCategory.PERMISSION),
					}
				)
				return response

			method, path, query_params, body = self._normalize_request(request)
			result = self.router.route_request(method, path, query_params, body)
			if not authorized:
				self._withhold(result)

			# Surface a failed schema load instead of a silent 404 (no-op on a
			# healthy boot; only relevant once the Section-3 .tox rebuild ships).
			if (
				authorized
				and not result.get("success")
				and result.get("errorCategory") == ErrorCategory.NOT_FOUND
				and getattr(mcp, "schema_load_error", None)
			):
				result["error"] = (
					f"MCP OpenAPI schema failed to load "
					f"({mcp.schema_load_error}); CRUD/exec endpoints unavailable."
				)

			if result["success"]:
				response["statusCode"] = 200
				response["statusReason"] = "OK"
				response["data"] = json.dumps(safe_serialize(result))
			else:
				error_category = result.get("errorCategory", ErrorCategory.VALIDATION)
				response["statusCode"] = 200
				response["statusReason"] = self._get_status_reason_for_error(
					error_category
				)
				response["data"] = json.dumps(
					{
						"success": False,
						"data": None,
						"error": result["error"],
						"errorCategory": (
							str(error_category)
							if hasattr(error_category, "__str__")
							else None
						),
						# What a refusal names, for the client (MCP API 1.10.0, all of
						# it since 1.13.1): see _ERROR_DETAIL_KEYS.
						**{k: result[k] for k in _ERROR_DETAIL_KEYS if k in result},
					}
				)

		except Exception as e:
			log_message(f"Error handling request: {e}", LogLevel.ERROR)
			log_message(traceback.format_exc(), LogLevel.DEBUG)

			response["statusCode"] = 500
			response["statusReason"] = "Internal Server Error"
			response["data"] = json.dumps(
				{
					"success": False,
					"error": f"Internal server error: {exception_words(e)}" if authorized
					else _SEE_THE_TEXTPORT,
					"errorCategory": str(ErrorCategory.INTERNAL),
				}
			)

		# Never log response['data'] — capture responses carry multi-MB base64
		# payloads. Log only the status and byte length.
		_data = response.get("data") or ""
		log_message(
			f"Response status: {response['statusCode']} ({len(_data)} bytes)",
			LogLevel.DEBUG,
		)
		return response

	def onServerStart(self, webServerDAT: Any) -> str:
		"""Called by the callbacks DAT each time the Web Server DAT starts. Makes its
		listen address follow the local-only lock and returns what the textport
		should say about who can reach the server. Never raises."""
		return self._follow_lock(webServerDAT)

	def _follow_lock(self, webServerDAT: Any, announce: bool = False) -> str:
		"""Set (or give back) the Web Server DAT's listen address; see
		``net_policy.apply_bind``. ``announce`` logs the outcome when something
		changed or the lock could not move the socket: the first-request path has no
		callbacks DAT printing it."""
		self._bind_checked = True
		status = net_policy.apply_bind(webServerDAT)
		self._moved_at = time.monotonic() if status["lock"] and status["changed"] else None
		said = net_policy.describe(status)
		if announce and (
			status.get("changed") or (status.get("lock") and status.get("listen") != "loopback")
		):
			log_message(f"Web Server DAT: {said}", LogLevel.WARNING)
		return said

	def _is_moving(self) -> bool:
		"""Whether the lock moved the server and it has not started again. An old callbacks
		DAT does not say when it has: then for ``_MOVE_SECONDS``."""
		return self._moved_at is not None and time.monotonic() - self._moved_at < _MOVE_SECONDS

	@staticmethod
	def _local_only_denial(request: Any) -> Optional[str]:
		"""Why the local-only lock refuses this request, or None. Only called with
		the lock on, so anything that goes wrong here refuses (fails closed)."""
		try:
			client = request.get("clientAddress") if isinstance(request, dict) else None
			return net_policy.caller_denial(
				client,
				origin=auth.header_value(request, "Origin"),
				host=auth.header_value(request, "Host"),
			)
		except Exception as e:  # noqa: BLE001 - the lock is on: refuse
			return (
				f"Forbidden: the local-only check failed ({e.__class__.__name__}), so "
				f"the request is refused."
			)

	@staticmethod
	def _withhold(result) -> None:
		"""The public route answers "is TouchDesigner up, which version" to anyone. Which
		project file is open, its timeline, where its restore copy lies (the path names the
		user's folder; ticket 200) and what went wrong are for a caller with the token."""
		if not isinstance(result, dict):
			return
		if not result.get("success"):
			log_message(f"Without the token: {_one_line(result.get('error'), 1000)}",
						LogLevel.WARNING)
			result["error"] = _SEE_THE_TEXTPORT
			for key in _ERROR_DETAIL_KEYS:
				result.pop(key, None)
			return
		data = result.get("data")
		if not isinstance(data, dict):
			return
		if "project" in data:
			data["project"] = {"withheld": "send the token to see the open project"}
		data.pop("timeline", None)
		if isinstance(data.get("restorePoint"), dict):
			data["restorePoint"] = {"status": data["restorePoint"].get("status")}

	def _read_only_denial(self, method: str, path: str, authorized: bool = True) -> Optional[str]:
		"""Read-only policy checkpoint (D3). Returns a denial reason string when the
		route is blocked, else None (allowed). Where the list of what only reads is missing,
		the reason names a file: only a caller with the token gets it (ticket 200).

		- Flag unset -> ALWAYS None (no-op; zero new friction).
		- Read-only mode (TD_BUILDER_LIVE_READONLY truthy) -> allow ONLY READ_ONLY;
		  DESTRUCTIVE **and** WRITE_CHECKPOINT are denied (an observe-only machine
		  must not accept a remote-forced disk write), and any unmatched/unclassified
		  route fails CLOSED. Resolves the operationId via the router's public
		  ``match`` (the same one routing would resolve), so parameterized read routes
		  are classified correctly. Decision logic lives in tier_policy (unit-tested).
		"""
		if not read_only_enabled():
			return None
		match = self.router.match(method, path)
		op_id = match.route.operation_id if match else None
		return read_only_denial(
			self._tier_map, op_id, self._tier_map_error if authorized else None)

	def _get_status_code_for_error(self, error_category) -> int:
		"""
		Map error category to HTTP status code

		Args:
		    error_category: The error category

		Returns:
		    Appropriate HTTP status code
		"""
		if error_category == ErrorCategory.NOT_FOUND:
			return 404
		elif error_category == ErrorCategory.PERMISSION:
			return 403
		elif error_category == ErrorCategory.VALIDATION:
			return 400
		elif error_category == ErrorCategory.EXTERNAL:
			return 502
		else:
			return 500

	def _get_status_reason_for_error(self, error_category) -> str:
		"""
		Map error category to HTTP status reason

		Args:
		    error_category: The error category

		Returns:
		    Status reason text
		"""
		if error_category == ErrorCategory.NOT_FOUND:
			return "Not Found"
		elif error_category == ErrorCategory.PERMISSION:
			return "Forbidden"
		elif error_category == ErrorCategory.VALIDATION:
			return "Bad Request"
		elif error_category == ErrorCategory.EXTERNAL:
			return "Bad Gateway"
		else:
			return "Internal Server Error"

	def register_handlers(self) -> None:
		"""Register all handlers (static + feedback)"""
		# Register the static handler module (hand-maintained; the "generated"
		# name is upstream heritage — nothing regenerates it here)
		import mcp.controllers.generated_handlers as handlers

		for operation_id in handlers.__all__:
			handler = getattr(handlers, operation_id, None)
			if callable(handler):
				self.router.register_handler(operation_id, handler)
			else:
				log_message(f"Handler for {operation_id} not found.", LogLevel.WARNING)

		# Register feedback handlers (Network Editor MCP extension)
		self._register_feedback_handlers()

		# Register D3 session handlers (save + mutation_status)
		self._register_session_handlers()

		# Node routes added after the schema (wire_td_node, MCP API 1.12.0)
		self._register_node_handlers()

	def _register_routes(self, routes: dict, label: str) -> None:
		"""Register ``{(method, path): handler}`` routes; the operationIds are the
		handler ``__name__``s."""
		for (method, path), handler in routes.items():
			operation_id = handler.__name__
			has_body = method.upper() in ["POST", "PUT", "PATCH"]
			self.router.register_route(method, path, operation_id, handler, has_body)
		log_message(f"Registered {len(routes)} {label} routes", LogLevel.INFO)

	def _register_feedback_handlers(self) -> None:
		"""Register visual feedback handlers for Network Editor MCP"""
		try:
			from mcp.controllers.feedback_handlers import get_feedback_routes

			self._register_routes(get_feedback_routes(), "feedback")
		except ImportError as e:
			log_message(f"Feedback handlers not available: {e}", LogLevel.WARNING)

	def _register_session_handlers(self) -> None:
		"""Register D3 session endpoints (save_td_project + get_mutation_status).

		Same dynamic-registration pattern as the feedback handlers — the static
		handler module (generated_handlers.py, hand-maintained) and the
		openapi.yaml routing source are deliberately untouched. The operationIds
		are the handler __name__s.
		"""
		try:
			from mcp.controllers.session_handlers import get_session_routes

			self._register_routes(get_session_routes(), "session")
		except ImportError as e:
			log_message(f"Session handlers not available: {e}", LogLevel.WARNING)


	def _register_node_handlers(self) -> None:
		"""Register the node routes added after the OpenAPI schema (ticket 39)."""
		try:
			from mcp.controllers.node_handlers import get_node_routes

			self._register_routes(get_node_routes(), "node")
		except ImportError as e:
			log_message(f"Node handlers not available: {e}", LogLevel.WARNING)


api_controller_openapi = APIControllerOpenAPI()
