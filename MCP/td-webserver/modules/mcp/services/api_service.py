"""
TouchDesigner MCP Web Server API Service Implementation
Provides API functionality related to TouchDesigner
"""

import ast
import collections
import contextlib
import functools
import datetime
import difflib
import enum
import hashlib
import importlib
import inspect
import io
import itertools
import json
import os
import pickle
import pydoc
import re
import shutil
import sys
import time
from typing import Any, NamedTuple, Optional, Protocol

import td
import tdu  # B16 — expose tdu helpers (Color, Position, Vector, Dependency, ...) to user scripts
from utils.logging import log_message
from utils.result import error_result, success_result
from utils.serialization import ValueReader, cut_middle, exception_words, read_value
from utils.td_errors import (
	COOKING_OFF_NOTE,
	ENGINE_BLIND_NOTE,
	KINDS as FINDING_KINDS,
	collect as collect_findings,
	component_path,
	glsl_failure_text,
	glsl_unread_note,
	project_roots,
	script_error_text,
)
from utils import docked as docked_dats
from utils import follow as follow_editor
from utils import menu_rule
from utils import script_reads
from utils import script_watch
from utils import temp_viewers
from utils import undo as undo_steps
from utils import unsaved_work
from utils.td_wires import wires_into
from utils.types import LogLevel, Result
from utils.version import get_mcp_api_version


def _run_glsl_receipt(node, properties):
	"""W-A3 hook: run the GLSL compile-status check for a just-applied mutation and
	return a compact receipt dict (or None). Module-level + lazily-imported so
	(a) api_service keeps its file-path unit-loadability — a top-level
	``from mcp.services... import`` breaks under the test harness where the MCP SDK
	owns the ``mcp`` name — and (b) tests can monkeypatch it. NEVER raises: a
	broken receipt check must never fail the mutation it is annotating.
	"""
	try:
		from mcp.services.glsl_status import glsl_status_service
	except Exception:  # noqa: BLE001 — import unavailable under test / partial deploy
		return None
	try:
		return glsl_status_service.receipt_for_mutation(node, properties)
	except Exception:  # noqa: BLE001
		return None


def _shader_states(changed, dats) -> dict:
	"""The compile states of the GLSL operators a script gave another shader (ticket 227);
	``{}`` when they cannot be read. Lazy import as in ``_run_glsl_receipt``."""
	try:
		from mcp.services.glsl_status import glsl_status_service
		return glsl_status_service.states_after_script(changed, dats)
	except Exception as e:  # noqa: BLE001 - a word less, never a script without an answer
		log_message(f"Shader states after a script skipped: {e}", LogLevel.WARNING)
		return {}


def _glsl_sidecar_summary(node):
	"""GLSL create ergonomics: TD's create() ships a GLSL-family op with docked
	sidecars — the shader DAT(s) to write into and the ``<name>_info`` where
	compile errors land — plus pre-wired shader-source pars (proven live
	2026-07-14, TD 2025.32820: glslTOP -> _pixel/_compute/_info, glslPOP ->
	_compute/_info, glslMAT -> _pixel/_vertex/_info). Surfacing them on the
	create reply is what tells an agent WHERE to write shader code instead of
	hunting or creating duplicate DATs. Lazy import + swallow-all for the same
	reasons as ``_run_glsl_receipt`` above; returns None for non-GLSL ops, on
	any failure, or when there is nothing to report.
	"""
	try:
		from utils.glsl import SHADER_SOURCE_PARS, is_glsl_family, op_type_of
		if not is_glsl_family(node):
			return None
		docked = []
		for child in getattr(node, "docked", None) or []:
			docked.append({
				"name": str(getattr(child, "name", "")),
				"type": op_type_of(child),
			})
		pars = {}
		for par_name in SHADER_SOURCE_PARS:
			par = getattr(getattr(node, "par", None), par_name, None)
			if par is None:
				continue
			val = str(getattr(par, "val", "") or "")
			# glslTOP mirrors pixeldat on the legacy pdat alias — skip repeats.
			if val and val not in pars.values():
				pars[par_name] = val
		if not docked and not pars:
			return None
		return {"docked": docked, "shader_source_pars": pars}
	except Exception:  # noqa: BLE001
		return None


def place(host, x, y):
	"""Position an op AND its docked children as a group.

	TD has no native group-move (only op.docked + per-op nodeX/nodeY). One
	implementation for both callers: create_node's nodeX/nodeY and the ``place``
	helper injected into execute_python_script. The rule is the offline build's
	(utils/docked.py, ticket 337). See the td-builder-howto skill, "Place every node".
	"""
	return docked_dats.place(host, x, y)


def _docked_places(node) -> list:
	"""The docked DATs of a node with their places; [] when they cannot be read."""
	try:
		return docked_dats.places(node)
	except Exception:  # noqa: BLE001 - a word less, never an edit without its answer
		return []


def _safe_parent():
	"""``td.parent()`` (the webserver component, in a request), or None."""
	try:
		return td.parent()
	except Exception:  # noqa: BLE001
		return None


def _project_roots() -> list:
	"""The top-level operators a script's new nodes can be under: the root's
	children without TouchDesigner's own /ui and /sys and without the webserver
	component (ticket 50, read only with Follow Agent on)."""
	bridge = _bridge_component_path()
	try:
		return [o for o in project_roots(td.op("/"))
				if not (bridge and str(getattr(o, "path", "")) == bridge)]
	except Exception:  # noqa: BLE001
		return []


def _bridge_component_path() -> Optional[str]:
	"""Path of the webserver component serving this request (``td.parent()`` in a
	request is the component holding the webserver DAT), or None if it cannot be
	told. The root is never treated as the component."""
	return component_path(_safe_parent())


# exec_node_method methods the component's own nodes are not open to (names from
# TouchDesigner's class help): those that delete or replace the operator, those that
# change what a DAT holds, and those that do what the other node tools refuse there.
# Reading ones (``cell``, ``findChildren``, ``errors``) go through.
_BRIDGE_UNSAFE_METHODS = frozenset({
	"destroy", "changeType",
	"clear", "write", "load", "copy", "setSize",
	"appendRow", "appendRows", "appendCol", "appendCols", "insertRow", "insertCol",
	"replaceRow", "replaceCol", "deleteRow", "deleteRows", "deleteCol", "deleteCols",
	"create", "copyOPs", "loadTox", "loadByteArray", "reload", "collapseSelected",
	"unload", "progressiveUnload", "destroyCustomPars", "copyParameters", "resetPars",
	"setInputs",
})


def _bridge_refusal(path, action: str, around: bool = False) -> Optional[Result]:
	"""Ticket 11: the node tools never delete or change the webserver component they
	talk through, nor anything inside it (``around``: nor a component containing it,
	for a delete). Returns the refusal, or None when ``path`` is not protected."""
	bridge = _bridge_component_path()
	if bridge is None or not isinstance(path, str) or not path:
		return None
	target = path.rstrip("/") or "/"
	if target == bridge:
		where = f"{target} is the TD Builder webserver component this tool talks through"
	elif target.startswith(bridge + "/"):
		where = f"{target} is inside the TD Builder webserver component {bridge}, which this tool talks through"
	elif around and (target == "/" or bridge.startswith(target + "/")):
		where = f"{target} contains the TD Builder webserver component {bridge}, which this tool talks through"
	else:
		return None
	return error_result(
		f"Refused: {where}. The node tools do not change it: {action} it can break the "
		"live connection, and that looks like TouchDesigner hanging. Nothing was "
		"changed. Reading it still works. A "
		"script (execute_python_script) could still do it; do not: ask the user to "
		"change the component by hand.",
		{"protected": bridge},
	)


# --- the node an edit names (ticket 191, MCP API 1.20.0) ----------------------------
# What ``op()`` reads as a pattern, and the space it reads as "and then": no name of a
# node can hold one of them, so a path with one is never the path of one node.
_PATTERN_CHARS = frozenset('*?^[]@"')
_MATCHES_SHOWN = 10


def _node_to_edit(path, beside=None) -> tuple:
	"""``(node, refusal)`` for the path an edit names; both None when there is no such node.

	``op()`` gives the first match of a pattern, so an edit with one changed a node nobody
	named. Such a path is refused, whatever it matches now, with the nodes it matches. The
	reading tools go on taking patterns. ``beside`` is the network a name without a path is
	looked up in first (the source of a wire)."""
	text = str(path).strip()
	places = [td] if beside is None or text.startswith("/") else [beside, td]
	if not any(ch in _PATTERN_CHARS or ch.isspace() for ch in text):
		for place in places:
			node = None
			with contextlib.suppress(Exception):
				node = place.op(text)
			if node is not None and getattr(node, "valid", True):
				return node, None
		return None, None
	found = []
	for place in places:
		with contextlib.suppress(Exception):
			found = found or [str(node.path) for node in place.ops(text)]
	shown = ", ".join(found[:_MATCHES_SHOWN])
	if len(found) > _MATCHES_SHOWN:
		shown += f" and {len(found) - _MATCHES_SHOWN} more"
	matches = f"{len(found)} nodes: {shown}" if len(found) > 1 else shown or "no node"
	return None, error_result(
		f"`{text}` is a pattern, not the path of one node, and an edit takes one node by its "
		f"path. It matches {matches}. Nothing was changed. Call again for each node you mean.")


def _path_now(node, before: str) -> str:
	"""The node's path after an edit, which can have renamed it; the one it had before when
	the edit removed it."""
	try:
		return str(node.path) if getattr(node, "valid", True) else before
	except Exception:  # noqa: BLE001 - a removed node raises for its path
		return before


# What ``allowCooking`` can be asked to be that is not "on" (ticket 79).
_OFF_WORDS = ("", "0", "false", "off", "no")


def _asks_cooking_off(properties) -> bool:
	"""Whether a parameter edit asks to switch ``allowCooking`` off: a value that is
	false (False, 0, None), one of ``_OFF_WORDS``, or a ``{"mode": ..., "val": ...}``
	object holding one of those."""
	if not isinstance(properties, dict) or "allowCooking" not in properties:
		return False
	value = properties["allowCooking"]
	if isinstance(value, dict):
		value = value.get("val", value.get("value"))
	if isinstance(value, str):
		return value.strip().lower() in _OFF_WORDS
	return not value


def _cooking_off_refusal(path, properties) -> Optional[Result]:
	"""Ticket 79 (owner ruling of 23 December 2026): ``update_td_node_parameters``
	does not switch ``allowCooking`` off on a component that holds the webserver
	component. On the component itself and inside it every parameter edit is refused
	already (``_bridge_refusal``). Returns the refusal, or None.

	Measured on TouchDesigner 2025.33550 (ticket 68) on a second component on port
	9982: the edit was answered, the port closed and the next call said that nothing
	listens. With cooking switched on again by hand the component answered at once,
	as a fresh start: its count of edits at 0, its restore point record "not_run",
	its kept script results gone."""
	if not _asks_cooking_off(properties):
		return None
	bridge = _bridge_component_path()
	if bridge is None or not isinstance(path, str) or not path:
		return None
	target = path.rstrip("/") or "/"
	if not (target == "/" or bridge.startswith(target + "/")):
		return None
	return error_result(
		f"Refused: {target} contains the TD Builder webserver component {bridge}, which "
		"this tool talks through. Switching allowCooking off there stops the webserver: "
		"its port closes and no tool can switch cooking on again. When a person does, "
		"the component starts fresh: its record of this session's edits, its restore "
		"point record and the kept script results are gone. Nothing was changed: no "
		"parameter of this call was written. Send the call again without allowCooking. "
		"A script (execute_python_script) could still do it; do not: ask the user.",
		{"protected": bridge},
	)


def _legal_form(name: str) -> Optional[str]:
	"""``tdu.legalName(name)`` when it differs from ``name``, that is when ``name``
	holds a character a node name cannot hold (``noise 1`` -> ``noise_1``). None when
	the name is legal as asked, or when it cannot be judged.

	Measured on TouchDesigner 2025.33550 (ticket 68): ``create()`` does NOT clean
	such a name. It raises ``tdError: Illegal node name specified`` for every name
	``tdu.legalName`` changes (space, ``-``, ``.``, ``#``, a letter outside ASCII,
	a leading or trailing space) and makes nothing. ``noise/1`` is refused too,
	though ``tdu.legalName`` leaves it alone; that one is left to ``create()``."""
	try:
		legal = tdu.legalName(name)
	except Exception:  # noqa: BLE001 — no such helper: create() decides
		return None
	return legal if isinstance(legal, str) and legal and legal != name else None


def _child_named(parent, name: str):
	"""The child of ``parent`` named exactly ``name``, or None. Compares names, so
	wildcard characters in ``name`` match nothing but themselves (``parent.op()``
	would treat them as a pattern)."""
	try:
		for child in getattr(parent, "children", None) or []:
			if getattr(child, "name", None) == name:
				return child
	except Exception:  # noqa: BLE001 — a parent that cannot list: leave it to create()
		return None
	return None


def _whole_number(value) -> Optional[int]:
	"""A network-editor coordinate: an int, or a float with no fraction. Else None."""
	if isinstance(value, bool):
		return None
	if isinstance(value, int):
		return value
	if isinstance(value, float) and value.is_integer():
		return int(value)
	return None


# --- a password field (ticket 197) ----------------------------------------------------
_PASSWORD_WORDS = "<a password, not shown>"


def _is_password(par) -> bool:
	"""Whether TouchDesigner shows dots for the parameter's text (``par.password``, which a
	custom text parameter can have on)."""
	try:
		return par.password is True
	except Exception:  # noqa: BLE001 - a build without the flag
		return False


# --- what a parameter write really left behind (read back) ----------------------

def _plain(value):
	"""A JSON-safe copy of a value read from TouchDesigner."""
	if value is None or isinstance(value, (bool, int, float, str)):
		return value
	return str(value)


def _modified(proj):
	"""``project.modified`` as it is: a list of paths on 2025.33070 and 2025.33550, a bool in
	older builds; None when TouchDesigner offers no such attribute or it cannot be read. What
	it means is ``utils/unsaved_work.py``'s business."""
	try:
		value = getattr(proj, "modified")
	except Exception:  # noqa: BLE001 - missing attribute
		return None
	return None if callable(value) else value


def _wired_inputs(node) -> list:
	"""get_td_nodes: the wires into ``node``, short: ``{"from", "input"}`` plus
	``"output"`` when the source's output is not 0 and ``"kind": "comp"`` for a
	COMP's top connector. Empty for a node without wires. Never raises."""
	out = []
	try:
		for w in wires_into(node):
			entry = {"from": w["from_path"], "input": w["to_input"]}
			if w.get("from_output"):
				entry["output"] = w["from_output"]
			if w.get("kind"):
				entry["kind"] = w["kind"]
			out.append(entry)
	except Exception:  # noqa: BLE001 - a listing must not fail on one node
		return []
	return out


def _count(n: int, word: str) -> str:
	return f"{n} {word}{'' if n == 1 else 's'}"


def _wires_on(connector) -> list:
	"""The wires on one input connector: ``[{"from", "output"}]``. Never raises."""
	out = []
	with contextlib.suppress(Exception):
		for c in getattr(connector, "connections", None) or []:
			out.append({"from": str(getattr(getattr(c, "owner", None), "path", "?")),
						"output": getattr(c, "index", None)})
	return out


def _connector_family(connector, node):
	"""The family a connector carries: its In/Out operator's for a component, else
	the node's own. None when it cannot be read."""
	with contextlib.suppress(Exception):
		inner = getattr(connector, "inOP", None) or getattr(connector, "outOP", None)
		if inner is not None and getattr(inner, "family", None):
			return str(inner.family)
	with contextlib.suppress(Exception):
		return str(node.family)
	return None


# --- get_td_nodes filters (ticket 48) --------------------------------------------

_FAMILY_NAMES = ("CHOP", "COMP", "DAT", "MAT", "POP", "SOP", "TOP")


def _known_types() -> dict:
	"""{family: [operator type names]} from TouchDesigner's ``families`` (it holds
	the operator classes). Empty when it cannot be read."""
	out = {}
	with contextlib.suppress(Exception):
		fams = getattr(td, "families", None)
		for fam in fams:
			names = []
			for cls in fams[fam] or []:
				name = getattr(cls, "__name__", None)
				if isinstance(name, str):
					names.append(name)
			out[str(fam)] = names
	return out


def _node_filter(op_type, family, nodes) -> dict:
	"""The filter as TouchDesigner spells it, or ``{"error": ...}`` naming the
	valid families, or the nearest types and the types present here."""
	known = _known_types()
	fam = None
	if family:
		names = sorted(set(known) | set(_FAMILY_NAMES))
		fam = next((f for f in names if f.lower() == str(family).strip().lower()), None)
		if fam is None:
			return {"error": f"Unknown family {family!r}. The families are: {', '.join(names)}. "
							 "Nothing was listed."}
	typ = None
	if op_type:
		asked = str(op_type).strip()
		all_types = sorted({t for ts in known.values() for t in ts})
		here = sorted({str(getattr(n, "OPType", "")) for n in nodes} - {""})
		pool = all_types or here
		typ = next((t for t in pool if t.lower() == asked.lower()), None)
		if typ is None:
			near = difflib.get_close_matches(asked, pool, n=8, cutoff=0.5)
			near += [t for t in pool if asked.lower() in t.lower() and t not in near][:8]
			return {"error": (
				f"Unknown operator type {op_type!r}. Types are TouchDesigner's own names "
				f"(glslTOP, noiseCHOP). Nearest: {', '.join(near[:8]) or 'none'}. Under this "
				f"parent: {', '.join(here[:30]) or 'none'}. Nothing was listed.")}
	return {"type": typ, "family": fam}


def _passes(node, wanted: dict) -> bool:
	if wanted.get("type") and str(getattr(node, "OPType", "")) != wanted["type"]:
		return False
	if wanted.get("family") and str(getattr(node, "family", "")) != wanted["family"]:
		return False
	return True


def _driven_by(par, mode_name) -> dict:
	"""What drives a bound or exported parameter (ticket 12). Measured on
	2025.33550: a bind has ``bindExpr`` (``bindMaster`` is the Par it resolves to);
	an export has ``exportOP`` and ``exportSource``, a Channel (``name``) for a CHOP
	export, a Cell (``row``, ``col``) for a DAT export. Never raises."""
	out = {}
	try:
		if mode_name == "BIND":
			text = getattr(par, "bindExpr", None)
			if text:
				out["bindExpr"] = str(text)
		elif mode_name == "EXPORT":
			src_op = getattr(par, "exportOP", None)
			if src_op is not None:
				out["exportOP"] = str(getattr(src_op, "path", src_op))
			src = getattr(par, "exportSource", None)
			if src is not None:
				kind = type(src).__name__
				desc = {"type": kind}
				if hasattr(src, "row") and hasattr(src, "col"):
					desc.update(row=src.row, col=src.col)
				elif hasattr(src, "name"):
					desc["name"] = str(src.name)
				out["exportSource"] = desc
	except Exception:  # noqa: BLE001 - the sidecar must never break a read
		pass
	return out


def _same_value(asked, got) -> bool:
	"""Whether a value read back is the one asked for (numbers by value, so 1 and
	1.0 and "1" agree; anything else by its text)."""
	def number(v):
		if isinstance(v, (bool, int, float)):
			return float(v)
		if isinstance(v, str):
			try:
				return float(v)
			except ValueError:
				return None
		return None

	if isinstance(got, bool) and isinstance(asked, str):  # a toggle written as "on"/"off"
		word = asked.strip().lower()
		if word in ("on", "true", "off", "false"):
			return got == (word in ("on", "true"))
	a, g = number(asked), number(got)
	if a is not None and g is not None:
		return abs(a - g) <= 1e-6 * max(1.0, abs(a))
	return str(asked) == str(got)


# --- what a write asks for (ticket 190, MCP API 1.20.0) -----------------------------
# A parameter is written with a plain value, with ``{"raw": value}``, or with an object
# that names the mode and holds the text or the value for it: the member of the parameter
# it goes to, and the keys it may stand under.
_MODE_WRITES = {
	"EXPRESSION": ("expr", ("expr",)),
	"BIND": ("bindExpr", ("bindExpr", "expr")),
	"CONSTANT": ("val", ("val", "value")),
}


def _asked_write(value) -> tuple:
	"""``(mode, member, content)``: what one write asks for. The mode is None for a value
	written as it is, the member None for a mode alone (``export``).

	Read whole before the parameter is touched, by the write and by the check after it. An
	object that is none of the forms raises ValueError with the form it was meant as: a
	missing text is not an empty one, which would delete the parameter's expression, and
	TouchDesigner writes the text of any object into a text parameter without a word
	(measured on 2025.33550)."""
	if _is_raw(value):
		return None, "val", value["raw"]
	if not isinstance(value, dict):
		return None, "val", value
	mode = str(value.get("mode") or "").upper()
	if mode == "EXPORT":
		# W6.1 — par.mode = EXPORT is settable, but par.bindMaster is read-only in TD. The
		# source of an EXPORT-mode parameter is wired by an Export DAT operator (rows from
		# source-op.par to target-op.par), so only the mode can be set here.
		if value.get("bindMaster"):
			raise ValueError(
				"EXPORT mode source binding cannot be set via par.bindMaster "
				"(read-only in TD). Wire the source via an Export DAT "
				"(rows: <source_op> <source_par> <target_op> <target_par>), "
				"or use mode='bind' with bindExpr for the modern equivalent."
			)
		return mode, None, None
	if mode and mode not in _MODE_WRITES:
		raise ValueError(
			f"unsupported mode: {mode!r}; "
			"must be 'constant', 'expression', 'bind', or 'export'. Nothing was changed."
		)
	if mode:
		member, keys = _MODE_WRITES[mode]
		content = next((value[key] for key in keys if key in value), None)
		if isinstance(content, str) or (
			mode == "CONSTANT" and content is not None and not isinstance(content, dict)
		):
			return mode, member, content
	raise ValueError(_right_form(mode, value))


def _right_form(mode: str, value: dict) -> str:
	"""Why an object is refused as a parameter's value, with the form to send instead. It
	holds the caller's own text or value when there is no doubt which one that is."""
	if not mode:
		meant = {"expr": "EXPRESSION", "expression": "EXPRESSION", "bindExpr": "BIND",
				 "bind": "BIND", "val": "CONSTANT", "value": "CONSTANT"}
		kinds = {meant[key] for key in value if key in meant}
		mode = kinds.pop() if len(kinds) == 1 else ""
	member, keys = _MODE_WRITES.get(mode, ("expr", ("expr",)))
	given = [v for key, v in value.items() if key != "mode" and v is not None]
	mine = given[0] if len(given) == 1 and mode else None
	if mode == "CONSTANT" and isinstance(mine, dict):
		return (
			"an object is not a value a parameter can hold; a custom parameter that holds "
			f"Python objects takes {json.dumps({'raw': mine}, default=str)}. Nothing was changed."
		)
	if mine is None or isinstance(mine, (dict, list)):
		shown = "<value>" if mode == "CONSTANT" else '"<text>"'
	else:
		shown = json.dumps(mine if mode == "CONSTANT" else str(mine), default=str)
	form = f'{{"mode": "{(mode or "EXPRESSION").lower()}", "{member}": {shown}}}'
	got = ", ".join(f'"{key}"' for key in value) or "nothing"
	if mode:
		needs = f'{"an" if mode == "EXPRESSION" else "a"} {mode.lower()} is written as {form}'
	else:
		needs = (
			f'a parameter takes a plain value, {form}, {{"mode": "bind", "bindExpr": '
			'"<text>"} or {"mode": "constant", "val": <value>}'
		)
	return f"{needs}; the object sent has {got}. Nothing was changed."


