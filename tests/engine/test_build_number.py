"""Ticket 100: the TouchDesigner build number every built file carries, and the 12
parameters whose starting value that number decides.

TouchDesigner fills a parameter a file leaves out the way the build named in the file's
`.build` did. Every built file says `build 2025.31760`, and TouchDesigner 2025.33550 then
starts 12 parameters of 8 operators at that older build's value (Web Server DAT
`minprotocol` at tls10, not tls12; ticket 92's measurement). A newer number is no way out:
TouchDesigner 2025.33070 opens a file that says 2025.33550 only after a "File load version
conflict" dialog. So the number stays old and one place writes it for both builders. Of
the 12, 7 are written with their declared default whenever a design leaves them out, 2
(new in 2025.33550) only when the KB in use lists them, and 3 cannot be written: a design
that sets one gets a warning (measured; see WRITTEN_WHEN_LEFT_OUT and NOT_KEPT_FROM_FILE).

The tests of the number and the lists need no fetched KB; the ones that build a file or
read the shipped KB need KB/operators.json and are marked requires_kb.
"""
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import paths  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402

pytestmark = pytest.mark.usefixtures("no_packing")

_NUMBER = re.compile(r"^(\d+)\.(\d{4})\.(\d+)$")
# The oldest TouchDesigner build this project records as run (docs/WHAT_IS_TESTED.md).
OLDEST_RUN = "099.2025.32460"

# Ticket 92's 12, with the declared default of TouchDesigner 2025.33550.
# 7 that exist in every build run here: always written when a design leaves them out.
THE_7 = {
    "DAT:webserver": {"minprotocol": "tls12"},
    "CHOP:lag": {"snap": "on"},
    "POP:extrude": {"axis": "z"},
    "POP:sopto": {"polygons": "fiveandmoretoclosedlinestrip"},
    "POP:alembicin": {"indexunit": "seconds", "loadtype": "nextframe",
                      "sampleratemode": "filefps"},
}
# 2 new in 2025.33550: written only when the KB in use lists them on that operator.
THE_2 = {"POP:sphere": {"legacyorient": "off"}, "POP:pointfilein": {"splatformat": "auto"}}
# 3 new in 2025.33550 that it does not keep from a file naming an older build.
NOT_KEPT = {"POP:texturemap": ("outsidenearfaru", "outsidenearfarv", "outsidenearfarw")}


def _order(td_build: str) -> tuple:
    m = _NUMBER.match(td_build)
    assert m, f"not a TouchDesigner build: {td_build!r}"
    return tuple(int(g) for g in m.groups())


def _written(text: str) -> str:
    """'099.2025.31760' from the text of a `.build` file."""
    lines = dict(ln.split(" ", 1) for ln in text.splitlines() if " " in ln)
    return f"{lines['version']}.{lines['build']}"


def _codes(lines: list) -> list:
    return [ln.split(" ", 1)[0] for ln in lines if ln and ln != "?"]


# --- the number ------------------------------------------------------------------------

def test_build_file_text():
    assert bridge.build_file_text().splitlines() == [
        "version 099", "build 2025.31760", "time Fri Dec 20 10:00:00 2025",
        "osname Windows", "osversion 10"]


def test_the_number_is_not_newer_than_any_build_run_here():
    # A newer number makes an older TouchDesigner ask "Proceed with load?" on every file.
    assert _order(_written(bridge.build_file_text())) <= _order(OLDEST_RUN)


def test_the_number_is_not_newer_than_the_kbs_build():
    kb = json.loads((paths.KB_ROOT / "manifest.json").read_text(encoding="utf-8"))["td_build"]
    assert _order(_written(bridge.build_file_text())) <= _order(kb), kb


# --- the lists -------------------------------------------------------------------------

def test_the_lists_hold_ticket_92s_12():
    always = {t: {c: v for c, v, since in e if since is None}
              for t, e in bridge.WRITTEN_WHEN_LEFT_OUT.items()}
    marked = {t: {c: v for c, v, since in e if since == "2025.33550"}
              for t, e in bridge.WRITTEN_WHEN_LEFT_OUT.items()}
    assert {t: v for t, v in always.items() if v} == THE_7
    assert {t: v for t, v in marked.items() if v} == THE_2
    assert all(since in (None, "2025.33550")
               for e in bridge.WRITTEN_WHEN_LEFT_OUT.values() for _c, _v, since in e)
    assert bridge.NOT_KEPT_FROM_FILE == NOT_KEPT
    written = {(t, c) for t, e in bridge.WRITTEN_WHEN_LEFT_OUT.items() for c, _v, _s in e}
    assert not written & {(t, c) for t, cs in NOT_KEPT.items() for c in cs}
    assert len(written) + sum(len(v) for v in NOT_KEPT.values()) == 12


