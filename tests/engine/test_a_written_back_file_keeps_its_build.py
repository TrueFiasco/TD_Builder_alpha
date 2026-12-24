"""Ticket 142: a parsed file written back keeps its source's build line, byte for byte.

TouchDesigner fills a parameter a file leaves out the way the build named in the file's
``.build`` did (ticket 100), so the build line is part of what a file means. The two
builders write one number from one place (``build_file_text``). The writer that puts a
PARSED ``.toe``/``.tox`` back (``builders/toe_builder.py``: the command line's
``--format lossless`` and the fixture round trip) writes no number of its own: the
source's ``.build`` goes back as it was read, whatever build it names, and a source
without one gets none. Nothing writes ``build 0`` (the builder's "basic mode" that did
went with ticket 111). The ``td_convert`` tool writes no file at all: it converts a
design between the builder and canonical JSON layers.
"""
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "user_components"

# TouchDesigner writes these lines; osname and osversion are kept although the parser
# reads only version, build and time.
SOURCE_BUILDS = {
    "33070": b"version 099\nbuild 2025.33070\ntime Mon Dec 15 10:20:30 2026\n"
             b"osname Windows\nosversion 10\n",
    "33550": b"version 099\nbuild 2025.33550\ntime Tue Dec 23 06:12:45 2026\n"
             b"osname Windows\nosversion 10\n",
    "32820": b"version 099\nbuild 2025.32820\ntime Thu Jul  2 14:54:50 2026\n",
}


def _source(tmp_path, build_text=None):
    """pulseglow.tox expanded (a fixture without .build), with ``build_text`` as its .build."""
    src = tmp_path / "src"
    here = FIXTURES / "pulseglow.tox.dir"
    for f in here.rglob("*"):
        if f.is_file():  # as TouchDesigner writes them: LF (a checkout may give CRLF)
            to = src / "pulseglow.tox.dir" / f.relative_to(here)
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(f.read_bytes().replace(b"\r\n", b"\n"))
    toc = (FIXTURES / "pulseglow.tox.toc").read_bytes().replace(b"\r\n", b"\n")
    if build_text is not None:
        (src / "pulseglow.tox.dir" / ".build").write_bytes(build_text)
        head, rest = toc.split(b"\n", 1)
        toc = head + b"\n.build\n" + rest
    (src / "pulseglow.tox.toc").write_bytes(toc)
    return src / "pulseglow.tox.dir"


def _write_back(src_dir, out):
    from builders.toe_builder import TOEBuilder
    from core.lossless_json import from_lossless_json_dict, to_lossless_json_dict
    from parsers.lossless_parser import parse_toe_lossless

    parsed = parse_toe_lossless(src_dir, verbose=False)
    # through the JSON form, as the command line's --format lossless takes it
    network = from_lossless_json_dict(json.loads(json.dumps(to_lossless_json_dict(parsed))))
    TOEBuilder(network, verbose=False).build(out / "pulseglow.tox", mode="tox")
    return out / "pulseglow.tox.dir"


def _files(d):
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in d.rglob("*") if p.is_file()}


@pytest.mark.parametrize("build", sorted(SOURCE_BUILDS))
def test_the_source_build_line_goes_back_byte_for_byte(tmp_path, build):
    src = _source(tmp_path, SOURCE_BUILDS[build])
    out = _write_back(src, tmp_path / "out")
    assert (out / ".build").read_bytes() == SOURCE_BUILDS[build]
    assert _files(out) == _files(src)
    toc = (tmp_path / "out" / "pulseglow.tox.toc").read_bytes()
    assert toc == (tmp_path / "src" / "pulseglow.tox.toc").read_bytes()


def test_it_is_not_the_builders_number(tmp_path):
    src = _source(tmp_path, SOURCE_BUILDS["33070"])
    out = _write_back(src, tmp_path / "out")
    assert bridge.TD_BUILD_WRITTEN.split(".", 1)[1].encode() not in (out / ".build").read_bytes()
    assert (out / ".build").read_bytes() != bridge.build_file_text().encode()


def test_a_source_without_a_build_file_gets_none(tmp_path):
    src = _source(tmp_path)
    out = _write_back(src, tmp_path / "out")
    assert not (out / ".build").exists()
    assert _files(out) == _files(src)
    assert b".build" not in (tmp_path / "out" / "pulseglow.tox.toc").read_bytes()