def _mode_word(par) -> str:
	"""``expression``: the parameter's mode now, in lower case."""
	mode = getattr(par, "mode", None)
	return str(getattr(mode, "name", None) or mode or "").rsplit(".", 1)[-1].lower()


def _read_back(target, asked):
	"""``(same, value)`` for a parameter just written: a mode by its name and its text or
	value, anything else by ``par.val``."""
	mode, member, content = _asked_write(asked)
	if mode is None:
		got = _plain(getattr(target, "val", target))
		return _same_value(content, got), got
	got = {"mode": _mode_word(target)}
	same = got["mode"] == mode.lower()
	if member is not None:
		got[member] = _plain(getattr(target, member, None))
		same = same and (
			_same_value(content, got[member]) if member == "val" else str(got[member]) == content)
	return same, got


# --- menu values (ticket 108, MCP API 1.17.0) --------------------------------------
# A plain value for a menu with a fixed list is judged before it is written: by the
# component's copy of the engine's rule (utils/menu_rule.py, the same bytes as
# MCP/engine/core/menu_rule.py) and with TouchDesigner's own list at that moment.
# Measured on 2025.33550 (ticket 93): set by script, a word a menu does not list
# becomes the menu's FIRST entry and nothing is raised (1,833 of 1,833 menus where it
# can be seen). 78 menus keep any word, and nothing TouchDesigner says about a
# parameter tells them apart, so the caller sends what the KB knows as hints.

def _is_raw(value) -> bool:
	"""``{"raw": value}``: the value is written as it is, never judged, never corrected."""
	return isinstance(value, dict) and set(value) == {"raw"}


def _names(value) -> set:
	return {n for n in value if isinstance(n, str)} if isinstance(value, (list, tuple)) else set()


def _operator_name(node) -> str:
	"""The operator's type as TouchDesigner shows it, "Movie File In TOP": its label and
	family. Its Python type where the label cannot be read."""
	label, family = getattr(node, "label", None), getattr(node, "family", None)
	if isinstance(label, str) and label and isinstance(family, str) and family:
		return f"{label} {family}"
	return str(getattr(node, "OPType", "") or type(node).__name__)


def _hint_key(node) -> str:
	"""The key of the operator's row in a call's hints: its label and family in lower-case
	letters and digits ("moviefileintop"), which is how the KB entry's name reads too."""
	return "".join(c for c in _operator_name(node).lower() if c.isalnum())


def _running_build() -> str:
	"""The TouchDesigner build a menu's list is read from, "2025.33550"."""
	try:
		return f"{td.app.version}.{td.app.build}"
	except Exception:  # noqa: BLE001
		return "(build unknown)"


class _MenuWrites:
	"""What one write call knows about menu values, and what it learns.

	Knows: the ``hints`` sent with the call, ``{operator key: {"old": {parameter: {old
	word: current word}}, "machine": [parameter, ...], "any": [parameter, ...]}}``, and
	the parameter names it marks ``raw``. Hints that are not such a table are ignored: a
	call without them is judged by TouchDesigner's list and the machine names alone.

	Learns: how many written values the rule judged, and those written as another word
	than the one asked.
	"""

	def __init__(self, hints=None, raw=None):
		self.hints = hints if isinstance(hints, dict) else {}
		self.raw = frozenset(_names(raw))
		self.checked = 0
		self.repaired = {}

	def row(self, node) -> dict:
		row = self.hints.get(_hint_key(node))
		return row if isinstance(row, dict) else {}

	def report(self) -> dict:
		return {"menuRule": menu_rule.RULE_VERSION, "menuChecked": self.checked,
				"menuRepaired": self.repaired}


def _menu_value(name, value, menus):
	"""``(True, the plain value)`` when a write hands the rule something to judge: a plain
	value, or the constant object's (spelled ``val`` or ``value``). ``(False, None)`` for
	a name the call marks raw, for ``{"raw": ...}``, and for every other mode."""
	if name in menus.raw:
		return False, None
	if _is_raw(value):
		return False, None
	mode, _member, content = _asked_write(value)
	return (True, content) if mode in (None, "CONSTANT") else (False, None)


def _menu_of(node, par, name, menus):
	"""What the rule judges a value of ``par`` by: TouchDesigner's own list at this
	moment, with what the machine names and the call's hints say about it. None for
	anything but a menu with a fixed list (style ``Menu`` and at least one entry): a text
	menu (``StrMenu``) takes any text, and a ``Menu`` without entries is no list."""
	if str(getattr(par, "style", "")) != "Menu":
		return None
	words = getattr(par, "menuNames", None)
	if not words:
		return None
	menu = {
		"type": "menu",
		"menuNames": [str(w) for w in words],
		"menuLabels": [str(label) for label in (getattr(par, "menuLabels", None) or ())],
	}
	default = getattr(par, "default", None)
	if isinstance(default, str):
		menu["default"] = default
	# An old parameter name is answered with the parameter itself, whose name is the
	# current one; the hints know current names only.
	names = {name, str(getattr(par, "name", name))}
	row = menus.row(node)
	if names & menu_rule.MACHINE_NAMES or names & _names(row.get("machine")):
		menu["machine_menu"] = True
	if names & _names(row.get("any")):
		menu["keeps_any_word"] = True
	old = row.get("old")
	for known in names:
		words_of = old.get(known) if isinstance(old, dict) else None
		if isinstance(words_of, dict):
			menu["former_words"] = {str(k): v for k, v in words_of.items() if isinstance(v, str)}
	return menu


def _menu_verdict(node, par, name, value, menus):
	"""``(verdict, plain value, refusal)`` for a value about to be written to ``par``.

	The verdict is None when the rule has nothing to say (not a menu with a fixed list, a
	machine-filled or any-word menu, an expression, a value that is no text and no
	number): the value is then written as before 1.17.0. ``refusal`` is the whole message
	of a refused value, else None. Never raises: a fault in the check must not stop a
	write, so it is logged and the value is written as given."""
	try:
		judged, plain = _menu_value(name, value, menus)
		if not judged:
			return None, None, None
		menu = _menu_of(node, par, name, menus)
		if menu is None:
			return None, None, None
		verdict = menu_rule.judge(menu, plain)
		if verdict.kind == menu_rule.NOTHING:
			return None, None, None
		refusal = None
		if verdict.kind == menu_rule.REFUSE:
			refusal = menu_rule.refusal_message(
				verdict, menu, plain, node=str(getattr(node, "name", "")),
				operator=_operator_name(node), param=name, build=_running_build())
		return verdict, plain, refusal
	except Exception as e:  # noqa: BLE001
		log_message(f"Menu check of {name} failed; written as given: {e}", LogLevel.ERROR)
		return None, None, None


def _with_word(value, word):
	"""The write ``value`` with the menu's own word in place of what was asked."""
	if isinstance(value, dict):
		return {"mode": value["mode"], "val": word}
	return word


def set_menu(op_or_path, name, value):
	"""For a script (execute_python_script): set one parameter through the rule the edit
	tools use. Writes the menu's word and returns it. Where update_td_node_parameters
	would refuse, it raises ValueError with the refusal's words and writes nothing. A
	parameter that is no menu with a fixed list is written as given.

	It has no hints from the KB: an old word of a menu is refused, and a menu that keeps
	any word is held to its list. For those, set ``par.val`` yourself."""
	node = td.op(op_or_path) if isinstance(op_or_path, str) else op_or_path
	if node is None or not getattr(node, "valid", True):
		where = f" at {op_or_path}" if isinstance(op_or_path, str) else ""
		raise ValueError(f"set_menu: no operator{where}")
	par = getattr(getattr(node, "par", None), str(name), None)
	if par is None or not hasattr(par, "val"):
		raise ValueError(f"set_menu: {getattr(node, 'name', node)} has no parameter {name!r}")
	if isinstance(value, dict):
		raise ValueError("set_menu: the value is a text or a number, not an object")
	verdict, _plain_value, refusal = _menu_verdict(node, par, str(name), value, _MenuWrites())
	if refusal:
		raise ValueError(refusal)
	word = verdict.word if verdict is not None and verdict.kind == menu_rule.REPAIR else value
	par.val = word
	return word


# --- save_td_project(mode="increment") (build-review ticket 08) -----------------
# The checks before a save stop after this many seconds, so a large project is never
# stalled by them. They only warn, but for a stored value that cannot be saved.
_SAVE_CHECK_SECONDS = 2.0
# Operator storage above this (pickled bytes, all operators together) is warned about:
# storage is saved inside the .toe (a long real-world build shipped 35 MB of bench
# frames that way).
_STORAGE_WARN_BYTES = 1024 * 1024
# Stored values that cannot be saved: how many a refusal names, how much of a key or of the
# name of a type it shows, and how much of what Python says.
_NOT_SAVED_SHOWN = 5
_NAME_MAX = 80
_WHY_NOT_SAVED_MAX = 200
_NUMBERED_TOE = re.compile(r"^(?P<base>.+?)(?:\.(?P<n>\d+))?\.toe$", re.IGNORECASE)


def _split_numbered(name: str):
	"""``show.7.toe`` -> ("show", 7); ``show.toe`` -> ("show", None); else (None, None)."""
	m = _NUMBERED_TOE.match(name or "")
	if not m:
		return None, None
	n = m.group("n")
	return m.group("base"), (int(n) if n is not None else None)


def _next_numbered_path(folder: str, base: str) -> str:
	"""``<folder>/<base>.<N>.toe`` with N above every number on disk for that base.

	TouchDesigner has been seen to write N+1 when asked for N, so N+1 must be free
	too: both are, because N is above every existing number. The loop is belt and
	braces for a file appearing in between.
	"""
	pattern = re.compile(r"^" + re.escape(base) + r"\.(\d+)\.toe$", re.IGNORECASE)
	highest = 0
	for entry in os.listdir(folder):
		m = pattern.match(entry)
		if m:
			highest = max(highest, int(m.group(1)))
	n = highest + 1
	while (os.path.exists(os.path.join(folder, f"{base}.{n}.toe"))
			or os.path.exists(os.path.join(folder, f"{base}.{n + 1}.toe"))):
		n += 1
	return os.path.join(folder, f"{base}.{n}.toe")


def _file_state(path: str):
	"""(exists, mtime_ns, size) — to tell whether a file was written."""
	try:
		st = os.stat(path)
		return True, st.st_mtime_ns, st.st_size
	except OSError:
		return False, None, None


def _saved_file() -> Optional[tuple]:
	"""The open project's file as it was last saved: its path and ``_file_state``."""
	try:
		path = os.path.join(td.project.folder, td.project.name)
		return (path, *_file_state(path))
	except Exception:  # noqa: BLE001 - a project without a name
		return None


def _saved_anew(returned, before: Optional[tuple]) -> bool:
	"""Whether a ``project.save`` saved the project: it says so (it gives False when it wrote
	no file), and the project's file is not the one from ``before`` it."""
	now = _saved_file()
	return bool(returned) and now is not None and now[1] is True and now != before


def _cannot_write_in(folder: str) -> str:
	"""Why no file can be made in the folder; "" when one can (ticket 201, F18). An empty
	file is made and removed: ``os.access`` does not see the rights of a Windows folder,
	and ``tempfile`` would hang TouchDesigner in one that refuses new files (it goes on
	trying names). One name for all, so a TouchDesigner that ends in between leaves one
	file at most; the next check takes it away."""
	probe = os.path.join(folder, ".tdbuilder-can-write.tmp")

	def make():
		os.close(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL))
	try:
		try:
			make()
		except FileExistsError:
			with contextlib.suppress(FileNotFoundError):
				os.remove(probe)
			make()
	except OSError as e:
		return e.strerror or type(e).__name__
	with contextlib.suppress(OSError):
		os.remove(probe)
	return ""


# Restore copies: ``<project>.<16 hex digits>.toe`` in the restore folder, as
# ``_restore_point_path`` names them, and the ``.tmp`` of one that was cut short. A
# checkpoint that went there (``.tdbuilder-restore.toe``) was asked for and stays.
_RESTORE_COPY = re.compile(r".+\.[0-9a-f]{16}\.toe(\.tmp)?")
RESTORE_COPIES_KEPT_DAYS = 30


def _remove_old_restore_copies(folder: str) -> int:
	"""Remove the restore copies older than RESTORE_COPIES_KEPT_DAYS and return how many
	(ticket 201, F16): each is a whole project file, one for every numbered save an agent
	worked on. Anything else in the folder is not the component's. Never raises."""
	oldest, removed = time.time() - RESTORE_COPIES_KEPT_DAYS * 24 * 3600, 0
	with contextlib.suppress(OSError):
		for entry in list(os.scandir(folder)):
			with contextlib.suppress(OSError):
				if (_RESTORE_COPY.fullmatch(entry.name)
						and entry.is_file(follow_symlinks=False)
						and entry.stat(follow_symlinks=False).st_mtime < oldest):
					os.remove(entry.path)
					removed += 1
	return removed


class _TimeIsUp(Exception):
	"""The time for the look before a save is over."""


class _Scale:
	"""A file for ``pickle`` that keeps nothing: it counts the bytes, and ends the pickling
	when the time is up. pickle writes a large value piece by piece, so one is left in the
	middle; a class that takes long to describe itself is not."""

	def __init__(self, seconds: float):
		self.bytes, self._deadline = 0, time.monotonic() + seconds

	def in_time(self) -> None:
		if time.monotonic() >= self._deadline:
			raise _TimeIsUp

	def write(self, data) -> None:
		self.bytes += memoryview(data).nbytes  # an array comes as a buffer without len()
		self.in_time()


# What ``copy.deepcopy`` asks nothing of; most of what is stored.
_COPIED_AS_IT_IS = frozenset({type(None), bool, int, float, complex, str, bytes, tuple, list, dict,
							  set, frozenset, bytearray})


class _Weigher(pickle.Pickler):
	"""pickle, which also asks each value inside for ``__deepcopy__``, as ``copy.deepcopy``
	does. TouchDesigner copies the storage before it saves it (its dialog names ``deepcopy``),
	and a class whose ``__getattr__`` raises something else than an AttributeError can be
	pickled and not copied: ``def __getattr__(self, name): return self[name]`` for one. No
	copy is made. A ``__deepcopy__`` of the class's own that raises is not found out."""

	def __init__(self, scale: _Scale):
		super().__init__(scale, protocol=pickle.HIGHEST_PROTOCOL)

	def persistent_id(self, value):
		if type(value) not in _COPIED_AS_IT_IS and not isinstance(value, type):
			getattr(value, "__deepcopy__", None)
		return None


# What pickle itself says about a value: names of types and functions only. Any other words
# of an error are left out, because a class can put a part of the value into them; also these
# words, when Python code raised them and not pickle.
_PICKLE_SAYS = re.compile(
	r"cannot pickle '[\w.<>]+' object|Can't pickle local object '[\w.<>]+'"
	r"|(?:attribute lookup \S+ on \S+ failed|import of module \S+ failed"
	r"|it's not (?:found as|the same object as) \S+)\Z")


def _cut(text: str, most: int) -> str:
	return text if len(text) <= most else text[:most].rstrip() + "..."


def _class_name(value) -> str:
	"""``_thread.lock``. A class can be made so that asking for its name raises."""
	try:
		kind = type(value)
		return _cut(str(kind.__qualname__) if kind.__module__ == "builtins"
					else f"{kind.__module__}.{kind.__qualname__}", _NAME_MAX)
	except BaseException:  # noqa: BLE001
		return "an object whose class has no readable name"


def _why_not_saved(value, error: BaseException) -> str:
	"""``_thread.lock, TypeError: cannot pickle '_thread.lock' object``. ``error`` as it was
	caught around the pickling: with no Python code on the way to it, pickle raised it."""
	said = None
	if error.__traceback__ is not None and error.__traceback__.tb_next is None:
		try:
			said = _PICKLE_SAYS.search(str(error))
		except Exception:  # noqa: BLE001 - it can hold an object that has no text
			pass
	return (f"{_class_name(value)}, {_class_name(error).rsplit('.', 1)[-1]}"
			+ (f": {_cut(said[0], _WHY_NOT_SAVED_MAX)}" if said else ""))


def _look_at_storage(path: str, storage, scale: _Scale, cannot: list) -> None:
	"""Weigh an operator's stored values, and add to ``cannot`` those that cannot be saved:
	what the answer says about each, and the code that takes it out.

	Read on TouchDesigner 2025.33550 (ticket 230): pickle takes operators, parameters,
	``tdu.Dependency``, the ``DependDict`` a StorageManager keeps, numpy arrays and instances
	of a class in a DAT. It refuses locks, threads, sockets, open files, generators, lambdas,
	modules, and whatever holds one. ``copy.deepcopy`` drew the line at the same place for
	TouchDesigner's own kinds; for others see ``_Weigher``. Whether an entry has a startup value, which the help says
	is saved in its place, nothing on an operator tells."""
	for place, (key, value) in enumerate(dict(storage).items()):
		what = ""
		try:
			scale.in_time()
			if type(key) is not str:
				what, thing = "the key itself: ", key
				_Weigher(scale).dump(key)
			what, thing = "", value
			_Weigher(scale).dump(value)
		except _TimeIsUp:
			raise
		except BaseException as e:  # noqa: BLE001 - whatever the value raises, it is not
			try:                   # saved; a SystemExit would leave the call without an answer
				shown = repr(key)
			except BaseException:  # noqa: BLE001
				shown = f"a {_class_name(key)}"
			# ``unstore`` would take a pattern: with the key "cache*" also "cache_a".
			literal = type(key) is str and len(shown) <= _NAME_MAX
			held = f"op({path!r}).storage"
			cannot.append((
				f"{path}, key {_cut(shown, _NAME_MAX)} ({what}{_why_not_saved(thing, e)})",
				f"{held}.pop({shown if literal else f'list({held})[{place}]'})"))


def _stored_value_refusal(cannot: list) -> Optional[str]:
	"""Why nothing is saved while operators hold values that cannot be saved (ticket 230):
	``cannot`` as ``_look_at_storage`` fills it. None when it is empty."""
	if not cannot:
		return None
	shown = "; ".join(said for said, _out in cannot[:_NOT_SAVED_SHOWN])
	if len(cannot) > _NOT_SAVED_SHOWN:
		shown += f"; and {len(cannot) - _NOT_SAVED_SHOWN} more"
	many = len(cannot) > 1
	return (
		f"Not saved: {f'{len(cannot)} stored values' if many else 'a stored value'} "
		f"cannot be written to the file, and TouchDesigner opens a dialog for "
		f"{'them' if many else 'it'} that stops every later request until someone clicks it: "
		f"{shown}. Take {'each' if many else 'it'} out of the operator's storage, for example "
		f"{cannot[0][1]}, then save again. Keep such an object in a variable of "
		"an extension or a module, not in storage. If it was given a startup value "
		"(storeStartupValue), TouchDesigner's help says that one is saved in its place; nothing "
		"that can be read shows whether it was, so then ask the user to save from the menu."
	)


class _Look(NamedTuple):
	"""What a look before a save found."""
	warnings: list           # they stop nothing
	unsure: list             # what was not looked at, in sentences
	refusal: Optional[str]   # why this save is not made


def _look_before_save(seconds: float) -> _Look:
	"""What a save would write. Never raises.

	Warnings: components with cooking switched off, large operator storage (the biggest
	named), and the webserver component itself being part of the project. The refusal is for
	a stored value that cannot be saved, because only a save that cannot open a dialog is
	attempted (ticket 230). The look stops after ``seconds``. What was not reached by then,
	and an operator that cannot be read, is not refused: ``unsure`` says so.
	"""
	warnings, unsure = [], []
	scale = _Scale(seconds)
	try:
		host = td.parent()
		host_path = getattr(host, "path", None)
		if host_path:
			warnings.append(
				f"The webserver component {host_path} is part of this project and is "
				"saved with it. Remove it from a file you ship."
			)
	except Exception:  # noqa: BLE001
		pass
	cooking_off, storage, cannot, unread = [], [], [], []
	checked = total = 0
	try:
		root = td.op("/")
		ops = [root, *root.findChildren()] if root is not None else []
		total = len(ops)
		for o in ops:
			path, before = "an operator without a path", scale.bytes
			try:
				scale.in_time()
				path = o.path
				if getattr(o, "isCOMP", False) and getattr(o, "allowCooking", True) is False:
					cooking_off.append(path)
				st = getattr(o, "storage", None)
				if st:
					_look_at_storage(path, st, scale, cannot)
			except _TimeIsUp:
				unsure.append(
					f"Pre-save checks stopped after {seconds:g} s ({checked} of {total} operators "
					"checked, also for stored values that cannot be saved); the save went ahead."
				)
				break
			except Exception as e:  # noqa: BLE001
				unread.append(f"{path} ({type(e).__name__})")
			finally:
				if scale.bytes > before:
					storage.append((scale.bytes - before, path))
			checked += 1
	except Exception as e:  # noqa: BLE001
		unsure.append(f"Pre-save checks could not run: {e}")
	if unread:
		shown = ", ".join(unread[:_NOT_SAVED_SHOWN])
		more = f" and {len(unread) - _NOT_SAVED_SHOWN} more" if len(unread) > _NOT_SAVED_SHOWN else ""
		unsure.append(
			f"{_count(len(unread), 'operator')} could not be read before the save: {shown}{more}. "
			"A stored value there that cannot be saved was not found; the save went ahead."
		)
	if cooking_off:
		shown = ", ".join(cooking_off[:5])
		more = f" and {len(cooking_off) - 5} more" if len(cooking_off) > 5 else ""
		warnings.append(
			f"Cooking is switched off on {len(cooking_off)} component(s): {shown}{more}. "
			"They are saved that way."
		)
	if scale.bytes > _STORAGE_WARN_BYTES:
		storage.sort(reverse=True)
		biggest = ", ".join(f"{p} ({b // 1024} KB)" for b, p in storage[:3])
		warnings.append(
			f"Operator storage totals about {scale.bytes // 1024} KB and is saved in the file. "
			f"Biggest: {biggest}."
		)
	return _Look(warnings, unsure, _stored_value_refusal(cannot))


# The name under which a script's ``project.save`` finds ``_looked_before``.
_LOOKED_BEFORE = "__looked_before_save__"


def _looked_before(save, saved=lambda: None):
	"""``save`` itself, after the look every save takes (ticket 230). A script's
	``project.save(...)`` is run as ``_looked_before(project.save)(...)``, so the look is at
	the moment of the save: a script may take the value out, or put one in, before it.
	What was not looked at goes to the script's error output, which the answer shows.
	``saved()`` is called after a save that worked (ticket 195)."""
	look = _look_before_save(_SAVE_CHECK_SECONDS)
	if look.refusal:
		raise ValueError(look.refusal)
	for said in look.unsure:
		print(f"project.save: {said}", file=sys.stderr)

	def saving(*args, **kwargs):
		before = _saved_file()
		returned = save(*args, **kwargs)
		if _saved_anew(returned, before):
			saved()
		return returned
	return saving


def _look_before_each_save(tree: ast.Module) -> None:
	"""Have every ``project.save(...)`` of a script go through ``_looked_before``."""
	for node in ast.walk(tree):
		if _is_project_save(node):
			looked = ast.Call(
				func=ast.Name(id=_LOOKED_BEFORE, ctx=ast.Load()), args=[node.func], keywords=[])
			node.func = ast.copy_location(looked, node.func)
			ast.copy_location(looked.func, looked)


# TouchDesigner's Increment Filename preference (ticket 15, measured on 2025.33550
# and 2025.33070): at 1 or 2 ``project.save(path)`` writes the asked number PLUS ONE;
# at 0 it writes exactly the path. Read and set from a script with no dialog; a new
# value applies to the next save at once.
_INCREMENT_PREF = "general.inc"