def test_left_out_lines_fill_only_what_the_design_leaves_out():
    lines = ["?", "loadtype 0 immediate", "file 0 a.abc"]
    assert bridge._left_out_lines("POP:alembicin", lines) == [
        "indexunit 0 seconds", "sampleratemode 0 filefps"]
    assert bridge._left_out_lines("TOP:noise", lines) == []


def test_the_two_new_ones_only_when_the_kb_lists_them(monkeypatch):
    asked = []

    def kb(listed):
        def lists(token, code):
            asked.append((token, code))
            return listed
        return lists

    monkeypatch.setattr(bridge, "kb_lists_parameter", kb(False))
    assert bridge._left_out_lines("POP:sphere", ["?"]) == []
    assert bridge._left_out_lines("POP:pointfilein", ["?"]) == []
    monkeypatch.setattr(bridge, "kb_lists_parameter", kb(True))
    assert bridge._left_out_lines("POP:sphere", ["?"]) == ["legacyorient 0 off"]
    assert bridge._left_out_lines("POP:pointfilein", ["?"]) == ["splatformat 0 auto"]
    assert bridge._left_out_lines("POP:sphere", ["legacyorient 0 on"]) == []
    # the 7 never ask the KB
    asked.clear()
    bridge._left_out_lines("DAT:webserver", ["?"])
    assert asked == []


def test_kb_lists_parameter_reads_the_kb_in_use(monkeypatch):
    fake = {"operators": [{"build_token": "POP:sphere", "parameters": [{"code": "legacyorient"}]},
                          {"build_token": "POP:pointfilein", "parameters": [{"code": "file"}]}]}
    monkeypatch.setattr(resolver, "_kb_cache", fake)
    assert resolver.kb_lists_parameter("POP:sphere", "legacyorient") is True
    assert resolver.kb_lists_parameter("POP:pointfilein", "splatformat") is False
    assert resolver.kb_lists_parameter("POP:nosuch", "legacyorient") is False


def test_kb_lists_parameter_with_no_kb(monkeypatch, tmp_path):
    monkeypatch.setattr(resolver, "_kb_cache", None)
    monkeypatch.setattr(resolver, "KB_PATH", tmp_path / "no_operators.json")
    assert resolver.kb_lists_parameter("POP:sphere", "legacyorient") is False
    assert bridge._left_out_lines("POP:sphere", ["?"]) == []
    assert bridge._left_out_lines("DAT:webserver", ["?"]) == ["minprotocol 0 tls12"]


def test_not_kept_warning():
    assert bridge._not_kept_warning("tm", "POP:texturemap", ["?", "file 0 a"]) is None
    assert bridge._not_kept_warning("s1", "POP:sphere", ["outsidenearfaru 0 0.5"]) is None
    one = bridge._not_kept_warning("tm", "POP:texturemap", ["outsidenearfaru 0 0.5"])
    assert one.startswith("'tm': ") and "outsidenearfaru" in one and "outsidenearfarv" not in one
    assert "2025.31760" in one and "after loading" in one
    three = bridge._not_kept_warning("tm", "POP:texturemap", [
        "outsidenearfaru 0 1", "outsidenearfarv 0 1", "outsidenearfarw 0 1"])
    assert all(c in three for c in NOT_KEPT["POP:texturemap"])


# --- the shipped KB, both builders -----------------------------------------------------

def _shipped_codes() -> dict:
    data = json.loads(Path(paths.KB_OPERATORS).read_text(encoding="utf-8"))
    return {o["build_token"]: {p.get("code") for p in o.get("parameters", [])}
            for o in data["operators"] if o.get("build_token")}


@pytest.mark.requires_kb
def test_kb_lists_parameter_agrees_with_the_shipped_kb():
    codes = _shipped_codes()
    for token, pars in {**THE_7, **THE_2}.items():
        for code in pars:
            assert resolver.kb_lists_parameter(token, code) is (code in codes.get(token, ())), \
                (token, code)


_DESIGN_OPS = [("webserver1", "webserver", "DAT"), ("lag1", "lag", "CHOP"),
               ("extrude1", "extrude", "POP"), ("soptopop1", "sopto", "POP"),
               ("alembicin1", "alembicin", "POP"), ("sphere1", "sphere", "POP"),
               ("texturemap1", "texturemap", "POP"), ("pointfilein1", "pointfilein", "POP"),
               ("noise1", "noise", "TOP")]
