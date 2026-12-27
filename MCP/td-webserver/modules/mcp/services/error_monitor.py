"""Error Monitor Service for Network Editor MCP.

get_cook_errors, get_error_summary and get_python_exceptions: three views over
two sources.
  1. What TouchDesigner's operators report, read by ``utils.td_errors.collect``
     (ticket 61) from the root: errors(), warnings() (GLSL compile failures are
     promoted to errors), the Info CHOPs docked to Engine COMPs, and
     scriptErrors() (failed Python callbacks, which leave errors() and
     warnings() empty).
  2. The rows of every Error DAT in the project (no hardcoded paths), which
     carry a frame and a severity.

Wave 3 (B11/B12/B13): the previous implementation only checked a 4-path
hardcoded list for an Error DAT and never called `op.errors()`, so:
  - flap_lfo NameError on `frequency` expression -> invisible
  - flap_pivot "Not enough sources" -> invisible
  - "no DAT found" was silently returned as zero errors

The new aggregator works WITHOUT any Error DAT (op.errors() is built-in to
every operator). Error DATs are merged in when they exist.
"""

from typing import Any, Dict, List, Optional, Tuple

import td
from utils.logging import log_message
from utils.td_errors import (
    COOKING_OFF_NOTE,
    ENGINE_BLIND_NOTE,
    KINDS,
    collect,
    glsl_failure_text,
    glsl_unread_note,
    is_interface_path,
    repeats_script_error,
    script_error_text,
)
from utils.types import LogLevel, Result


# Error DAT column mapping (standard TD Error DAT structure).
ERROR_DAT_COLUMNS = {
    "source": 0,    # operator path
    "message": 1,   # error text
    "absframe": 2,  # absolute frame
    "frame": 3,     # local frame
    "severity": 4,  # 0=info, 1=warning, 2=error, 3=fatal
    "type": 5,      # operator type/family
}

SEVERITY_MAP = {
    0: "info", 1: "warning", 2: "error", 3: "fatal",
    "0": "info", "1": "warning", "2": "error", "3": "fatal",
    "info": "info", "warning": "warning", "error": "error", "fatal": "fatal",
    # Live-observed Error DAT column strings (W-D research, TD 2025.32820):
    # hard errors log severity="abort" (onError int 3) and informational rows
    # log "message" — without these keys both fell through to the "info"
    # default, mis-bucketing real aborts as info.
    "abort": "fatal", "message": "info",
}

# The ``kind`` of a record, by the kind of the finding it was made from.
_RECORD_KIND = {
    "error": "op_errors",
    "warning": "op_warnings",
    "glsl_compile": "glsl_compile_failure",
    "glsl_info": "glsl_compile_failure",
    "engine": "engine_status",
    "script": "script_error",
}