@contextlib.contextmanager
def _increment_preference_off(report: dict):
	"""Switch the Increment Filename preference to 0 for the save, and put back the
	value read, also when the save raises. Fills ``report``: ``before``,
	``switched_off``, ``restored`` (None when nothing was switched), and
	``read_error`` / ``switch_error`` / ``restore_error`` when one of those failed.
	Never raises on its own account: a preference that cannot be read or set, or that
	reads as something that is not a number, leaves the save as it was, and the
	read-back after the save still catches a bumped number.
	"""
	report.update({"before": None, "switched_off": False, "restored": None})
	prefs = None
	try:
		prefs = td.ui.preferences
		report["before"] = prefs[_INCREMENT_PREF]
	except Exception as e:  # noqa: BLE001
		report["read_error"] = str(e) or type(e).__name__
		prefs = None
	if prefs is not None and not isinstance(report["before"], (int, float)):
		# Ticket 68: nothing, or a word. Not a value this code understands, so it is
		# neither switched nor written back; the read-back after the save still
		# catches a bumped number.
		report["read_error"] = (
			f"the preference reads {report['before']!r}, which is not a number; it was left alone"
		)
		prefs = None
	if prefs is not None and report["before"] != 0:
		try:
			prefs[_INCREMENT_PREF] = 0
			report["switched_off"] = True
		except Exception as e:  # noqa: BLE001
			report["switch_error"] = str(e) or type(e).__name__
	try:
		yield report
	finally:
		if report["switched_off"]:
			try:
				prefs[_INCREMENT_PREF] = report["before"]
				report["restored"] = prefs[_INCREMENT_PREF] == report["before"]
			except Exception as e:  # noqa: BLE001
				report["restored"] = False
				report["restore_error"] = str(e) or type(e).__name__


def _increment_preference_on() -> tuple:
	"""``(on, value)``: whether TouchDesigner would bump the number of a save now.
	A preference that cannot be read, or reads as something that is not a number,
	counts as on: the guard that asks then checks the next number too."""
	try:
		value = td.ui.preferences[_INCREMENT_PREF]
	except Exception:  # noqa: BLE001
		return True, None
	if isinstance(value, (int, float)):
		return value != 0, value
	return True, value


def _files_a_script_save_writes(path: str, increment_on: bool) -> list:
	"""The files ``project.save(path)`` in a script lands on, the named one first
	(ticket 64). With the Increment Filename preference on, TouchDesigner writes the
	number after the one asked (``show.3.toe`` -> ``show.4.toe``) and, asked for an
	unnumbered name, ``show.toe`` and ``show.1.toe`` (ticket 15, measured on
	2025.33550 and 2025.33070). ``<base>.toe``, which every numbered save rewrites
	without asking, is not listed: that write raises no dialog."""
	files = [path]
	if increment_on:
		folder, name = os.path.split(path)
		base, n = _split_numbered(name)
		if base is not None:
			files.append(os.path.join(folder, f"{base}.{(n or 0) + 1}.toe"))
	return files


_SAVE_ADVICE = (
	'Use the save_td_project tool with mode="increment" '
	'(save_td_project(mode="increment")): it saves to the next free '
	"numbered file and reports the file really written. Or save to a new "
	"path that does not exist yet. A dialog opened by a script blocks every "
	"later request until someone clicks it."
)
_OVERWRITE_DIALOG = "That can open TouchDesigner's overwrite dialog. "
# Methods of ``ui.preferences`` that change values.
_PREFERENCE_CHANGERS = frozenset({"load", "resetToDefaults", "__setitem__", "update"})
# The Increment Filename preference as the save guard knows it: ("read", the value
# read before the script, None when it could not be read), ("script", the number
# the script sets), or not followed.
_NOT_FOLLOWED = ("not_followed", None)
# The most folders a relative path is read in (ticket 221). Each save that may not have run
# can double them, and every reading asks the disk on TouchDesigner's main thread.
_MOST_FOLDERS = 32
_TRY = (ast.Try,) + ((ast.TryStar,) if hasattr(ast, "TryStar") else ())
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# Context managers known to let every error through: what follows such a ``with`` runs
# only when its body ran to its end. Any other may swallow the error that stopped the
# body, as ``contextlib.suppress`` does (ticket 184).
_LET_ERRORS_THROUGH = frozenset({
	"open", "io.open", "zipfile.ZipFile",
	"threading.Lock", "threading.RLock", "threading.Condition",
	"threading.Semaphore", "threading.BoundedSemaphore",
	"tempfile.TemporaryDirectory", "tempfile.NamedTemporaryFile", "tempfile.TemporaryFile",
	"contextlib.nullcontext", "contextlib.closing",
	"contextlib.redirect_stdout", "contextlib.redirect_stderr",
})


def _is_project_save(node) -> bool:
	"""``project.save(...)`` or ``<anything>.project.save(...)``."""
	if not isinstance(node, ast.Call):
		return False
	func = node.func
	if not (isinstance(func, ast.Attribute) and func.attr == "save"):
		return False
	recv = func.value
	return (isinstance(recv, ast.Name) and recv.id == "project") or (
		isinstance(recv, ast.Attribute) and recv.attr == "project")


def _saved_path(call: ast.Call):
	"""What a ``project.save`` call gives as its path (first argument or ``path=``),
	or None."""
	return call.args[0] if call.args else next(
		(k.value for k in call.keywords if k.arg == "path"), None)


class _Names:
	"""What the names of a script stand for, as far as the script shows it: enough to
	tell ``threading.Lock()`` from a manager the guard knows nothing about."""

	def __init__(self, tree: ast.Module):
		self.bound = {}  # name -> what it is bound to: a dotted name, a call, or None
		calls = set()    # the targets of ``name = <call>``
		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				for alias in node.names:
					top = alias.name.split(".")[0]
					self._bind(alias.asname or top, alias.name if alias.asname else top)
			elif isinstance(node, ast.ImportFrom):
				for alias in node.names:
					self._bind(alias.asname or alias.name, f"{node.module}.{alias.name}")
			elif (isinstance(node, ast.Assign) and len(node.targets) == 1
					and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call)):
				calls.add(id(node.targets[0]))
				self._bind(node.targets[0].id, node.value)
			elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
				self._bind(node.name, None)
			elif isinstance(node, ast.arg):
				self._bind(node.arg, None)
			elif (isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load)
					and id(node) not in calls):
				self._bind(node.id, None)

	def _bind(self, name: str, to) -> None:
		self.bound.setdefault(name, []).append(to)

	def _dotted(self, node) -> Optional[str]:
		if isinstance(node, ast.Attribute):
			held = self._dotted(node.value)
			return held and f"{held}.{node.attr}"
		if not isinstance(node, ast.Name):
			return None
		to = set(self.bound.get(node.id, [node.id]))
		only = to.pop() if len(to) == 1 else None
		return only if isinstance(only, str) else None

	def lets_errors_through(self, manager) -> bool:
		"""Whether ``with <manager>`` is known not to swallow an error: made by one of
		``_LET_ERRORS_THROUGH``, in the ``with`` or in the one assignment of its name."""
		if isinstance(manager, ast.Name):
			to = self.bound.get(manager.id, [])
			manager = to[0] if len(to) == 1 else None
		return isinstance(manager, ast.Call) and self._dotted(manager.func) in _LET_ERRORS_THROUGH


def _preference_target(target):
	"""Whether ``target`` is the Increment Filename preference:
	``<...>.preferences['general.inc']``. True: it is. None: a preference under a
	key that is not written out, so it may be. False: something else."""
	if not isinstance(target, ast.Subscript):
		return False
	held = target.value
	if not (isinstance(held, ast.Attribute) and held.attr == "preferences"):
		return False
	key = target.slice
	if isinstance(key, ast.Constant):
		return key.value == _INCREMENT_PREF
	return None


def _changes_preference(node) -> bool:
	"""Whether anything inside ``node`` writes or deletes the Increment Filename
	preference (or a preference whose key is not written out), or calls a method of
	``preferences`` that changes values."""
	for sub in ast.walk(node):
		if (
			isinstance(sub, ast.Subscript)
			and not isinstance(sub.ctx, ast.Load)
			and _preference_target(sub) is not False
		):
			return True
		if (
			isinstance(sub, ast.Call)
			and isinstance(sub.func, ast.Attribute)
			and sub.func.attr in _PREFERENCE_CHANGERS
			and isinstance(sub.func.value, ast.Attribute)
			and sub.func.value.attr == "preferences"
		):
			return True
	return False


def _preference_number(statement):
	"""The number ``statement`` sets the Increment Filename preference to, when it is
	a plain ``<...>.preferences['general.inc'] = <a number written out>``. None for
	every other statement."""
	if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
		return None
	if _preference_target(statement.targets[0]) is not True:
		return None
	value = statement.value
	if (
		isinstance(value, ast.Constant)
		and isinstance(value.value, (int, float))
		and not isinstance(value.value, bool)
	):
		return value.value
	return None


def _file_key(path: str) -> str:
	return os.path.normcase(os.path.abspath(path))


def _folders(folders) -> list:
	"""``folders`` in order, each once. None stands for the folder the project is in
	before the script. One more than ``_MOST_FOLDERS`` is all that is kept: from there on
	a relative path is refused, whichever the others are."""
	kept, seen = [], set()
	for folder in folders:
		key = None if folder is None else _file_key(folder)
		if key not in seen:
			seen.add(key)
			kept.append(folder)
			if len(kept) > _MOST_FOLDERS:
				break
	return kept or [None]


def _save_refusal(asked: str, written: str, index: int, held: str, preference,
				  one_of_several: bool = False) -> str:
	"""The refusal for ``project.save(asked)`` landing on ``written``: the file named
	(``index`` 0) or the next number. ``held`` says why the file counts as there:
	"disk" (it exists), "sure" (an earlier save of the script writes it) or "maybe"
	(another save of the script may). ``one_of_several``: ``asked`` is a relative path
	and the project can be in more than one folder by then, so the file is named."""
	there = {
		"disk": "already exists",
		"sure": "an earlier project.save in this script writes",
		"maybe": "another project.save in this script may write",
	}[held]
	if index == 0:
		if held == "disk" and one_of_several:
			return (
				f"project.save({asked!r}) can land on {os.path.normpath(written)}, which "
				"already exists: an earlier project.save in this script moves the "
				"project to another folder only if it runs, and a relative path is read "
				"in the folder the project is in by then. "
				+ _OVERWRITE_DIALOG + _SAVE_ADVICE
			)
		if held == "disk":
			return (
				f"project.save({asked!r}) targets a file that already exists, "
				"which can open TouchDesigner's overwrite dialog. " + _SAVE_ADVICE
			)
		by_then = "the file exists by then" if held == "sure" else "the file can exist by then"
		return (
			f"project.save({asked!r}) targets {written}, which {there}: {by_then}, "
			"which can open TouchDesigner's overwrite dialog. " + _SAVE_ADVICE
		)
	source, value = preference
	if source == "not_followed":
		return (
			f"project.save({asked!r}) could land on {written}, which {there}: while "
			"TouchDesigner's Increment Filename preference is on a save writes the "
			"number after the one asked, and this script changes the preference in a "
			"way this check cannot follow. " + _OVERWRITE_DIALOG + _SAVE_ADVICE
		)
	if source == "script":
		setting = f"the script sets it to {value!r} before this save"
	else:
		setting = f"it is {value!r}" if isinstance(value, (int, float)) else "it could not be read"
	return (
		f"project.save({asked!r}) would land on {written}, which {there}: while "
		"TouchDesigner's Increment Filename preference is on "
		f"({setting}) a save writes the number after the one asked. "
		+ _OVERWRITE_DIALOG + _SAVE_ADVICE
	)


class _ScriptSaves:
	"""The script save guard (build-review ticket 08, tickets 64 and 79). Reads a
	script's ``project.save`` calls in the order the script runs them and gives the
	refusal for the first one that can raise TouchDesigner's overwrite dialog:
	a save with no path, and a save whose path, written out as a text (first argument
	or ``path=``), lands on a file that is there. "Lands on" is the file named and,
	while the Increment Filename preference is on, the next number up (ticket 64).
	"Is there" is: on disk now, or written by another save of the same script.

	What it follows through the script (ticket 79, code review of 2026-12-23,
	findings 17 and 19):

	* The preference. It starts as read before the script. A plain
	  ``ui.preferences['general.inc'] = <a number written out>`` at the top level of
	  the script, or of a ``try`` or ``with`` body there, sets the value for the saves
	  after it. Any other change of it (in a branch, a loop or a function, to a value
	  that is not a number written out, through a key that is not written out) cannot
	  be followed: from there on the preference counts as on, and the refusal names
	  no value. The same after a body that may have stopped early and holds a change.
	  A save inside a function is judged the same way when the script changes the
	  preference anywhere.
	* The files the other saves of the script write. With the preference off a save
	  writes the name asked; with it on, a numbered name writes the NEXT number and
	  not the one asked; a numbered save writes ``<base>.toe`` as well, either way
	  (ticket 15, measured). A save that has run by the time the next one does "has
	  written" its file; one that may not have run, or that ran under a preference
	  that is not known, "may have written" it.
	* The folder the project is in, for a later relative path: the folder of the last
	  save that has run, and the folder of each save since then that may have run. A
	  relative path is read in each of them, and a file that is there in either
	  refuses it (ticket 135). With more than ``_MOST_FOLDERS`` it is refused unread:
	  the guard runs on TouchDesigner's main thread (ticket 221).

	Which saves have run (ticket 184: the same rule at every depth). The statements of
	one block run one after the other. A block that may not run to its end is read the
	same way inside, and for what follows it the project can be where it was before the
	block or in any folder a save of the block moved it to. Such blocks are: the arms of
	an ``if`` or a ``match`` (each read from where the project was before the statement),
	the body of a loop or a class, a ``try`` body with a handler, a handler, an ``else``,
	and a ``with`` body, unless its context manager is known to let errors through
	(``_LET_ERRORS_THROUGH``). A function runs when it is called, not where it is
	written: its relative paths are read in every folder a save of the script moves to.

	``project.save(None)`` is refused as a save with no path. That TouchDesigner
	takes None as no path is NOT measured: if it does, the measurement is the save
	this guard exists to stop.

	A deterrent, NOT a wall, like the time.sleep guard: an aliased receiver
	(``p = project; p.save()``), a computed path, ``getattr``, a save in a loop that
	runs twice, or the move a function makes when it is called after a later save
	passes."""

	def __init__(self, tree: ast.Module):
		self.tree = tree
		self.refusal = None
		self.saves = [node for node in ast.walk(tree) if _is_project_save(node)]
		if not self.saves:
			return                  # most scripts: read once, and nothing to judge
		self.names = _Names(tree)
		self.holds_save = self._around(self.saves)
		self.inside = 0             # blocks around the walk in which no preference is followed
		self.script_changes_preference = _changes_preference(tree)
		self.preference = None      # read when the first save needs it
		# The folders the project can be in by now. None: the one it is in before
		# the script (read when a save needs it). More than one: a save that may or
		# may not have run moved it.
		self.folders = [None]
		self.moved_to = []          # every folder a save moved the project to, in order
		self.written = set()        # by saves that have run by now
		self.may_be_written = set()

	def check(self) -> Optional[str]:
		if self.saves:
			try:
				self._block(self.tree.body)
			except RecursionError:
				self.refusal = (
					"The project.save calls of this script sit too deeply in its branches for the "
					"check that reads them before a script runs: in a chain of elif or case arms "
					"each arm counts as one inside the arm before it. Nothing was run. Move the "
					"saves out of the chain. " + _SAVE_ADVICE
				)
		return self.refusal

	def _around(self, nodes) -> set:
		"""The ids of ``nodes`` and of everything they sit in: the walk goes into these
		only, so a long expression that holds no save costs nothing."""
		held_by = {id(child): node for node in ast.walk(self.tree)
				   for child in ast.iter_child_nodes(node)}
		around = set()
		for node in nodes:
			while node is not None and id(node) not in around:
				around.add(id(node))
				node = held_by.get(id(node))
		return around

	def _run(self, part) -> None:
		"""A block, one expression, or a step of the walk."""
		if callable(part):
			part()
		else:
			self._block(part if isinstance(part, list) else [part])

	def _block(self, statements) -> None:
		"""Statements that run one after the other."""
		for statement in statements:
			if self.refusal:
				return
			number = None if self.inside else _preference_number(statement)
			if number is not None:
				self.preference = ("script", number)
				continue
			if not isinstance(statement, _TRY + (ast.With, ast.AsyncWith)):
				self._follow_no_change_in(statement)
			self._visit(statement)

	def _change_in(self, nodes) -> bool:
		return self.script_changes_preference and any(_changes_preference(node) for node in nodes)

	def _follow_no_change_in(self, *nodes) -> None:
		if self._change_in(nodes):
			self.preference = _NOT_FOLLOWED

	def _visit(self, node) -> None:
		"""One statement or expression: its saves in the order they run."""
		if self.refusal:
			return
		if isinstance(node, _TRY):
			self._try(node)
		elif isinstance(node, (ast.With, ast.AsyncWith)):
			self._with(node.items, node.body)
		elif id(node) not in self.holds_save:
			return
		elif isinstance(node, (ast.If, ast.IfExp)):
			self._visit(node.test)
			self._arms(node.body, node.orelse)
		elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
			self._visit(node.test if isinstance(node, ast.While) else node.iter)
			self._arms(node.body)
			self._arms(node.orelse)
		elif hasattr(ast, "Match") and isinstance(node, ast.Match):
			self._visit(node.subject)
			self._cases(node.cases)
		elif isinstance(node, ast.BoolOp):
			self._visit(node.values[0])
			self._arms(node.values[1:])
		elif isinstance(node, _COMPREHENSIONS):
			first, *others = node.generators
			made = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
			self._visit(first.iter)
			self._arms([*first.ifs, *others, *made])
		elif isinstance(node, _FUNCTIONS):
			self._function(node)
		elif isinstance(node, ast.ClassDef):
			for part in (*node.decorator_list, *node.bases, *node.keywords):
				self._visit(part)
			self._arms(node.body)
		else:
			for part in ast.iter_child_nodes(node):
				self._visit(part)
			if _is_project_save(node):
				self._judge(node)

	def _apart(self, part) -> set:
		"""A block that may not run, or not to its end: read in order, and the files
		its saves write are handed back instead of counted as written. Afterwards
		the project can be in the folder it was in before the block, or in any
		folder a save of the block moved it to."""
		before, folders, seen = set(self.written), list(self.folders), len(self.moved_to)
		self._run(part)
		new = self.written - before
		self.written = before
		self.folders = _folders(folders + self.moved_to[seen:])
		return new

	def _may_stop_early(self, part) -> None:
		# Two steps: ``|=`` on the attribute would read the set before the walk replaces it.
		new = self._apart(part)
		self.may_be_written |= new

	def _arms(self, *arms, inside: int = 1) -> None:
		"""Blocks of which at most one runs: each is read from where the project was
		before the statement, and none is compared with another."""
		folders, may = self.folders, self.may_be_written
		left, new = [], set(may)
		self.inside += inside
		for arm in arms:
			self.folders, self.may_be_written = folders, set(may)
			new |= self._apart(arm)
			new |= self.may_be_written
			left += self.folders
		self.inside -= inside
		self.folders, self.may_be_written = _folders(left), new

	def _cases(self, cases) -> None:
		"""The cases of a ``match``: a guard runs before the cases after it."""
		if cases:
			if cases[0].guard is not None:
				self._arms(cases[0].guard)
			self._arms(cases[0].body, lambda: self._cases(cases[1:]))

	def _function(self, node) -> None:
		"""It runs later, or never, or often: its saves can find the project in any
		folder a save of the script moves it to, and the preference at any value the
		script gives it. For what follows, the project may have moved with them."""
		arguments = node.args
		for part in (*getattr(node, "decorator_list", ()), *arguments.defaults,
					 *(d for d in arguments.kw_defaults if d is not None)):
			self._visit(part)
		folders, preference, seen = list(self.folders), self.preference, len(self.moved_to)
		self.folders = _folders(folders + self._every_folder)
		if self.script_changes_preference:
			self.preference = _NOT_FOLLOWED
		self._arms(node.body)
		self.preference = preference
		self.folders = _folders(folders + self.moved_to[seen:])

	@functools.cached_property
	def _every_folder(self) -> list:
		"""The folders the script's saves move the project to, wherever they stand. A
		relative path with a folder in it is read once in each of the others."""
		asked = [given.value for given in map(_saved_path, self.saves)
				 if isinstance(given, ast.Constant) and isinstance(given.value, str)]
		whole = _folders([None] + [os.path.dirname(path) for path in asked if os.path.isabs(path)])
		return _folders(itertools.chain(whole, (
			os.path.dirname(path) for name in asked
			if not os.path.isabs(name) and os.path.dirname(name)
			for path in self._paths(name, whole)
		)))

	def _with(self, items, body) -> None:
		"""A context manager that is not known to let errors through may swallow the one
		that stopped the body: what follows runs then too, as after a ``try`` with a
		handler (ticket 184)."""
		if not items:
			self._block(body)
			return
		self._follow_no_change_in(items[0])
		self._visit(items[0])
		if self.names.lets_errors_through(items[0].context_expr):
			self._with(items[1:], body)
			return
		self._may_stop_early(lambda: self._with(items[1:], body))
		self._follow_no_change_in(*items[1:], *body)

	def _try(self, statement) -> None:
		"""The body and ``else`` run in order. A handler or ``finally`` runs after
		however much of the body ran, so once anything in the statement changes the
		preference they are judged without a value, and the project can be in the
		folder it was in before the body or in any folder a save of the body moved
		it to. With handlers, the body may have stopped anywhere and only one of
		``else`` and the handlers runs: what each writes may be written."""
		changes = self._change_in((*statement.body, *statement.handlers, *statement.orelse))
		ran_to_its_end = None
		if not statement.handlers:
			folders, seen = list(self.folders), len(self.moved_to)
			self._block(statement.body)
			self._block(statement.orelse)
			# Without a handler the statement after the ``try`` runs only when the
			# body ran to its end. Its ``finally`` runs either way.
			ran_to_its_end = (list(self.folders), len(self.moved_to))
			self.folders = _folders(self.folders + folders + self.moved_to[seen:])
		else:
			self._may_stop_early(statement.body)

			def run(handler):
				if changes:
					self.preference = _NOT_FOLLOWED
				self._block(handler.body)

			self._arms(statement.orelse, *(
				functools.partial(run, handler) for handler in statement.handlers), inside=0)
		if changes:
			self.preference = _NOT_FOLLOWED
		self._block(statement.finalbody)
		if ran_to_its_end and len(self.moved_to) == ran_to_its_end[1]:
			# No save in the ``finally`` moved the project: it is where the body left it.
			self.folders = ran_to_its_end[0]

	def _judge(self, call: ast.Call) -> None:
		first = _saved_path(call)
		if first is None:
			# ``**kwargs`` may carry the path: left to the script, like a computed one.
			if not any(k.arg is None for k in call.keywords):
				self.refusal = (
					"project.save() with no path is not allowed in execute_python_script: "
					"it can open TouchDesigner's overwrite dialog. " + _SAVE_ADVICE
				)
			return
		if not isinstance(first, ast.Constant):
			return
		if first.value is None:
			shown = "project.save(None)" if call.args else "project.save(path=None)"
			self.refusal = (
				f"{shown} is taken as a save with no path, which is not allowed in "
				"execute_python_script: it can open TouchDesigner's overwrite dialog. "
				"Whether TouchDesigner takes None as no path was not measured; it is "
				"refused to be safe. " + _SAVE_ADVICE
			)
			return
		if not isinstance(first.value, str):
			return
		if len(self.folders) > _MOST_FOLDERS and not os.path.isabs(first.value):
			self.refusal = (
				f"project.save({first.value!r}) is given a relative path, and the project can be "
				f"in more than {_MOST_FOLDERS} folders by then: the other saves of this script go "
				"to different folders, and whether they have run is open. Give the full path. "
				+ _SAVE_ADVICE
			)
			return
		paths = self._paths(first.value, self.folders)
		if self.preference is None:
			self.preference = ("read", _increment_preference_on()[1])
		source, value = self.preference
		known = source != "not_followed" and isinstance(value, (int, float))
		increment_on = value != 0 if known else True
		for path in paths:
			for index, written in enumerate(_files_a_script_save_writes(path, increment_on)):
				key = _file_key(written)
				held = (
					"disk" if os.path.exists(written)
					else "sure" if key in self.written
					else "maybe" if key in self.may_be_written
					else None
				)
				if held:
					self.refusal = _save_refusal(
						first.value, written, index, held, self.preference,
						one_of_several=len(paths) > 1)
					return
		# What this save writes (ticket 15, measured). A numbered name: the next
		# number and not the one asked while the preference is on, and <base>.toe
		# either way. Preference not known: any of them. A relative path that can
		# mean several files: any of them.
		keys, folders = [], []
		for path in paths:
			files = _files_a_script_save_writes(path, increment_on)
			folder, name = os.path.split(path)
			base, number = _split_numbered(name)
			if number is not None:
				if known and increment_on:
					files = files[1:]
				files.append(os.path.join(folder, f"{base}.toe"))
			keys.extend(_file_key(written) for written in files)
			# No folder in the path: the project's own could not be read, and it stays
			# where it is.
			folders.append(folder or None)
		(self.written if known and len(paths) == 1 else self.may_be_written).update(keys)
		if os.path.dirname(first.value):  # a bare name lands where the project is
			self.moved_to.extend(folders)
			self.folders = _folders(folders)

	def _paths(self, asked: str, folders: list) -> list:
		"""The files ``project.save(asked)`` can mean: the path itself, or for a
		relative path one in each of the ``folders`` the project can be in."""
		if os.path.isabs(asked):
			return [asked]
		paths, seen = [], set()
		for folder in folders:
			path = asked
			try:
				path = os.path.join(folder if folder is not None else td.project.folder, asked)
			except Exception:  # noqa: BLE001
				pass
			if _file_key(path) not in seen:
				seen.add(_file_key(path))
				paths.append(path)
		return paths


