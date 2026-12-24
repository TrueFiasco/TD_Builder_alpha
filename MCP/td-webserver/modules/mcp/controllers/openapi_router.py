"""
OpenAPI schema based router for TouchDesigner MCP Web Server

This module provides utilities to:
- Load OpenAPI schema
- Extract route definitions
- Match incoming requests to routes
- Call registered handler functions based on operationId
"""

from dataclasses import dataclass, field
import inspect
import json
import traceback
from typing import Any, NamedTuple, Optional, Protocol

from mcp import openapi_schema
from utils.error_handling import ErrorCategory, categorize_error, format_error
from utils.logging import log_message
from utils.result import error_result
from utils.serialization import exception_words
from utils.types import LogLevel, Result


@dataclass
class RouteDefinition:
	"""Definition of an API route extracted from OpenAPI schema"""

	method: str
	path_pattern: str
	operation_id: str
	parameters: list[dict[str, Any]] = field(default_factory=list)
	has_request_body: bool = False


class RouteMatch(NamedTuple):
	"""Result of matching a request path to a route"""

	route: RouteDefinition
	path_params: dict[str, str]


def load_schema(schema_path: str = None) -> dict[str, Any]:
	"""
	Load OpenAPI schema from preloaded global variable
	"""
	if openapi_schema:
		log_message("Using preloaded OpenAPI schema", LogLevel.DEBUG)
		return openapi_schema
	else:
		log_message("OpenAPI schema not available", LogLevel.ERROR)
		return {"paths": {}}


def extract_routes(schema: dict[str, Any] = None) -> list[RouteDefinition]:
	"""
	Extract route definitions from OpenAPI schema

	Args:
	    schema: Parsed OpenAPI schema (optional, loaded from file if None)

	Returns:
	    List of RouteDefinition objects
	"""
	if schema is None:
		schema = load_schema()

	routes = []

	for path, path_item in schema.get("paths", {}).items():
		for method, operation in path_item.items():
			if method.upper() not in [
				"GET",
				"POST",
				"PUT",
				"DELETE",
				"PATCH",
				"OPTIONS",
			]:
				continue

			operation_id = operation.get("operationId")
			if not operation_id:
				log_message(
					f"Operation without operationId at {method.upper()} {path}",
					LogLevel.WARNING,
				)
				continue

			route = RouteDefinition(
				method=method.upper(),
				path_pattern=path,
				operation_id=operation_id,
				parameters=operation.get("parameters", []),
				has_request_body="requestBody" in operation,
			)
			routes.append(route)

	return routes


def match_route(
	method: str, path: str, routes: list[RouteDefinition]
) -> Optional[RouteMatch]:
	"""
	Match request method and path to a route definition

	Args:
	    method: HTTP method of the request (GET, POST, etc.)
	    path: URL path of the request
	    routes: List of route definitions to match against

	Returns:
	    RouteMatch if a matching route is found, None otherwise
	"""
	for route in routes:
		if route.method == method.upper() and route.path_pattern == path:
			return RouteMatch(route=route, path_params={})

	for route in routes:
		if route.method != method.upper():
			continue

		if "{" not in route.path_pattern:
			continue

		path_params = {}

		pattern_parts = route.path_pattern.split("/")
		path_parts = path.split("/")

		if len(pattern_parts) > len(path_parts) and all(
			"{" not in p for p in pattern_parts[len(path_parts) :]
		):
			continue

		match = True

		for i, (pattern_part, path_part) in enumerate(zip(pattern_parts, path_parts)):
			if not pattern_part and not path_part:
				continue

			if "{" in pattern_part and "}" in pattern_part:
				param_name = pattern_part[1:-1]

				if i == len(pattern_parts) - 1 and i < len(path_parts) - 1:
					param_value = "/".join([path_part] + path_parts[i + 1 :])
					path_params[param_name] = param_value
					match = True
					break
				else:
					path_params[param_name] = path_part
			elif pattern_part != path_part:
				match = False
				break

		if match and len(pattern_parts) <= len(path_parts):
			return RouteMatch(route=route, path_params=path_params)

	return None


def _misfit(handler, params: dict[str, Any]) -> Optional[str]:
	"""Why the arguments do not fit the handler, or None. Asked before the call, because a
	TypeError out of the call can as well come from inside the handler."""
	try:
		signature = inspect.signature(handler)
	except (TypeError, ValueError):  # a callable that does not tell what it takes
		return None
	try:
		signature.bind(**params)
	except TypeError as e:
		return str(e)
	return None


class RequestHandler(Protocol):
	"""Protocol for request handlers"""

	def __call__(self, **kwargs) -> Result: ...


def _read_body(body) -> tuple:
	"""``(the request body as a dict, None)``, or ``(None, why it is none)``. Read here,
	once for every route: the handlers took a body they could not read for an empty one and
	said that a parameter was missing."""
	try:
		read = json.loads(body) if isinstance(body, (str, bytes)) else body
	except ValueError as e:
		# Without the text itself: it can hold a script.
		return None, f"The request body is not JSON ({e}). Nothing was done."
	if not isinstance(read, dict):
		return None, ("The request body must be a JSON object, not a "
					  f"{type(read).__name__}. Nothing was done.")
	return read, None


