"""What TouchDesigner reports as wrong, read in one place (ticket 61).

``collect`` reads the errors, warnings, GLSL compile failures, Engine COMP problems
and failed Python callbacks at or under an operator and gives one record per
finding, all of one shape. The live error tools are views over it:
get_td_node_errors (api_service), get_cook_errors / get_error_summary /
get_python_exceptions (error_monitor, which adds the rows of Error DATs) and
get_glsl_status (glsl_status, which adds the compiler's log).

Like ``utils.glsl`` this imports nothing from ``td``: it takes operators as
arguments and only reads documented attributes, so the unit tests can drive it
with plain stand-ins.

* ``split_messages`` keeps the lines of one error together. ``op.errors()`` and
  ``op.warnings()`` return one string; an error such as a failed parameter
  expression spans several lines, and only its LAST line ends with the
  ``(<op path>)`` that says where it is.
* ``is_interface_path`` tells TouchDesigner's own interface (``/ui``, ``/sys``)
  from the project, so the error tools can answer for the project by default;
  ``component_path`` names the webserver component, which the tools leave alone.
* ``engine_status`` reads what TouchDesigner offers about an Engine COMP: the
  Info CHOP docked to it (``<name>_info1``). In TouchDesigner 2025.33070 its
  channels are engine_launching, engine_running, engine_none, engine_error,
  component_loading, component_loaded, component_unloading, component_none,
  component_error and crash_reload_count; ``engine_error`` and
  ``component_error`` are the ones read here. ``initialize_fail`` (named on the
  Engine COMP page of older help) is not there any more; it is still read when
  present, for older builds. Errors of single operators INSIDE the loaded
  component live in another process and are not visible from here.
* ``script_errors`` reads failed Python callbacks. When a callback (onCook of a
  Script CHOP/DAT, an Execute DAT callback) raises, ``errors()`` and
  ``warnings()`` stay empty on the operator and on the DAT; the traceback is
  only in ``scriptErrors()`` of the DAT that holds the callback, once as
  "Error:" and once more as "Warning:". It is the DAT's last failure. It goes away when
  the callback next runs cleanly, and with any write to the DAT's text, the same text too,
  in the same call; it comes back when the callback fails again (read on 2025.33550 for the
  Parameter Execute, CHOP Execute, DAT Execute and Execute DAT). A callback that a script
  starts with a pulse does not show there.
* ``glsl_result`` reads the Info DAT docked to a GLSL COMP. TouchDesigner reports a
  shader that does not compile as a warning on a GLSL TOP and as an error on a GLSL
  MAT, and not at all on a GLSL COMP: ``errors()``, ``warnings()`` and
  ``scriptErrors()`` stay empty, and only the Info DAT holds the compiler's lines
  (measured on 2025.33550, ticket 165). No Info DAT is made for it. Reading the text
  can compile the shader: TouchDesigner cooks the GLSL COMP for the read when something
  changed since its last cook, and not otherwise, so the text is right. Measured:
  0.005 ms when nothing changed, 24 and 537 ms after a changed shader. No member tells
  beforehand which it is, so ``collect`` begins no further read once they have taken
  ``GLSL_READ_LIMIT_MS``. One long compile can go over that. ``_glsl_turn`` says in
  which order they are read.
* With cooking off, on the operator or on a component above it, the Info DAT keeps the
  text of the last compile, and ``cook(force=True)`` does not renew it (measured on a
  GLSL COMP). Such a text says nothing about the shader as it is now.
"""

import time
from typing import Any, Dict, List, Optional, Tuple

from utils.glsl import (
	is_compile_failure_message,
	is_glsl_family,
	is_glsl_specific_compile_message,
	says_compiled,
	scan_compiler_log,
)

# TouchDesigner's own interface networks: not part of what the user builds.
INTERFACE_ROOTS = ("/ui", "/sys")

# Info CHOP channels of an Engine COMP that mean "something is wrong" when 1.
# initialize_fail is not among the channels of 2025.33070; it is kept for older
# builds and simply skipped where the Info CHOP has no such channel.
ENGINE_ERROR_CHANNELS = ("initialize_fail", "engine_error", "component_error")

