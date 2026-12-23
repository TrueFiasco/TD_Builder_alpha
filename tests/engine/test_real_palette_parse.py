"""W1 Honest Parsers — integration proof against the REAL shipped palette.

Parses the exact comps the ultra-audit reproduced A1–A4 on, straight from the
local TouchDesigner install (toeexpand + parse_component). Skips wholesale on
machines without TouchDesigner — the hermetic equivalents of the assertions
live in tests/unit/test_user_components_engine.py and the committed
quotefont.tox.dir fixture; this file exists so a reviewer on a TD machine can
re-check the real-world recovery with one command.

The palette is the one of the installed TouchDesigner whose toeexpand the parser
runs, never a path with a build number in it: with 2025.32820 written here, every
test skipped from the day that build was replaced, and two expectations went stale
unseen. The values below hold on 2025.33070 and 2025.33550.

License note: nothing from the palette is committed — the comps are read from
the user's own install at test time.
"""
from __future__ import annotations

import functools
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
for p in (str(REPO), str(REPO / "MCP" / "server_core")):
    if p not in sys.path:
        sys.path.insert(0, p)

import paths  # noqa: E402
from kb_build import user_components as uc  # noqa: E402


def installed_palette() -> Path | None:
    """The palette shipped with the TouchDesigner whose file tools this repo uses."""
    tool = paths.resolve_td_tool("toeexpand")
    palette = tool.parents[1] / "Samples" / "Palette" if tool else None
    return palette if palette and palette.is_dir() else None


PALETTE = installed_palette()

needs_palette = pytest.mark.skipif(
    PALETTE is None, reason="no installed TouchDesigner with a palette found")


@functools.lru_cache(maxsize=None)
def _parse(rel: str):
    return uc.parse_component(PALETTE / rel)


def test_the_palette_follows_the_installed_touchdesigner(tmp_path, monkeypatch):
    root = tmp_path / "TouchDesigner.2031.10000"
    tool = root / "bin" / "toeexpand.exe"
    tool.parent.mkdir(parents=True)
    tool.write_bytes(b"")
    monkeypatch.setenv("TD_TOEEXPAND", str(tool))
    assert installed_palette() is None          # tools without a palette: skip
    (root / "Samples" / "Palette").mkdir(parents=True)
    assert installed_palette() == root / "Samples" / "Palette"


@needs_palette
def test_masterradiomenu_escaped_quote_default_and_marker_tails():
    sk = _parse("UI/Basic Widgets/Core/masterRadioMenu.tox")
    by = {p["name"]: p for p in sk["custom_parameters"]}
    # A1: was a lone backslash with NO warning
    assert by["Menulabels"]["default"] == '"Apple" "Banana" "Kiwi" "Grape" "Hat"'
    # A1: escaped quotes inside a menu LABEL
    assert by["Tableformat"]["menu"][2]["label"] == \
        'Row 0 is header. Use "name" and "label" columns'
    # A4: '0 2 op(...).module.par()' tail — whole par was lost before
    assert [m["token"] for m in by["Value0"]["menu"]] == \
        ["apple", "banana", "kiwi", "grape", "hat"]
    # A4: the 166-entry Font menu with source-expr + quoted enable survives
    assert len(by["Font"]["menu"]) == 166


@needs_palette
def test_movieplayer_file_is_the_saved_expression():
    sk = _parse("Tools/moviePlayer.tox")
    by = {p["name"]: p for p in sk["custom_parameters"]}
    # The saved line holds a quoted path with spaces (A2: it was cut at the first
    # space) and, after it, the expression the parameter runs on. The path is only
    # the last value TouchDesigner cached, so the expression is the default (AM4).
    assert by["File"]["default"] == "app.samplesFolder + '/Map/Nature/Movie.1.mp4'"
    assert by["File"]["default_is_expression"] is True


@needs_palette
def test_noise_pixel_format_menu_recovered():
    sk = _parse("Generators/noise.tox")
    by = {p["name"]: p for p in sk["custom_parameters"]}
    # A4: the entire Format par (menu, page, default) was rejected before
    assert by["Format"]["page"] == "Noise"
    assert len(by["Format"]["menu"]) == 27
    assert by["Format"]["default"] == "rgba8fixed"
    assert sk["parse_warnings"] == []


@needs_palette
def test_changecolor_multiword_page_recovered():
    sk = _parse("ImageFilters/changeColor.tox")
    assert sk["parse_warnings"] == []
    pages = {p.get("page") for p in sk["custom_parameters"]}
    # A3: every par on the quoted multi-word page degraded before
    assert "Change Color" in pages


def _switch_warnings(sk) -> list[str]:
    """Saved on/off values the parser dropped (see the xfail at the end)."""
    return [w for w in sk["parse_warnings"]
            if "saved value 'on' is not a number" in w
            or "saved value 'off' is not a number" in w]


@needs_palette
def test_graphplot_leaves_out_two_defaults_and_says_so():
    sk = _parse("Tools/graphPlot.tox")
    # 98 pars incl. 'X Units'/'Y Lines' multi-word pages (A3) and the
    # '<enable> 1 <help>' tail (A4). Two defaults are honestly OMITTED:
    #   Rangeoctavesy: its typecode-773198338 multi-range layout uses literal
    #     `None` slot placeholders (committing the string 'None' would be
    #     silent-wrong), page/order still recovered;
    #   Viewrangey: its second component runs on an expression, so the numbers in
    #     the file are not the pair a user sees (AM4).
    assert len(sk["custom_parameters"]) >= 90
    warns = [w for w in sk["parse_warnings"] if w not in _switch_warnings(sk)]
    assert len(warns) == 2, warns
    assert "Rangeoctavesy" in warns[0]
    assert "Viewrangey2" in warns[1] and "expression" in warns[1]
    by = {p["name"]: p for p in sk["custom_parameters"]}
    assert by["Rangeoctavesy"]["page"] == "Y Units"
    assert "default" not in by["Rangeoctavesy"]
    assert "default" not in by["Viewrangey"]


@needs_palette
@pytest.mark.xfail(strict=True, reason=(
    "the .cparm parser has no switch type: it reads a switch as a number from 0 to 1 "
    "and drops its saved 'on' or 'off'. Fix in kb_build/user_components.py, then "
    "delete this mark and _switch_warnings"))
@pytest.mark.parametrize("rel, name", [("Tools/graphPlot.tox", "Sopvectors"),
                                       ("Tools/moviePlayer.tox", "Internalaudio")])
def test_a_switch_keeps_its_saved_value(rel, name):
    sk = _parse(rel)
    by = {p["name"]: p for p in sk["custom_parameters"]}
    assert _switch_warnings(sk) == []
    assert "default" in by[name]
