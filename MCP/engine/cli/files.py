"""What the programs for the command line share: reading a person's file, writing beside a
person's files, and saying it on any console (ticket 274).

A file is written through ``execution/output_guard.py``, the guard a build uses: what the
programs did not write there themselves is first kept under ``Backup/``, and the message names
the copy. Nothing here is a rule of its own.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

# engine/ (core, builders), server_core/ (the guard, the packing) and the repository root
# (paths): a launcher's bootstrap gives them; a program started directly gets them here.
_ENGINE_ROOT = Path(__file__).resolve().parents[1]
for _root in (_ENGINE_ROOT, _ENGINE_ROOT.parent / "server_core", _ENGINE_ROOT.parents[1]):
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))

from meta_agentic.execution import packing  # noqa: E402
from meta_agentic.execution.output_guard import OutputGuard  # noqa: E402


class Unreadable(ValueError):
    """A file no program can start on. The text says why."""


def read_json(path: Path):
    """The JSON in a file as a person's shell writes it: UTF-8 with or without a byte order
    mark, or UTF-16, which Windows PowerShell 5.1 writes with ``>``."""
    if not path.exists():
        raise Unreadable(f"File not found: {path}")
    try:
        return json.loads(path.read_bytes())    # it tells UTF-8, UTF-16 and UTF-32 apart
    except json.JSONDecodeError as e:
        raise Unreadable(f"Invalid JSON: {e}") from None
    except UnicodeDecodeError as e:
        raise Unreadable(f"Failed to read file: {path} is not in UTF-8 (byte {e.start} is part "
                         f"of no letter). Save it as UTF-8.") from None
    except Exception as e:
        raise Unreadable(f"Failed to read file: {e}") from None


def any_letter():
    """A letter the console has no sign for is written as ``\\u821e``. It ended the program
    with an error in the middle of its answer."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


def warn(message: str):
    print(f"Warning: {message}", file=sys.stderr)


def put(path: Path, data: bytes):
    """Write a file of the program's own. One that is there and is a person's is kept."""
    OutputGuard(path.parent, path.name, warn).write(path.name, data)


def pack(toecollapse, toc: Path, log):
    """Pack ``x.tox.toc`` into ``x.tox`` and read it back, as a build does. Returns the file,
    or None when it was not made; what was there before is then as it was."""
    packed = toc.with_suffix("")
    return OutputGuard(toc.parent, packed.name, warn).replace(
        packed.name, lambda: packing.pack(toecollapse, toc, log, warn))


def saved(path: Path) -> str:
    """When a file was last written, as a person reads it."""
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def from_before(packed: Path) -> str:
    """The sentence for a packed file that this run did not make, or "" when there is none."""
    if not packed.is_file():
        return ""
    return f"The {packed.name} in that folder is from before this run: saved {saved(packed)}."


def stamped(metadata) -> str:
    """The stamp a parsed project carries, for behind its name, as what it says: a build of
    TD Builder writes the same one into every file, so it is not when that was built."""
    says = [f"TouchDesigner {metadata.build_number}"] if metadata.build_number else []
    says += [str(metadata.build_date)] if metadata.build_date else []
    return f" (its own stamp says {', '.join(says)})" if says else ""