ENGINE_BLIND_NOTE = (
	"Errors of single operators inside an Engine COMP's loaded component run in "
	"another process and are not visible to these tools. Open the component's "
	".tox (its File parameter) in TouchDesigner to see them, or check that its "
	"outputs carry the values you expect."
)


def _path_suffix(line: str) -> Optional[Tuple[str, str]]:
	"""``"message (/a/b)"`` -> ``("message", "/a/b")``; None when the line does not
	end with an operator path in brackets."""
	if "(" not in line or not line.endswith(")"):
		return None
	msg_part, path_part = line.rsplit("(", 1)
	candidate = path_part[:-1].strip()
	if not candidate.startswith("/"):
		return None
	return msg_part.strip(), candidate


def split_messages(text: str) -> List[Tuple[str, Optional[str]]]:
	"""Split the text of ``op.errors()``/``op.warnings()`` into ``(message, path)``.

	A line that ends with ``(<op path>)`` closes an error; the lines before it
	that did not close an earlier one belong to it, joined with newlines. Lines
	after the last closed error stay one message each, with no path (a recursive
	read can drop the path of a one-line message).
	"""
	out: List[Tuple[str, Optional[str]]] = []
	pending: List[str] = []
	for raw in (text or "").splitlines():
		line = raw.strip()
		if not line:
			continue
		found = _path_suffix(line)
		if found is None:
			pending.append(line)
			continue
		message, path = found
		out.append(("\n".join(pending + [message]) if message else "\n".join(pending), path))
		pending = []
	out.extend((line, None) for line in pending)
	return out


def is_interface_path(path: Any) -> bool:
	"""True for TouchDesigner's own interface: ``/ui``, ``/sys`` and below."""
	p = str(path or "")
	return any(p == root or p.startswith(root + "/") for root in INTERFACE_ROOTS)


def project_roots(root: Any) -> List[Any]:
	"""The operators at the top of the project: the children of ``root`` without
	TouchDesigner's own interface. Never raises."""
	try:
		return [o for o in (getattr(root, "children", None) or [])
				if not is_interface_path(getattr(o, "path", ""))]
	except Exception:  # noqa: BLE001
		return []


def project_ops(root: Any) -> List[Any]:
	"""Every operator of the project under ``root``. /ui and /sys (about 32,000
	operators of TouchDesigner's own interface) are not walked at all. Raises what
	``findChildren`` raises.

	Measured on TouchDesigner 2025.33550: ``op('/').findChildren()`` leaves /ui and
	/sys out by itself (847 operators from the root of the test project, against
	22,635 under /ui and 9,563 under /sys when asked there), so there this returns
	the same operators as the plain walk it replaced. It states the rule here
	instead of relying on that."""
	found: List[Any] = []
	for top in project_roots(root):
		found.append(top)
		walk = getattr(top, "findChildren", None)   # only a component has it
		if callable(walk):
			found.extend(walk())
	return found


def component_path(host: Any) -> Optional[str]:
	"""Path of the webserver component ``host`` (``td.parent()`` in a request), or
	None if it cannot be told. The root is never treated as the component."""
	path = getattr(host, "path", None)
	if not isinstance(path, str) or not path.startswith("/") or path == "/":
		return None
	return path.rstrip("/")


def is_engine_comp(op: Any) -> bool:
	return str(getattr(op, "OPType", "") or "") == "engineCOMP"


def engine_status(engine: Any) -> Dict[str, Any]:
	"""What the Engine COMP's docked Info CHOP says.

	Returns ``{"path", "status_read", "raised"}``: ``status_read`` is False when no
	docked Info CHOP (or none of its channels) could be read; ``raised`` lists the
	error channels that are 1. Never raises.
	"""
	result = {"path": str(getattr(engine, "path", "")), "status_read": False, "raised": []}
	try:
		info = next(
			(d for d in (getattr(engine, "docked", None) or [])
			 if str(getattr(d, "OPType", "")) == "infoCHOP"),
			None,
		)
		if info is None:
			return result
		for name in ENGINE_ERROR_CHANNELS:
			chan = info.chan(name)
			if chan is None:
				continue
			result["status_read"] = True
			if float(chan.eval()) >= 0.5:
				result["raised"].append(name)
	except Exception:  # noqa: BLE001 - a status read must never break an error tool
		pass
	return result