class OpenAPIRouter:
	"""
	Router that uses OpenAPI schema to route requests to appropriate handlers
	"""

	def __init__(self, load_schema: bool = True):
		"""
		Initialize the router

		Args:
		    load_schema: Whether to load routes from schema on initialization
		"""
		self.routes: list[RouteDefinition] = []
		self._handlers: dict[str, RequestHandler] = {}

		if load_schema:
			self.routes = extract_routes()

			log_message(
				f"OpenAPI Schema Version: {openapi_schema.get('info', {}).get('version', 'unknown')}",
				LogLevel.INFO,
			)

			log_message(
				f"Router initialized with {len(self.routes)} routes", LogLevel.INFO
			)

			for r in self.routes:
				log_message(
					f"Route loaded: {r.method} {r.path_pattern} (operationId: {r.operation_id})",
					LogLevel.DEBUG,
				)

			self._routes_by_operation_id: dict[str, RouteDefinition] = {
				r.operation_id: r for r in self.routes
			}
		else:
			self._routes_by_operation_id: dict[str, RouteDefinition] = {}

	def match(self, method: str, path: str) -> Optional[RouteMatch]:
		"""Public route resolution for out-of-band policy checks (D3 tiering).

		A thin wrapper over ``match_route`` so a caller (the tier checkpoint in
		``api_controller``) can resolve ``method``/``path`` to a ``RouteMatch`` — and
		thus a ``route.operation_id`` — WITHOUT invoking the handler. Returns the same
		``RouteMatch|None`` ``route_request`` matches on, so the policy layer keys on
		the exact ``operation_id`` the runtime would dispatch (parameterized read
		routes included), never a brittle (method, path) tuple.
		"""
		return match_route(method, path, self.routes)

	def register_handler(self, operation_id: str, handler: RequestHandler) -> None:
		"""
		Register a handler for an operation

		Args:
		    operation_id: Operation ID from OpenAPI schema
		    handler: Function to handle requests for this operation
		"""
		if operation_id not in self._routes_by_operation_id:
			log_message(
				f"Warning: operationId '{operation_id}' not found in schema",
				LogLevel.WARNING,
			)
		self._handlers[operation_id] = handler

	def register_route(
		self,
		method: str,
		path: str,
		operation_id: str,
		handler: RequestHandler,
		has_request_body: bool = False
	) -> None:
		"""
		Register a route dynamically (not from OpenAPI schema).

		Used for extensions like Network Editor MCP feedback endpoints.

		Args:
		    method: HTTP method (GET, POST, etc.)
		    path: URL path pattern (e.g., "/api/feedback/capture/top")
		    operation_id: Unique operation identifier
		    handler: Function to handle requests
		    has_request_body: Whether this route accepts a request body
		"""
		route = RouteDefinition(
			method=method.upper(),
			path_pattern=path,
			operation_id=operation_id,
			parameters=[],
			has_request_body=has_request_body
		)

		# Add to routes list
		self.routes.append(route)
		self._routes_by_operation_id[operation_id] = route

		# Register the handler
		self._handlers[operation_id] = handler

		log_message(
			f"Registered dynamic route: {method} {path} -> {operation_id}",
			LogLevel.INFO
		)

	def route_request(
		self, method: str, path: str, query_params: dict[str, Any], body: Optional[str]
	) -> Result:
		"""
		Route a request to the appropriate handler based on method and path

		Args:
		    method: HTTP method of the request
		    path: URL path of the request
		    query_params: Dictionary of query parameters
		    body: Request body as string (if present)

		Returns:
		    Result of the handler execution
		"""
		try:
			match = match_route(method, path, self.routes)
			if not match:
				error_msg = f"No route matched for {method} {path}"
				log_message(error_msg, LogLevel.WARNING)
				return error_result(
					format_error(error_msg, ErrorCategory.NOT_FOUND),
					{"errorCategory": ErrorCategory.NOT_FOUND},
				)

			handler = self._handlers.get(match.route.operation_id)
			if not handler:
				error_msg = f"No handler registered for {method} {path} (operation: {match.route.operation_id})"
				log_message(error_msg, LogLevel.ERROR)
				return error_result(
					format_error(error_msg, ErrorCategory.INTERNAL),
					{"errorCategory": ErrorCategory.INTERNAL},
				)

			params = {**match.path_params, **query_params}

			error_msg = None
			if method.upper() in ["POST", "PUT", "PATCH"] and body:
				params["body"], error_msg = _read_body(body)
			if error_msg is None:
				misfit = _misfit(handler, params)
				if misfit is not None:
					error_msg = f"Handler argument mismatch: {misfit}"
			if error_msg is not None:
				log_message(error_msg, LogLevel.ERROR)
				return error_result(
					format_error(error_msg, ErrorCategory.VALIDATION),
					{"errorCategory": ErrorCategory.VALIDATION},
				)

			return handler(**params)

		except Exception as e:
			error_msg = f"Handler execution error: {exception_words(e)}"
			error_category = categorize_error(e)
			log_message(error_msg, LogLevel.ERROR)
			log_message(traceback.format_exc(), LogLevel.DEBUG)
			return error_result(
				format_error(error_msg, error_category),
				{"errorCategory": error_category},
			)