_TOKEN = {"webserver1": "DAT:webserver", "lag1": "CHOP:lag", "extrude1": "POP:extrude",
          "soptopop1": "POP:sopto", "alembicin1": "POP:alembicin", "sphere1": "POP:sphere",
          "texturemap1": "POP:texturemap", "pointfilein1": "POP:pointfilein"}


def _build(tmp_path: Path, mode: str, parameters=None):
    """(the working folder, the builder) of a build of the 8 operators and a Noise TOP."""
    from meta_agentic.execution.tox_builder import ToxBuilder
    parameters = parameters or {}
    design = {"operators": [dict({"name": n, "type": t, "family": f},
                                 **({"parameters": parameters[n]} if n in parameters else {}))
                            for n, t, f in _DESIGN_OPS]}
    out = tmp_path / mode
    if mode == "toe":
        b = bridge.ToeBuilderBridge(out, verbose=False)
        b.build_from_design(design, "num")
        return out / "num.toe.dir", b
    b = ToxBuilder(out, verbose=False)
    b.build_tox(design, "num")
    return out / "num.tox.dir", b


def _parm(folder: Path, mode: str, name: str) -> list:
    sub = folder / ("project1" if mode == "toe" else "num")
    return (sub / f"{name}.parm").read_text(encoding="utf-8").splitlines()


@pytest.mark.requires_kb
def test_toe_and_tox_write_the_same_build_file(tmp_path):
    (toe, _), (tox, _) = _build(tmp_path, "toe"), _build(tmp_path, "tox")
    a, b = (toe / ".build").read_text(encoding="utf-8"), (tox / ".build").read_text(encoding="utf-8")
    assert a == b == bridge.build_file_text()


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_a_design_that_leaves_them_out(tmp_path, mode):
    """The 7 once each; the 2 once each exactly when the shipped KB lists them; none of the
    3; nothing on a Noise TOP; no warning about keeping values."""
    codes = _shipped_codes()
    folder, b = _build(tmp_path, mode)
    for name, token in _TOKEN.items():
        lines = _parm(folder, mode, name)
        for code, value in THE_7.get(token, {}).items():
            assert lines.count(f"{code} 0 {value}") == 1, (name, lines)
        for code, value in THE_2.get(token, {}).items():
            want = 1 if code in codes.get(token, ()) else 0
            assert _codes(lines).count(code) == want, (name, lines)
            assert lines.count(f"{code} 0 {value}") == want, (name, lines)
        for code in NOT_KEPT.get(token, ()):
            assert code not in _codes(lines), (name, lines)
    assert not set(_codes(_parm(folder, mode, "noise1"))) & {
        c for v in (*THE_7.values(), *THE_2.values()) for c in v}
    assert not [w for w in b.build_warnings if "will not keep" in str(w)]


@pytest.mark.requires_kb
@pytest.mark.parametrize("listed", [True, False])
def test_the_two_follow_the_kb_in_a_build(tmp_path, monkeypatch, listed):
    monkeypatch.setattr(bridge, "kb_lists_parameter", lambda token, code: listed)
    folder, _ = _build(tmp_path, "tox")
    want = 1 if listed else 0
    assert _parm(folder, "tox", "sphere1").count("legacyorient 0 off") == want
    assert _parm(folder, "tox", "pointfilein1").count("splatformat 0 auto") == want


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_a_value_the_design_gives_is_kept_and_written_once(tmp_path, mode):
    folder, _ = _build(tmp_path, mode, {"webserver1": {"minprotocol": "tls10", "active": False},
                                        "lag1": {"snap": False}})
    web, lag = _parm(folder, mode, "webserver1"), _parm(folder, mode, "lag1")
    assert [ln for ln in web if ln.startswith("minprotocol ")] == ["minprotocol 0 tls10"], web
    assert [ln for ln in lag if ln.startswith("snap ")] == ["snap 0 off"], lag


@pytest.mark.requires_kb
@pytest.mark.parametrize("mode", ["toe", "tox"])
def test_a_design_that_sets_one_of_the_3_gets_one_warning(tmp_path, mode):
    folder, b = _build(tmp_path, mode, {"texturemap1": {"outsidenearfaru": 0.5,
                                                        "outsidenearfarv": 0.25}})
    lines = _parm(folder, mode, "texturemap1")
    assert "outsidenearfaru 0 0.5" in lines and "outsidenearfarv 0 0.25" in lines, lines
    assert "outsidenearfarw" not in _codes(lines)
    warned = [str(w) for w in b.build_warnings if "will not keep" in str(w)]
    assert len(warned) == 1, b.build_warnings
    assert warned[0].startswith("'texturemap1': ")
    assert "outsidenearfaru, outsidenearfarv" in warned[0] and "outsidenearfarw" not in warned[0]