def engine_message(status: Dict[str, Any]) -> str:
	"""The error text for an Engine COMP whose Info CHOP raised an error channel."""
	raised = ", ".join(f"{name}=1" for name in status.get("raised") or [])
	return (
		f"Engine COMP: TouchEngine reports {raised} (its docked Info CHOP). The "
		"component did not load or stopped; check its File parameter and open the "
		".tox in TouchDesigner to see the cause."
	)


def _components(scope: Any, td_module: Any, recurse: bool) -> List[Any]:
	"""``scope``, and with ``recurse`` every COMP under it: one walk for the Engine
	COMPs and the GLSL COMPs. Never raises."""
	found: List[Any] = [scope]
	try:
		comp_type = getattr(td_module, "COMP", None)
		if recurse and comp_type is not None and hasattr(scope, "findChildren"):
			found.extend(scope.findChildren(type=comp_type))
	except Exception:  # noqa: BLE001
		pass
	return found


# --- the GLSL operators TouchDesigner reports no failed compile for ----------------

# Measured on 2025.33550: see the module's docstring.
SILENT_GLSL_TYPES = ("glslCOMP",)

GLSL_READ_LIMIT_MS = 50

# Why the shader of one was not checked.
GLSL_NO_RESULT = "no compile result to read"
GLSL_COOKING_OFF = "cooking is switched off on {}"
GLSL_LEFT = "left for the next call"

_GLSL_BLIND_NOTE = (
	"TouchDesigner reports no error for a GLSL COMP whose shader does not compile, so each "
	"of these may be broken: call get_glsl_status on it."
)
_GLSL_LEFT_NOTE = (
	f" Those left for the next call were not read because the compiles before them took "
	f"{GLSL_READ_LIMIT_MS} ms: asking again goes further, since a shader that is compiled "
	"is read at once."
)

_GLSL_COOKING_NOTE = (
	" Where cooking is switched off, switch it on first: until then the compile result is "
	"that of an older shader."
)

_GLSL_LINES_SHOWN = 10

_clock = time.perf_counter
# {path: (number of its last read, reads in a row that cooked it)}. One that is gone or
# renamed does no harm.
_glsl_reads: Dict[str, Tuple[int, int]] = {}


def is_silent_glsl_op(op: Any) -> bool:
	return str(getattr(op, "OPType", "") or "") in SILENT_GLSL_TYPES


def glsl_unread_note(unread: List[Dict[str, str]]) -> str:
	"""What the error tools say about the GLSL COMPs ``collect`` did not check."""
	reasons = {entry["why"] for entry in unread}
	return (_GLSL_BLIND_NOTE + (_GLSL_LEFT_NOTE if GLSL_LEFT in reasons else "")
			+ (_GLSL_COOKING_NOTE if reasons - {GLSL_LEFT, GLSL_NO_RESULT} else ""))


def _glsl_turn(path: str) -> Tuple[int, int]:
	"""The sort key for reading GLSL COMPs under the limit. First the ones read before:
	most have not changed and cost nothing, so a failure once listed stays listed. Then
	the new ones and those that cooked at their last two reads (their inputs move, say),
	the longest waiting first: so every scan gets further, whatever comes before."""
	last, cooked = _glsl_reads.get(path, (0, 2))
	return (0, 0) if cooked < 2 else (1, last)


def cooking_off_at(op: Any) -> Optional[str]:
	"""The path where cooking is switched off for ``op``: its own or that of the nearest
	component above it. None when it can cook."""
	try:
		while op is not None:
			if getattr(op, "allowCooking", True) is False:
				return str(getattr(op, "path", ""))
			op = op.parent()
	except Exception:  # noqa: BLE001
		pass
	return None


COOKING_OFF_NOTE = (
	"Errors and warnings there are those of the last cook, and what a script reads there is "
	"older than the project (a TOP that never cooked is a black picture)."
)


