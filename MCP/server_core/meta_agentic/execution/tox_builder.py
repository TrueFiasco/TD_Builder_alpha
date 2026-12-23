"""
TOX Builder - Build TouchDesigner .tox component files from design specs.
"""

import subprocess
from pathlib import Path
from typing import Optional
import logging

logger = logging.getLogger(__name__)

from paths import resolve_td_tool, td_tool_missing_error

from .toe_builder_bridge import (ToeBuilderBridge, _truthy, _DESIGN, _LAYOUT, COMP_TILE_W,
                                 COMP_TILE_H, build_file_text)

# Hang-guard for the toecollapse subprocess. Generous (toecollapse is normally fast);
# this only catches a genuinely stuck process so the build can't block forever. NOTE:
# the MCP *client* may impose a much shorter tool-call timeout (~45s) that the server
# cannot override — on a client timeout the .tox usually still completes on disk.
COLLAPSE_TIMEOUT_S = 300


class ToxBuilder(ToeBuilderBridge):
    """Builder for TOX (component) files."""

    def build_tox(self, design: dict, component_name: str = None) -> Optional[Path]:
        """Convert TD Designer network_design JSON to TOX file."""
        self.log("=" * 60)
        self.log("Building TOX from TD Designer output")
        self.log("=" * 60)

        network = design.get("network_design", design)
        component_name = component_name or network.get("project", "component")
        # Ticket 17: a .tox is a standalone component by default -- shader/script text is
        # embedded in its DATs and nothing is linked on disk (a .toe too, since ticket 72).
        # "standalone": false (a .tox meant for one project) links files relatively instead.
        self.standalone = _truthy(network.get("standalone", True))
        self._reset_file_tracking()
        self._artifact = f"{component_name}.tox"
        # Ticket 78: one node for a component the design describes twice, and a stop,
        # before any file is written, on a part of the design no build would write.
        network = self._settle(network, as_tox=True, root=component_name)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.project_dir = self._fresh_working_folder(self._artifact)
        self.toc_entries = []
        self._placed = {}
        self._plan_layout(network, component_name, _LAYOUT.with_parent_groups(network))

        self._build_connection_map(network.get("connections", []))
        # BUG-3: prime component interfaces before ANY op writes (design order is
        # arbitrary; a consumer may be written before its palette/external_tox comp).
        self._prepass_component_io(network)
        # BUG-012 FIX: Extract table_data for Table DAT operators
        self.table_data_map = network.get("table_data", {})

        self.log("[1/4] Writing build file...")
        self._write_file(".build", build_file_text())  # ticket 100: one fixed number, see TD_BUILD_WRITTEN

        self.log("[2/4] Creating root component...")
        comp_n = (f"COMP:base\n{_LAYOUT.tile_line(*_LAYOUT.TOX_ROOT_TILE)}\n"
                  "flags =  parlanguage 0\nend\n")
        self._write_file(f"{component_name}.n", comp_n)
        parm_content = """?
?
"""
        self._write_file(f"{component_name}.parm", parm_content)
        (self.project_dir / component_name).mkdir(exist_ok=True)

        flat_operators = network.get("operators", [])
        if flat_operators:
            self.log(f"[3/4] Writing {len(flat_operators)} operators...")

            # =================================================================
            # BUG-022 FIX: Respect 'parent' field for operator hierarchy
            # Group operators by parent, write containers first, then children
            # =================================================================

            # Step 1: Identify parent containers and group children (core/design.py, the
            # one reading of the "parent" form): parent name -> the operators that name
            # it, the operators that name none, and those by name. The reader leaves out
            # what is not an object; a build stops on it.
            for op in flat_operators:
                if not isinstance(op, dict):
                    raise ValueError(
                        f"\"operators\" must be a list of objects such as "
                        f"{{\"name\": \"noise1\", \"type\": \"TOP:noise\"}}; got {str(op)[:60]!r}.")
            parent_containers, root_operators, container_ops = _DESIGN.parent_groups(network)
            self._parented = {f"{component_name}/{parent}/{child.get('name')}"
                              for parent, group in parent_containers.items() for child in group}

            # Step 2: Write parent containers first (create directories)
            for parent_name in parent_containers.keys():
                if parent_name in container_ops:
                    # Parent is in our operators list, write it as container
                    parent_op = container_ops[parent_name]
                    container_path = f"{component_name}/{parent_name}"

                    # Determine container type/position. Honour the declared type/family via
                    # the shared resolver (BUG 2) instead of a blind COMP:{op_type}, so e.g.
                    # type:"geometry" -> COMP:geo (not COMP:geometry).
                    op_type = parent_op.get("type", "base")
                    family = parent_op.get("family", "COMP")
                    position = self._position(parent_op, self._auto_default(
                        parent_op, component_name, parent_name, _LAYOUT.CONTAINER_HOME))
                    td_type = self._map_op_type(op_type, component_name, family)

                    # Write container .n file (honor the parent COMP's render/display flags — BUG-2)
                    n_content = f"""{td_type}
tile {position[0]} {position[1]} {COMP_TILE_W} {COMP_TILE_H}
flags =  {self._flags_tokens(parent_op.get("flags", {}) or {})}parlanguage 0
end
"""
                    self._write_file(f"{container_path}.n", n_content)
                    # Apply the parent container's own parameters (instancing/material/...),
                    # its custom parameters split off first (BUG-K).
                    custom, parent_params, custom_lines = self._custom_pars(
                        parent_op, parent_name, td_type, self._parameters(parent_op))
                    parm_lines = ["?"]
                    parm_lines += self._param_lines(
                        self._writer_params(parent_op, parent_params), td_type,
                        op_type, container_path, component_name, parent_name)
                    parm_lines += custom_lines
                    parm_lines.append("?")
                    self._write_file(f"{container_path}.parm", "\n".join(parm_lines) + "\n")
                    if custom:
                        self._write_custom_parameters(container_path, *custom)

                    # Create container directory
                    (self.project_dir / container_path).mkdir(parents=True, exist_ok=True)
                    self.log(f"    Created container: {parent_name}")
                else:
                    # Parent not in operators list - create implicit container
                    container_path = f"{component_name}/{parent_name}"
                    home = self._auto_default({}, component_name, parent_name,
                                              _LAYOUT.CONTAINER_HOME)
                    n_content = f"""COMP:base
tile {home[0]} {home[1]} {COMP_TILE_W} {COMP_TILE_H}
flags =  parlanguage 0
end
"""
                    self._write_file(f"{container_path}.n", n_content)
                    self._write_file(f"{container_path}.parm", "?\n?\n")
                    (self.project_dir / container_path).mkdir(parents=True, exist_ok=True)
                    self.log(f"    Created implicit container: {parent_name}")

            # Step 3: Write root-level operators (excluding ones we made into containers)
            for idx, op in enumerate(root_operators):
                op_name = op.get("name")
                if op_name not in parent_containers:
                    # Not a parent container, write as regular operator
                    self._write_operator(op, component_name, idx)

            # Step 4: Write child operators into their parent containers
            for parent_name, children in parent_containers.items():
                container_path = f"{component_name}/{parent_name}"
                for idx, op in enumerate(children):
                    self._write_operator(op, container_path, idx)

        for container in network.get("containers", []):
            self._write_container(container, component_name)

        # Ticket 17: nodes this build put on top of each other -- advice, never a failure.
        self._advise_overlaps()

        if not self.standalone and self._linked_files:
            folders = sorted({p.split("/")[0] + "/" if "/" in p else p
                              for p in self._linked_files})
            w = (f"This .tox links {len(self._linked_files)} file(s) by relative path and "
                 f"TouchDesigner resolves them against the folder of the open .toe: copy "
                 f"{', '.join(repr(f) for f in folders)} from the output folder to sit "
                 f"beside the .toe that loads this component.")
            self.build_warnings.append(w)
            self.log(f"    WARNING: {w}")
        # Ticket 72: name files an earlier linked build left that this one ignores.
        self._report_unused_files()

        toc_path = self._write_tox_toc(component_name)
        self._write_component_summary(component_name)
        tox_path = self._collapse_tox(component_name)

        if tox_path:
            self.log("=" * 60)
            self.log(f"[SUCCESS] Created: {tox_path}")
            self.log(f"         Size: {tox_path.stat().st_size} bytes")
            self.log("=" * 60)

        return tox_path

    def _toc_sort_key(self, filepath):
        ext_priority = {".n": 0, ".cparm": 1, ".parm": 2, ".panel": 3, ".network": 4}
        parts = filepath.rsplit(".", 1)
        if len(parts) == 2:
            ext = "." + parts[1]
            base = parts[0]
        else:
            ext = ""
            base = filepath
        priority = ext_priority.get(ext, 5)
        depth = filepath.count("/") + filepath.count("\\")
        return (depth, base, priority, filepath)

    def _write_tox_toc(self, component_name: str) -> Path:
        self.log("[4/4] Writing TOC...")
        sorted_entries = sorted(self.toc_entries, key=self._toc_sort_key)
        header = "# 4 0 0 0 1"
        lines = [header] + sorted_entries
        toc_content = "\n".join(lines) + "\n"
        toc_path = self.output_dir / f"{component_name}.tox.toc"
        toc_path.write_text(toc_content, encoding="utf-8", newline="\n")
        self.log(f"  Created TOC with {len(sorted_entries)} entries")
        return toc_path

    def _collapse_tox(self, component_name: str) -> Optional[Path]:
        self.log("[5/4] Collapsing to TOX...")
        tox_path = self.output_dir / f"{component_name}.tox"

        # Resolve the tool BEFORE touching the previous .tox: no TouchDesigner, no change.
        toecollapse = resolve_td_tool("toecollapse")
        if toecollapse is None:
            self.log(f"[ERROR] {td_tool_missing_error('toecollapse')}")
            return None

        # The previous .tox is set aside (kept under Backup/ if it was changed since the
        # builder wrote it) and put back if the collapse does not produce one.
        guard = self._guard(tox_path.name)
        token = guard.set_aside(tox_path.name)
        made = None
        try:
            made = self._run_tox_collapse(toecollapse, component_name, tox_path)
        finally:
            if made:
                guard.settle(token, tox_path.name)
            else:
                guard.restore(token)
        return made

    def _run_tox_collapse(self, toecollapse, component_name: str, tox_path: Path) -> Optional[Path]:
        # Pass the .toc file path, not the .dir directory
        toc_path = self.output_dir / f"{component_name}.tox.toc"
        try:
            result = subprocess.run(
                [str(toecollapse), str(toc_path)],
                capture_output=True, text=True, timeout=COLLAPSE_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            # A genuinely stuck toecollapse — fail cleanly instead of blocking forever.
            self.log(
                f"[ERROR] toecollapse exceeded {COLLAPSE_TIMEOUT_S}s and was aborted. "
                f"If your MCP client also reported a timeout (~45s) the build may still have "
                f"completed on disk at {tox_path} — check there before rebuilding."
            )
            return None

        # Check for subprocess errors
        if result.returncode != 0:
            self.log(f"[ERROR] toecollapse failed with return code {result.returncode}")
            if result.stderr:
                self.log(f"  stderr: {result.stderr}")
            return None

        if tox_path.exists() and tox_path.stat().st_size > 50:
            return tox_path
        else:
            self.log(f"[ERROR] Collapse failed: {result.stderr}")
            return None


def build_tox_from_design(design: dict, output_dir: Path, component_name: str = None) -> Optional[Path]:
    """Convenience function to build TOX from TD Designer output."""
    builder = ToxBuilder(output_dir)
    return builder.build_tox(design, component_name)