def _save_to_new_file(target: str, pref_report: Optional[dict] = None):
	"""The ONE ``project.save`` call in the webserver (CI-pinned by
	tests/unit/test_no_save_dialog_guard.py). Always an explicit path, and the caller
	has made sure the path, and the next number up, do not exist: a save with no path
	or onto an existing file is what raises TouchDesigner's dialogs. The Increment
	Filename preference is off for the call, so the file written is the path asked.
	"""
	with _increment_preference_off(pref_report if pref_report is not None else {}):
		return td.project.save(target)


class IApiService(Protocol):
	"""API service interface"""

	def get_td_info(self) -> Result: ...
	def get_td_python_classes(self, mode: str = "full") -> Result: ...
	def get_td_python_class_details(self, class_name: str, mode: str = "own") -> Result: ...
	def get_module_help(self, module_name: str, mode: str = "summary",
						loaded_only: bool = False) -> Result: ...
	def get_node_detail(self, node_path: str, pattern: Optional[str] = None,
						limit: Optional[int] = None, offset: int = 0) -> Result: ...
	def get_node_errors(self, node_path: str, recurse: bool = True) -> Result: ...
	def update_node(self, node_path: str, properties: dict[str, Any],
					menu_hints=None, menu_raw=None) -> Result: ...
	def exec_node_method(
		self, node_path: str, method: str, args: list, kwargs: dict
	) -> Result: ...


# --- Kept script results ------------------------------------------------------
# A script can outlive the client's wait (120 s, and the host may give up sooner);
# TouchDesigner finishes it anyway. The last few scripts keep their result and
# printed output so the client collects them instead of running the script again.
# Sizes are in characters; a field over its cap keeps its start and its end.
SCRIPT_RESULTS_KEPT = 8
SCRIPT_FIELD_CAPS = {"result": 32000, "stdout": 32000, "stderr": 8000, "error": 8000}
_SCRIPT_PAYLOAD_FIELDS = ("result", "stdout", "stderr", "error")
_SCRIPT_HEAD_CHARS = 120
_SCRIPT_ID_RE = re.compile(r"[A-Za-z0-9_.\-]{1,64}")


class _NoContextSentinel:
	"""B16 — placeholder for `me` and `parent` in exec_python_script.

	These TD names are contextual bindings whose values depend on the operator
	a script runs inside. exec_python_script runs scripts from the WebServer
	DAT context, where `td.op.me` doesn't exist and `td.parent()` resolves to
	`/mcp_webserver_base` (MCP infrastructure). Returning that to user code
	silently misleads — every attribute access misfires somewhere unhelpful.

	Each instance raises a clear RuntimeError when accessed, pointing the
	caller at the abs-path workaround.
	"""

	def __init__(self, name: str, hint: str):
		self._name = name
		self._hint = hint

	def __getattr__(self, attr):
		raise RuntimeError(
			f"`{self._name}` is not available in exec_python_script — {self._hint} "
			f"(attempted: {self._name}.{attr})"
		)

	def __call__(self, *args, **kwargs):
		raise RuntimeError(
			f"`{self._name}()` is not available in exec_python_script — {self._hint}"
		)

	def __repr__(self):
		return f"<unavailable: {self._name}>"


# --- where a script failed (ticket 193, MCP API 1.20.0) ------------------------------
_SCRIPT_FILE = "<exec_python_script>"  # the file name a script is compiled under
_SOURCE_LINE_MAX = 80
# Python's own library. The line of the project that called into it is what can be repaired.
_LIBRARY = os.path.normcase(os.path.dirname(os.path.abspath(contextlib.__file__))) + os.sep


def _places_of(error, namespace) -> list:
	"""``(file, line, function)`` of the calls on the way to ``error``, the outermost first.

	The file is None for the script itself, whose functions share its ``namespace``; other
	code goes by the name Python has for it (a Text DAT's module by the DAT's path). Left
	out are Python's own library and all that runs inside a helper of this component
	(``place``, ``set_menu``). A line comes once in a row: a comprehension stands on its own
	line, and a function that calls itself would fill the list."""
	places = []
	step = error.__traceback__.tb_next if error.__traceback__ else None  # the first is exec()
	while step is not None and step.tb_frame.f_globals is not globals():
		# Between the script and its own call.
		if step.tb_frame.f_globals in (vars(script_watch), vars(unsaved_work)):
			step = step.tb_next
			continue
		code, file = step.tb_frame.f_code, step.tb_frame.f_code.co_filename
		if file == _SCRIPT_FILE:
			own = step.tb_frame.f_globals is namespace
			file = None if own else "an earlier script"
		elif file.startswith("<") or os.path.normcase(file).startswith(_LIBRARY):
			step = step.tb_next
			continue
		if not places or places[-1][:2] != (file, step.tb_lineno):
			places.append((file, step.tb_lineno, code.co_name))
		step = step.tb_next
	return places


def _shown_place(place, lines) -> str:
	"""``line 2 in read(): `return d['speed']` `` in the script, ``line 4 in read() of
	/project1/speeds`` elsewhere."""
	file, number, function = place
	text = f"line {number}" + ("" if function.startswith("<") else f" in {function}()")
	if file is not None:
		return f"{text} of {file}"
	source = lines[number - 1].strip() if 0 < number <= len(lines) else ""
	if len(source) > _SOURCE_LINE_MAX:
		source = source[:_SOURCE_LINE_MAX].rstrip() + "..."
	return f"{text}: `{source}`" if source else text


def _script_error(error, script: str, namespace) -> str:
	"""The error text of a script that raised: what Python says, then the kind of the error
	and its place, on the first line.

	``Script execution failed: 'speed' (KeyError at line 2 in read(): `return d['speed']`,
	called at line 4: `x = read({})`)``. What Python says stays at the front: the live client
	looks there for a name that is not defined, also a client older than this component."""
	places = _places_of(error, namespace)
	lines = re.split(r"\r\n|\r|\n", script)  # as Python counts them; splitlines() knows more ends
	where = ""
	if places:
		where = f"at {_shown_place(places[-1], lines)}"
	if len(places) > 1:
		where += f", called at {_shown_place(places[-2], lines)}"
	if len(places) > 2:
		where += (f", {'called' if len(places) == 3 else 'started'} at "
				  f"{_shown_place(places[0], lines)}")
	if not isinstance(error, Exception):  # SystemExit, KeyboardInterrupt
		return (
			f"Script execution failed: the script raised {error!r}. That only stopped the "
			"script: TouchDesigner was not closed and the connection still works."
			+ (f" (A{where[1:]})" if where else "")
		)
	kind = f"{type(error).__name__} {where}".rstrip()
	try:
		said = str(error)
	except BaseException:  # noqa: BLE001 - an exception whose text cannot be made
		said = ""
	if not said:  # a bare ``assert``
		return f"Script execution failed: {kind}"
	first, line_end, rest = said.partition("\n")
	return f"Script execution failed: {first} ({kind}){line_end}{rest}"


_PLAIN_VALUE_TYPES = (str, int, float, bool, type(None))
_PLAIN_STRING_MAX = 200


def _plain_value(member):
	"""(True, value) when ``member`` is a plain class value worth showing as-is.

	A str/int/float/bool/None, or a tuple of those (as a list). A long string is
	cut at about 200 characters. Anything else gives (False, None).
	"""
	if isinstance(member, _PLAIN_VALUE_TYPES):
		if isinstance(member, str) and len(member) > _PLAIN_STRING_MAX:
			return True, member[:_PLAIN_STRING_MAX] + "..."
		return True, member
	if isinstance(member, tuple) and all(isinstance(v, _PLAIN_VALUE_TYPES) for v in member):
		return True, list(member)
	return False, None


_UNREAD = object()  # a member only reading the object would tell


def _listed_members(obj) -> list:
	"""``(name, what the class holds under it)`` for the members of a live object, which is
	not read (ticket 197): the property, not its value. A value can be the user's (the text
	of the clipboard, ``ui.clipboard``) and reading one runs code of TouchDesigner."""
	members = []
	for name in dir(obj):
		try:
			members.append((name, inspect.getattr_static(obj, name)))
		except AttributeError:  # made up on demand, as a component's promoted members are
			members.append((name, _UNREAD))
	return members


def _own_description(member) -> str:
	"""The member's own docstring, never only the docstring of its type.

	inspect.getdoc falls back to the type's docstring, so a plain value would carry
	Python's help text for str/int/bool. Properties and method descriptors carry
	their own and keep it.
	"""
	doc = inspect.getdoc(member) or ""
	if doc and not inspect.isclass(member):
		try:
			if doc == (inspect.getdoc(type(member)) or ""):
				return ""
		except Exception:
			pass
	return doc


def _tdutils_definition_names() -> dict:
	"""Public names DEFINED in TD's `tdutils.TDDefinitions` (ParMode, PaneType, ...).

	TD exposes these to a Text DAT through `__main__`, not through `td`. Only objects
	whose ``__module__`` starts with "tdutils" are returned, so the stdlib names that
	module imports (sys, re, math, typing, ...) are not injected. Returns {} when the
	module cannot be imported (older TD builds, unit tests).
	"""
	try:
		defs = importlib.import_module("tdutils.TDDefinitions")
	except Exception:
		return {}
	names = {}
	for name in dir(defs):
		if name.startswith("_"):
			continue
		try:
			obj = getattr(defs, name)
		except Exception:
			continue
		module = getattr(obj, "__module__", None)
		if isinstance(module, str) and module.startswith("tdutils"):
			names[name] = obj
	return names