def _switched_off(scope: Any, comps: List[Any]) -> List[str]:
	"""The components whose cooking is off that a read of ``scope`` goes into (MCP API
	1.25.0): the one ``scope`` is in, or those of ``comps`` below it, without one that lies in
	another. Never raises."""
	around = cooking_off_at(scope)
	if around is not None:
		return [around]
	off: List[str] = []
	for op in comps:
		try:
			if getattr(op, "allowCooking", True) is False:
				off.append(str(op.path))
		except Exception:  # noqa: BLE001
			continue
	return [path for path in off
			if not any(path.startswith(other.rstrip("/") + "/") for other in off)]


def glsl_result(op: Any) -> Dict[str, Any]:
	"""What the Info DAT docked to ``op`` says about its shader. Reading it can compile
	the shader (see the module's docstring).

	Returns ``{"path", "info", "errors", "read", "cooked"}``: ``errors`` are the
	compiler's errors; ``read`` is False when there is no Info DAT or it holds neither an
	error nor "Compiled Successfully"; ``cooked`` is True when the read cooked. Only a
	stage the operator compiled is in the text, so the DAT of a stage that does not run
	is not judged. Never raises.
	"""
	result: Dict[str, Any] = {"path": str(getattr(op, "path", "")), "info": None,
							  "errors": [], "read": False, "cooked": False}
	try:
		info = next((d for d in (getattr(op, "docked", None) or [])
					 if str(getattr(d, "OPType", "")) == "infoDAT"), None)
		if info is None:
			return result
		result["info"] = str(getattr(info, "path", ""))
		cooks = getattr(info, "totalCooks", 0)
		text = str(info.text or "")
		result["cooked"] = getattr(info, "totalCooks", 0) != cooks
		result["errors"] = scan_compiler_log(text)
		result["read"] = bool(result["errors"]) or says_compiled(text)
	except Exception:  # noqa: BLE001 - a status read must never break an error tool
		pass
	return result


def glsl_result_message(result: Dict[str, Any]) -> str:
	"""The error text for a GLSL operator whose Info DAT alone says that the compile
	failed: where that stands, then the compiler's errors."""
	errors = result["errors"]
	lines = [f"the Info DAT {result['info']} says:"]
	lines.extend(errors[:_GLSL_LINES_SHOWN])
	if len(errors) > _GLSL_LINES_SHOWN:
		lines.append(f"and {len(errors) - _GLSL_LINES_SHOWN} more")
	return "\n".join(lines)


# --- failed Python callbacks (scriptErrors) ---------------------------------------

_SCRIPT_PREFIXES = ("Error:", "Warning:")


def split_script_errors(text: str) -> List[Tuple[str, Optional[str]]]:
	"""Split the text of ``scriptErrors()`` into ``(traceback, dat path)``, once
	each: TouchDesigner gives every failure twice, as "Error:" and as "Warning:",
	and the closing line holds only the path in brackets."""
	out: List[Tuple[str, Optional[str]]] = []
	for message, path in split_messages(text):
		first, _, rest = message.partition("\n")
		for prefix in _SCRIPT_PREFIXES:
			if first.startswith(prefix):
				first = first[len(prefix):].strip()
				break
		message = "\n".join(part for part in (first, rest) if part)
		if message and (message, path) not in out:
			out.append((message, path))
	return out


def last_line(message: str) -> str:
	"""The exception line of a traceback (its last non-empty line)."""
	lines = [ln.strip() for ln in str(message or "").splitlines() if ln.strip()]
	return lines[-1] if lines else ""


def _script_entries(holder: Any, recurse: bool, td_module: Any) -> List[Dict[str, Any]]:
	try:
		text = holder.scriptErrors(recurse=recurse) or ""
	except Exception:  # noqa: BLE001 - older builds, stand-ins without the method
		return []
	entries = []
	for message, path in split_script_errors(str(text)):
		dat_path = path or str(getattr(holder, "path", ""))
		dat = None
		try:
			dat = td_module.op(dat_path) if path else holder
		except Exception:  # noqa: BLE001
			dat = None
		dock = getattr(dat, "dock", None) if dat is not None else None
		entries.append({
			"dat": dat_path,
			"docked_to": (str(getattr(dock, "path", "")) or None) if dock is not None else None,
			"type": str(getattr(dat, "OPType", "") or "") if dat is not None else "",
			"message": message,
		})
	return entries


