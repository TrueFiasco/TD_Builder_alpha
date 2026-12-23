"""The registry a KB build starts from, kept beside the KB it makes (ticket 77).

A build changes its registry in place: it adds its notes to summaries and descriptions,
replaces wrong phrases, applies the corrections for one TouchDesigner build. Its output is
therefore no starting point for the next build: a note removed since would stay, a reworded
one would be there twice, and the corrections of the last TouchDesigner build would show
under those of the next. So every build puts the registry it started from, unchanged, into
the KB folder as ``operators.base.json.xz`` (1.3 MB). The next build starts from that
file, from `New KB build/Output/build_gate/operators.regrounded.json`, or from a new
regrounding of the KB, and all three give the same KB. Nothing but the build reads it.

A KB built before this has no such file. Its ``sources.lock.json`` names the registry it was
built from by sha256, so as long as that file exists it can be put beside the KB:

  py -3.11 kb_build/base_registry.py <KB folder> [--from <registry>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import machine_menus  # noqa: E402
from corrections import CorrectionError  # noqa: E402

NAME = "operators.base.json.xz"


def find(kb_dir: Path) -> Path:
    """The registry in a KB folder to start from: its base, else its operators.json, which
    load() refuses when a build wrote it."""
    base = Path(kb_dir) / NAME
    return base if base.is_file() else Path(kb_dir) / "operators.json"


def _bytes(path: Path) -> bytes:
    raw = Path(path).read_bytes()
    return lzma.decompress(raw) if Path(path).suffix == ".xz" else raw


def load(path: Path) -> dict:
    """The registry in ``path``; raises when a KB build wrote it (only build_kb gives the
    metadata a ``td_build``)."""
    registry = json.loads(_bytes(path).decode("utf-8"))
    built = (registry.get("metadata") or {}).get("td_build")
    if built:
        raise CorrectionError(
            f"{path} is the output of an earlier KB build (for TouchDesigner {built}), and its "
            f"notes and corrections cannot be taken out again. Start from the registry that "
            f"build started from: {NAME} in the KB folder, or operators.regrounded.json "
            f"(kb_build/README.md, \"The registry a build starts from\")")
    return registry


def keep(source: Path, kb_dir: Path) -> Path:
    """Write the registry a build started from into the KB folder: its bytes as they are,
    unless it lists values of a menu TouchDesigner fills from the machine. Those never go
    into a KB (machine_menus.py)."""
    raw = _bytes(source)
    registry = json.loads(raw.decode("utf-8"))
    if sum(machine_menus.strip_all(o.get("parameters") or []) for o in registry["operators"]):
        raw = json.dumps(registry, ensure_ascii=False).encode("utf-8")
    out = Path(kb_dir) / NAME
    out.write_bytes(lzma.compress(raw, preset=2))
    return out


def add_to_built_kb(kb_dir: Path, source: Path) -> Path:
    """keep() for a KB built before builds did it, once its lock proves ``source`` is the
    registry it was built from."""
    lock = json.loads((Path(kb_dir) / "sources.lock.json").read_text(encoding="utf-8"))
    sha = hashlib.sha256(Path(source).read_bytes()).hexdigest()
    # By name too: locks up to kb-v0.2.2 also list the KB/operators.json no build read.
    started_from = {r.get("sha256") for r in lock["inputs"]
                    if r["path"].endswith(("operators.regrounded.json", NAME))}
    if sha not in started_from:
        raise CorrectionError(f"{kb_dir} was not built from {source}: its sources.lock.json "
                              f"names another registry")
    load(source)
    return keep(source, kb_dir)


def main(argv=None) -> None:
    import common as C
    ap = argparse.ArgumentParser(description="put the registry a KB was built from beside it")
    ap.add_argument("kb", type=Path, help="the KB folder")
    ap.add_argument("--from", dest="source", type=Path, default=C.REGROUNDED,
                    help="the registry it was built from (default: the regrounded one)")
    args = ap.parse_args(argv)
    try:
        out = add_to_built_kb(args.kb, args.source)
    except (CorrectionError, OSError) as e:
        sys.exit(f"REFUSED -- {e}. Nothing was written.")
    print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
