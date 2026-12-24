"""
TOX Builder - Build TouchDesigner .tox component files from design specs.
"""

from pathlib import Path
from typing import Optional
import logging

logger = logging.getLogger(__name__)

from paths import resolve_td_tool, td_tool_missing_error

from . import packing
from .toe_builder_bridge import ToeBuilderBridge, _truthy, _LAYOUT, _OP_NAMES, build_file_text


class ToxBuilder(ToeBuilderBridge):
    """Builder for TOX (component) files."""

    def build_tox(self, design: dict, project_name: str = None) -> Optional[Path]:
        """Convert TD Designer network_design JSON to TOX file.

        `project_name` is the file's name and may hold any character a file name may; the
        component inside has its legal form (ticket 209)."""
        self.log("=" * 60)
        self.log("Building TOX from TD Designer output")
        self.log("=" * 60)

        network = self._design_itself(design)
        project_name = project_name or network.get("project", "component")
        component_name = _OP_NAMES.legal_name(project_name)
        # Ticket 17: a .tox is a standalone component by default -- shader/script text is
        # embedded in its DATs and nothing is linked on disk (a .toe too, since ticket 72).
        # "standalone": false (a .tox meant for one project) links files relatively instead.
        self.standalone = _truthy(network.get("standalone", True))
        self._reset_file_tracking()
        self._artifact = f"{project_name}.tox"
        if component_name != str(project_name):
            self._adjusted[
                f"project '{project_name}': the component in {self._artifact} is named "
                f"'{component_name}' (TouchDesigner takes the letters A to Z, digits and "
                f"underscores in a name)"] = True
        # Ticket 78: one node for a component the design describes twice, and a stop,
        # before any file is written, on a part of the design no build would write.
        network = self._settle(network, as_tox=True, root=component_name)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.project_dir = self._fresh_working_folder(self._artifact)
        self.toc_entries = []
        self._placed = {}
        self._plan_layout(network, component_name)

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

        # (An operator that names a "parent" stands inside it in the network ``_settle``
        # gave back: core/parent_form.py, the one reading of that form, BUG-022, ticket 97.)
        operators = network.get("operators", [])
        if operators:
            self.log(f"[3/4] Writing {len(operators)} operators...")
            for idx, op in enumerate(operators):
                self._write_operator(op, component_name, idx)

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

        toc_path = self._write_tox_toc(project_name)
        self._write_component_summary(project_name)
        tox_path = self._collapse_tox(project_name)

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

    def _write_tox_toc(self, project_name: str) -> Path:
        self.log("[4/4] Writing TOC...")
        sorted_entries = sorted(self.toc_entries, key=self._toc_sort_key)
        header = "# 4 0 0 0 1"
        lines = [header] + sorted_entries
        toc_content = "\n".join(lines) + "\n"
        toc_path = self.output_dir / f"{project_name}.tox.toc"
        toc_path.write_text(toc_content, encoding="utf-8", newline="\n")
        self.log(f"  Created TOC with {len(sorted_entries)} entries")
        return toc_path

    def _collapse_tox(self, project_name: str) -> Optional[Path]:
        self.log("[5/4] Collapsing to TOX...")
        tox_path = self.output_dir / f"{project_name}.tox"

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
            made = self._run_tox_collapse(toecollapse, project_name, tox_path)
        finally:
            if made:
                guard.settle(token, tox_path.name)
            else:
                guard.restore(token)
        return made

    def _run_tox_collapse(self, toecollapse, project_name: str, tox_path: Path) -> Optional[Path]:
        """Pack and check the .tox: None when toecollapse failed; a file that lacks an entry
        of its .toc is removed and raises packing.PackedFileIncomplete."""
        return packing.pack(toecollapse, self.output_dir / f"{project_name}.tox.toc",
                            self.log, self._warn)


def build_tox_from_design(design: dict, output_dir: Path, component_name: str = None) -> Optional[Path]:
    """Convenience function to build TOX from TD Designer output."""
    builder = ToxBuilder(output_dir)
    return builder.build_tox(design, component_name)