class ErrorMonitorService:
    """Aggregator over Error DAT records + op.errors() output."""

    def __init__(self, error_dat_path: Optional[str] = None):
        # Retained for backward compat with constructor callers. When set, this
        # specific DAT is included in the merge regardless of OPType heuristic.
        self.error_dat_path = error_dat_path
        log_message("ErrorMonitorService initialized (Wave 3 aggregator)", LogLevel.INFO)

    # ------------------------------------------------------------------
    # Source discovery
    # ------------------------------------------------------------------

    def _find_all_error_dats(self, scope_op: Optional[Any] = None) -> List[Any]:
        """Return every Error DAT in the project (or under scope_op if given).

        Replaces the old `_find_error_dat` singleton + 4-path hardcoded list.
        Searches the whole tree by OPType == 'errorDAT'; also honours any
        explicitly-configured path from __init__.
        """
        root = scope_op if scope_op is not None else td.root
        try:
            all_dats = root.findChildren(type=td.DAT) if hasattr(td, "DAT") else []
        except Exception as e:
            log_message(f"findChildren(type=DAT) failed: {e}", LogLevel.WARNING)
            all_dats = []

        error_dats = [d for d in all_dats if getattr(d, "OPType", "") == "errorDAT"]

        # Include the explicitly-configured path if set and not already found.
        if self.error_dat_path:
            configured = td.op(self.error_dat_path)
            if configured is not None and configured.valid and configured not in error_dats:
                error_dats.append(configured)

        return error_dats

    # ------------------------------------------------------------------
    # Parsing helpers
    # ------------------------------------------------------------------

    def _parse_error_dat(self, error_dat: Any) -> List[Dict[str, Any]]:
        """Extract rows from a single Error DAT into normalized records."""
        records: List[Dict[str, Any]] = []
        try:
            num_rows = error_dat.numRows
        except Exception:
            return records
        if num_rows <= 1:
            return records

        for row_idx in range(1, num_rows):
            try:
                source = self._get_cell(error_dat, row_idx, "source")
                message = self._get_cell(error_dat, row_idx, "message")
                absframe = self._get_cell(error_dat, row_idx, "absframe", default=0)
                frame = self._get_cell(error_dat, row_idx, "frame", default=0)
                severity_raw = self._get_cell(error_dat, row_idx, "severity", default=0)
                op_type = self._get_cell(error_dat, row_idx, "type", default="")

                # numeric str -> int where possible
                try:
                    severity_raw = int(severity_raw)
                except (TypeError, ValueError):
                    pass

                records.append({
                    "source": source,
                    "message": message,
                    "absframe": int(absframe) if str(absframe).strip().lstrip("-").isdigit() else 0,
                    "frame": int(frame) if str(frame).strip().lstrip("-").isdigit() else 0,
                    "severity": SEVERITY_MAP.get(severity_raw, "info"),
                    "type": op_type,
                    "kind": "error_dat",
                    "_dat_path": str(getattr(error_dat, "path", "")),
                    "_row": row_idx,
                })
            except Exception as e:
                log_message(f"Error parsing DAT row {row_idx}: {e}", LogLevel.WARNING)

        return records

    @staticmethod
    def _record(finding: Dict[str, Any], scope_path: str) -> Dict[str, Any]:
        """One finding of ``utils.td_errors.collect`` as a record of these tools.

        errors() and warnings() carry no frame and no severity, so those are 0 and
        "error" / "warning". A GLSL compile failure, which TouchDesigner reports as
        a warning, is an error here (kind 'glsl_compile_failure'), so a broken
        shader lands in the error bucket of get_error_summary.
        """
        kind = finding["kind"]
        record = {"source": finding["path"]}
        message, severity, op_type = finding["message"], "error", finding["op_type"]
        if kind in ("error", "warning", "glsl_compile"):
            # An entry whose text names no operator is put at the scope, without a type.
            record["source"] = finding["named"] or scope_path
            if not finding["named"]:
                op_type = ""
            if kind == "warning":
                severity = "warning"
            elif kind == "glsl_compile":
                message = glsl_failure_text(message)
        elif kind == "glsl_info":
            message = glsl_failure_text(message)
        elif kind == "script":
            record["docked_to"] = finding["docked_to"]
            message = script_error_text(finding)
        record.update({
            "message": message,
            "absframe": 0,  # not provided by errors() / warnings()
            "frame": 0,
            "severity": severity,
            "type": op_type,
            "kind": _RECORD_KIND[kind],
        })
        return record

    def _get_cell(self, dat: Any, row: int, col_name: str, default: Any = "") -> Any:
        """Safely read a DAT cell by column name, falling back to index."""
        try:
            value = dat[row, col_name]
            return str(value) if value is not None else default
        except Exception:
            pass
        try:
            col_idx = ERROR_DAT_COLUMNS.get(col_name, 0)
            value = dat[row, col_idx]
            return str(value) if value is not None else default
        except Exception:
            return default

    # ------------------------------------------------------------------
    # Aggregator
    # ------------------------------------------------------------------

    def _collect_all_errors(
        self, scope_path: Optional[str] = None, include_interface: bool = True,
        kinds: Tuple[str, ...] = KINDS,
    ) -> Tuple[List[Dict[str, Any]], int, Dict[str, Any]]:
        """Error DAT rows and the collector's findings as one list of records.

        Returns ``(records, interface_left_out, notes)``. With
        ``include_interface=False`` the records of TouchDesigner's own interface
        (``/ui``, ``/sys``) are left out and counted. A row or finding that only
        repeats a failed callback is dropped (the callback's record carries the
        whole traceback), and records with the same source, message and absframe
        are one. ``notes`` says what was read: how many Error DATs, how many
        entries errors() and warnings() held, the Engine COMPs in scope, the GLSL
        COMPs whose shader was not checked. ``kinds`` as in the collector.
        """
        scope_op = td.op(scope_path) if scope_path else td.root
        notes: Dict[str, Any] = {
            "scope_path": str(getattr(scope_op, "path", "/")) if scope_op else scope_path,
            "error_dats_found": 0,
            "op_errors_lines": 0,
            "op_warnings_lines": 0,
        }

        # Source 1: Error DAT contents (if any exist).
        rows: List[Dict[str, Any]] = []
        try:
            error_dats = self._find_all_error_dats(scope_op)
            notes["error_dats_found"] = len(error_dats)
            notes["error_dat_paths"] = [str(d.path) for d in error_dats]
            for dat in error_dats:
                rows.extend(self._parse_error_dat(dat))
        except Exception as e:
            log_message(f"Error DAT scan failed: {e}", LogLevel.WARNING)
            notes["error_dat_scan_error"] = str(e)

        # Source 2: what the operators report (utils.td_errors.collect).
        kept: List[Dict[str, Any]] = []
        left_out: List[Dict[str, Any]] = []
        if scope_op is not None:
            collected = collect(scope_op, td, recurse=True,
                                include_interface=include_interface, kinds=kinds)
            fallback = str(getattr(scope_op, "path", "/"))
            notes["op_errors_lines"] = collected["read"]["errors"]
            notes["op_warnings_lines"] = collected["read"]["warnings"]
            for source, why in collected["unread"].items():
                log_message(f"op.{source}() roll-up failed: {why}", LogLevel.WARNING)
                notes[f"op_{source}_scan_error"] = why
            if collected["engine_comps"]:
                notes["engine_comps"] = collected["engine_comps"]
                notes["engine_note"] = ENGINE_BLIND_NOTE
            if collected["engine_unread"]:
                notes["engine_status_unread"] = collected["engine_unread"]
            if collected["glsl_unread"]:
                notes["glsl_not_checked"] = collected["glsl_unread"]
                notes["glsl_note"] = glsl_unread_note(collected["glsl_unread"])
            if collected["cooking_off"]:
                notes["cooking_off"] = collected["cooking_off"]
                notes["cooking_off_note"] = COOKING_OFF_NOTE
            notes["script_errors"] = collected["read"]["script"]

            # An Error DAT row that says what a failed callback says is dropped,
            # wherever the callback is.
            scripts = [f for f in collected["findings"] + collected["left_out"]
                       if f["kind"] == "script"]
            if scripts:
                rows = [r for r in rows if not repeats_script_error(
                    r.get("source"), r.get("message"), scripts)]
            kept = [self._record(f, fallback) for f in collected["findings"]]
            left_out = [self._record(f, fallback) for f in collected["left_out"]]
        else:
            notes["script_errors"] = 0

        if include_interface:
            kept = rows + kept
        else:
            kept = [r for r in rows if not is_interface_path(r.get("source"))] + kept
            left_out = [r for r in rows if is_interface_path(r.get("source"))] + left_out
        return self._one_of_each(kept), len(self._one_of_each(left_out)), notes

    @staticmethod
    def _one_of_each(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Dedup by (source, message, absframe). DAT-sourced records win over
        op_errors-sourced when they share a key (they carry severity)."""
        deduped: Dict[Tuple[str, str, int], Dict[str, Any]] = {}
        for rec in records:
            key = (rec.get("source", ""), rec.get("message", ""), rec.get("absframe", 0))
            existing = deduped.get(key)
            if existing is None or (existing.get("kind") == "op_errors" and rec.get("kind") == "error_dat"):
                deduped[key] = rec
        return list(deduped.values())

    # ------------------------------------------------------------------
    # Public methods (3 tools, one list of records)
    # ------------------------------------------------------------------

    def get_cook_errors(
        self,
        source_filter: Optional[str] = None,
        severity_filter: Optional[str] = None,
        limit: int = 100,
        include_interface: bool = True,
    ) -> Result:
        """Return cook + parameter-expression errors aggregated from all sources.

        ``include_interface=False`` leaves out TouchDesigner's own interface
        (``/ui``, ``/sys``) and says how many entries that left out
        (``interface_left_out``). The default stays True so a client that does not
        know the argument gets every entry.
        """
        try:
            records, interface_left_out, notes = self._collect_all_errors(
                include_interface=include_interface)

            # W-A1: order so a GLSL compile failure is FIRST (and never pushed past
            # the limit), then other errors/fatals, then warnings/info.
            def _rank(rec: Dict[str, Any]) -> int:
                if rec.get("kind") == "glsl_compile_failure":
                    return 0
                if rec.get("severity") in ("fatal", "error"):
                    return 1
                return 2

            records = sorted(records, key=_rank)

            matched: List[Dict[str, Any]] = []
            for rec in records:
                if source_filter and source_filter not in rec.get("source", ""):
                    continue
                if severity_filter and rec.get("severity") != severity_filter:
                    continue
                matched.append(rec)
            filtered = matched[:limit]

            log_message(
                f"Aggregated {len(filtered)} errors "
                f"(error_dats={notes['error_dats_found']}, op_errors_lines={notes['op_errors_lines']})",
                LogLevel.INFO,
            )

            return {
                "success": True,
                "data": {
                    "errors": filtered,
                    "total_count": len(filtered),
                    # Before the limit; interface entries left out are counted apart.
                    "matched_count": len(matched),
                    "interface_left_out": interface_left_out,
                    "notes": notes,
                },
            }
        except Exception as e:
            log_message(f"get_cook_errors failed: {e}", LogLevel.ERROR)
            return {"success": False, "error": f"Exception aggregating errors: {e}"}

    def get_error_summary(self, include_interface: bool = True) -> Result:
        """Bucket aggregated errors by severity; return counts and latest per bucket.

        ``include_interface=False`` leaves out TouchDesigner's own interface
        (``/ui``, ``/sys``) and counts it (``interface_left_out``), as
        get_cook_errors does. The default stays True for an older client."""
        try:
            records, interface_left_out, notes = self._collect_all_errors(
                include_interface=include_interface)

            summary = {
                "info":    {"count": 0, "latest": None},
                "warning": {"count": 0, "latest": None},
                "error":   {"count": 0, "latest": None},
                "fatal":   {"count": 0, "latest": None},
            }

            for rec in records:
                sev = rec.get("severity", "info")
                bucket = summary.get(sev)
                if bucket is None:
                    continue
                bucket["count"] += 1
                # Keep latest by absframe (when available; op_errors records have 0).
                if bucket["latest"] is None or rec.get("absframe", 0) > bucket["latest"].get("absframe", 0):
                    bucket["latest"] = rec

            return {
                "success": True,
                "data": {
                    "summary": summary,
                    "total_count": len(records),
                    "interface_left_out": interface_left_out,
                    "notes": notes,
                },
            }
        except Exception as e:
            log_message(f"get_error_summary failed: {e}", LogLevel.ERROR)
            return {"success": False, "error": f"Exception summarizing errors: {e}"}

    def get_python_exceptions(self, limit: int = 50, include_interface: bool = True) -> Result:
        """Filter aggregated records for Python-flavored exceptions (failed
        callbacks first). ``include_interface`` as in get_cook_errors."""
        try:
            # No shader finding is wanted here, so no shader is compiled for one.
            records, interface_left_out, notes = self._collect_all_errors(
                include_interface=include_interface,
                kinds=tuple(k for k in KINDS if k != "glsl_info"))
            records = sorted(records, key=lambda r: r.get("kind") != "script_error")

            exceptions: List[Dict[str, Any]] = []
            for rec in records:
                if len(exceptions) >= limit:
                    break
                # W-A1 folded op.warnings() into the shared aggregator for the three
                # authorized error tools (get_td_node_errors/get_error_summary/
                # get_cook_errors). get_python_exceptions was NOT in that scope, and
                # its `"dat" in op_type` heuristic below would misclassify any plain
                # DAT-family warning (op_type contains "DAT") as a Python exception.
                # Keep this tool to its pre-wave sources (Error DAT rows + op.errors())
                # by dropping the warnings-sourced kinds. A GLSL compile failure is a
                # shader break, not a Python exception, so it is excluded too.
                if rec.get("kind") in ("op_warnings", "glsl_compile_failure"):
                    continue
                op_type = (rec.get("type") or "").lower()
                message = rec.get("message") or ""
                is_python = (
                    "python" in op_type
                    or "script" in op_type
                    or "dat" in op_type
                    or "Traceback" in message
                    or "Exception" in message
                    or "Error:" in message
                    or "NameError" in message
                    or "AttributeError" in message
                    or "TypeError" in message
                    or "ValueError" in message
                    or "SyntaxError" in message
                )
                if is_python:
                    exceptions.append(rec)

            return {
                "success": True,
                "data": {
                    "exceptions": exceptions,
                    "total_count": len(exceptions),
                    "interface_left_out": interface_left_out,
                    "notes": notes,
                },
            }
        except Exception as e:
            log_message(f"get_python_exceptions failed: {e}", LogLevel.ERROR)
            return {"success": False, "error": f"Exception filtering Python errors: {e}"}

    # ------------------------------------------------------------------
    # Maintenance
    # ------------------------------------------------------------------

    def clear_errors(self) -> Result:
        """Clear every Error DAT we can find (best-effort)."""
        try:
            error_dats = self._find_all_error_dats()
            if not error_dats:
                return {"success": False, "error": "No Error DAT found"}

            cleared = []
            for dat in error_dats:
                if hasattr(dat, "clear") and callable(dat.clear):
                    try:
                        dat.clear()
                        cleared.append(str(dat.path))
                    except Exception as e:
                        log_message(f"Failed to clear {dat.path}: {e}", LogLevel.WARNING)

            if not cleared:
                return {"success": False, "error": "Error DATs found but none support clear()"}

            return {"success": True, "data": {"cleared_paths": cleared}}
        except Exception as e:
            return {"success": False, "error": f"Exception clearing errors: {e}"}


# Singleton instance for use by controllers
error_monitor = ErrorMonitorService()
