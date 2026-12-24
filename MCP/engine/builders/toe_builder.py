"""TOE/TOX Builder - write a parsed .toe/.tox back, byte for byte.

LOSSLESS only: the network has to come from a parsed file (parsers/lossless_parser.py) and
carry its ``lossless_data``; every file goes back as it was read. Users: the
td_fixture_pipeline round trip and the command line's ``--format lossless``
(cli/td_build.py).

A NEW network is not built here. This class once had a second half that wrote one from
operators and connections and checked nothing (ticket 111); the build of a design is
server_core/design_build.py, for the td_build_project tool and the command line alike.
The CANONICAL .parm line serializer is toe_builder_bridge._parm_line -- keep the .parm
emission here (a file whose raw text is missing) consistent with it.

Usage:
    builder = TOEBuilder(parsed_network)
    builder.build("output.toe")
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
_SERVER_CORE = str(Path(__file__).resolve().parents[2] / "server_core")
if _SERVER_CORE not in sys.path:        # for the guard of a person's files (build)
    sys.path.append(_SERVER_CORE)

import base64
import os
from typing import Dict, Any

from core import project_name
from core.models import TDNetwork, Operator
from meta_agentic.execution import working_folder
from meta_agentic.execution.output_guard import OutputGuard


def _td_quote_token(token: str) -> str:
    """Quote a .parm value/expression token the way TouchDesigner does.

    TD's .parm parser is whitespace-delimited, so any value or expression that
    contains a space must be wrapped in double quotes or TD truncates it at the
    first space -- e.g. the expression ``[3, 2, 7][me.chanIndex]`` becomes
    ``[3,`` ("'[' was never closed") and ``tx ty tz`` becomes ``tx``. Tokens
    that are already quoted -- e.g. values parsed verbatim from a real TD file
    during a lossless round-trip -- are returned untouched so we never
    double-quote them.
    """
    s = str(token)
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s  # already quoted (lossless round-trip value)
    if s == '' or any(ch.isspace() for ch in s):
        return '"' + s.replace('"', '\\"') + '"'
    return s


def _td_format_value(value: Any) -> str:
    """Format a constant .parm value token as TouchDesigner writes it.

    Python booleans map to TD's canonical toggle literals (``True`` -> ``on``,
    ``False`` -> ``off``) to match TD's own output. (TD's loader also accepts
    ``True``/``False``/``1``/``0``, so this is hygiene, not a correctness fix --
    the real corruption is unquoted whitespace, see :func:`_td_quote_token`.)
    All other values are whitespace-quoted via :func:`_td_quote_token`.
    """
    if isinstance(value, bool):
        return 'on' if value else 'off'
    return _td_quote_token(str(value))


class TOEBuilder:
    """Build .toe/.tox files from TDNetwork objects."""

    def __init__(self, network: TDNetwork, verbose: bool = True):
        """
        Initialize TOE builder.

        Args:
            network: TDNetwork object
            verbose: Print progress messages
        """
        self.network = network
        self.verbose = verbose
        self.files_written = []

        self.is_lossless = (
            network.lossless_data is not None and
            network.lossless_data.toc_order is not None
        )

    def build(self, output_path: Path, mode: str = "toe", warn=None):
        """
        Write the unpacked project of a .toe or .tox file: its folder and its .toc.

        It is written into a folder of its own and put in place when it is whole, by the
        guard a design build uses (ticket 274): the folder a program of ours left there goes,
        any other is kept under Backup/. This emptied it, whoever's files were in it.

        Args:
            output_path: Output file path (e.g. "project.toe"). Only .toe and .tox are taken
                for an ending: "set.v2" gives "set.v2.toe.dir".
            mode: "toe" or "tox"
            warn: gets one message when something was kept (the error channel, if left out)

        Returns:
            Path to created .toc file

        Raises:
            ValueError: the network was not parsed from a file
        """
        if not self.is_lossless:
            raise ValueError("this network was not parsed from a .toe or .tox, so there is "
                             "nothing to write back: build a new design with td_build_project "
                             "or td_build.py")
        output_path = Path(output_path)
        base_name = project_name.without_ending(output_path.name)[0]
        artifact = f"{base_name}.{mode}"
        self.mode = mode
        self.files_written = []

        folder = output_path.parent
        self.output_dir = folder / f"{artifact}.dir"
        self.toc_file = folder / f"{artifact}.toc"

        if self.verbose:
            print(f"\nBuilding {mode.upper()}: {base_name}")
            print("=" * 70)
            print("Mode: LOSSLESS")
            print(f"Output: {self.output_dir}")

        guard = OutputGuard(folder, artifact, warn or (
            lambda message: print(f"Warning: {message}", file=sys.stderr)))
        folder.mkdir(parents=True, exist_ok=True)
        unfinished = self.output_dir = working_folder.fresh(folder, artifact)
        try:
            self._build_lossless()
            self.output_dir = guard.put_project(unfinished, self._toc_text().encode("utf-8"))
        except BaseException:
            working_folder.discard(unfinished)
            raise

        if self.verbose:
            print()
            print("=" * 70)
            print(f"[BUILD COMPLETE]")
            print("=" * 70)
            print(f"\n[OK] {len(self.network.operators)} operators")
            print(f"[OK] {len(self.network.connections)} connections")
            print(f"[OK] {len(self.files_written)} files written")
            print(f"\nNext step:")
            print(f"  toecollapse {self.toc_file}")

        return self.toc_file

    def _build_lossless(self):
        """Build using lossless data for perfect round-trip."""
        if self.verbose:
            print(f"\nWriting files in original order (LOSSLESS)...")

        toc_order = self.network.lossless_data.toc_order
        toc_disk_paths = self.network.lossless_data.toc_disk_paths or {}
        raw_files = self.network.lossless_data.raw_files or {}

        # Create operator lookup
        operators_by_path = {op.path: op for op in self.network.operators}

        for idx, file_path in enumerate(toc_order, 1):
            if self.verbose and idx % 100 == 0:
                print(f"  Progress: {idx}/{len(toc_order)}")
            self._raise_if_outside(file_path)
            self._raise_if_outside(toc_disk_paths.get(file_path, file_path))

            # If we have the raw file content, write it exactly (perfect round-trip)
            if file_path in raw_files:
                disk_path = toc_disk_paths.get(file_path, file_path)
                self._write_file_from_data(disk_path, raw_files[file_path])
                continue

            # Metadata files
            if file_path in ['.build', '.start', '.grps', '.root', '.parm', '.application']:
                self._write_metadata_file(file_path, raw_files)

            # Operator .n files
            elif file_path.endswith('.n'):
                self._write_operator_n_file(file_path, operators_by_path)

            # Operator .parm files
            elif file_path.endswith('.parm'):
                self._write_operator_parm_file(file_path, operators_by_path)

            # Extra/raw files
            else:
                self._write_extra_or_raw_file(file_path, operators_by_path, raw_files)

    def _raise_if_outside(self, file_path: str):
        """No name in a parsed file leads out of the folder it is written into."""
        folder = os.path.abspath(self.output_dir)
        if not os.path.abspath(os.path.join(folder, file_path)).startswith(folder + os.sep):
            raise ValueError(f"the parsed file lists '{file_path}', which is no place inside "
                             f"the project's folder")

    def _write_text_file(self, path: Path, content: str):
        """Write text file with Unix line endings (LF only)."""
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(content)

    # =========================================================================
    # LOSSLESS MODE - Perfect reconstruction
    # =========================================================================

    def _write_metadata_file(self, file_path: str, raw_files: Dict):
        """Write metadata files from lossless data."""
        if file_path == '.build':
            meta = self.network.metadata
            lines = []
            if meta.td_version:
                lines.append(f"version {meta.td_version}")
            if meta.build_number:
                lines.append(f"build {meta.build_number}")
            if meta.build_date:
                lines.append(f"time {meta.build_date}")

            content = '\n'.join(lines) + '\n' if lines else '\n'
            self._write_text_file(self.output_dir / '.build', content)
            self.files_written.append('.build')
            return

        elif file_path == '.start':
            meta = self.network.metadata
            lines = [
                f"cookrate {meta.cookrate}",
                f"realtime {'on' if meta.realtime else 'off'}"
            ]
            content = '\n'.join(lines) + '\n'
            self._write_text_file(self.output_dir / '.start', content)
            self.files_written.append('.start')
            return

        # Other metadata files from raw_files
        if file_path in raw_files:
            self._write_file_from_data(file_path, raw_files[file_path])
        elif self.verbose:
            print(f"  WARNING: Metadata file {file_path} not in raw_files")

    def _write_operator_n_file(self, file_path: str, operators_by_path: Dict):
        """Write operator .n file."""
        # Determine operator path
        op_path = self._file_path_to_operator_path(file_path, '.n')

        if op_path not in operators_by_path:
            if self.verbose:
                print(f"  WARNING: Operator not found: {op_path}")
            return

        op = operators_by_path[op_path]

        # Create directory if needed
        if '/' in file_path:
            (self.output_dir / Path(file_path).parent).mkdir(parents=True, exist_ok=True)

        # Generate .n content
        content = self._generate_n_content(op)
        self._write_text_file(self.output_dir / file_path, content)
        self.files_written.append(file_path)

    def _write_operator_parm_file(self, file_path: str, operators_by_path: Dict):
        """Write operator .parm file."""
        op_path = self._file_path_to_operator_path(file_path, '.parm')

        if op_path not in operators_by_path:
            return

        op = operators_by_path[op_path]

        if op.parameters:
            content = self._generate_parm_content(op.parameters)
            self._write_text_file(self.output_dir / file_path, content)
            self.files_written.append(file_path)

    def _write_extra_or_raw_file(self, file_path: str, operators_by_path: Dict, raw_files: Dict):
        """Write extra file from operator or raw files."""
        # Determine operator path
        base_path = file_path.rsplit('.', 1)[0]
        op_path = '/' + base_path
        extension = file_path.split('.')[-1]

        # Create directory if needed
        if '/' in file_path:
            (self.output_dir / Path(file_path).parent).mkdir(parents=True, exist_ok=True)

        # Try operator extra_files
        if op_path in operators_by_path:
            op = operators_by_path[op_path]
            if extension in op.extra_files:
                file_data = op.extra_files[extension]
                self._write_file_from_data(file_path, file_data)
                return

        # Try raw_files
        if file_path in raw_files:
            self._write_file_from_data(file_path, raw_files[file_path])
        elif self.verbose:
            print(f"  WARNING: File not found: {file_path}")

    def _write_file_from_data(self, file_path: str, file_data: Dict):
        """Write file from stored data (handles text/binary)."""
        content = file_data['content']
        is_binary = file_data.get('is_binary', False)

        full_path = self.output_dir / file_path
        full_path.parent.mkdir(parents=True, exist_ok=True)

        if is_binary:
            # Decode base64 and write as binary
            binary_data = base64.b64decode(content)
            full_path.write_bytes(binary_data)
        else:
            # Write as text with Unix line endings
            self._write_text_file(full_path, content)

        self.files_written.append(file_path)

    # Files whose raw text the parsed data does not hold

    def _generate_n_content(self, op: Operator) -> str:
        """Generate .n file content from Operator."""
        lines = []

        # Operator type
        lines.append(op.op_type)

        # Position
        if op.position:
            if op.position.viewport:
                vp = op.position.viewport
                lines.append(f"v {vp[0]} {vp[1]} {vp[2]}")
            if op.position.tile:
                tp = op.position.tile
                lines.append(f"tile {tp[0]} {tp[1]} {tp[2]} {tp[3]}")

        # Flags (+ TD-specific metadata)
        flags_parts = []
        if op.flags:
            if op.flags.display:
                flags_parts.append("display on")
            if op.flags.render:
                flags_parts.append("render on")
            if op.flags.bypass:
                flags_parts.append("bypass on")
            if op.flags.lock:
                flags_parts.append("lock on")
            if op.flags.viewer:
                flags_parts.append("viewer on")
            if op.flags.current:
                flags_parts.append("current on")
            if op.flags.pickable:
                flags_parts.append("pickable on")
            if op.flags.activate:
                flags_parts.append("activate on")
            if not op.flags.expose:
                flags_parts.append("expose off")

        if op.custom_data and "parlanguage" in op.custom_data:
            flags_parts.append(f"parlanguage {op.custom_data['parlanguage']}")

        if flags_parts:
            lines.append(f"flags = {' '.join(flags_parts)}")

        # Inputs
        if op.inputs:
            lines.append("inputs")
            lines.append("{")
            for inp in op.inputs:
                # Use src (local name) for inputs
                lines.append(f"{inp.index} \t{inp.src}")
            lines.append("}")

        # Appearance (color)
        if op.appearance and op.appearance.color:
            c = op.appearance.color
            lines.append(f"color {c[0]} {c[1]} {c[2]}")

        lines.append("end")

        return '\n'.join(lines) + '\n'

    def _expand_array_parameters(self, parameters: Dict[str, Any]) -> Dict[str, Any]:
        """Expand array parameters into individual indexed/suffixed parameters.

        TouchDesigner uses individual parameters, not arrays:
        - t: [0, 1, 0] → tx: 0, ty: 1, tz: 0
        - fromrange: [0, 1] → fromrange1: 0, fromrange2: 1
        """
        # Expansion rules
        XYZ_PARAMS = {'t', 'r', 's', 'p', 'scale'}  # → tx, ty, tz
        INDEXED_PARAMS = {'fromrange', 'torange', 'const', 'fills'}  # → fromrange1, fromrange2

        expanded = {}

        for param_name, param_value in parameters.items():
            # Check if it's a list/tuple that needs expansion
            if isinstance(param_value, (list, tuple)):
                base_name = param_name.rstrip('0123456789')  # Remove trailing numbers

                if base_name in XYZ_PARAMS and len(param_value) >= 2:
                    # XYZ expansion: t → tx, ty, tz
                    suffixes = ['x', 'y', 'z', 'w'][:len(param_value)]
                    for suffix, val in zip(suffixes, param_value):
                        expanded[f"{base_name}{suffix}"] = val

                elif base_name in INDEXED_PARAMS and len(param_value) >= 2:
                    # Indexed expansion: fromrange → fromrange1, fromrange2
                    for i, val in enumerate(param_value):
                        expanded[f"{base_name}{i+1}"] = val

                elif len(param_value) == 3:
                    # Default: assume RGB or XYZ for 3-element arrays
                    suffixes = ['x', 'y', 'z'] if param_name not in {'color', 'rgb'} else ['r', 'g', 'b']
                    for suffix, val in zip(suffixes, param_value):
                        expanded[f"{param_name}{suffix}"] = val

                elif len(param_value) == 2:
                    # Default: assume indexed for 2-element arrays
                    for i, val in enumerate(param_value):
                        expanded[f"{param_name}{i+1}"] = val
                else:
                    # Can't expand, keep as-is (will likely fail but preserves intent)
                    expanded[param_name] = param_value
            else:
                # Not an array, keep as-is
                expanded[param_name] = param_value

        return expanded

    def _generate_parm_content(self, parameters: Dict[str, Any]) -> str:
        """Generate .parm file content from parameters dict."""
        # First, expand any array parameters
        parameters = self._expand_array_parameters(parameters)

        lines = ['?']

        for param_name, param_value in parameters.items():
            # Handle ParameterValue objects
            from core.models import ParameterValue
            if isinstance(param_value, ParameterValue):
                if param_value.mode.value == 'expression':
                    # Expression mode - TD uses an integer mode plus a constant fallback and expression payload.
                    # Format: paramname <mode:int> <constant> <expression>
                    mode_num = param_value.td_mode if getattr(param_value, "td_mode", None) is not None else 17
                    const_val = param_value.value if param_value.value is not None else 0
                    const_tok = _td_format_value(const_val)
                    expr_tok = _td_quote_token(str(param_value.expression))
                    lines.append(f"{param_name} {mode_num} {const_tok} {expr_tok}")
                else:
                    # Constant mode - usually mode 0, but preserve TD's numeric mode when present.
                    mode_num = param_value.td_mode if getattr(param_value, "td_mode", None) is not None else 0
                    lines.append(f"{param_name} {mode_num} {_td_format_value(param_value.value)}")

            # Handle dict (multi-component parameters)
            elif isinstance(param_value, dict):
                for index, value in param_value.items():
                    lines.append(f"{param_name} {index} {_td_format_value(value)}")

            # Handle simple values
            else:
                lines.append(f"{param_name} 0 {_td_format_value(param_value)}")

        lines.append('?')
        return '\n'.join(lines) + '\n'

    def _toc_text(self) -> str:
        """The text of the .toc file."""
        # Prefer exact reproduction if we have raw .toc lines (including headers/comments)
        toc_raw_lines = getattr(self.network.lossless_data, "toc_raw_lines", None)
        if toc_raw_lines:
            return '\n'.join(toc_raw_lines) + '\n'

        # Fallback: use file ordering
        toc_order = self.network.lossless_data.toc_order
        final_toc = [f for f in toc_order if f in self.files_written]
        return '\n'.join(final_toc) + '\n'

    # =========================================================================
    # Utilities
    # =========================================================================

    def _file_path_to_operator_path(self, file_path: str, extension: str) -> str:
        """Convert file path to operator path."""
        # project1/noise1.n -> /project1/noise1
        # project1/base/filter1.n -> /project1/base/filter1
        path_without_ext = file_path.replace(extension, '')
        return '/' + path_without_ext