class TouchDesignerApiService(IApiService):
	"""Implementation of the TouchDesigner API service"""

	def __init__(self):
		# Session-start safety net: TD's auto-backup only fires on save. Since MCP
		# API 1.9.0 each API mutation is one undo step (utils/undo.py), but undo
		# does not outlive TouchDesigner. Before the FIRST mutating call per server
		# process we COPY the last-saved .toe to a restore point — a pure filesystem
		# copy via _snapshot_toe(), never project.save(), so no modal dialog can hang
		# the WebServer thread. Guarded by _session_saved → at most one copy per process.
		self._session_saved = False
		# Diagnosable outcome of that copy so a swallowed failure (e.g. a Windows
		# deny-read lock on the open .toe) is observable via get_td_info, not just an
		# invisible log line. One of: "not_run" | "ok: <path>" | "skipped: <reason>"
		# | "unavailable: <reason>".
		self._restore_point_status = "not_run"

		# --- D3 (W6a): live-mutation recovery + explicit-checkpoint state. Layered
		# strictly BELOW PR #21's restore-point block above (which is byte-frozen).
		# All fields are per-process (reset on TD restart, like _session_saved).
		self._mutation_seq = 0             # 0 = no API mutation yet; first commit -> 1
		self._last_mutation = None         # {seq, tool, target, timestamp, outcome}
		self._dirty_since_snapshot = False  # >=1 API mutation since last EXPLICIT snapshot
		self._last_snapshot = None         # {path, source_mtime, at_seq} — save_td_project
		self._restore_point_meta = None    # {source_mtime, at_seq} — implicit restore point
		self._restore_retry_at = 0.0       # not before this (time.monotonic), after a failure
		# (the project file as saved when they were made, how many edits since then)
		self._edits_since_save = (None, 0)
		# The last of those edits, to be named before they are thrown away (ticket 195).
		self._last_edits = collections.deque(maxlen=unsaved_work.MOST_EDITS)
		self._saved = None                 # unsaved_work.Saved, after a save it knows of

		# Kept script results: the last SCRIPT_RESULTS_KEPT scripts that ran, oldest
		# first, by id (the client's, or one made here). Per-process, like the above.
		self._script_results = collections.OrderedDict()
		self._script_counter = 0

	def _ensure_session_restore_point(self) -> None:
		"""Copy the last-saved .toe to a restore point once, before the first mutation.
		A copy that failed is tried again at the next edit (ticket 201, F17).

		TD's auto-backup only fires on save, and the undo steps API mutations make
		(MCP API 1.9.0) are gone when TouchDesigner closes, so we capture a
		whole-project restore point. This is a PURE FILESYSTEM COPY
		(_snapshot_toe) of the on-disk .toe — it never calls project.save(), so no TD
		modal dialog can be raised in ANY project state, and it never rebinds the
		project identity or increments the filename. It does NOT touch the .tox the
		component was imported from.

		Why not project.save()? TD has no silent non-rebinding save-a-copy: no-arg
		project.save() writes the real file AND increments to <name>.2.toe (and if that
		increment target already exists, pops an OVERWRITE-confirmation modal), while
		project.save(<path>) is Save-As and REBINDS project.name/folder/path. Either
		form can raise a modal, and the WebServer DAT's onHTTPRequest runs on TD's
		single main thread — a modal there freezes the whole connection (~60 s hang, no
		timeout rescue, cannot be dismissed programmatically). A filesystem copy
		sidesteps all of it.

		Tradeoff: captures LAST-SAVED on-disk state, not unsaved in-memory edits.

		Best-effort: any failure is recorded in _restore_point_status (surfaced via
		get_td_info) and logged; the mutation always proceeds.
		"""
		if self._session_saved or time.monotonic() < self._restore_retry_at:
			return
		started = time.monotonic()
		# Set the flag first: whatever comes, one attempt per call. A failure takes it back.
		self._session_saved = True
		try:
			src = os.path.join(td.project.folder, td.project.name)
			if not os.path.exists(src):
				# GENUINELY never-saved ONLY — keyed on FILE EXISTENCE, never on the
				# name. A SAVED project whose name is "untitled.toe"/"NewProject.1.toe"
				# EXISTS on disk → takes the copy branch below (do NOT add a name
				# heuristic). With nothing on disk there is nothing to copy, and every
				# save form would dialog or rebind → skip (best-effort).
				self._restore_point_status = "skipped: project not saved to disk"
				log_message(
					"Session restore point skipped: project not yet saved to disk "
					"(save once to enable restore points).",
					LogLevel.INFO,
				)
				return
			dst = self._restore_point_path(src)
			self._snapshot_toe(src, dst)  # dialog-free by construction
			self._restore_point_status = f"ok: {dst}"
			log_message(
				f"Session restore point: copied last-saved {src} -> {dst} "
				f"(unsaved in-session edits are NOT captured).",
				LogLevel.INFO,
			)
			removed = _remove_old_restore_copies(os.path.dirname(dst))
			if removed:
				log_message(
					f"Restore copies older than {RESTORE_COPIES_KEPT_DAYS} days removed "
					f"from {os.path.dirname(dst)}: {removed}.",
					LogLevel.INFO,
				)
		except Exception as e:  # noqa: BLE001 — safety net must not block work
			self._restore_point_status = f"unavailable: {e}"
			# The next edit tries again. One that took long to fail (a full disk, a big
			# project) waits twenty times as long, so that it never slows every edit.
			self._session_saved = False
			now = time.monotonic()
			self._restore_retry_at = now + 20 * (now - started)
			log_message(
				f"Session restore-point copy failed (continuing): {e}",
				LogLevel.WARNING,
			)

	@staticmethod
	def _restore_point_path(src: str) -> str:
		"""Stable per-project restore target in a dedicated dir.

		~/.td_builder/restore_points/<stem>.<hash>.toe — keeps the artist's project
		folder clean and reuses the ~/.td_builder convention (utils/auth.py). The hash
		of the ABSOLUTE source path disambiguates projects that share a basename
		(scene.toe in different folders) so they never clobber each other in the flat
		dir. TD_RESTORE_DIR overrides the base dir (advanced users; and hermetic tests
		redirect writes away from the real $HOME).
		"""
		base = os.environ.get("TD_RESTORE_DIR") or os.path.join(
			os.path.expanduser("~"), ".td_builder", "restore_points"
		)
		stem = os.path.splitext(os.path.basename(src))[0]
		key = hashlib.sha1(
			os.path.normcase(os.path.abspath(src)).encode("utf-8")
		).hexdigest()[:16]
		return os.path.join(base, f"{stem}.{key}.toe")

	@staticmethod
	def _snapshot_toe(src: str, dst: str) -> None:
		"""Dialog-free .toe snapshot: atomically copy src -> dst.

		ONLY filesystem ops (makedirs + copyfile + os.replace) → cannot raise a TD
		modal in ANY state; it either succeeds or raises a Python exception the caller
		handles. Atomic: copy to <dst>.tmp then os.replace, so a crash mid-copy never
		leaves a truncated restore point. `tmp` MUST stay colocated with `dst` (same
		dir/volume) so os.replace is an atomic same-volume rename — do not relocate it
		or a cross-device os.replace re-emerges (copyfile itself is fine cross-volume).

		RAISES on I/O failure; callers choose best-effort (swallow, as the session
		restore point does) vs fail-fast (JSON error, as a future explicit save tool
		will). Shared dialog-proof primitive — reused by [D3] save_td_project.
		"""
		os.makedirs(os.path.dirname(dst), exist_ok=True)
		tmp = dst + ".tmp"  # colocated with dst — see docstring
		try:
			shutil.copyfile(src, tmp)
			os.replace(tmp, dst)
		finally:
			if os.path.exists(tmp):
				try:
					os.remove(tmp)  # clean a partial temp on failure
				except OSError:
					pass

	def get_td_info(self) -> Result:
		"""Get information about the TouchDesigner server"""

		version = td.app.version
		build = td.app.build

		# Surface the session restore-point outcome so the AI can tell the user where
		# rollback lives — and, critically, so a SILENTLY-swallowed copy failure (e.g.
		# a Windows deny-read lock on the open .toe) is observable rather than an
		# invisible log line. _restore_point_status is "<word>: <detail>" (or
		# "not_run"); split it into a structured field.
		word, _, rest = self._restore_point_status.partition(": ")
		restore_point = {
			"status": word,                       # not_run | ok | skipped | unavailable
			"path": rest if word == "ok" else None,
			"detail": rest or None,
		}

		server_info = {
			"server": f"TouchDesigner {version}.{build}",
			"version": f"{version}.{build}",
			"osName": td.app.osName,
			"osVersion": td.app.osVersion,
			"mcpApiVersion": get_mcp_api_version(),
			"restorePoint": restore_point,
			"project": self._project_state(),
			"timeline": self._timeline_state(),
			# Ticket 50 (MCP API 1.13.0): "on", "off", or "absent" (a component
			# without the Follow Agent toggle).
			"followAgent": follow_editor.switch_state(_safe_parent()),
			# Ticket 195 (MCP API 1.26.0): the client asks this before it sends a script
			# that closes the project; an older component closes at once.
			"looksBeforeClosing": True,
			# Ticket 326 (MCP API 1.27.0): project.load waits for a save, whatever the call says.
			"loadWaitsForASave": True,
		}

		return success_result(server_info)

	@staticmethod
	def _timeline_state() -> dict:
		"""The root timeline (current frame, rate, playing or paused) and the
		project's cook rate. Like ``project``, the controller drops this block for
		a caller without the token. A value TouchDesigner does not offer is None."""
		def read(get):
			try:
				return _plain(get())
			except Exception:  # noqa: BLE001 - one missing value must not fail the call
				return None

		time_comp = getattr(getattr(td, "root", None), "time", None)
		play = read(lambda: time_comp.play)
		return {
			"frame": read(lambda: time_comp.frame),
			"rate": read(lambda: time_comp.rate),
			"playing": None if play is None else bool(play),
			"cookRate": read(lambda: td.project.cookRate),
		}

	def _project_state(self) -> dict:
		"""Which project file is open, at which save number, and whether there is
		unsaved work, as far as TouchDesigner says. ``saveVersion``/``saveBuild``
		are the TouchDesigner version that last saved the file (not a save
		counter); the save number is the ``.N`` in the file name. ``modified`` is
		TouchDesigner's own answer as True/False, None where it offers none.
		``api_dirty_since_snapshot`` is this webserver's own view (as in
		get_mutation_status): it changed something since the last save_td_project;
		a save by hand is not seen there. The
		route is public, so the controller drops this block for a caller without
		the token."""
		proj = getattr(td, "project", None)

		def read(attr):
			try:
				value = getattr(proj, attr)
			except Exception:  # noqa: BLE001 - one missing attribute must not fail the call
				return None
			return None if callable(value) else _plain(value)

		name = read("name")
		_, number = _split_numbered(name or "")
		return {
			"name": name,
			"folder": read("folder"),
			"saveNumber": number,
			"saveVersion": read("saveVersion"),
			"saveBuild": read("saveBuild"),
			"saveTime": read("saveTime"),
			"modified": self._unsaved_work().sure,   # None: not known
			"api_dirty_since_snapshot": bool(self._dirty_since_snapshot),
		}

	# =====================================================================
	# D3 (W6a): explicit checkpoint + live-mutation recovery. Everything below
	# LAYERS ON TOP of PR #21's frozen restore-point regions
	# (_ensure_session_restore_point / _restore_point_path / _snapshot_toe /
	# get_td_info's restorePoint block) — none of those are modified.
	# =====================================================================

	@staticmethod
	def _iso_mtime(mtime: float) -> str:
		"""ISO-8601 of a filesystem mtime — the artist's last-save time, not now()."""
		return datetime.datetime.fromtimestamp(mtime).isoformat()

	@staticmethod
	def _now_iso() -> str:
		return datetime.datetime.now().isoformat()

	def _restore_point_triple(self) -> dict:
		"""Structured {status, path, detail} parse of _restore_point_status.

		Same shape get_td_info builds inline (that block is #21-frozen) — a parallel
		helper so the mutator envelopes can stamp it without touching #21's code.
		"""
		word, _, rest = self._restore_point_status.partition(": ")
		return {
			"status": word,                       # not_run | ok | skipped | unavailable
			"path": rest if word == "ok" else None,
			"detail": rest or None,
		}

	def _restore_point_extended(self) -> dict:
		"""M1: the triple + the IMPLICIT restore point's staleness fields.

		source_mtime/at_seq come from _restore_point_meta and are surfaced ONLY when
		the copy actually landed (status 'ok'); null otherwise, so a caller never
		reads a skipped/failed snapshot's timing as if it were a live rollback point.
		"""
		triple = self._restore_point_triple()
		meta = self._restore_point_meta or {}
		ok = triple["status"] == "ok"
		return {
			**triple,
			"source_mtime": meta.get("source_mtime") if ok else None,
			"at_seq": meta.get("at_seq") if ok else None,
		}

	def _ensure_restore_point_tracked(self) -> None:
		"""Caller-layer wrapper over the FROZEN _ensure_session_restore_point().

		copyfile does not preserve mtime, so the implicit restore point's source
		mtime exists only at copy time — capture it here (pre-copy) so the recovery
		contract can disclose how stale the DEFAULT rollback target is. Records
		_restore_point_meta {source_mtime, at_seq} iff the copy landed (status
		'ok'); at_seq is 0 unless an earlier try failed (the copy fires before the
		first mutation commit). Never blocks the mutation. The §11 spy targets the underlying
		_ensure_session_restore_point, which this invokes transitively.
		"""
		if self._session_saved:
			return
		src_mtime = None
		try:
			src = os.path.join(td.project.folder, td.project.name)
			if os.path.exists(src):
				src_mtime = self._iso_mtime(os.path.getmtime(src))
		except Exception:  # noqa: BLE001 — a stat failure must never block work
			src_mtime = None
		self._ensure_session_restore_point()  # FROZEN primitive (best-effort)
		if self._restore_point_status.startswith("ok"):
			self._restore_point_meta = {"source_mtime": src_mtime, "at_seq": self._mutation_seq}

	def _count_edit(self, words: str, step: Optional[bool] = None) -> None:
		"""Count an edit since the last save of the project file, by whoever saved it. The
		file as it was at the edit is compared, not the time: a network drive has a clock
		of its own."""
		saved = _saved_file()
		since, edits = self._edits_since_save
		if saved != since:
			self._last_edits.clear()
		self._edits_since_save = (saved, edits + 1 if saved == since else 1)
		self._last_edits.append(unsaved_work.Edit(time.monotonic(), words, step))

	def _edits_now(self) -> tuple:
		"""How many edits were made since the project file was last saved, and the last ones
		of them, oldest first."""
		saved, edits = self._edits_since_save
		return (edits, list(self._last_edits)) if saved == _saved_file() else (0, [])

	def _undo_menu(self) -> Optional[list]:
		"""What the Undo menu holds; None when it cannot be read or keeps nothing new."""
		undo = getattr(getattr(td, "ui", None), "undo", None)
		try:
			if getattr(undo, "globalState", True) is False:
				return None
		except Exception:  # noqa: BLE001
			return None
		return undo_steps.names(getattr(td, "ui", None))

	def _remember_saved(self) -> None:
		"""The project was saved right now: what comes from here on is unsaved (ticket 195)."""
		file = _saved_file()
		self._edits_since_save = (file, 0)
		self._last_edits.clear()
		self._saved = unsaved_work.Saved(
			file, unsaved_work.names_of(_modified(td.project)), self._undo_menu())

	def _unsaved_work(self) -> unsaved_work.Unsaved:
		"""What closing the open project now would lose (ticket 195)."""
		count, last = self._edits_now()
		return unsaved_work.compare(
			self._saved, _saved_file(), count, last, _modified(td.project), self._undo_menu(),
			undo_steps.STEP_PREFIX, has_file=(_saved_file() or (None, False))[1])

	def _record_mutation(
		self, tool: str, target: str, outcome: str = "ok", shown: str = "",
		step: Optional[bool] = None, is_edit: bool = True
	) -> None:
		"""Single commit-point increment: bump the seq receipt, record the last
		mutation, mark the session dirty since the last EXPLICIT snapshot. The one
		server-side seq source; the future D4-live half reads it off the envelope.
		``is_edit``: False for a script that only read; it is no unsaved work.
		"""
		self._mutation_seq += 1
		self._last_mutation = {
			"seq": self._mutation_seq,
			"tool": tool,
			"target": target,
			"timestamp": self._now_iso(),
			"outcome": outcome,
		}
		self._dirty_since_snapshot = True
		if is_edit:
			self._count_edit(f"{tool} {shown or target}", step)

	def _record_failed_mutation(
		self, tool: str, target: str, shown: str = "", is_edit: bool = True
	) -> None:
		"""R1 (review rider): an effectful call raised IN-BAND (script/method
		exception) — the graph may be HALF-mutated, but the success-path stamp never
		runs. mutation_seq must NOT advance (nothing committed a receipt — that part
		of the contract is correct and kept), yet the session can no longer be
		presumed clean: mark it dirty so get_mutation_status never reports
		api_dirty_since_snapshot=false over a possibly-torn graph, and record the
		failure (outcome='error', seq = last COMMITTED seq, unchanged) so the
		recovery reader sees WHAT failed rather than a stale prior mutation.
		"""
		self._dirty_since_snapshot = True
		if is_edit:
			self._count_edit(f"{tool} {shown or target} (ended with an error)")
		self._last_mutation = {
			"seq": self._mutation_seq,  # unchanged: receipt of the last COMMIT, not this failure
			"tool": tool,
			"target": target,
			"timestamp": self._now_iso(),
			"outcome": "error",
		}

	def _stamp_mutation(
		self, data: dict, tool: str, target: str, outcome: str = "ok", shown: str = "",
		is_edit: bool = True
	) -> dict:
		"""OBS-1: record the mutation, then stamp mutation_seq + restorePoint into the
		mutator's response data so a client that never calls get_td_info still sees a
		skipped/unavailable restore point. ``openProject`` (ticket 201, F20) lets it see
		that another project has opened behind the port. Returns data for inline use."""
		undo = data.get("undo")
		step = None
		if isinstance(undo, dict) and undo.get("recorded") is True:
			step = True
		elif isinstance(undo, dict) and undo.get("why") == undo_steps.WHY_NOTHING:
			step = False
		self._record_mutation(tool, target, outcome, shown, step, is_edit)
		data["mutation_seq"] = self._mutation_seq
		data["restorePoint"] = self._restore_point_triple()
		proj = getattr(td, "project", None)
		folder, name = getattr(proj, "folder", None), getattr(proj, "name", None)
		data["openProject"] = (f"{folder}/{name}" if isinstance(folder, str)
							   and isinstance(name, str) and name else None)
		return data

	@staticmethod
	def _follow(data: dict, target) -> dict:
		"""Ticket 50 (MCP API 1.13.0): with the component's Follow Agent toggle on,
		move the open network editor to ``target`` (a node, or a function finding it)
		and say so in ``follow``. Called after the edit's undo step closed and after
		the edit was counted. With the toggle off nothing about the editor is read or
		changed and the answer has no ``follow`` (utils/follow.py)."""
		report = follow_editor.follow(_safe_parent(), getattr(td, "ui", None), target,
									  getattr(td, "run", None))
		if report is not None:
			data["follow"] = report
		return data

	def _done_edit(self, data: dict, tool: str, target_path, follow_to,
				   container=None, dead=()) -> Result:
		"""The answer to an edit whose undo step has closed: count it
		(``_stamp_mutation``), then let the editor follow it (``_follow``). ``noticed``
		(ticket 227) says when ``container``, which the edit changed something in, is loaded
		from a file, and which references find nothing since (``dead``)."""
		noticed = script_watch.in_an_edit(container, list(dead))
		if noticed:
			data["noticed"] = noticed
		return success_result(self._follow(self._stamp_mutation(data, tool, target_path), follow_to))

	@staticmethod
	def _explicit_snapshot_targets(src: str) -> list:
		"""Ordered checkpoint targets for save_td_project (D-R2, EXPLICIT-only).

		Primary: <project_folder>/Backup/<stem>.tdbuilder-restore.toe — mirrors TD's
		own discoverable Backup/ convention for human-initiated checkpoints, with a
		DISTINCT suffix so it never collides with (or is mistaken for) TD's own
		<name>.<n>.toe auto-increments (Windows Backup/ is case-insensitive).
		Fallback: the dedicated restore-dir (~/.td_builder/restore_points/,
		TD_RESTORE_DIR-overridable), abs-path-hashed so same-basename projects never
		clobber each other AND kept distinct (by suffix) from the implicit restore
		point's <stem>.<hash>.toe. save_project tries these in order; only if BOTH
		raise does it fail-fast. The IMPLICIT restore point (PR #21) is untouched —
		it keeps its own frozen _restore_point_path target in the restore-dir.
		"""
		stem = os.path.splitext(os.path.basename(src))[0]
		targets = []
		folder = os.path.dirname(src)
		if folder and os.path.isdir(folder):
			targets.append(
				os.path.join(folder, "Backup", f"{stem}.tdbuilder-restore.toe")
			)
		base = os.environ.get("TD_RESTORE_DIR") or os.path.join(
			os.path.expanduser("~"), ".td_builder", "restore_points"
		)
		key = hashlib.sha1(
			os.path.normcase(os.path.abspath(src)).encode("utf-8")
		).hexdigest()[:16]
		targets.append(os.path.join(base, f"{stem}.{key}.tdbuilder-restore.toe"))
		return targets

	def save_project(self, mode: str = "checkpoint") -> Result:
		"""save_td_project. ``mode="checkpoint"`` (default): below. ``mode="increment"``:
		``_save_increment`` — save unsaved work to the next free numbered file.

		Checkpoint — client-callable (D3): a dialog-proof filesystem copy of the
		last-saved .toe. Wraps the shared _snapshot_toe primitive — NEVER
		project.save(), never an inline copyfile — so it cannot raise a TD modal in
		ANY project state. Writes to <project_folder>/Backup/ (falls back to the
		restore-dir); fail-fast JSON error on failure. Does NOT set _session_saved
		(independent of the implicit restore point) and never rebinds project
		identity (no TD API call at all).

		Captures LAST-MANUAL-SAVE state only — there is no dialog-safe way to flush
		in-memory edits — so source_mtime discloses exactly how stale the copy is, and
		``edits_not_in_copy`` how many edits made here since that save it misses.
		"""
		mode = (mode or "checkpoint").strip().lower()
		if mode == "increment":
			return self._save_increment()
		if mode != "checkpoint":
			return error_result(
				f"Unknown save mode {mode!r}: use \"checkpoint\" (copy the last-saved "
				"file) or \"increment\" (save unsaved work to the next numbered file)."
			)
		try:
			src = os.path.join(td.project.folder, td.project.name)
		except Exception as e:  # noqa: BLE001
			return error_result(f"Cannot resolve the project path: {e}")
		if not os.path.exists(src):
			# Keyed on FILE EXISTENCE, never the name (matches the implicit guard):
			# nothing on disk to copy, and every save form would dialog or rebind.
			return error_result(
				"Project has never been saved to disk — save it once (Ctrl+S) first, "
				"then retry. There is nothing on disk to checkpoint."
			)
		try:
			pre_mtime = os.path.getmtime(src)  # pre-copy: the ARTIST's save time [m7]
		except OSError as e:
			return error_result(f"Cannot stat the project file: {e}")
		source_mtime = self._iso_mtime(pre_mtime)
		missing = self._edits_now()[0]

		last_err = None
		dst_used = None
		for dst in self._explicit_snapshot_targets(src):
			try:
				self._snapshot_toe(src, dst)  # dialog-proof; raises on I/O failure
				dst_used = dst
				break
			except Exception as e:  # noqa: BLE001 — try the fallback target next
				last_err = e
		if dst_used is None:
			return error_result(
				f"Checkpoint failed — could not write a snapshot to the project "
				f"Backup folder or the restore dir: {last_err}"
			)

		# D-R6: a single at-copy-time stat cannot see an EXTERNAL writer mutating src
		# mid-copy; re-stat after the copy and flag a possibly-torn snapshot. The
		# primitive stays byte-untouched — this lives entirely in the caller.
		warning = None
		try:
			if os.path.getmtime(src) != pre_mtime:
				warning = (
					"the source .toe changed on disk during the copy; the snapshot may "
					"be torn (a mix of old and new bytes). Re-run save_td_project."
				)
		except OSError:
			pass

		# Set the explicit-snapshot state atomically with clearing the dirty flag [m6]
		# (source_mtime/at_seq cannot be reconstructed later, so they persist here).
		self._last_snapshot = {
			"path": dst_used,
			"source_mtime": source_mtime,
			"at_seq": self._mutation_seq,
			"edits_not_in_copy": missing,
		}
		if warning:
			# R2: persist the torn-copy caveat PAST the one-shot response — in the
			# timeout/recovery scenario the caller never saw it, and a recovery agent
			# reading get_mutation_status.last_snapshot must not treat a possibly-torn
			# anchor as a clean rollback target.
			self._last_snapshot["warning"] = warning
		# KEEP clearing even on a torn copy: this flag tracks post-snapshot API
		# mutations, NOT snapshot quality — the quality caveat lives in
		# last_snapshot["warning"] above, and what the copy misses in
		# last_snapshot["edits_not_in_copy"].
		self._dirty_since_snapshot = False

		not_in_copy = ""
		if missing:
			not_in_copy = (f"{_count(missing, 'edit')} made with these tools since that save "
						   f"{'is' if missing == 1 else 'are'} not in it.")
		elif self._unsaved_work().sure:
			not_in_copy = "The open project has unsaved work that is not in it."
		elif self._unsaved_work().sure is None and _modified(td.project):
			not_in_copy = "What was changed by hand since that save, if anything, is not in it."
		if not_in_copy:
			not_in_copy += (" save_td_project with mode=\"increment\" saves the project as it "
							"is now.")
		data = {
			"saved": True,
			"captured": "last_saved",          # the only value — no in-memory flush
			"path": dst_used,
			"source_path": src,
			"source_mtime": source_mtime,
			"rebound": False,
			"mutation_seq": self._mutation_seq,  # receipt only, never a gate
			"message": (
				f"Checkpoint written to {dst_used} (captures the last-saved state as "
				f"of {source_mtime}). {not_in_copy}".rstrip()
			),
			"edits_not_in_copy": missing,
		}
		if not_in_copy:
			data["not_in_copy"] = not_in_copy
		if warning:
			data["warning"] = warning
		return success_result(data)

	def _save_increment(self) -> Result:
		"""save_td_project(mode="increment") (build-review ticket 08).

		Saves the open project, unsaved work included, to the next free numbered file
		beside it, and the project moves to that file (owner ruling: intended). Only a
		save that cannot raise a dialog is attempted: an explicit path that does not
		exist, with the next number up free too. Refuses an untitled project, a folder that
		is missing or cannot be written, a target that exists, and a stored value that
		cannot be saved (``_look_before_save``, whose other checks only warn). The viewers
		of captures still going on are taken out first, so they are not saved. After
		saving, the file really written is read back from project.name/project.folder;
		if it is not on disk, the save failed.
		"""
		try:
			folder = td.project.folder
			name = td.project.name
		except Exception as e:  # noqa: BLE001
			return error_result(f"Cannot resolve the project path: {e}")
		if not folder or not os.path.isdir(folder):
			return error_result(
				f"The project folder {folder!r} does not exist, so there is nowhere to "
				"save beside it. Nothing was saved."
			)
		src = os.path.join(folder, name)
		if not os.path.isfile(src):
			return error_result(
				"The project has never been saved to disk (untitled), so it has no "
				"name or folder to number from, and saving it would open a dialog. Ask "
				"the user to save it once (Ctrl+S), then retry. Nothing was saved."
			)
		base, _n = _split_numbered(name)
		if base is None:
			return error_result(
				f"The project file {name!r} is not a .toe, so it cannot be numbered. "
				"Nothing was saved."
			)
		try:
			target = _next_numbered_path(folder, base)
		except OSError as e:
			return error_result(f"Cannot list the project folder: {e}. Nothing was saved.")
		if os.path.exists(target):
			return error_result(
				f"{target} already exists; saving onto it could open TouchDesigner's "
				"overwrite dialog. Nothing was saved."
			)
		reason = _cannot_write_in(folder)
		if reason:
			return error_result(
				f"No file can be made in the project folder {folder} ({reason}). Nothing was "
				"saved. Ask the user to save the project to another folder (File > Save As), "
				"then retry."
			)

		look = _look_before_save(_SAVE_CHECK_SECONDS)
		if look.refusal:
			return error_result(look.refusal)
		temp_viewers.remove_all()

		def same(a, b):
			return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

		unnumbered = os.path.join(folder, f"{base}.toe")
		before = _file_state(unnumbered)
		file_before = _saved_file()
		pref = {}
		try:
			returned = _save_to_new_file(target, pref)
		except Exception as e:  # noqa: BLE001
			return error_result(f"The save to {target} failed: {e}" + self._save_aftermath(pref))
		try:
			now_folder, now_name = td.project.folder, td.project.name
		except Exception as e:  # noqa: BLE001
			return error_result(
				f"Asked TouchDesigner to save to {target}, but the project path cannot be "
				f"read back to confirm it: {e}" + self._save_aftermath(pref)
			)
		written = os.path.join(now_folder, now_name)
		moved = not same(written, src)
		if not moved or not os.path.isfile(written):
			return error_result(
				f"The save failed: asked for {target}, and TouchDesigner reports the "
				f"project as {written}, which is "
				+ ("still the old file" if not moved else "not on disk")
				+ f" (save returned {returned!r}). Nothing new was written."
				+ self._save_aftermath(pref)
			)

		# Measured on 2025.33550 and 2025.33070: every numbered save also writes
		# <base>.toe (creates it if absent), whatever the preference. Reported, not undone
		# (owner's decision on ticket 15).
		after = _file_state(unnumbered)
		unnumbered_rewritten = bool(after[0] and after != before and not same(unnumbered, written))
		landed = same(written, target)

		mtime = self._iso_mtime(os.path.getmtime(written))
		self._last_snapshot = {
			"path": written,
			"source_mtime": mtime,
			"at_seq": self._mutation_seq,
			"captured": "in_memory",
		}
		self._dirty_since_snapshot = False
		if _saved_anew(returned, file_before):
			self._remember_saved()

		message = f"Saved to {written}; the open project is now that file."
		if not landed:
			message += f" Asked for {target}; TouchDesigner wrote {written} instead."
		if unnumbered_rewritten:
			message += (f" TouchDesigner also {'rewrote' if before[0] else 'made'} {unnumbered}"
						" with this save.")
		message += self._save_aftermath(pref)
		data = {
			"saved": True,
			"mode": "increment",
			"captured": "in_memory",
			"path": written,
			"asked_path": target,
			"landed_as_asked": landed,
			"previous_path": src,
			"rebound": True,
			"unnumbered_path": unnumbered,
			"unnumbered_existed": before[0],
			"unnumbered_rewritten": unnumbered_rewritten,
			"increment_preference": pref,
			"warnings": look.warnings + look.unsure,
			"checks_complete": not look.unsure,
			"mutation_seq": self._mutation_seq,
			"message": message,
		}
		return success_result(data)

	@staticmethod
	def _save_aftermath(pref: dict) -> str:
		"""The Increment Filename preference, in words, when it could not be put back
		(success or failure answer); "" otherwise."""
		out = ""
		if pref.get("switched_off") and pref.get("restored") is False:
			out += (f" TouchDesigner's Increment Filename preference could not be set back to "
					f"{pref.get('before')!r} ({pref.get('restore_error') or 'it reads differently'}): "
					"it is 0 now. Set it back in Edit > Preferences > General.")
		return out

	def get_mutation_status(self, script_id=None) -> Result:
		"""Post-timeout reconciliation surface (D3). AUTHENTICATED — deliberately NOT
		folded into the tokenless get_td_info. last_snapshot backs the explicit
		checkpoint; restore_point exposes the implicit PR #21 target + its staleness
		fields (M1). A client polls this after a timeout to learn what committed.

		``last_script`` names the newest script that ran, without its output, and
		``kept_script_ids`` lists the kept ones, newest first. With ``script_id``
		(an id, or "last") the answer also has ``script``: that script's kept result
		and printed output, or None with a ``script_note`` saying what is kept."""
		data = {
			"last_committed_seq": self._mutation_seq,
			"last_mutation": self._last_mutation,
			"api_dirty_since_snapshot": self._dirty_since_snapshot,
			"last_snapshot": self._last_snapshot,
			"restore_point": self._restore_point_extended(),
		}
		newest = next(reversed(self._script_results.values()), None)
		data["last_script"] = self._script_summary(newest) if newest else None
		data["kept_script_ids"] = list(reversed(self._script_results))
		if isinstance(script_id, (list, tuple)):
			script_id = script_id[0] if script_id else None
		if script_id not in (None, ""):
			script_id = str(script_id)
			record = newest if script_id == "last" else self._script_results.get(script_id)
			data["script"] = dict(record) if record else None
			if record is None:
				data["script_note"] = self._no_script_note(script_id)
		return success_result(data)

	def _script_key(self, script_id) -> str:
		"""The id a script is kept under: the client's when it is a short plain
		token, else one made here. "last" means the newest, so it is never an id."""
		if (
			isinstance(script_id, str)
			and script_id != "last"
			and _SCRIPT_ID_RE.fullmatch(script_id)
		):
			return script_id
		self._script_counter += 1
		return f"td{self._script_counter}"

	def _keep_script_result(
		self, script_id, script: str, started: str, seconds: float, outcome: str,
		result=None, stdout: str = "", stderr: str = "", error: Optional[str] = None,
	) -> None:
		"""Keep what a script that RAN gave back, so a client whose wait ended
		first collects it instead of running the script again. Each field has a cap
		(SCRIPT_FIELD_CAPS); over it, the start and the end are kept and ``cut`` says
		how much there was. Never raises: the script's own answer comes first."""
		try:
			record = {
				"id": self._script_key(script_id),
				"script_head": " ".join(script.split())[:_SCRIPT_HEAD_CHARS],
				"started": started,
				"finished": self._now_iso(),
				"seconds": round(seconds, 3),
				"outcome": outcome,
				"mutation_seq": self._mutation_seq,
			}
			cut = {}
			as_text = None
			if result is not None:
				try:
					as_text = json.dumps(result, default=str)
				except Exception:
					as_text = repr(result)
			texts = {"result": as_text, "stdout": stdout or "", "stderr": stderr or "", "error": error}
			for name, text in texts.items():
				record[name + "_chars"] = len(text) if text else 0
			kept = {"result": result, "stdout": stdout or "", "stderr": stderr or "", "error": error}
			for name, text in texts.items():
				if not text:
					continue
				shown, total = cut_middle(text, SCRIPT_FIELD_CAPS[name])
				if total is not None:
					cut[name] = {"kept": SCRIPT_FIELD_CAPS[name], "of": total}
					kept[name] = shown
			if cut:
				record["cut"] = cut
			record.update(kept)
			self._script_results.pop(record["id"], None)
			self._script_results[record["id"]] = record
			while len(self._script_results) > SCRIPT_RESULTS_KEPT:
				self._script_results.popitem(last=False)
		except Exception as keep_error:
			log_message(f"Could not keep the script result: {keep_error}", LogLevel.WARNING)

	@staticmethod
	def _script_summary(record: dict) -> dict:
		"""A kept script without its output: enough to recognise it."""
		return {k: v for k, v in record.items() if k not in _SCRIPT_PAYLOAD_FIELDS}

	def _no_script_note(self, script_id: str) -> str:
		ids = list(reversed(self._script_results))
		if not ids:
			return (
				"No script has run since this webserver component started, so there is no "
				"result to collect. If a script call timed out, it never reached TouchDesigner."
			)
		return (
			f"No result is kept under id '{script_id}'. Kept ids, newest first: "
			f"{', '.join(ids)}. A script that ran is kept until {SCRIPT_RESULTS_KEPT} newer "
			"ones have run or TouchDesigner restarts; if neither happened, this one never "
			'reached TouchDesigner. script_id="last" gives the newest.'
		)

	def get_td_python_classes(self, mode: str = "full") -> Result:
		"""Get list of Python classes and modules available in TouchDesigner.

		B25 — mode parameter controls response size:
		  "full"    (default): every class with full docstring (~50k tokens, current behavior)
		  "summary": category counts only (~150 tokens)
		  "names":   sorted name list, no descriptions (~1-2k tokens)
		"""
		mode = (mode or "full").strip().lower()

		if mode == "summary":
			categories = {
				"baseClasses": 0,    # Non-op classes (Color, Vector, Position, ...)
				"opSubclasses": 0,   # CHOP/TOP/SOP/MAT/DAT/COMP/POP families
				"singletons": 0,     # Module-level singletons (app, project, ui, ...)
				"exceptions": 0,     # Exception subclasses
			}
			op_suffixes = ("CHOP", "TOP", "SOP", "MAT", "DAT", "COMP", "POP")
			for name, obj in inspect.getmembers(td):
				if name.startswith("_"):
					continue
				try:
					if inspect.isclass(obj) and issubclass(obj, BaseException):
						categories["exceptions"] += 1
					elif inspect.isclass(obj) and any(name.endswith(s) for s in op_suffixes):
						categories["opSubclasses"] += 1
					elif inspect.isclass(obj):
						categories["baseClasses"] += 1
					else:
						categories["singletons"] += 1
				except Exception:
					categories["singletons"] += 1
			return success_result({
				"mode": "summary",
				"categories": categories,
				"total": sum(categories.values()),
			})

		if mode == "names":
			names = sorted(
				name for name in dir(td) if not name.startswith("_")
			)
			return success_result({
				"mode": "names",
				"names": names,
				"total": len(names),
			})

		# Default: full — preserves existing response shape.
		classes = []
		for name, obj in inspect.getmembers(td):
			if name.startswith("_"):
				continue
			description = inspect.getdoc(obj) or ""
			classes.append({"name": name, "description": description})
		return success_result({"mode": "full", "classes": classes})

	def get_td_python_class_details(self, class_name: str, mode: str = "own") -> Result:
		"""Get detailed information about a specific Python class or module.

		``mode`` (follows ``get_td_python_classes``'s summary/names/full):
		  "own" (default): the members the class defines itself, with
		    descriptions, plus ``inherits`` (its MRO, nearest first) and a line
		    saying how to get the rest. One operator class can inherit another
		    operator's class (pointfileinTOP -> moviefileinTOP -> TOP -> OP), so
		    the chain is the real MRO, never a fixed depth.
		  "chain": every member, names only, grouped under the class that
		    defines it (an override is listed under the most derived definer).
		  "full": every member with its description, inherited ones included
		    (the old answer; about 80 KB for containerCOMP).
		A module or other non-class object has no chain: all its members are
		its own. A live object (no class, module or function: ``ui``, ``project``) is
		listed without being read, in every mode.
		"""
		mode = (mode or "own").strip().lower()
		if mode not in ("own", "chain", "full"):
			return error_result(
				f"Invalid mode {mode!r}; use 'own' (default: the class's own members "
				"and its chain), 'chain' (every member by defining class, names "
				"only) or 'full' (every member with its description)."
			)

		obj = None
		if hasattr(td, class_name):
			obj = getattr(td, class_name)
			log_message(f"Found {class_name} in td module", LogLevel.DEBUG)
		else:
			# Names scripts have from tdutils.TDDefinitions (ParMode, PaneType, ...).
			definitions = _tdutils_definition_names()
			if class_name in definitions:
				obj = definitions[class_name]
			else:
				log_message(f"Class not found: {class_name}", LogLevel.WARNING)
				return error_result(f"Class or module not found: {class_name}")

		# The real MRO, nearest first, without `object`. Non-classes have none.
		mro = []
		if inspect.isclass(obj):
			try:
				mro = [c for c in inspect.getmro(obj) if c is not object]
			except Exception:
				mro = [obj]

		def defined_in(name: str) -> str:
			for cls in mro:
				try:
					if name in vars(cls):
						return cls.__name__
				except TypeError:
					continue
			return class_name

		methods = []
		properties = []
		groups = {c.__name__: {"methods": [], "properties": []} for c in mro}
		groups.setdefault(class_name, {"methods": [], "properties": []})

		live = not (inspect.isclass(obj) or inspect.ismodule(obj) or inspect.isroutine(obj))
		for name, member in (_listed_members(obj) if live else inspect.getmembers(obj)):
			if name.startswith("_"):
				continue

			try:
				is_method = (
					inspect.isfunction(member)
					or inspect.ismethod(member)
					or inspect.ismethoddescriptor(member)
				)
				owner = defined_in(name)
				groups.setdefault(owner, {"methods": [], "properties": []})[
					"methods" if is_method else "properties"
				].append(name)
				if mode == "chain" or (mode == "own" and owner != class_name):
					continue
				info = {"name": name,
						"type": "unknown" if member is _UNREAD else type(member).__name__}
				plain, value = (False, None) if is_method or live else _plain_value(member)
				if plain:
					info["value"] = value
				else:
					info["description"] = "" if member is _UNREAD else _own_description(member)
				if is_method:
					methods.append(info)
				else:
					properties.append(info)
			except Exception as e:
				log_message(
					f"Error processing member {name}: {str(e)}", LogLevel.WARNING
				)

		if inspect.isclass(obj):
			type_info = inspect.classify_class_attrs(obj)[0].kind
		else:
			type_info = type(obj).__name__

		inherits = [c.__name__ for c in mro[1:]]
		class_details = {
			"name": class_name,
			"type": type_info,
			"mode": mode,
			"description": inspect.getdoc(obj) or "",
			"inherits": inherits,
		}
		if live:
			class_details["more"] = (
				f"`{class_name}` is a live object, not a class: its members are listed and "
				"not read, so no value is shown. Read the one you need with "
				f"execute_python_script (`result = {class_name}.<member>`)."
			)
		# An Enum's members are what a caller needs (ParMode.CONSTANT, ...).
		try:
			if inspect.isclass(obj) and issubclass(obj, enum.Enum):
				class_details["enum_members"] = [m.name for m in obj]
		except Exception:
			pass
		if mode == "chain":
			class_details["members_by_class"] = [
				{"class": cls, **members} for cls, members in groups.items()
				if members["methods"] or members["properties"] or cls == class_name
			]
			return success_result(class_details)

		class_details["methods"] = methods
		class_details["properties"] = properties
		if mode == "own":
			inherited = sum(
				len(m["methods"]) + len(m["properties"])
				for cls, m in groups.items() if cls != class_name
			)
			class_details["inherited_count"] = inherited
			if inherited:
				class_details["more"] = (
					f"{inherited} inherited members not shown (from "
					f"{' -> '.join(inherits)}). get_td_class_details("
					f"class_name='{class_name}', mode='chain') lists them by name under "
					f"the class that defines each; mode='full' adds every description; "
					f"or ask for a base class by name, e.g. class_name='{inherits[0]}'."
				)
		return success_result(class_details)

	def get_module_help(
		self, module_name: str, mode: str = "summary", loaded_only: bool = False
	) -> Result:
		"""Get Python help() output for a module or class. ``loaded_only`` (read-only mode,
		ticket 196): only of modules that are loaded and what stands in them, so that no
		code of a module runs and no live object (``td.ui``) is read.

		W6.2 (B35) — `mode` controls response size:
		  "summary" (default): short overview — type, first-line docstring,
		    public attribute list (first 20). ~1-3 KB.
		  "full": complete pydoc.render_doc() text. NO cap — the caller has
		    explicitly opted in. Note: `target='td'` produces ~35 MB; narrow
		    to e.g. 'td.OP' for a sane size.

		Default was changed from full to summary because `pydoc.render_doc(td)`
		measured 34,988,767 chars (~35 MB) in live probe — far beyond any
		reasonable MCP response budget.
		"""

		if loaded_only:
			target = self._loaded_help_target(module_name)
			if target is None:
				return error_result(
					f"No help for {module_name}: in read-only mode help is given for modules that "
					"are loaded and for what stands in them (json, td, td.OP), and this one is "
					"not loaded, or not there, or reached through a live object.")
		else:
			failed = []
			target = self._resolve_help_target(module_name, failed)
			if target is None:
				log_message(f"Module not found: {module_name}", LogLevel.WARNING)
				return error_result(f"Module not found: {module_name}" + (
					f" (it ended with {failed[0]} while it was loaded)" if failed else ""))

		try:
			mode_norm = (mode or "summary").strip().lower()
			if mode_norm == "summary":
				attrs = sorted([a for a in dir(target) if not a.startswith("_")])
				raw_doc = (getattr(target, "__doc__", "") or "").strip()
				first_line = raw_doc.split("\n", 1)[0] if raw_doc else ""
				lines = [
					f"Help summary for {module_name}",
					"",
					f"  Type: {type(target).__name__}",
				]
				if first_line:
					lines.append(f"  Docstring: {first_line}")
				attr_preview = ", ".join(attrs[:20])
				suffix = "..." if len(attrs) > 20 else ""
				lines.append(
					f"  Public attributes ({len(attrs)}): {attr_preview}{suffix}"
				)
				lines.append("")
				lines.append(
					f"  For full text, call with mode='full' AND a narrower target"
				)
				lines.append(
					f"  (e.g. '{module_name}.OP' or '{module_name}.CHOP')."
				)
				help_text = "\n".join(lines)
			elif mode_norm == "full":
				# No cap — caller has explicitly opted in. A text (td.ui.clipboard) is
				# documented by its type: pydoc would look for a module of that name, and
				# say the text in its error.
				help_text = self._normalize_help_text(
					pydoc.render_doc(str if isinstance(target, str) else target))
			else:
				return error_result(
					f"Invalid mode {mode!r}; must be 'summary' or 'full'"
				)
		except Exception as exc:  # noqa: BLE001
			log_message(
				f"Error generating help for {module_name}: {str(exc)}",
				LogLevel.ERROR,
			)
			return error_result(
				f"Failed to get help for {module_name}: {str(exc)}",
			)

		log_message(
			f"Retrieved help for {module_name} (mode={mode_norm}, {len(help_text)} chars)",
			LogLevel.DEBUG,
		)
		return success_result(
			{
				"moduleName": module_name,
				"mode": mode_norm,
				"helpText": help_text,
			}
		)

	def get_node(self, node_path: str) -> Result:
		"""Alias for get_node_detail for backwards compatibility"""
		return self.get_node_detail(node_path)

	def get_node_detail(
		self,
		node_path: str,
		pattern: Optional[str] = None,
		limit: Optional[int] = None,
		offset: int = 0,
	) -> Result:
		"""A node and its parameters (ticket 12, MCP API 1.11.0: ``pattern`` keeps
		matching names, ``offset``/``limit`` page them in whole entries; the answer
		counts them and gives ``nextOffset`` while more follow)."""

		node = td.op(node_path)

		if node is None or not node.valid:
			return error_result(f"Node not found at path: {node_path}")

		patterns = [p for p in re.split(r"[\s,]+", pattern or "") if p]
		node_info = self._get_node_summary(node, patterns, limit, offset)
		return success_result(node_info)

	def get_node_errors(self, node_path: str, recurse: bool = True) -> Result:
		"""The errors and warnings at ``node_path``, and below it with ``recurse``.

		A view over ``utils.td_errors.collect`` (ticket 61), which reads them. Asked for
		a path, this tool answers for all of it, TouchDesigner's own /ui and /sys
		included when the path holds them. ``errors`` lists GLSL compile failures first
		(TouchDesigner reports them as warnings, and for a GLSL COMP not at all; they are
		errors here so they cannot be missed), then Engine COMPs, failed Python callbacks
		and the entries of errors(); ``warnings`` holds the rest of warnings().
		"""

		node = td.op(node_path)

		if node is None or not node.valid:
			return error_result(f"Node not found at path: {node_path}")

		collected = collect_findings(node, td, recurse=recurse, include_interface=True)
		for source, why in collected["unread"].items():
			log_message(
				f"Error getting {source} from node {node_path}: {why}",
				LogLevel.WARNING,
			)

		def at(finding: dict) -> dict:
			return {"nodePath": finding["path"], "nodeName": finding["name"],
					"opType": finding["op_type"]}

		# A warning that names an operator which is gone is put at the node asked for.
		asked = {"nodePath": node.path, "nodeName": node.name, "opType": node.OPType}

		by_kind: dict[str, list[dict[str, Any]]] = {kind: [] for kind in FINDING_KINDS}
		for f in collected["findings"]:
			if f["kind"] == "error":
				entry = {**at(f), "message": f["message"]}
			elif f["kind"] == "warning":
				entry = {**(at(f) if f["found"] else asked), "message": f["message"],
						 "severity": "warning"}
			elif f["kind"] == "glsl_compile":
				entry = {**(at(f) if f["found"] else asked),
						 "message": glsl_failure_text(f["message"]),
						 "severity": "error", "isGlslCompileFailure": True}
			elif f["kind"] == "glsl_info":
				entry = {**at(f), "message": glsl_failure_text(f["message"]),
						 "severity": "error", "isGlslCompileFailure": True}
			elif f["kind"] == "engine":
				entry = {**at(f), "message": f["message"], "severity": "error"}
			else:  # a failed Python callback
				entry = {**at(f), "dockedTo": f["docked_to"], "message": script_error_text(f),
						 "severity": "error", "isCallbackError": True}
			by_kind[f["kind"]].append(entry)

		glsl_failures = by_kind["glsl_compile"] + by_kind["glsl_info"]
		errors_out = (glsl_failures + by_kind["engine"] + by_kind["script"]
					  + by_kind["error"])
		warnings_list = by_kind["warning"]
		data = {
			"nodePath": node.path,
			"nodeName": node.name,
			"opType": node.OPType,
			"errorCount": len(errors_out),
			"hasErrors": bool(errors_out),
			"errors": errors_out,
			"warningCount": len(warnings_list),
			"hasWarnings": bool(warnings_list),
			"warnings": warnings_list,
			"glslCompileFailureCount": len(glsl_failures),
		}
		# GLSL COMPs whose shader was not checked: they are not clean.
		if collected["glsl_unread"]:
			data["glslNotChecked"] = collected["glsl_unread"]
			data["glslNote"] = glsl_unread_note(collected["glsl_unread"])
		# Engine COMPs: the loaded component runs in another process, so the errors of
		# its operators are not visible here; the answer says so.
		if collected["engine_comps"]:
			data["engineComps"] = collected["engine_comps"]
			data["engineNote"] = ENGINE_BLIND_NOTE
		# Ticket 227 (MCP API 1.25.0): where cooking is off, all of this is of the last cook.
		if collected["cooking_off"]:
			data["cookingOff"] = collected["cooking_off"]
			data["cookingOffNote"] = COOKING_OFF_NOTE
		return success_result(data)

	def get_nodes(
		self,
		parent_path: str,
		pattern: Optional[str] = None,
		include_properties: bool = False,
		limit: Optional[int] = None,
		op_type: Optional[str] = None,
		family: Optional[str] = None,
	) -> Result:
		"""Get nodes under the specified parent path, optionally filtered by pattern

		Args:
		    parent_path: Path to the parent node
		    pattern: Pattern to filter nodes by name (e.g. "text*" for all nodes starting with "text")
		    include_properties: Whether to include full node properties (default False for better performance)
		    limit: Max children to return. Defaults to 200 server-side when None; the
		        response is sliced to this many and flagged truncated when the parent has
		        more children. Counts (totalCount/returnedCount/truncated) are ALWAYS emitted.
		        Non-positive values are treated as absent (a negative slice would silently
		        drop children from the end).

		Returns:
		    Result: Success with list of nodes or error
		"""

		parent_node = td.op(parent_path)
		if parent_node is None or not parent_node.valid:
			return error_result(f"Parent node not found at path: {parent_path}")

		if pattern:
			log_message(
				f"Calling parent_node.findChildren(name='{pattern}')",
				LogLevel.DEBUG,
			)
			nodes = parent_node.findChildren(name=pattern)
		else:
			log_message("Calling parent_node.findChildren(depth=1)", LogLevel.DEBUG)
			nodes = parent_node.findChildren(depth=1)

		# Ticket 48 (MCP API 1.12.0): keep one operator type and/or one family of
		# the nodes listed above (direct children; with a pattern, the tree below).
		wanted = None
		if op_type or family:
			wanted = _node_filter(op_type, family, nodes)
			if "error" in wanted:
				return error_result(wanted["error"], {"filter": {"type": op_type, "family": family}})
			nodes = [n for n in nodes if _passes(n, wanted)]

		# Server-side default cap so a runaway child count still produces a loud,
		# self-describing truncation flag instead of an unbounded response.
		# Non-positive limits fall back to the default rather than negative-slicing.
		# Only the nodes shown are summarised (each gives exactly one entry).
		effective_limit = limit if limit is not None and limit > 0 else 200
		total = len(nodes)
		summary = self._get_node_summary if include_properties else self._get_node_summary_light
		shown = [summary(node) for node in nodes[:effective_limit]]
		data = {
			"nodes": shown,
			"totalCount": total,
			"returnedCount": len(shown),
			"truncated": total > len(shown),
		}
		if wanted is not None:
			# Only with a filter.
			data["filter"] = {"type": wanted["type"], "family": wanted["family"]}
			data["leftOut"] = total - len(shown)
		return success_result(data)

	def create_node(
		self,
		parent_path: str,
		node_type: str,
		node_name: Optional[str] = None,
		parameters: Optional[dict[str, Any]] = None,
		node_x: Optional[int] = None,
		node_y: Optional[int] = None,
		menu_hints=None,
		menu_raw=None,
	) -> Result:
		"""Create a new node under the specified parent path.

		``node_x``/``node_y`` (whole numbers, optional) place it at creation, with its
		docked children, through the shared ``place``; a missing one keeps the node's
		own coordinate. The answer always carries the node's position read back
		(``nodeX``/``nodeY``) and whether it was placed.

		``menu_hints`` and ``menu_raw`` are what the call knows about the menu values in
		``parameters`` (see ``_MenuWrites``); both are optional.
		"""

		coords = {}
		for label, value in (("nodeX", node_x), ("nodeY", node_y)):
			if value is None:
				continue
			whole = _whole_number(value)
			if whole is None:
				return error_result(
					f"{label} must be a whole number (network-editor units), got {value!r}. "
					"Nothing was created."
				)
			if not -2**31 <= whole < 2**31:
				return error_result(
					f"{label} must be from -2147483648 to 2147483647, got {value!r}: "
					"TouchDesigner holds no other. Nothing was created."
				)
			coords[label] = whole

		self._ensure_restore_point_tracked()
		parent_node, refused = _node_to_edit(parent_path)
		if refused is not None:
			return refused
		if parent_node is None:
			return error_result(
				f"Parent node not found at path: {parent_path}",
			)

		refused = _bridge_refusal(getattr(parent_node, "path", parent_path), "creating nodes in")
		if refused is not None:
			return refused

		# Ticket 10 ("refuse and tell"): a name that is taken creates nothing, whatever
		# the type there. TouchDesigner's create() would add a number (noise1 ->
		# noise2), so a retry after a timeout made a second node.
		if node_name is not None:
			# Ticket 68: a name a node cannot have is refused here, with its legal
			# form, instead of by TouchDesigner's "Illegal node name specified".
			legal = _legal_form(node_name)
			if legal is not None:
				return self._name_not_legal(node_name, legal, _child_named(parent_node, legal))
			taken = _child_named(parent_node, node_name)
			if taken is not None:
				return self._name_taken(taken, node_name)

		# One undo step: the node, its parameters and its position (utils/undo.py).
		parent_shown = str(getattr(parent_node, "path", parent_path)).rstrip("/")
		undo_target = (
			f"{parent_shown}/{node_name}" if node_name else f"{node_type} in {parent_shown or '/'}"
		)
		with undo_steps.step(td.ui, "create_td_node", undo_target) as undo_report:
			# B15 — when no name is supplied, use 1-arg create() so TD auto-names
			# (math1, math2, ...). Passing node_name=None to the 2-arg form produces
			# a node literally named "None".
			if node_name is None:
				new_node = parent_node.create(node_type)
			else:
				new_node = parent_node.create(node_type, node_name)

			if new_node is None or not new_node.valid:
				return error_result(
					f"Failed to create node of type {node_type} under {parent_path}"
				)

			# From here on the node is there: whatever fails, the answer names it.
			param_report = None
			glsl_receipt = None
			raised = None
			try:
				if parameters is not None:
					# Every name not set is reported with its reason, never only logged.
					menus = _MenuWrites(menu_hints, menu_raw)
					set_names, failed, differs = self._write_properties(new_node, parameters, menus)
					param_report = {"set": set_names, "failed": failed, "readBackDiffers": differs,
									# Ticket 09 (MCP API 1.11.0): the same read-back count
									# as update_td_node_parameters.
									"readBackChecked": len(set_names),
									# Ticket 108 (MCP API 1.17.0): the same menu report.
									**menus.report()}
					# The same GLSL compile receipt as update_td_node_parameters.
					if set_names and isinstance(parameters, dict):
						glsl_receipt = _run_glsl_receipt(new_node, parameters)

				if coords:
					place(
						new_node,
						coords.get("nodeX", new_node.nodeX),
						coords.get("nodeY", new_node.nodeY),
					)
			except Exception as e:  # noqa: BLE001 - answered below, when the undo step is closed
				raised = e

		if raised is None:
			try:
				result = self._created_answer(new_node, param_report, glsl_receipt, undo_report,
											  placed=bool(coords), name_checked=node_name is not None)
			except Exception as e:  # noqa: BLE001 - made, and cannot be read back
				raised = e
		if raised is not None:
			return self._made_then_failed(new_node, f"{parent_shown}/{node_name or '?'}", raised,
										  param_report, undo_report)
		return self._done_edit(
			result, "create_td_node", new_node.path, new_node, parent_node,
			script_watch.dead_after_writing(new_node, (param_report or {}).get("set") or ()))

	def _created_answer(self, new_node, param_report, glsl_receipt, undo_report,
						placed: bool, name_checked: bool) -> dict:
		"""What create_td_node answers: the node as it is now."""
		node_info = self._get_node_summary(new_node)
		# W6.3 (B36) — surface path/name/type at top-level data so existing
		# clients (td_live_client.py:436-438 reads data['path']) get a useful
		# string instead of falling back to 'unknown'. Keep `result` nested for
		# any caller already reading the full node summary there.
		result = {
			"path": new_node.path,
			"name": new_node.name,
			"type": new_node.OPType,
			"result": node_info,
			# Read back from the node, never echoed from the request.
			"nodeX": new_node.nodeX,
			"nodeY": new_node.nodeY,
			"placed": placed,
			# Ticket 337 (MCP API 1.28.0): where its docked DATs lie, the one a person
			# edits first; read back too.
			"dockedPlaces": _docked_places(new_node),
			# Since MCP API 1.10.0 a taken name is refused before create(), so a name
			# that differs from the one asked was changed for its characters only.
			"nameChecked": name_checked,
		}
		if param_report is not None:
			result["parameters"] = param_report
		if glsl_receipt is not None:
			result["glslStatus"] = glsl_receipt
		sidecars = _glsl_sidecar_summary(new_node)
		if sidecars is not None:
			result["glsl_sidecars"] = sidecars
		result["undo"] = undo_report
		return result

	def _made_then_failed(self, node, asked_path: str, raised, param_report, undo_report) -> Result:
		"""Ticket 194: the node was made and something after that raised. The answer names it,
		so that nobody makes it twice, and the edit is recorded like a script that failed part
		way (``_record_failed_mutation``)."""
		path = _path_now(node, asked_path)
		self._record_failed_mutation("create_td_node", path)
		op_type = str(getattr(node, "OPType", "") or type(node).__name__)
		text = (f"{path} ({op_type}) was created, but what came after it raised "
				f"{exception_words(raised)}. "
				+ ("Do not create it again: it is in the project." if getattr(node, "valid", True)
				   else "It is not there any more."))
		with contextlib.suppress(Exception):
			text += f" Its position is ({node.nodeX}, {node.nodeY})."
		if param_report is not None:
			text += f" Parameters set: {', '.join(param_report['set']) or 'none'}."
			if param_report["failed"]:
				text += " Not set: " + "; ".join(
					f"{f['name']} ({f['reason']})" for f in param_report["failed"]) + "."
		return error_result(text + undo_steps.failure_note(undo_report))

	@staticmethod
	def _name_taken(taken, node_name: str) -> Result:
		"""The refusal for a taken name: the node there, its type, path and docked
		helpers, and what to do (use it, or another name)."""
		path = str(getattr(taken, "path", ""))
		op_type = str(getattr(taken, "OPType", "") or type(taken).__name__)
		docked = []
		with contextlib.suppress(Exception):
			docked = [str(getattr(d, "name", "")) for d in (getattr(taken, "docked", None) or [])]
		helpers = f", with docked {', '.join(docked)}" if docked else ""
		return error_result(
			f"A node named `{node_name}` already exists at {path} ({op_type}{helpers}). "
			"Nothing was created. Use it (get_td_node_parameters / "
			f"update_td_node_parameters on {path}), or choose another name. If an earlier "
			"create_td_node call timed out, this may be the node it made.",
			{"existing": {"name": str(getattr(taken, "name", node_name)), "type": op_type,
						  "path": path, "docked": docked}},
		)

	@staticmethod
	def _name_not_legal(node_name: str, legal: str, taken) -> Result:
		"""The refusal for a name a node cannot have (ticket 68): the legal form, and
		the node that already carries it when there is one."""
		details = {"legalName": legal}
		if taken is None:
			then = f"Call create_td_node again with `{legal}` or another legal name."
		else:
			path = str(getattr(taken, "path", ""))
			op_type = str(getattr(taken, "OPType", "") or type(taken).__name__)
			then = (
				f"A node named `{legal}` already exists at {path} ({op_type}): use it, or "
				"call create_td_node again with another legal name."
			)
			details["existing"] = {"name": legal, "type": op_type, "path": path}
		return error_result(
			f"`{node_name}` is not a name a node can have, and TouchDesigner refuses it. "
			f"Nothing was created. With each character a node name cannot hold replaced "
			f"by `_` it is `{legal}`. {then}",
			details,
		)

	def delete_node(self, node_path: str) -> Result:
		"""Delete the node at the specified path"""

		self._ensure_restore_point_tracked()
		node, refused = _node_to_edit(node_path)
		if refused is not None:
			return refused
		if node is None:
			return error_result(f"Node not found at path: {node_path}")
		path = str(getattr(node, "path", node_path))
		refused = _bridge_refusal(path, "deleting", around=True)
		if refused is not None:
			return refused

		node_info = self._get_node_summary(node)
		container = script_watch.container_of(node)
		dead = script_watch.dead_references(td)
		with undo_steps.step(td.ui, "delete_td_node", path) as undo_report:
			node.destroy()

		# The node itself is asked, not its path: a callback can have made another node
		# there already.
		if getattr(node, "valid", True):
			log_message(f"Failed to verify node deletion: {path}", LogLevel.WARNING)
			return error_result(f"Failed to delete node: {path}")
		log_message(f"Node deleted successfully: {path}", LogLevel.DEBUG)
		data = {"deleted": True, "node": node_info, "undo": undo_report}
		noticed = script_watch.in_an_edit(container, script_watch.newly_dead(td, dead))
		if noticed:
			data["noticed"] = noticed
		return success_result(self._stamp_mutation(data, "delete_td_node", path))

	def wire_node(
		self,
		node_path: str,
		input_index=0,
		source_path: Optional[str] = None,
		output_index=0,
		action: str = "connect",
	) -> Result:
		"""Ticket 39 (MCP API 1.12.0): connect or disconnect ONE input of a node.

		``connect``: output ``output_index`` of ``source_path`` into input
		``input_index`` of ``node_path`` (a wire already there is replaced and named).
		Connectors are used on both ends, so a component as the source works (passing
		the component itself to ``connect()`` fails in TouchDesigner) and so does a
		component's own input. ``disconnect``: removes the wires into that input.
		``source_path`` may be a path or the name of a node beside ``node_path``.
		One undo step; the answer lists the node's inputs as read back afterwards.
		"""
		action = str(action or "connect").strip().lower()
		if action not in ("connect", "disconnect"):
			return error_result(
				f"action must be \"connect\" or \"disconnect\", got {action!r}. Nothing was wired.")
		indexes = {}
		for label, value in (("input_index", input_index), ("output_index", output_index)):
			whole = _whole_number(0 if value is None else value)
			if whole is None or whole < 0:
				return error_result(
					f"{label} must be a whole number, 0 or more, got {value!r}. Nothing was wired.")
			indexes[label] = whole
		i_in, i_out = indexes["input_index"], indexes["output_index"]

		self._ensure_restore_point_tracked()
		target, refused = _node_to_edit(node_path)
		if refused is not None:
			return refused
		if target is None:
			return error_result(f"Node not found at path: {node_path}. Nothing was wired.")
		target_path = str(getattr(target, "path", node_path))
		refused = _bridge_refusal(target_path, "wiring")
		if refused is not None:
			return refused
		ins = list(getattr(target, "inputConnectors", None) or [])
		if not ins:
			return error_result(f"{target_path} has no inputs. Nothing was wired.")
		if i_in >= len(ins):
			return error_result(
				f"{target_path} has no input {i_in}: it has {_count(len(ins), 'input')} "
				f"(0 to {len(ins) - 1}). Nothing was wired.")
		conn_in = ins[i_in]
		before = _wires_on(conn_in)

		if action == "disconnect":
			if not before:
				return success_result(self._wire_answer(
					target, action, i_in, None, None, False, [], None))
			raised = None
			with undo_steps.step(td.ui, "wire_td_node", f"disconnect {target_path}[{i_in}]") as undo_report:
				try:
					conn_in.disconnect()
				except Exception as e:  # noqa: BLE001 - the wire can be gone all the same
					raised = e
			if raised is not None:
				return error_result(
					f"Disconnecting input {i_in} of {target_path} raised {exception_words(raised)}. "
					+ self._input_after_a_failure(target_path, i_in, conn_in, before, undo_report,
												  same="Nothing changed"),
					{"inputs": _wired_inputs(target), "undo": undo_report})
			return self._done_edit(self._wire_answer(
				target, action, i_in, None, None, True, before, undo_report),
				"wire_td_node", target_path, target, script_watch.container_of(target))

		if not source_path:
			return error_result(
				"source_path is needed to connect (the node whose output feeds the input). "
				"Nothing was wired.")
		beside = None
		with contextlib.suppress(Exception):
			beside = target.parent()
		source, refused = _node_to_edit(source_path, beside)
		if refused is not None:
			return refused
		if source is None:
			return error_result(
				f"Source node not found: {source_path} (a path, or the name of a node beside "
				f"{target_path}). Nothing was wired.")
		source_shown = str(getattr(source, "path", source_path))
		if source is target or source_shown == target_path:
			return error_result(f"{target_path} cannot be wired into itself. Nothing was wired.")
		outs = list(getattr(source, "outputConnectors", None) or [])
		if not outs:
			return error_result(f"{source_shown} has no outputs. Nothing was wired.")
		if i_out >= len(outs):
			return error_result(
				f"{source_shown} has no output {i_out}: it has {_count(len(outs), 'output')} "
				f"(0 to {len(outs) - 1}). Nothing was wired.")
		conn_out = outs[i_out]
		src_family, dst_family = _connector_family(conn_out, source), _connector_family(conn_in, target)
		# Families are compared before TouchDesigner is asked: measured on 2025.33550,
		# a CHOP into a component whose In operator is a TOP raised there but still
		# left an (empty) undo entry. A component with no In/Out operator to read
		# reports "COMP" and is left to TouchDesigner.
		if src_family and dst_family and src_family != dst_family and "COMP" not in (
				src_family, dst_family):
			return error_result(
				f"Cannot wire output {i_out} of {source_shown} ({src_family}) into input "
				f"{i_in} of {target_path} ({dst_family}): a wire joins operators of the "
				"same family (a component's connector carries the family of its In/Out "
				"operator). Nothing was wired.",
				{"sourceFamily": src_family, "targetFamily": dst_family})
		step_target = f"{source_shown}[{i_out}] -> {target_path}[{i_in}]"
		raised = None
		with undo_steps.step(td.ui, "wire_td_node", step_target) as undo_report:
			try:
				conn_in.connect(conn_out)
			except Exception as e:  # noqa: BLE001 - TouchDesigner's own refusal
				raised = e
		if raised is not None:
			said = str(raised).split(" See help")[0].strip().rstrip(".")
			return error_result(
				f"TouchDesigner refused to connect output {i_out} of {source_shown} "
				f"({src_family or '?'}) into input {i_in} of {target_path} "
				f"({dst_family or '?'}): {said}. "
				+ self._input_after_a_failure(target_path, i_in, conn_in, before, undo_report),
				{"sourceFamily": src_family, "targetFamily": dst_family,
				 "inputs": _wired_inputs(target), "undo": undo_report})
		made = any(w["from"] == source_shown and w["output"] == i_out for w in _wires_on(conn_in))
		if not made:
			changed = ""
			if _wires_on(conn_in) != before:
				changed = " " + self._input_after_a_failure(
					target_path, i_in, conn_in, before, undo_report)
			return error_result(
				f"TouchDesigner did not make the wire from output {i_out} of {source_shown} "
				f"({src_family or '?'}) into input {i_in} of {target_path} ({dst_family or '?'}); "
				f"it raised no error. The families may not connect.{changed}",
				{"inputs": _wired_inputs(target), "undo": undo_report})
		return self._done_edit(self._wire_answer(
			target, action, i_in, source_shown, i_out, True, before, undo_report),
			"wire_td_node", target_path, target, script_watch.container_of(target))

	def _input_after_a_failure(self, target_path: str, i_in: int, connector, before: list,
							   undo_report: dict, same: str = "Nothing was wired") -> str:
		"""What the input holds after a wire edit that failed. A wire that changed all the same
		is recorded, like a script that failed part way (ticket 194)."""
		def shown(wires):
			return ", ".join(f"{w['from']} (output {w['output']})" for w in wires) or "nothing"
		now = _wires_on(connector)
		if now != before:
			self._record_failed_mutation("wire_td_node", target_path)
			return (f"The input CHANGED: input {i_in} holds {shown(now)}, before {shown(before)}."
					+ undo_steps.failure_note(undo_report))
		step = ""
		if undo_report.get("recorded"):
			step = (f" TouchDesigner still recorded an undo step "
					f"({undo_report.get('step')}); Ctrl+Z on it changes nothing here.")
		return f"{same}: input {i_in} holds {shown(now)}.{step}"

	@staticmethod
	def _wire_answer(target, action, i_in, source, i_out, changed, before, undo_report) -> dict:
		answer = {
			"action": action,
			"node": str(getattr(target, "path", "")),
			"input": i_in,
			"source": source,
			"output": i_out,
			"changed": changed,
			"replaced": before,
			# Read back from the node after the change, never echoed from the request.
			"inputs": _wired_inputs(target),
			"inputConnectorCount": len(getattr(target, "inputConnectors", None) or []),
		}
		if undo_report is not None:
			answer["undo"] = undo_report
		return answer

	def exec_node_method(
		self, node_path: str, method: str, args: list, kwargs: dict
	) -> Result:
		"""Call method on the specified node"""

		args = [] if args is None else args
		kwargs = {} if kwargs is None else kwargs
		if not isinstance(args, (list, tuple)):
			# A text would be taken letter by letter (ticket 201, F22).
			return error_result(
				"`args` must be a list of the method's arguments, e.g. [\"abc\", 1], not a "
				f"{type(args).__name__}. {method}() was not called.")
		if not isinstance(kwargs, dict):
			return error_result(
				"`kwargs` must be an object of the method's named arguments, e.g. "
				f"{{\"name\": 1}}, not a {type(kwargs).__name__}. {method}() was not called.")
		self._ensure_restore_point_tracked()
		node, refused = _node_to_edit(node_path)
		if refused is not None:
			return refused
		if node is None:
			return error_result(f"Node not found at path: {node_path}")
		path = str(getattr(node, "path", node_path))

		if not hasattr(node, method):
			return error_result(f"Method {method} not found on node {path}")
		if method in _BRIDGE_UNSAFE_METHODS:
			refused = _bridge_refusal(
				path, f"calling {method}() on", around=(method == "destroy"))
			if refused is not None:
				return refused

		method_name = method
		method = getattr(node, method)
		if not callable(method):
			return error_result(f"{method} is not a callable method")

		raised = None
		container = script_watch.container_of(node, method_name)
		dead = script_watch.dead_references(td) if method_name == "destroy" else None
		with undo_steps.step(
			td.ui, "exec_node_method", f"{path}.{method_name}()"
		) as undo_report:
			try:
				result = method(*args, **kwargs)
			except BaseException as e:  # noqa: BLE001 - SystemExit too: it would leave no answer
				raised = e
		if raised is not None:
			# The method may have changed the graph before it raised: flag the session
			# dirty (NO seq bump) so recovery state stays honest.
			self._record_failed_mutation("exec_node_method", _path_now(node, path))
			return error_result(
				f"{path}.{method_name}() raised {exception_words(raised)}"
				+ undo_steps.failure_note(undo_report))

		# Ticket 79: the method has run. Whatever reading its return value does (a
		# generator with a fault in it raises there), the edit is recorded.
		processed_result, unread = self._read_result(result)
		log_message(
			f"Method: {method_name}, args: {args}, kwargs: {kwargs}",
			LogLevel.DEBUG,
		)
		log_message(
			f"Method execution complete, result type: {type(result).__name__}",
			LogLevel.DEBUG,
		)

		path = _path_now(node, path)
		data = {"path": path, "result": processed_result}
		if unread:
			data["resultError"] = unread
		data["undo"] = undo_report
		return self._done_edit(data, "exec_node_method", path, lambda: td.op(path),
							   container, script_watch.newly_dead(td, dead))

	def exec_python_script(
		self, script: str, script_id=None, unsaved_work_is_lost=None
	) -> Result:
		"""Execute a Python script directly in TouchDesigner

		Args:
		    script (str): The Python script to execute
		    script_id: The client's id for this script. Its result and printed
		        output are kept under it (see _keep_script_result), so a client that
		        stopped waiting collects them with get_mutation_status.
		    unsaved_work_is_lost: True: a script may quit over unsaved work (ticket 195).
		        Anything else is no. It does not cover project.load (ticket 326).

		Returns:
		    Result: Success result with execution output or error result with message
		"""

		self._ensure_restore_point_tracked()

		# Script namespace rule, lowest layer first (a later layer wins on a clash):
		#   1. the public names DEFINED in `tdutils.TDDefinitions` -- TD's value types
		#      such as ParMode, PaneType, JustifyType, Bounds, ParChange. A Text DAT sees
		#      these because TD puts them in `__main__`; they are NOT attributes of `td`.
		#      Only objects whose __module__ starts with "tdutils" are taken (the module
		#      also re-exports sys/re/math/typing names). Skipped if the module is absent.
		#   2. the public names of the `td` module (what `from td import *` gives: run,
		#      the operator classes such as textDAT/glslTOP/TOP, OP, Par, ...);
		#   3. the entries below. `me` and `parent` get sentinels -- td.me / td.parent
		#      would otherwise leak in and point at the webserver component
		#      (td.parent() resolves to /mcp_webserver_base). `result` and `place` are
		#      this tool's own.

		local_vars = _tdutils_definition_names()
		_td_names = getattr(td, "__all__", None) or [
			n for n in dir(td) if not n.startswith("_")
		]
		local_vars.update({n: getattr(td, n) for n in _td_names if hasattr(td, n)})
		local_vars.update({
			# Workhorse functions
			"op":        td.op,
			"ops":       td.ops,
			"td":        td,
			"tdu":       tdu,
			# Network roots / state
			"project":   td.project,
			"root":      td.root,
			"absTime":   td.absTime,
			"app":       td.app,
			"ui":        td.ui,
			# Contextual shortcuts — exist as TD attrs; values may be unhelpful
			# in this context, but standard TD scripts reference them.
			"iop":       td.iop,
			"ipar":      td.ipar,
			"ext":       td.ext,
			"mod":       td.mod,
			# System info
			"families":  td.families,
			"monitors":  td.monitors,
			"licenses":  td.licenses,
			"sysinfo":   td.sysinfo,
			# Sentinels for misleading contextual names
			"me":        _NoContextSentinel(
				"me",
				"scripts run outside any node. Use absolute paths via op('/abs/path').",
			),
			"parent":    _NoContextSentinel(
				"parent",
				"`parent` resolves to MCP infrastructure (/mcp_webserver_base) from this context, "
				"not your project. Use op('/abs/path/to/parent') instead.",
			),
			# Output channel
			"result":    None,
			# Layout helper (module level, shared with create_node): move an op + its
			# docked children as a group.
			"place":     place,
			# Set one menu parameter through the rule the edit tools use (ticket 108).
			"set_menu":  set_menu,
		})

		# Ticket 50: only with the Follow Agent toggle on, note which operators exist
		# (the highest id) and which one place() moved last, to show the newest one
		# after the script. With it off nothing extra is read or wrapped.
		follow_on = follow_editor.switch_state(_safe_parent()) == "on"
		follow_seen = {"placed": None, "before": 0}
		if follow_on:
			follow_seen["before"] = follow_editor.max_id(_project_roots())

			def _placed(host, x, y):
				follow_seen["placed"] = host
				return place(host, x, y)

			local_vars["place"] = _placed

		stdout_capture = io.StringIO()
		stderr_capture = io.StringIO()

		# Parse once, then run the script EXACTLY once. The previous implementation
		# re-eval()'d the last source line to capture a return value, which
		# double-executed a side-effectful final statement — e.g. a script ending
		# in `op('/x').create(...)` created TWO nodes. Instead: if the last
		# top-level statement is a bare expression AND the script doesn't bind
		# `result` itself, rewrite that expression to `result = <expr>` in the AST
		# so its value is captured with no second execution.
		try:
			tree = ast.parse(script, mode="exec")
		except SyntaxError as exec_error:
			return error_result(f"Script execution failed: {str(exec_error)}")

		# Best-effort static guard: time.sleep() runs on TD's single main thread and
		# freezes TD + the live connection for the duration with no rescue. This is a
		# deterrent, NOT a sandbox — a script can still obfuscate via getattr(time,'sleep').
		if self._script_calls_time_sleep(tree):
			return error_result(
				"time.sleep() is not allowed in execute_python_script — it runs on "
				"TouchDesigner's single main thread; sleeping there freezes TD and the "
				"live connection for the duration with no rescue. Split the delay across "
				"multiple tool calls instead."
			)

		# Same kind of guard for the save forms that can raise a dialog (owner ruling,
		# build-review ticket 08: scripts may save, never through a dialog).
		save_refusal = self._script_save_refusal(tree)
		if save_refusal:
			return error_result(save_refusal)

		# Ticket 195: closing or replacing the project throws unsaved work away.
		known = unsaved_work_is_lost is True
		held_back = unsaved_work.before_it_runs(
			tree, _is_project_save, self._unsaved_work, time.monotonic(), known)
		if held_back:
			return error_result(held_back)
		unsaved_work.follow(tree, _is_project_save)
		gate = local_vars[unsaved_work.GATE] = unsaved_work.Gate(
			td.project, known, self._unsaved_work, time.monotonic)

		def saved():
			self._remember_saved()
			gate.saved()

		_look_before_each_save(tree)
		local_vars[_LOOKED_BEFORE] = functools.partial(_looked_before, saved=saved)
		# Ticket 227: what the script does without a word from TouchDesigner is noted.
		watch = local_vars[script_watch.WATCH] = script_watch.Watch(td)
		watch.follow(tree)

		if (
			tree.body
			and isinstance(tree.body[-1], ast.Expr)
			and not self._script_assigns_result(tree)
		):
			last = tree.body[-1]
			assign = ast.Assign(
				targets=[ast.Name(id="result", ctx=ast.Store())],
				value=last.value,
			)
			ast.copy_location(assign, last)
			tree.body[-1] = assign
			ast.fix_missing_locations(tree)

		try:
			code = compile(tree, _SCRIPT_FILE, "exec")
		except SyntaxError as exec_error:
			return error_result(f"Script execution failed: {str(exec_error)}")

		started = self._now_iso()
		clock = time.perf_counter()
		with (
			contextlib.redirect_stdout(stdout_capture),
			contextlib.redirect_stderr(stderr_capture),
		):
			exec_error = None
			# The whole script is one undo step; one that fails part way leaves what
			# it did before the error as that step (utils/undo.py).
			with undo_steps.step(
				td.ui, "execute_python_script", undo_steps.script_excerpt(script)
			) as undo_report:
				watch.start()
				try:
					# Single namespace (globals IS locals) so the script behaves like real
					# module-level code: comprehensions, generator expressions, and nested
					# defs resolve free names (imports, loop vars, helpers) via the same dict
					# top-level statements write into. Side effect: scripts lose implicit
					# access to this module's own globals; td/tdu are injected into local_vars.
					exec(code, local_vars)
				except BaseException as caught:  # noqa: BLE001
					# Ticket 68: SystemExit (``raise SystemExit``, exit(), quit()) and
					# KeyboardInterrupt are not Exceptions. They left this handler,
					# so the request got no answer and the session stayed unmarked.
					# Measured on 2025.33550: sys.exit() raises nothing there.
					# TouchDesigner replaces it by a function that prints "System
					# exit requested with arguments: ..." and the script goes on.
					exec_error = caught
			# A script that left nothing to undo, and by its text only reads, is no edit.
			only_read = (undo_report.get("why") == undo_steps.WHY_NOTHING
						 and script_reads.only_reads(ast.parse(script)))
			if exec_error is not None:
				watch.close()
				# R1: the script may have mutated the graph before raising — flag
				# the session dirty (NO seq bump) before returning the error. The
				# earlier returns (parse/compile SyntaxError, time.sleep guard) fire
				# BEFORE any user code runs, so they correctly stay clean.
				self._record_failed_mutation(
					"execute_python_script", "<script>", undo_steps.script_excerpt(script),
					is_edit=not only_read)
				# Fold any output captured before the failure into the error string —
				# it is the only field guaranteed to reach the client on an error path.
				partial_stdout = stdout_capture.getvalue()
				partial_stderr = stderr_capture.getvalue()
				message = _script_error(exec_error, script, local_vars)
				message += undo_steps.failure_note(undo_report)
				if gate.loading:
					message += unsaved_work.LOADS_NOW
				self._keep_script_result(
					script_id, script, started, time.perf_counter() - clock, "error",
					stdout=partial_stdout, stderr=partial_stderr, error=message,
				)
				if partial_stdout:
					message += (
						"\n--- stdout captured before failure ---\n" + partial_stdout
					)
				if partial_stderr:
					message += (
						"\n--- stderr captured before failure ---\n" + partial_stderr
					)
				return error_result(message)

			# Ticket 79: the script has run to its end. Whatever reading its
			# ``result`` does (a generator with a fault in it raises there), the edit
			# is recorded and the output kept.
			processed_result, unread = self._read_result(local_vars.get("result"))

			stdout_val = stdout_capture.getvalue()
			stderr_val = stderr_capture.getvalue()

			data = {"result": processed_result}
			if unread:
				data["resultError"] = unread
			data.update({"stdout": stdout_val, "stderr": stderr_val, "undo": undo_report})
			if gate.loading:
				data["loading"] = True
			answer = self._stamp_mutation(data, "execute_python_script", "<script>",
										  shown=undo_steps.script_excerpt(script),
										  is_edit=not only_read)
			if gate.nothing_since_a_save():
				self._remember_saved()     # once more: the script's own Undo step is closed now
			self._keep_script_result(
				script_id, script, started, time.perf_counter() - clock, "ok",
				result=processed_result, stdout=stdout_val, stderr=stderr_val,
				error=(
					"The script ran to its end, but its result could not be read: " + unread
				) if unread else None,
			)
			# After the result is kept: a shader's compile can take its time.
			noticed = watch.report(_shader_states)
			if noticed:
				answer["noticed"] = noticed
			if follow_on:
				# Once, at the end: the operator the script created last, else the one
				# place() moved last; a script that only read moves nothing.
				answer = self._follow(answer, lambda: (
					follow_editor.newest_created(_project_roots(), follow_seen["before"])
					or follow_seen["placed"]))
			return success_result(answer)

	@staticmethod
	def _script_calls_time_sleep(tree: ast.Module) -> bool:
		"""Best-effort static detector for a ``time.sleep()`` call in a user script.

		Matches ``time.sleep(...)``, a bare ``sleep(...)``, and the names an import of the
		script gives them (``import time as t``, ``from time import sleep as x``). This is a
		static deterrent, NOT a sandbox — a script can still obfuscate the call (e.g.
		``getattr(time, 'sleep')(...)``), or wait in a loop.
		"""
		modules, functions = {"time"}, {"sleep"}
		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				modules.update(a.asname for a in node.names if a.name == "time" and a.asname)
			elif isinstance(node, ast.ImportFrom) and node.module == "time":
				functions.update(a.asname for a in node.names if a.name == "sleep" and a.asname)
		for node in ast.walk(tree):
			if not isinstance(node, ast.Call):
				continue
			func = node.func
			if (
				isinstance(func, ast.Attribute)
				and func.attr == "sleep"
				and isinstance(func.value, ast.Name)
				and func.value.id in modules
			):
				return True
			if isinstance(func, ast.Name) and func.id in functions:
				return True
		return False

	@staticmethod
	def _script_save_refusal(tree: ast.Module) -> Optional[str]:
		"""Refuse the ``project.save`` forms that can raise a TouchDesigner dialog:
		the refusal for the first one in the script, or None. The rules are
		``_ScriptSaves``'s: a save with no path, and a save whose path, written out,
		lands on a file that exists or that an earlier save of the script writes,
		read in the order the script runs."""
		return _ScriptSaves(tree).check()

	@staticmethod
	def _script_assigns_result(tree: ast.Module) -> bool:
		"""True if the script explicitly binds a top-level name ``result``.

		When it does, a trailing bare expression must NOT overwrite that value —
		the explicit ``result`` is authoritative (matches the old behavior, which
		only ran the last-line capture when ``result`` was unset). Handles plain,
		annotated, augmented, and tuple/list-unpacking assignments.
		"""
		for node in tree.body:
			if isinstance(node, ast.Assign):
				for target in node.targets:
					for sub in ast.walk(target):
						if isinstance(sub, ast.Name) and sub.id == "result":
							return True
			elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
				if isinstance(node.target, ast.Name) and node.target.id == "result":
					return True
		return False

	def _apply_property(self, par, value):
		"""Apply a property value to a Par, handling expression / constant / bind / export modes.

		W6.1 (B33) — accept dict-shape values for mode-aware parameter writes:

		  {"mode": "constant",   "val": <scalar>}     # explicit constant assignment (or "value")
		  {"mode": "expression", "expr": "<text>"}    # Python expression (e.g. "absTime.frame * 0.1")
		  {"mode": "bind",       "bindExpr": "<text>"}  # bind expression (or "expr" as alias)
		  {"mode": "export"}                          # the mode alone; the source is an Export DAT's

		Any other object is refused before the parameter is touched, with the right form
		in the reason (``_asked_write``, ticket 190). Everything that is no object passes
		through to par.val unchanged — backwards-compatible with pre-W6.1 callers.

		Round-trip-compatible with Wave 3 B23's _expressions sidecar: the read
		side emits {mode: 'expression', expr: '...', eval_error?: '...'} and
		this write side accepts the same shape (eval_error ignored on write).

		Param attributes used (verified on real TD params, 2026-05-14):
		  par.mode     — ParMode enum (CONSTANT / EXPRESSION / BIND / EXPORT)
		  par.expr     — expression text for EXPRESSION mode
		  par.bindExpr — bind-expression text for BIND mode
		  par.bindMaster — Par reference for EXPORT mode (must be a Par object)
		  par.val      — the constant/evaluated value

		Raises ValueError for unsupported modes or malformed `bindMaster`.
		TD raises its own exceptions when a param doesn't support the requested
		mode (e.g. menu-int params can't take expressions) — those propagate
		up to update_node's failed[] list, with the mode and the texts put back.

		``{"raw": value}`` (MCP API 1.17.0) is the value itself, written as it is.
		"""
		mode, member, content = _asked_write(value)
		if mode is None:
			par.val = content
			return
		before = par.mode
		texts = {name: getattr(par, name, None) for name in ("expr", "bindExpr")}
		try:
			par.mode = getattr(type(before), mode)
			if member is not None:
				setattr(par, member, content)
		except Exception as refused:
			stuck = self._put_back(par, before, texts)
			if stuck:
				raise ValueError(f"{refused} {stuck}") from refused
			raise

	@staticmethod
	def _put_back(par, mode, texts) -> str:
		"""Give a parameter back the mode and the texts it had before a write that failed.
		Writing a text can change the mode, so the mode comes last. Says in words what
		could not be put back, else ``""``."""
		try:
			for name, text in texts.items():
				if text is not None and getattr(par, name, None) != text:
					setattr(par, name, text)
			if par.mode != mode:
				par.mode = mode
			return ""
		except Exception as stuck:  # noqa: BLE001
			return f"And its mode is now {_mode_word(par)}: the one before could not be put back ({stuck})."

	def _write_properties(self, node, properties, menus=None) -> tuple:
		"""Write ``{name: value}`` onto a node's parameters (or plain attributes).

		Returns ``(updated, failed, differs)``: the names written, ``{name, reason}``
		for each one not written, and ``{name: value read back}`` for each written
		one whose value now is not the one written (a clamped number, ...).

		A plain value for a menu with a fixed list is judged first (ticket 108; the
		section "menu values" above). A listed word is written. A value whose word is
		certain is written as that word, and ``menus`` (a ``_MenuWrites``) notes it. Any
		other value is NOT written and goes into ``failed`` with the rule's message.
		"""
		menus = menus if menus is not None else _MenuWrites()
		updated, failed, differs = [], [], {}
		if not isinstance(properties, dict):
			failed.append({
				"name": "(all)",
				"reason": "parameters must be an object of name: value, got "
				f"{type(properties).__name__}",
			})
			return updated, failed, differs
		again = []
		for prop_name, prop_value in properties.items():
			self._write_property(node, prop_name, prop_value, menus, updated, failed, differs, again)
		# A menu's list can follow another parameter of the same call. What was refused is
		# judged once more, against the list as it is now that the others are written, and
		# only if it is refused again does it count as not written.
		for prop_name, prop_value in again:
			self._write_property(node, prop_name, prop_value, menus, updated, failed, differs, None)
		if again:  # in the order of the call, whenever each was decided
			order = {name: i for i, name in enumerate(properties)}
			updated.sort(key=lambda name: order.get(name, len(order)))
			failed.sort(key=lambda f: order.get(f.get("name"), len(order)))
		return updated, failed, differs

	def _write_property(self, node, prop_name, prop_value, menus, updated, failed, differs,
						again) -> None:
		"""One name of a write. ``again`` takes a refused menu value, to be judged once
		more after the other names; None when this is that second time."""
		written = prop_value
		try:
			if hasattr(node.par, prop_name):
				par = getattr(node.par, prop_name)
				if hasattr(par, "val"):
					asked = _asked_write(prop_value)[2]  # raises for an object that is none of the forms
					if isinstance(asked, str) and asked == _PASSWORD_WORDS:
						raise ValueError(
							f"`{_PASSWORD_WORDS}` stands for a password in what "
							"get_td_node_parameters gives; it is not written as a value. "
							"Nothing was changed.")
					verdict, plain, refusal = _menu_verdict(node, par, prop_name, prop_value, menus)
					if refusal is not None:
						if again is not None:
							again.append((prop_name, prop_value))
						else:
							failed.append({"name": prop_name, "reason": refusal})
						return
					if verdict is not None and verdict.kind == menu_rule.REPAIR:
						written = _with_word(prop_value, verdict.word)
					# W6.1 (B33) — _apply_property handles scalar AND
					# dict-shape {mode, expr/val/bindExpr/bindMaster} writes.
					self._apply_property(par, written)
					updated.append(prop_name)
					target = par
					if verdict is not None:
						menus.checked += 1
						if verdict.kind == menu_rule.REPAIR:
							menus.repaired[prop_name] = {
								"asked": plain, "written": verdict.word,
								"by": menu_rule.repair_reason(verdict, plain),
							}
				else:
					failed.append({"name": prop_name, "reason": "Not a settable parameter"})
					return
			elif hasattr(node, prop_name):
				prop = getattr(node, prop_name)
				if isinstance(prop_value, dict):
					raise ValueError(
						f"`{prop_name}` is no parameter but an attribute of the node, and takes a "
						"plain value, not an object. Nothing was changed.")
				if isinstance(prop, (int, float, str)):
					setattr(node, prop_name, prop_value)
					updated.append(prop_name)
					target = None
				else:
					failed.append({"name": prop_name, "reason": "Not a settable property"})
					return
			else:
				failed.append({"name": prop_name, "reason": "Property not found on node"})
				return
		except Exception as e:
			log_message(
				f"Error updating property {prop_name}: {str(e)}", LogLevel.ERROR
			)
			failed.append({"name": prop_name, "reason": str(e)})
			return
		try:
			if target is None:
				got = _plain(getattr(node, prop_name))
				same = _same_value(prop_value, got)
			else:
				# Against what was written: after a repair that is the menu's word.
				same, got = _read_back(target, written)
				if _is_password(target):
					got = _PASSWORD_WORDS
			if not same:
				differs[prop_name] = got
		except Exception as e:  # noqa: BLE001 - a read-back must not undo a write
			differs[prop_name] = f"(could not read back: {e})"

	def update_node(self, node_path: str, properties: dict[str, Any],
					menu_hints=None, menu_raw=None) -> Result:
		"""Update properties of the node at the specified path.

		``menu_hints`` and ``menu_raw`` are what the call knows about menu values (see
		``_MenuWrites``); both are optional."""

		self._ensure_restore_point_tracked()
		node, refused = _node_to_edit(node_path)
		if refused is not None:
			return refused
		if node is None:
			return error_result(f"Node not found at path: {node_path}")
		path = str(getattr(node, "path", node_path))
		refused = _bridge_refusal(path, "changing parameters on")
		if refused is None:
			refused = _cooking_off_refusal(path, properties)
		if refused is not None:
			return refused

		# One undo step: every parameter written, and the GLSL receipt's docked
		# `<name>_info` DAT when it makes one (utils/undo.py).
		renames = isinstance(properties, dict) and "name" in properties
		dead = script_watch.dead_references(td) if renames else None
		with undo_steps.step(td.ui, "update_td_node_parameters", path) as undo_report:
			menus = _MenuWrites(menu_hints, menu_raw)
			updated_properties, failed_properties, differs = self._write_properties(
				node, properties, menus
			)
			# W-A3 — if this write could have affected a shader (GLSL op, or a
			# .text / shader-source-par write on a DAT a GLSL op reads), staple the
			# compile status onto the receipt so the failure is flagged WITHOUT the
			# caller having to remember to check. Best-effort; never blocks the write.
			glsl_receipt = (
				_run_glsl_receipt(node, properties) if updated_properties else None
			)

		path = _path_now(node, path)  # `name` is an attribute this tool can write
		result = {
			"path": path,
			"updated": updated_properties,
			"failed": failed_properties,
			"message": f"Updated {len(updated_properties)} properties",
			# Read back after writing: how many were checked, and the value
			# TouchDesigner holds for each one that is not what was asked.
			"readBackChecked": len(updated_properties),
			"readBackDiffers": differs,
			# MCP API 1.17.0: the rule menu values were judged by, how many written
			# values it judged, and those written as another word than the one asked.
			**menus.report(),
			"undo": undo_report,
		}

		if updated_properties:
			log_message(
				f"Successfully updated properties: {updated_properties}",
				LogLevel.DEBUG,
			)
			if glsl_receipt is not None:
				result["glslStatus"] = glsl_receipt
			lost = script_watch.newly_dead(td, dead)
			lost += [reference for reference
					 in script_watch.dead_after_writing(node, updated_properties)
					 if reference not in lost]
			return self._done_edit(result, "update_td_node_parameters", path, node,
								   script_watch.container_of(node), lost)
		else:
			log_message(
				f"No properties were updated. Failed: {failed_properties}",
				LogLevel.WARNING,
			)
			if failed_properties:
				reasons = "; ".join(
					f"{f.get('name')}: {f.get('reason')}" for f in failed_properties
				)
				return error_result(
					f"Failed to update any properties ({reasons})",
					{"failed": failed_properties, "menuRule": menu_rule.RULE_VERSION},
				)
			else:
				return error_result("No matching properties to update")

	def _get_node_properties(self, node, pars=None):
		"""Return (params_dict, expressions_dict).

		params_dict holds scalar evaluated values (backwards-compatible with the
		previous return shape, just-the-dict).

		B23 — expressions_dict is a per-param sidecar populated only for params
		that have non-default mode (expression / bind / export) OR raised during
		par.eval(). Shape per entry:
		    {"mode": "expression", "expr": "sin(...)", "eval_error": "NameError: ..."}
		Empty when the node has no params with expressions/errors — the caller
		can omit the `_expressions` key from the response entirely.
		"""
		params_dict = {}
		expressions_dict = {}
		for par in (node.pars("*") if pars is None else pars):
			eval_error = None
			try:
				value = par.eval()
				if _is_password(par):
					params_dict[par.name] = _PASSWORD_WORDS
				else:
					# A custom parameter can hold any Python object (ticket 189).
					params_dict[par.name] = (
						value.path if isinstance(value, td.OP) else read_value(value, td)
					)
			except Exception as e:
				eval_error = str(e)
				params_dict[par.name] = f"<Error: {eval_error}>"
				log_message(
					f"Error evaluating parameter {par.name}: {eval_error}",
					LogLevel.DEBUG,
				)

			# B23 — read mode + expression; build sidecar only when non-default.
			try:
				mode_obj = getattr(par, "mode", None)
				mode_name = getattr(mode_obj, "name", None) if mode_obj is not None else None
				expr = getattr(par, "expr", "") or ""
				is_non_default_mode = mode_name is not None and mode_name != "CONSTANT"
				if is_non_default_mode or eval_error:
					entry = {}
					if mode_name:
						entry["mode"] = mode_name.lower()
					if expr:
						entry["expr"] = expr
					# Ticket 12: what drives a bound or exported parameter.
					entry.update(_driven_by(par, mode_name))
					if eval_error:
						entry["eval_error"] = eval_error
					if entry:
						expressions_dict[par.name] = entry
			except Exception as e:
				# Sidecar is best-effort — never let it break the main response.
				log_message(
					f"B23 sidecar build failed for {par.name}: {e}",
					LogLevel.DEBUG,
				)

		return params_dict, expressions_dict

	def _get_node_summary_light(self, node) -> dict:
		"""Get lightweight information about a node (without properties for better performance)"""
		try:
			node_info = {
				"id": node.id,
				"name": node.name,
				"path": node.path,
				"opType": node.OPType,
				"properties": {},  # Empty properties for lightweight response
			}
			inputs = _wired_inputs(node)
			if inputs:
				node_info["inputs"] = inputs

			return node_info
		except Exception as e:
			log_message(
				f"Error collecting node information: {str(e)}", LogLevel.WARNING
			)
			return {"name": node.name if hasattr(node, "name") else "unknown"}

	def _get_node_summary(self, node, patterns=None, limit=None, offset=0) -> dict:
		"""Get detailed information about a node"""
		try:
			# By name, once each: patterns that overlap must not count a parameter
			# twice (ticket 58; 2025.33550 already returns each once).
			pars = list({p.name: p for p in (
				node.pars(*patterns) if patterns else node.pars("*"))}.values())
			total = len(pars)
			offset = max(int(offset or 0), 0)
			end = total if limit is None else min(offset + int(limit), total)
			shown = pars[offset:end]
			params, expressions = self._get_node_properties(node, shown)
			node_info = {
				"id": node.id,
				"name": node.name,
				"path": node.path,
				"opType": node.OPType,
				"properties": params,
				# Ticket 12 (MCP API 1.11.0): how many parameters match, how many are
				# here, and where the next page starts.
				"parameterCount": total,
				"returnedCount": len(shown),
				"offset": offset,
				"truncated": end < total,
			}
			if end < total:
				node_info["nextOffset"] = end
			if patterns:
				node_info["pattern"] = " ".join(patterns)
			inputs = _wired_inputs(node)
			if inputs:
				node_info["inputs"] = inputs
			# B23 — only surface the sidecar when at least one param has
			# expr/mode/eval_error. Normal nodes pay zero overhead.
			if expressions:
				node_info["_expressions"] = expressions
			return node_info
		except Exception as e:
			log_message(
				f"Error collecting node information: {str(e)}", LogLevel.WARNING
			)
			return {"name": node.name if hasattr(node, "name") else "unknown"}

	@staticmethod
	def _loaded_help_target(module_name: str) -> Optional[Any]:
		"""A module that is loaded, or what stands in one or in a class of it; None for the
		rest. Nothing is loaded and no live object is asked: ``td.mod.text1`` would run a
		DAT, and a module can load another when it is asked for a name it has not got."""
		own = {"td": td, "tdu": tdu}
		name = str(module_name or "").strip()
		for dotted in (name, f"td.{name}"):
			parts = dotted.split(".")
			for held in range(len(parts), 0, -1):       # the longest name that is a module
				module = ".".join(parts[:held])
				target = own.get(module) or sys.modules.get(module)
				if target is None:
					continue
				for part in parts[held:]:
					if inspect.isclass(target) or target is td or target is tdu:
						target = getattr(target, part, None)
					else:
						target = vars(target).get(part) if inspect.ismodule(target) else None
				if target is not None:
					return target
				break
		return None

	def _resolve_help_target(self, module_name: str, failed: list) -> Optional[Any]:
		"""Locate a module/class for help() lookup. A module whose code ended the program
		(SystemExit) goes into ``failed`` by the name of what it raised."""
		if not module_name:
			return None

		target_name = module_name.strip()
		if not target_name:
			return None

		# Handle dotted names like "td.noiseCHOP" or "td.tdu.SomeClass"
		def resolve_dotted_name(name: str) -> Optional[Any]:
			parts = name.split(".")
			# Only allow access starting from td or tdu
			if parts[0] == "td":
				obj: Any = td
			elif parts[0] == "tdu" and hasattr(td, "tdu"):
				obj = td.tdu
			else:
				return None
			for part in parts[1:]:
				# Validate part is non-empty and a valid identifier
				if not part or not part.isidentifier():
					return None
				if not hasattr(obj, part):
					return None
				obj = getattr(obj, part)
			return obj

		# Try resolving as a dotted name
		if "." in target_name:
			resolved = resolve_dotted_name(target_name)
			if resolved is not None:
				return resolved

		# Try direct attribute of td
		if hasattr(td, target_name):
			return getattr(td, target_name)

		# Try importing as a module
		imported = self._import_module_safely(target_name, failed)
		if imported:
			return imported

		# Try importing with td. prefix
		if not target_name.startswith("td."):
			imported = self._import_module_safely(f"td.{target_name}", failed)
			if imported:
				return imported

		return None

	def _import_module_safely(self, target: str, failed: list) -> Optional[Any]:
		try:
			return importlib.import_module(target)
		except (ImportError, ModuleNotFoundError) as e:
			log_message(f"Failed to import module '{target}': {str(e)}", LogLevel.DEBUG)
			return None
		except Exception as e:
			log_message(
				f"Unexpected error importing module '{target}': {str(e)}",
				LogLevel.WARNING,
			)
			return None
		except BaseException as e:  # noqa: BLE001 - ``raise SystemExit`` in the module
			failed.append(type(e).__name__)
			return None

	def _normalize_help_text(self, text: str) -> str:
		"""Normalize help text by removing terminal control sequences.

		The pydoc module uses backspace characters (\b) for text formatting
		(e.g., bold text is written as "c\bc" to print 'c' over 'c').
		This method removes those backspace sequences to produce clean text.
		If a backspace is encountered at the start (empty buffer), it is safely
		ignored as there is no character to remove.
		"""
		if not text:
			return text
		buffer: list[str] = []
		for char in text:
			if char == "\b":
				if buffer:
					buffer.pop()
				continue
			buffer.append(char)
		return "".join(buffer)

	def _read_result(self, result: Any) -> tuple:
		"""``(value, None)``: a script's ``result`` or a method's return value, made
		ready for JSON. ``(None, reason)`` when reading it raised (ticket 79): a
		generator with a fault in it, an object whose items cannot be listed. It
		catches everything, as the script tool does for the script itself: by now
		the script or method has run, and the answer must say so."""
		try:
			return self._process_method_result(result), None
		except BaseException as unread:  # noqa: BLE001
			return None, exception_words(unread)

	def _process_method_result(self, result: Any) -> Any:
		"""A script's ``result`` or a method's return value as data JSON can carry, read
		by ``ValueReader`` up to its limits (``utils/serialization.py``).

		Two things are said of the value itself and not of one inside it: an operator
		comes with its parameters, and what can be stepped through (a generator, a range,
		an Enum class) is read step by step, each under its name or number.
		"""
		reader = ValueReader(td)
		if result is None or isinstance(result, (int, float, str, list, tuple, dict)):
			return reader.read(result)
		steps = reader.steps_of(result)
		if steps is not None:
			return reader.read_steps(steps)
		if reader.is_a(result, "OP") and getattr(result, "valid", True):
			return self._get_node_summary(result)
		return reader.read(result)


api_service = TouchDesignerApiService()