def script_errors(scope: Any, td_module: Any, recurse: bool = True) -> List[Dict[str, Any]]:
	"""Failed Python callbacks at or under ``scope``, and in the callback DATs
	docked to ``scope`` (asked for a Script CHOP, its callbacks DAT is where the
	traceback is). One entry per DAT and traceback: ``{"dat", "docked_to",
	"type", "message"}``. Never raises."""
	found: List[Dict[str, Any]] = []
	seen = set()
	holders = [(scope, recurse)]
	try:
		holders += [(d, False) for d in (getattr(scope, "docked", None) or [])]
	except Exception:  # noqa: BLE001
		pass
	for holder, rec in holders:
		for entry in _script_entries(holder, rec, td_module):
			key = (entry["dat"], entry["message"])
			if key not in seen:
				seen.add(key)
				found.append(entry)
	return found


def script_error_text(entry: Dict[str, Any]) -> str:
	"""The message an error tool shows for a failed callback."""
	where = f" (callback of {entry['docked_to']})" if entry.get("docked_to") else ""
	return f"Python callback failed{where}:\n{entry.get('message', '')}"


def repeats_script_error(source: Any, message: Any, entries: List[Dict[str, Any]]) -> bool:
	"""True when an Error DAT row (or another record) at ``source`` says what a
	failed callback in ``entries`` already says: same DAT or docked operator, and
	the row holds the traceback's exception line or is part of the traceback.
	``entries`` are ``script_errors`` entries or ``collect`` findings of kind
	``script``."""
	text = " ".join(str(message or "").split())
	if not text:
		return False
	for entry in entries:
		if str(source or "") not in (entry.get("dat", entry.get("path")), entry.get("docked_to")):
			continue
		full = " ".join(str(entry.get("message") or "").split())
		tail = last_line(entry.get("message"))
		if (tail and tail in text) or text in full:
			return True
	return False


# --- the collector -------------------------------------------------------------------

# The kinds of a finding. ``glsl_compile`` is a WARNING of TouchDesigner's that says a
# shader did not compile (errors() stays empty for it); ``glsl_info`` is a failed compile
# that only the Info DAT docked to a GLSL COMP tells of; ``engine`` is an error channel
# of an Engine COMP's docked Info CHOP; ``script`` is a failed Python callback.
KINDS = ("error", "warning", "glsl_compile", "glsl_info", "engine", "script")

_GLSL_FAILURE_PREFIX = "GLSL COMPILE FAILURE: "


def glsl_failure_text(message: Any) -> str:
	"""How the error tools write a finding of kind ``glsl_compile`` or ``glsl_info``."""
	return f"{_GLSL_FAILURE_PREFIX}{message}"


def finding_text(finding: Dict[str, Any]) -> str:
	"""A finding as TouchDesigner wrote it: its lines, then the path it named in
	brackets."""
	message, named = str(finding.get("message") or ""), finding.get("named")
	if not named:
		return message
	return f"{message} ({named})" if message else f"({named})"


def _resolve(td_module: Any, path: str) -> Any:
	"""The operator at ``path`` if it is there and valid, else None. The test is an
	identity test: an operator's truth value is TouchDesigner's to define
	(ticket 62)."""
	try:
		found = td_module.op(path)
	except Exception:  # noqa: BLE001
		return None
	if found is None or not getattr(found, "valid", False):
		return None
	return found


def _read(scope: Any, method: str, recurse: bool, unread: Dict[str, str], source: str) -> str:
	fn = getattr(scope, method, None)
	if not callable(fn):
		return ""
	try:
		return str(fn(recurse=recurse) or "")
	except Exception as e:  # noqa: BLE001 - one source failing must not hide the others
		unread[source] = str(e) or type(e).__name__
		return ""


