"""Lossless Parser - .toe.dir to Extended JSON with perfect round-trip fidelity.

Migrated from C:/TD_Projects/gpt/toe_to_json_LOSSLESS.py
Adapted to use unified system data models and schema.
"""

import json
import base64
import re
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime

import sys
from pathlib import Path as PathLib
sys.path.insert(0, str(PathLib(__file__).parent.parent))

from core.models import (
    TDNetwork, Operator, Connection, Metadata, Position, Flags,
    OperatorFamily, FormatLayer, LosslessData, Statistics, ExtraFile, Input
)
from core.models import ParameterValue, ExpressionLanguage, ParameterMode
from core.component_manifest import constant_and_text, parm_quoted_fields, quoted_lines
from core.operator_registry import OperatorRegistry
from core.unpacking import on_disk, without_number

_PROJECT_FILES = ('.build', '.start', '.grps', '.root', '.parm', '.application')


class LosslessParser:
    """
    Parse .toe.dir to Extended JSON (Layer 4: Lossless format).

    Captures EVERY file for 100% round-trip fidelity:
    - Reads .toc to get complete file list
    - Captures ALL files (not just .n and .parm)
    - Handles binary files via base64 encoding
    - Preserves exact .toc ordering
    """

    def __init__(
        self,
        toe_dir: Path,
        registry: Optional[OperatorRegistry] = None,
        unwrap_palette: bool = False,
        name: Optional[str] = None,
    ):
        """
        Initialize lossless parser.

        Args:
            toe_dir: Path to .toe.dir or .tox.dir directory
            registry: Optional OperatorRegistry for validation
            unwrap_palette: When True, unwrap the `/name/name` palette
                wrapper structure (icon+help wrapper around the inner
                component). Used by the palette-embedding pipeline.
            name: The packed file's own name ("show.toe"), when the folder has
                another one (core/unpacking.py unpacks under a short name).
        """
        self.toe_dir = Path(toe_dir)
        self.name = (name or self.toe_dir.name).removesuffix('.dir')
        self.registry = registry
        self.unwrap_palette = unwrap_palette

        self.operators: Dict[str, Operator] = {}  # Key: path
        self.raw_files: Dict[str, Dict[str, Any]] = {}
        self.toc_order: List[str] = []
        self.toc_raw_lines: List[str] = []
        self.toc_disk_paths: Dict[str, str] = {}
        self.metadata: Optional[Metadata] = None
        self.not_read: List[str] = []  # lines nothing here can take in, each with its file
        self._listed: Dict[str, str] = {}  # a file's name in the project -> its .toc line

    def parse(self, verbose: bool = True) -> TDNetwork:
        """
        Parse .toe.dir to TDNetwork (Extended JSON format).

        Args:
            verbose: Print progress messages

        Returns:
            TDNetwork with format_layer="lossless"
        """
        if verbose:
            print(f"Parsing {self.toe_dir} (LOSSLESS MODE)")
            print("=" * 70)

        # Find and parse .toc
        toc_file = self._find_toc_file()
        if not toc_file:
            raise FileNotFoundError(
                f"No .toc file found for {self.toe_dir}: the list of its files, "
                f"'{self.toe_dir.stem}.toc', has to lie beside it")

        if verbose:
            print(f"Reading: {toc_file}")

        all_files = self._parse_toc(toc_file)

        if verbose:
            print(f"Found {len(all_files)} files in .toc")

        # Parse metadata
        self._parse_metadata()

        # Capture ALL files
        self._capture_all_files(all_files, verbose)

        # Build hierarchy
        self._build_hierarchy()

        # Unwrap palette wrapper if requested (palette TOXs nest the real
        # component inside a /name/name wrapper with icon + help children).
        if self.unwrap_palette:
            self._unwrap_palette_structure(verbose=verbose)

        # Extract connections
        connections = self._extract_connections()

        # Generate statistics
        statistics = self._generate_statistics(connections)

        if verbose:
            print(f"\n[OK] Parsed {len(self.operators)} operators")
            print(f"[OK] Captured {len(self.raw_files)} raw files")

        # Assemble TDNetwork
        network = TDNetwork(
            format_version="2.0.0",
            format_layer=FormatLayer.LOSSLESS,
            metadata=self.metadata,
            operators=list(self.operators.values()),
            connections=connections,
            lossless_data=LosslessData(
                raw_files=self.raw_files,
                toc_order=self.toc_order,
                toc_raw_lines=self.toc_raw_lines,
                toc_disk_paths=self.toc_disk_paths,
            ),
            statistics=statistics,
            not_read=self.not_read,
        )

        return network

    def _find_toc_file(self) -> Optional[Path]:
        """The .toc beside the folder, "x.toe.toc" for "x.toe.dir". Another one there is the
        list of another project (ticket 252: it was taken, and half of this one was missing)."""
        toc_file = self.toe_dir.with_suffix('.toc')
        return toc_file if self.toe_dir.suffix == '.dir' and toc_file.exists() else None

    def _parse_toc(self, toc_file: Path) -> List[str]:
        """Parse .toc and preserve raw lines + duplicate filename mapping.

        TouchDesigner `.toc` can include duplicate disambiguators like:
          `project1/audioAnalysis/snare.n 2`

        In expanded `.toe.dir`/`.tox.dir`, those files appear on disk as:
          `project1/audioAnalysis/snare.n.2`
        """
        content = toc_file.read_text(encoding='utf-8')

        toc_raw_lines: List[str] = []
        toc_order: List[str] = []
        toc_disk_paths: Dict[str, str] = {}

        for raw in content.splitlines():
            line = raw.strip()
            if not line:
                continue

            toc_raw_lines.append(line)

            # Header/comment lines are preserved but not treated as files
            if line.startswith('#'):
                continue

            disk_path = self._toc_line_to_disk_path(line)
            toc_order.append(line)
            toc_disk_paths[line] = disk_path

        self.toc_raw_lines = toc_raw_lines
        self.toc_order = toc_order
        self.toc_disk_paths = toc_disk_paths
        self._listed = {without_number(line): line for line in toc_order}
        self._listed_lower = {name.lower() for name in self._listed}
        return toc_order

    def _toc_line_to_disk_path(self, toc_line: str) -> str:
        """Map a `.toc` entry to the on-disk file name inside `.toe.dir`."""
        return on_disk(toc_line)

    def _file_of(self, path: str) -> Optional[Path]:
        """The file the project calls `path` ("box/snare.parm"), numbered or not. None when
        the list has that name in other capitals only: Windows would open that file, and it
        belongs to another operator."""
        line = self._listed.get(path)
        if line is None and path.lower() in self._listed_lower:
            return None
        return self.toe_dir / self.toc_disk_paths.get(line, path)

    def _read_file(self, path: Path) -> tuple:
        """(content, is it base64) of a file, byte for byte. Reading it as text would turn the
        byte 13 into 10, and a .table or .text holds lengths as well as letters: 13 rows came
        back as 10 (ticket 252)."""
        data = path.read_bytes()
        try:
            return data.decode('utf-8'), False
        except UnicodeDecodeError:
            return base64.b64encode(data).decode('ascii'), True

    def _leave_out(self, line: str, file: str):
        """Note a line that says nothing this parser knows; the answer names it."""
        line = ' '.join(line.split())
        self.not_read.append(f"'{line if len(line) <= 60 else line[:57] + '...'}' in '{file}'")

    def _numbers(self, line: str, file: str, kind=float) -> Optional[List]:
        """The numbers after the first word of a line, or None."""
        try:
            return [kind(word) for word in line.split()[1:]]
        except ValueError:
            self._leave_out(line, file)
            return None

    def _parse_metadata(self):
        """Parse metadata from special files (.build, .start)."""
        # Determine mode
        ending = Path(self.name).suffix.lower()
        mode = "toe" if ending == '.toe' else "tox"
        project_name = self.name[:-4] if ending in ('.toe', '.tox') else self.name

        metadata_dict = {
            "project_name": project_name,
            "mode": mode,
            "root_comp": ("project1" if mode == "toe" else project_name),
            "cookrate": 60,
            "realtime": True
        }

        # Parse .build
        build_file = self.toe_dir / '.build'
        if build_file.exists():
            for line in build_file.read_text(encoding='utf-8').strip().split('\n'):
                parts = line.split(None, 1)
                if len(parts) == 2:
                    key, value = parts
                    if key == 'version':
                        metadata_dict['td_version'] = value
                    elif key == 'build':
                        metadata_dict['build_number'] = value
                    elif key == 'time':
                        metadata_dict['build_date'] = value

        # Parse .start
        start_file = self.toe_dir / '.start'
        if start_file.exists():
            for line in start_file.read_text(encoding='utf-8').strip().split('\n'):
                parts = line.split()
                if len(parts) >= 2:
                    if parts[0] == 'cookrate':
                        try:   # 59.94 and 29.97 are usual in video work
                            rate = float(parts[1])
                            metadata_dict['cookrate'] = int(rate) if rate.is_integer() else rate
                        except ValueError:
                            self._leave_out(line, '.start')
                    elif parts[0] == 'realtime':
                        metadata_dict['realtime'] = parts[1] == 'on'

        # Add timestamp
        metadata_dict['created_at'] = datetime.now().isoformat()

        self.metadata = Metadata(**metadata_dict)

    def _capture_all_files(self, all_files: List[str], verbose: bool):
        """Capture EVERY file from .toc."""
        if verbose:
            print("\nCapturing files...")

        for idx, file_path in enumerate(all_files, 1):
            if verbose and idx % 100 == 0:
                print(f"  Progress: {idx}/{len(all_files)}")

            if not file_path:
                continue

            disk_path = self.toc_disk_paths.get(file_path) or self._toc_line_to_disk_path(file_path)
            own_name = without_number(file_path)

            # Metadata files
            if own_name in _PROJECT_FILES:
                self._capture_raw_file(file_path, disk_path=disk_path)
                continue

            # Operator definition files
            if own_name.endswith('.n'):
                # Capture raw .n for perfect round-trip
                self._capture_raw_file(file_path, disk_path=disk_path)
                self._parse_operator(file_path, disk_path=disk_path)
                continue

            # Operator parameter files
            if own_name.endswith('.parm'):
                # Capture raw .parm for perfect round-trip
                self._capture_raw_file(file_path, disk_path=disk_path)
                continue

            # All other files
            self._capture_extra_or_raw_file(file_path, disk_path=disk_path)

    def _capture_raw_file(self, toc_path: str, disk_path: Optional[str] = None):
        """Capture a file from `.toc` (store under toc_path, read from disk_path)."""
        disk_path = disk_path or toc_path
        full_path = self.toe_dir / disk_path
        if not full_path.exists():
            return

        content, is_binary = self._read_file(full_path)
        self.raw_files[toc_path] = {
            'content': content,
            'is_binary': is_binary
        }

    def _capture_extra_or_raw_file(self, toc_path: str, disk_path: Optional[str] = None):
        """Capture extra file (attached to operator or standalone)."""
        # Determine if this belongs to an operator
        base_path, _, extension = without_number(toc_path).rpartition('.')
        op_path = '/' + base_path if not base_path.startswith('/') else base_path

        disk_path = disk_path or toc_path
        full_path = self.toe_dir / disk_path
        if not full_path.exists():
            return

        content, is_binary = self._read_file(full_path)
        extra_file = ExtraFile(content=content, is_binary=is_binary)

        # Always store in raw_files for true lossless round-trip
        self.raw_files[toc_path] = {
            'content': content,
            'is_binary': is_binary
        }

        # Try to attach to operator
        if op_path in self.operators:
            self.operators[op_path].extra_files[extension] = extra_file
        # else: already stored in raw_files above

    def _parse_operator(self, node_path: str, disk_path: Optional[str] = None):
        """Parse operator from .n file."""
        disk_path = disk_path or self._toc_line_to_disk_path(node_path)
        node_file = self.toe_dir / disk_path
        if not node_file.exists():
            return

        # Extract operator name/path (ignore duplicate suffix in `.toc` line)
        op_path = without_number(node_path).removesuffix('.n')
        full_path = f"/{op_path}"
        parent, _, op_name = op_path.rpartition('/')
        parent_path = f"/{parent}" if parent else None

        lines = quoted_lines(node_file.read_bytes().decode('utf-8').strip()) or ['']

        # Parse operator type
        op_type_line = lines[0].strip()
        if ':' in op_type_line:
            family_str, specific_type = op_type_line.split(':', 1)
            family_str = family_str.upper()
        else:
            family_str = "UNKNOWN"
            specific_type = op_type_line

        # Convert to OperatorFamily
        try:
            family = OperatorFamily(family_str)
        except ValueError:
            # An operator of no family TouchDesigner has
            self._leave_out(op_type_line, node_path)
            return

        # Create operator
        operator = Operator(
            path=full_path,
            name=op_name,
            family=family,
            type=specific_type.lower(),
            parent=parent_path,
            flags=Flags()
        )

        # Parse .n file content
        i = 1
        viewport_pos = None
        tile_pos = None

        while i < len(lines):
            line = lines[i].strip()
            i += 1

            if not line or line == 'end':
                continue

            if line.startswith('v '):
                viewport_pos = self._numbers(line, node_path)
            elif line.startswith('tile '):
                tile_pos = self._numbers(line, node_path, int)
            elif line.startswith('flags ='):
                flags_str = line.replace('flags =', '').strip()
                parts = flags_str.split()
                flags_dict = {}
                for j in range(0, len(parts), 2):
                    if j + 1 < len(parts):
                        flags_dict[parts[j]] = parts[j + 1]

                operator.flags = Flags(
                    display=flags_dict.get('display', 'off') == 'on',
                    render=flags_dict.get('render', 'off') == 'on',
                    bypass=flags_dict.get('bypass', 'off') == 'on',
                    lock=flags_dict.get('lock', 'off') == 'on',
                    viewer=flags_dict.get('viewer', 'off') in ('on', '1', 'true', 'True'),
                    current=flags_dict.get('current', 'off') in ('on', '1', 'true', 'True'),
                    pickable=flags_dict.get('pickable', 'off') == 'on',
                    activate=flags_dict.get('activate', 'off') == 'on',
                    expose=flags_dict.get('expose', 'on') != 'off',
                )

                # Store ALL flags for lossless round-trip (preserves unknown flags like 'activate')
                operator.custom_data['raw_flags'] = flags_dict

                # Preserve important non-flag metadata needed for expression evaluation
                if 'parlanguage' in flags_dict:
                    try:
                        operator.custom_data['parlanguage'] = int(flags_dict['parlanguage'])
                    except ValueError:
                        operator.custom_data['parlanguage'] = flags_dict['parlanguage']
            elif line == 'inputs' or line == 'inputs:':
                i = self._parse_inputs_block(lines, i, operator, node_path)
            elif line == 'exports' or line == 'exports:':
                # Parse exports block - list of exported operators/parameters
                i, exports_list = self._parse_exports_block(lines, i)
                if exports_list:
                    operator.custom_data['exports'] = exports_list
            elif line.startswith('dict '):
                # dict line contains hex-encoded pickle data
                dict_data = line[5:].strip()  # Skip "dict " prefix
                if dict_data:
                    operator.custom_data['dict'] = dict_data
            elif line.startswith('color '):
                # color r g b [a] - preserve for round-trip
                color = self._numbers(line, node_path)
                if color:
                    operator.custom_data['color'] = color

        # Set position if found
        if viewport_pos or tile_pos:
            operator.position = Position(viewport=viewport_pos, tile=tile_pos)

        # Parse parameters
        parm_file = self._file_of(f"{op_path}.parm")
        if parm_file is not None and parm_file.exists():
            self._parse_parameters(parm_file, operator)

        self.operators[full_path] = operator

    def _parse_inputs_block(self, lines: List[str], start_idx: int, operator: Operator,
                            file: str) -> int:
        """Parse inputs block."""
        i = start_idx
        while i < len(lines) and lines[i].strip() != '{':
            i += 1
        i += 1

        while i < len(lines):
            line = lines[i].strip()
            i += 1
            if line == '}':
                break
            if line and not line.startswith('#'):
                parts = line.split(None, 1)
                if len(parts) < 2 or not parts[0].isdigit():
                    self._leave_out(line, file)
                    continue
                operator.inputs.append(Input(
                    index=int(parts[0]),
                    src=parts[1].strip()
                ))
        return i

    def _parse_exports_block(self, lines: List[str], start_idx: int) -> tuple:
        """Parse exports block - returns (new_index, list_of_exports).

        Format:
            exports
            {
            ExportName1
            ExportName2
            }
        """
        i = start_idx
        exports = []

        # Find opening brace
        while i < len(lines) and lines[i].strip() != '{':
            i += 1
        i += 1  # Skip the '{'

        # Read export names until closing brace
        while i < len(lines):
            line = lines[i].strip()
            i += 1
            if line == '}':
                break
            if line and not line.startswith('#'):
                exports.append(line)

        return i, exports

    def _parse_parameters(self, parm_file: Path, operator: Operator):
        """Parse parameters from .parm file."""
        content = parm_file.read_bytes().decode('utf-8')
        for raw_line in quoted_lines(content):
            line = raw_line.strip()
            if line == '?' or not line:
                continue

            # .parm line format (observed):
            #   <name> <mode:int> <value>
            #   <name> <mode:int> <const> <expr...>   (expression/bind/export-like modes)
            parts = line.split(None, 2)
            if len(parts) < 3 or not re.fullmatch(r'-?\d+', parts[1]):
                self._leave_out(line, parm_file.relative_to(self.toe_dir).as_posix())
                continue
            param_name, td_mode = parts[0], int(parts[1])

            # TD mode 0 is a plain constant; keep it as a raw string for builder friendliness.
            if td_mode == 0:
                operator.parameters[param_name] = parts[2]
                continue

            # Non-zero modes: preserve the TD mode integer and (when present) the expression payload.
            const_val, expr_val = constant_and_text(parts[2])
            if expr_val:
                operator.parameters[param_name] = ParameterValue(
                    value=const_val,
                    expression=expr_val,
                    language=ExpressionLanguage.PYTHON,
                    mode=ParameterMode.EXPRESSION,
                    td_mode=td_mode,
                )
            else:
                operator.parameters[param_name] = ParameterValue(
                    value=const_val,
                    language=ExpressionLanguage.PYTHON,
                    mode=ParameterMode.CONSTANT,
                    td_mode=td_mode,
                )

    def _build_hierarchy(self):
        """Build parent-child relationships."""
        for op in self.operators.values():
            if op.parent and op.parent in self.operators:
                parent_op = self.operators[op.parent]
                child_path = op.path
                if child_path not in parent_op.children:
                    parent_op.children.append(child_path)

    def _extract_connections(self) -> List[Connection]:
        """Extract connections from operator inputs."""
        connections = []
        for op in self.operators.values():
            for input_obj in op.inputs:
                connections.append(Connection(
                    source=self._source_path(op, input_obj.src),
                    target=op.path,
                    target_input=input_obj.index
                ))
            connections += self._component_wires(op)
        return connections

    @staticmethod
    def _source_path(op: Operator, source: str) -> str:
        """The path of a wire's source: a name is looked up beside the operator."""
        return source if source.startswith('/') else f"{op.parent or ''}/{source}"

    def _component_wires(self, op: Operator) -> List[Connection]:
        """The wires into a component. Its .n file has none: TouchDesigner keeps them in
        <component>.network, one row of three lines for each In op, `<number> <source>`, the
        In op's name and its family. A source "" is a connector nothing is wired to."""
        file = op.extra_files.get('network')
        if file is None or file.is_binary:
            return []
        lines = [line.strip() for line in quoted_lines(file.content)]
        if 'compinputs' not in lines:
            return []
        wires, rows = [], iter(lines[lines.index('compinputs') + 1:])
        for line in rows:
            if line in ('', '{'):
                continue
            if line == '}':
                break
            fields = [field for field, _quoted in parm_quoted_fields(line)]
            in_op, _family = next(rows, ''), next(rows, '')
            if len(fields) < 2 or not fields[0].isdigit():
                self._leave_out(line, f"{op.path[1:]}.network")
            elif fields[1]:
                wires.append(Connection(source=self._source_path(op, fields[1]), target=op.path,
                                        target_input=int(fields[0]), in_op=in_op))
        return wires

    def _unwrap_palette_structure(self, verbose: bool = True) -> None:
        """Unwrap the /name/name palette wrapper structure.

        Palette TOX files have an outer wrapper component that contains the
        real component plus 'icon' and 'help' children, e.g.:
            /audioAnalysis/audioAnalysis/...   (the real component)
            /audioAnalysis/icon                (wrapper-level icon)
            /audioAnalysis/help                (wrapper-level help)

        This method flattens to:
            /audioAnalysis/...

        Removes the wrapper-level icon/help operators, hoists the inner
        component to the root path, and remaps every child path,
        toc_order entry, raw_files key, and toc_disk_paths key
        accordingly.

        Ported from `td_builder_workspace/parsers/toe_to_json_LOSSLESS.py`
        (BUG-004: Complete lossless parser for palette TOX embedding).
        """
        # Find the single root operator (path with exactly one slash).
        root_paths = [p for p in self.operators.keys() if p.count('/') == 1]
        if len(root_paths) != 1:
            if verbose:
                print(f"  [UNWRAP] Cannot unwrap: found {len(root_paths)} root operators")
            return

        root_path = root_paths[0]                 # e.g. "/audioAnalysis"
        root_name = root_path[1:]                 # e.g. "audioAnalysis"
        inner_path = f"{root_path}/{root_name}"   # e.g. "/audioAnalysis/audioAnalysis"

        if inner_path not in self.operators:
            if verbose:
                print(f"  [UNWRAP] No inner component at {inner_path}")
            return

        # Identify wrapper-level extras to remove (icon, help).
        wrapper_items = ['icon', 'help']
        removed_paths: List[str] = []
        for item in wrapper_items:
            item_path = f"{root_path}/{item}"
            if item_path in self.operators:
                removed_paths.append(item_path)
                del self.operators[item_path]

        # Remap operators: hoist inner to root, prefix-rewrite descendants,
        # drop the original outer wrapper (replaced by the inner content).
        new_operators: Dict[str, Operator] = {}
        for path, op in self.operators.items():
            if path == root_path:
                inner_op = self.operators[inner_path]
                inner_op.path = root_path
                inner_op.name = root_name
                inner_op.parent = None
                inner_op.children = [c for c in inner_op.children if c not in wrapper_items]
                new_operators[root_path] = inner_op
            elif path == inner_path:
                # Skip — already moved to root_path above.
                continue
            elif path.startswith(inner_path + '/'):
                new_path = root_path + path[len(inner_path):]
                op.path = new_path
                op.parent = new_path.rsplit('/', 1)[0] if '/' in new_path[1:] else None
                new_operators[new_path] = op
            else:
                # Outside the wrapper subtree — keep as-is. Should not normally
                # happen for a well-formed palette but defend anyway.
                new_operators[path] = op
        self.operators = new_operators

        # Remap toc_order. Strip wrapper icon/help entries; rewrite inner-
        # component paths to root level. Normalise duplicate-suffix lines
        # ('snare.n 2') to bare names since we already parsed the .2 file.
        inner_file_prefix = f"{root_name}/{root_name}"   # e.g. "audioAnalysis/audioAnalysis"
        new_toc: List[str] = []
        for entry in self.toc_order:
            if entry.startswith('#'):
                new_toc.append(entry)
                continue

            normalized = re.sub(r' \d+$', '', entry)

            # Skip wrapper icon/help.
            if any(normalized.startswith(f"{root_name}/{item}.") or normalized.startswith(f"{root_name}/{item}/")
                   for item in wrapper_items):
                continue
            # Skip wrapper's own .n / .parm (replaced by inner component's).
            if normalized == f"{root_name}.n" or normalized == f"{root_name}.parm":
                continue
            # Hoist inner component .n / .parm to root.
            if normalized == f"{inner_file_prefix}.n":
                new_toc.append(f"{root_name}.n")
            elif normalized == f"{inner_file_prefix}.parm":
                new_toc.append(f"{root_name}.parm")
            # Hoist inner descendants: 'audioAnalysis/audioAnalysis/foo' → 'audioAnalysis/foo'.
            elif normalized.startswith(inner_file_prefix + '/'):
                new_toc.append(root_name + normalized[len(inner_file_prefix):])
            elif normalized.startswith(inner_file_prefix + '.'):
                new_toc.append(root_name + normalized[len(inner_file_prefix):])
            else:
                new_toc.append(normalized)
        self.toc_order = new_toc

        # Remap raw_files keys to match the new toc_order.
        new_raw_files: Dict[str, Dict[str, Any]] = {}
        for file_path, file_data in self.raw_files.items():
            if any(file_path.startswith(f"{root_name}/{item}.") or file_path.startswith(f"{root_name}/{item}/")
                   for item in wrapper_items):
                continue
            if file_path == f"{root_name}.n" or file_path == f"{root_name}.parm":
                continue
            if file_path == f"{inner_file_prefix}.n":
                new_raw_files[f"{root_name}.n"] = file_data
            elif file_path == f"{inner_file_prefix}.parm":
                new_raw_files[f"{root_name}.parm"] = file_data
            elif file_path.startswith(inner_file_prefix + '/'):
                new_raw_files[root_name + file_path[len(inner_file_prefix):]] = file_data
            elif file_path.startswith(inner_file_prefix + '.'):
                new_raw_files[root_name + file_path[len(inner_file_prefix):]] = file_data
            else:
                new_raw_files[file_path] = file_data
        self.raw_files = new_raw_files

        # Remap toc_disk_paths to match. The values (disk paths) need the
        # same prefix rewrite the keys (toc paths) just got.
        new_disk: Dict[str, str] = {}
        for toc_key, disk_value in self.toc_disk_paths.items():
            normalized_key = re.sub(r' \d+$', '', toc_key)
            if any(normalized_key.startswith(f"{root_name}/{item}.") or normalized_key.startswith(f"{root_name}/{item}/")
                   for item in wrapper_items):
                continue
            if normalized_key == f"{root_name}.n" or normalized_key == f"{root_name}.parm":
                continue
            if normalized_key == f"{inner_file_prefix}.n":
                new_disk[f"{root_name}.n"] = f"{root_name}.n"
            elif normalized_key == f"{inner_file_prefix}.parm":
                new_disk[f"{root_name}.parm"] = f"{root_name}.parm"
            elif normalized_key.startswith(inner_file_prefix + '/') or normalized_key.startswith(inner_file_prefix + '.'):
                new_key = root_name + normalized_key[len(inner_file_prefix):]
                new_disk[new_key] = new_key
            else:
                new_disk[normalized_key] = disk_value
        self.toc_disk_paths = new_disk

        if verbose:
            print(f"  [UNWRAP] Removed wrapper extras: {removed_paths}")
            print(f"  [UNWRAP] Remapped {len(new_operators)} operators")

    def _generate_statistics(self, connections: List[Connection]) -> Statistics:
        """Generate network statistics."""
        by_family = {}
        by_type = {}
        max_depth = 0
        total_params = 0

        for op in self.operators.values():
            family = op.family.value
            by_family[family] = by_family.get(family, 0) + 1

            op_type = op.op_type
            by_type[op_type] = by_type.get(op_type, 0) + 1

            depth = op.path.count('/')
            max_depth = max(max_depth, depth)

            total_params += len(op.parameters)

        return Statistics(
            total_operators=len(self.operators),
            total_connections=len(connections),
            total_parameters=total_params,
            max_depth=max_depth,
            by_family=by_family,
            by_type=by_type
        )


def parse_toe_lossless(toe_dir: Path, registry: Optional[OperatorRegistry] = None, verbose: bool = True,
                       name: Optional[str] = None) -> TDNetwork:
    """
    Convenience function to parse .toe.dir to TDNetwork (lossless).

    Args:
        toe_dir: Path to .toe.dir or .tox.dir
        registry: Optional OperatorRegistry
        verbose: Print progress
        name: The packed file's own name, when the folder has another one

    Returns:
        TDNetwork with lossless data
    """
    parser = LosslessParser(toe_dir, registry, name=name)
    return parser.parse(verbose=verbose)
