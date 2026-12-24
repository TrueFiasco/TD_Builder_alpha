"""Stand-ins for TouchDesigner's toecollapse and toeexpand, for tests on a computer without
TouchDesigner.

They behave as the real programs of 2025.33550 were measured to (ticket 209):
- toecollapse packs the entries of the ``.toc`` in order and stops at the first one it cannot
  open: a name with a space or a letter outside ASCII, a file that is not there. It writes the
  file with what it has, says "Warning. Unable to find file ..." on stderr and returns 0.
- It stores a name as the disk spells it, so two entries that differ only in upper and lower
  case both come back under one spelling where the disk does not tell them apart.
- toeexpand writes ``<file>.dir`` and ``<file>.toc`` beside the file and returns 1. At the
  first path that is too long for Windows it stops, says "Unable to create file '...'", lists
  what it wrote so far and returns 0 (tickets 228 and 252). Into a folder that is there it
  writes nothing, says so, and ends as after a good run (tickets 175 and 274).
The packed file itself has a form of its own (MAGIC and JSON); no test may depend on it.

In one process: ``install(monkeypatch)``. As programs: ``write_programs(folder)``.
"""
import base64
import json
import os
import subprocess
import sys
import types
from pathlib import Path

MAGIC = b"STAND-IN\n"
LONGEST_PATH, LONGEST_FOLDER = 259, 247


def _as_on_disk(folder: Path, rel: str) -> "str | None":
    """`rel` as the disk spells it, or None when it cannot be opened."""
    if not rel.isascii() or any(c.isspace() for c in rel):
        return None
    out, at = [], folder
    for part in rel.split("/"):
        names = os.listdir(at) if at.is_dir() else []
        name = part if part in names else next(
            (n for n in names if n.lower() == part.lower() and (at / part).exists()), None)
        if name is None:
            return None
        out.append(name)
        at = at / name
    return "/".join(out) if at.is_file() else None


def collapse(toc: Path, extra: bytes = b"", keep: "int | None" = None) -> "tuple[int, str]":
    """Pack; with `keep` only the first so many entries, without a word: a cause nobody has
    met yet."""
    toc = Path(toc)
    lines = toc.read_text(encoding="utf-8").splitlines()
    header = lines.pop(0) if lines and lines[0].startswith("# ") else None
    folder, packed, said = toc.with_suffix(".dir"), [], ""
    for rel in lines[:keep]:
        found = _as_on_disk(folder, rel)
        if found is None:
            said = f"Warning. Unable to find file {folder.as_posix()}/{rel} \r\n"
            break
        packed.append([found, base64.b64encode((folder / found).read_bytes()).decode()])
    toc.with_suffix("").write_bytes(
        MAGIC + json.dumps({"header": header, "files": packed}).encode() + b"\n" + extra)
    return 0, said


def expand(packed: Path) -> "tuple[int, str]":
    packed = Path(packed)
    data = packed.read_bytes()
    if not data.startswith(MAGIC):
        return 1, f"{packed.name} is not a file toeexpand can read\r\n"
    held = json.loads(data[len(MAGIC):].splitlines()[0])
    folder = packed.with_name(packed.name + ".dir")
    if folder.exists():
        return 1, (f"Warning. Directory {folder.as_posix()} already exists\r\n"
                   f"Please remove it before continuing\r\n")
    code, said = 1, f"{packed.name} expanded into directory {packed.name}.dir\r\n"
    lines = [held["header"]] if held["header"] else []
    for rel, content in held["files"]:
        target = folder / rel
        if len(str(target)) > LONGEST_PATH or len(str(target.parent)) > LONGEST_FOLDER:
            code, said = 0, f"Unable to create file '{rel}'\r\n"
            break
        os.makedirs(target.parent, exist_ok=True)
        target.write_bytes(base64.b64decode(content))
        lines.append(rel)
    packed.with_name(packed.name + ".toc").write_text("\n".join(lines) + "\n",
                                                      encoding="utf-8", newline="\n")
    return code, said


def install(monkeypatch, expander: bool = True):
    """Both builders pack with the stand-ins, in this process. Returns a namespace a test may
    change: `extra` (bytes a packed file carries, to tell two builds apart), `keep` (see
    collapse), `collapse` and `expand` (the programs), `calls` (what was started)."""
    from meta_agentic.execution import packing, toe_builder_bridge, tox_builder
    tools = types.SimpleNamespace(extra=b"", keep=None, expand=expand, calls=[])
    tools.collapse = lambda toc: collapse(toc, tools.extra, tools.keep)

    def run(args, cwd=None, **_kw):
        tools.calls.append([str(a) for a in args])
        work = {"toecollapse": tools.collapse, "toeexpand": tools.expand}[args[0]]
        code, said = work(Path(cwd or ".") / args[1])
        return types.SimpleNamespace(returncode=code, stdout=b"", stderr=said.encode("utf-8"))

    def resolve(name):
        return None if name == "toeexpand" and not expander else name

    for module in (packing, toe_builder_bridge, tox_builder):
        monkeypatch.setattr(module, "resolve_td_tool", resolve)
    monkeypatch.setattr(packing, "subprocess", types.SimpleNamespace(
        run=run, TimeoutExpired=subprocess.TimeoutExpired))
    return tools


def write_programs(folder: Path, keep: "int | None" = None) -> Path:
    """The two stand-ins as programs in `folder`; returns the path of toecollapse."""
    for name in ("toecollapse", "toeexpand"):
        command = f'"{sys.executable}" "{Path(__file__).resolve()}" {name} {keep if keep is not None else -1}'
        if os.name == "nt":
            program = folder / f"{name}.cmd"
            program.write_text(f"@{command} %*\n", encoding="utf-8")
        else:
            program = folder / name
            program.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
            program.chmod(0o755)
    return folder / ("toecollapse.cmd" if os.name == "nt" else "toecollapse")


if __name__ == "__main__":
    _name, _keep, _file = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
    _code, _said = (expand(_file) if _name == "toeexpand"
                    else collapse(_file, keep=None if _keep < 0 else _keep))
    sys.stderr.buffer.write(_said.encode("utf-8"))
    raise SystemExit(_code)