def _op_findings(text: str, scope: Any, td_module: Any, warnings: bool) -> List[Dict[str, Any]]:
	"""One finding per entry of ``errors()`` / ``warnings()``. An entry with no path
	is put at ``scope``; one that names an operator which is gone keeps the path, with
	no name and type."""
	found: List[Dict[str, Any]] = []
	for message, named in split_messages(text):
		where = scope if named is None else _resolve(td_module, named)
		kind = "error"
		if warnings:
			# The banner names itself ("The GLSL Shader has compile errors ..."); any
			# other compile-failure text counts on a GLSL operator only.
			glsl_op = is_glsl_family(where if where is not None else scope)
			failed = is_glsl_specific_compile_message(message) or (
				glsl_op and is_compile_failure_message(message))
			kind = "glsl_compile" if failed else "warning"
		found.append({
			"kind": kind,
			"path": str(getattr(where, "path", "")) if where is not None else str(named),
			"named": named,
			"found": where is not None,
			"name": str(getattr(where, "name", "") or "") if where is not None else "",
			"op_type": str(getattr(where, "OPType", "") or "") if where is not None else "",
			"message": message,
			"docked_to": None,
		})
	return found


def collect(
	scope: Any,
	td_module: Any,
	recurse: bool = True,
	include_interface: bool = False,
	kinds: Tuple[str, ...] = KINDS,
) -> Dict[str, Any]:
	"""Everything TouchDesigner reports as wrong at ``scope``, and below it with
	``recurse``. Only the sources of the ``kinds`` asked for are read. Never raises.

	Returns::

	    {"findings": [...],       # in this order: errors(), warnings() (a compile
	                              # failure where the warning stood), GLSL COMPs whose
	                              # Info DAT holds errors, Engine COMPs, failed
	                              # callbacks
	     "left_out": [...],       # findings in TouchDesigner's own interface (/ui,
	                              # /sys); they are in "findings" instead with
	                              # include_interface=True
	     "read": {"errors": n, "warnings": n, "script": n},   # entries each source
	                              # held, before any was dropped or left out
	     "engine_comps": [...],   # every Engine COMP in scope, by path
	     "engine_unread": [...],  # those whose state could not be read
	     "glsl_unread": [...],    # GLSL COMPs that were not checked, {"path", "why"}: no
	                              # Info DAT or no compile result in it, cooking off, or
	                              # the reads had taken GLSL_READ_LIMIT_MS
	     "cooking_off": [...],    # components whose cooking is off, by path: what is read
	                              # there is of the last cook. Read with the kinds
	                              # "glsl_info" and "engine"
	     "unread": {source: why}} # a source that raised: "errors", "warnings"

	One finding, whatever its kind::

	    {"kind":      one of KINDS,
	     "path":      the operator it is at,
	     "named":     the path as TouchDesigner's text named it; None when the text
	                  named none (the finding is then put at ``scope``) and for
	                  the kinds "glsl_info" and "engine",
	     "found":     False when the operator named is not there any more,
	     "name", "op_type":  of that operator; "" when it is not there,
	     "message":   the whole finding; its lines are kept together, joined with
	                  newlines. For "script" the traceback; for "glsl_compile"
	                  TouchDesigner's warning as it is (``glsl_failure_text`` adds
	                  the tools' prefix),
	     "docked_to": for "script", the operator the callbacks DAT is docked to
	                  (the Script CHOP of a script1_callbacks); else None}

	With failed callbacks read, an error or warning that only repeats one of them
	(the exception line again, at the DAT or at the operator it is docked to) is
	dropped: the callback's finding carries the whole traceback.
	"""
	wanted = set(kinds)
	unread: Dict[str, str] = {}
	read = {"errors": 0, "warnings": 0, "script": 0}
	found: List[Dict[str, Any]] = []

	if "error" in wanted:
		entries = _op_findings(_read(scope, "errors", recurse, unread, "errors"),
							   scope, td_module, warnings=False)
		read["errors"] = len(entries)
		found.extend(entries)

	if wanted & {"warning", "glsl_compile"}:
		entries = _op_findings(_read(scope, "warnings", recurse, unread, "warnings"),
							   scope, td_module, warnings=True)
		read["warnings"] = len(entries)
		found.extend(e for e in entries if e["kind"] in wanted)

	comps = (_components(scope, td_module, recurse)
			 if wanted & {"glsl_info", "engine"} else [])
	cooking_off = _switched_off(scope, comps) if comps else []

	# GLSL COMPs: a shader that does not compile is in none of TouchDesigner's reports.
	glsl_unread: List[Dict[str, str]] = []
	if "glsl_info" in wanted:
		# Named already, should another build report it as it does for a GLSL TOP.
		named = {f["path"] for f in found if is_compile_failure_message(f["message"])}
		silent = [(str(getattr(op, "path", "")), op) for op in comps if is_silent_glsl_op(op)]
		silent.sort(key=lambda pair: _glsl_turn(pair[0]))
		begun = _clock()
		for path, op in silent:
			if path in named:
				continue
			off = cooking_off_at(op)
			if off is not None:
				glsl_unread.append({"path": path, "why": GLSL_COOKING_OFF.format(off)})
				continue
			if (_clock() - begun) * 1000 >= GLSL_READ_LIMIT_MS:
				glsl_unread.append({"path": path, "why": GLSL_LEFT})
				continue
			result = glsl_result(op)
			number = 1 + max((last for last, _cooked in _glsl_reads.values()), default=0)
			in_a_row = _glsl_reads.get(path, (0, 0))[1]
			_glsl_reads[path] = (number, in_a_row + 1 if result["cooked"] else 0)
			if result["errors"]:
				found.append({
					"kind": "glsl_info", "path": result["path"], "named": None, "found": True,
					"name": str(getattr(op, "name", "") or ""),
					"op_type": str(getattr(op, "OPType", "") or ""),
					"message": glsl_result_message(result), "docked_to": None,
				})
			elif not result["read"]:
				glsl_unread.append({"path": path, "why": GLSL_NO_RESULT})

	# Engine COMPs: the loaded component runs in another process, so its operators'
	# errors are not in errors()/warnings(). What TouchDesigner offers here is the
	# docked Info CHOP's error channels.
	engine_comps: List[str] = []
	engine_unread: List[str] = []
	if "engine" in wanted:
		for engine in (c for c in comps if is_engine_comp(c)):
			status = engine_status(engine)
			engine_comps.append(status["path"])
			if status["raised"]:
				found.append({
					"kind": "engine", "path": status["path"], "named": None, "found": True,
					"name": str(getattr(engine, "name", "") or ""), "op_type": "engineCOMP",
					"message": engine_message(status), "docked_to": None,
				})
			elif not status["status_read"]:
				engine_unread.append(status["path"])

	# Failed Python callbacks: errors()/warnings() stay empty for them; the traceback
	# is only in scriptErrors() of the callbacks DAT. Asked for a Script CHOP, the
	# DATs docked to it are read too.
	if "script" in wanted:
		scripts = [{
			"kind": "script", "path": entry["dat"], "named": entry["dat"], "found": True,
			"name": entry["dat"].rsplit("/", 1)[-1], "op_type": entry["type"],
			"message": entry["message"], "docked_to": entry["docked_to"],
		} for entry in script_errors(scope, td_module, recurse=recurse)]
		read["script"] = len(scripts)
		if scripts:
			found = [f for f in found if f["kind"] not in ("error", "warning")
					 or not repeats_script_error(f["path"], f["message"], scripts)]
		found.extend(scripts)

	left_out: List[Dict[str, Any]] = []
	if not include_interface:
		left_out = [f for f in found if is_interface_path(f["path"])]
		if left_out:
			found = [f for f in found if not is_interface_path(f["path"])]
	return {
		"findings": found,
		"left_out": left_out,
		"read": read,
		"engine_comps": engine_comps,
		"engine_unread": engine_unread,
		"glsl_unread": glsl_unread,
		"cooking_off": (cooking_off if include_interface else
						[path for path in cooking_off if not is_interface_path(path)]),
		"unread": unread,
	}
