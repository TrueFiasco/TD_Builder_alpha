"""Tickets 17, 72 and 336 -- where the offline builder puts shader and script text.

Owner rulings: the text lives inside the DAT (its `.text` file in the archive) in every
build, a .toe as well as a .tox (ticket 72), and by default the DAT is linked to its file
as well, RELATIVELY and with `syncfile on`; the build writes that file under the output
folder (ticket 336, whose own tests are in test_text_inside_and_linked.py). `standalone:
true` gives the text inside alone: no `file`, no `syncfile`, nothing on disk beside the
built file. Never an absolute path from either (ticket 17, still in force).

Design fields under test:
  * design-level `standalone` (bool): true links nothing, false links everything.
  * on a DAT op: `"file": "shaders/sim.glsl"` (+ optional text, `"sync": false`).
  * unsafe paths (absolute, drive, UNC, `..`, outside the output folder) are a
    ValueError naming the op and the path -- on the field AND on `parameters["file"]`.

Reads the unpacked `.tox.dir/` / `.toe.dir/` (the same bytes `toeexpand` produces), so
no TouchDesigner binary is needed except for the collapse->expand round trip, which
self-skips without TD tools. KB-gated like the sibling builder tests.
"""
import copy
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from paths import resolve_td_tool  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402

# Linked files are there once the build is packed (ticket 208): by the stand-in, in this
# process, so no program is started (ticket 178).
pytestmark = [pytest.mark.requires_kb, pytest.mark.usefixtures("can_pack")]

SHADER = "// FILE_SYNC_MARKER\nvoid main() {}\n"
# Tabs, non-ASCII and Windows line endings must survive the embedded route unchanged.
AWKWARD = ("// \u00e9t\u00e9 \u2014 \u65e5\u672c \u00b5\r\n"
           "out vec4 fragColor;\r\n"
           "void main()\r\n{\r\n\tfragColor = vec4(1.0);\t// tab\r\n}\r\n")


def _tox(tmp_path, operators, name="fs", **design_extra):
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.build_tox({"operators": copy.deepcopy(operators), **design_extra}, name)
    return b


def _toe(tmp_path, operators, name="fp", **design_extra):
    b = ToeBuilderBridge(Path(tmp_path), verbose=False)
    b.build_from_design({"operators": copy.deepcopy(operators), **design_extra}, name)
    return b


def _op_dir(tmp_path, name="fs", toe=False):
    if toe:
        return tmp_path / f"{name}.toe.dir" / "project1"
    return tmp_path / f"{name}.tox.dir" / name


def _parm(op_dir, op_name):
    """The .parm of `op_name` as {param: rest-of-line} (the '?' fences dropped)."""
    text = (op_dir / f"{op_name}.parm").read_text(encoding="utf-8")
    out = {}
    for line in text.splitlines():
        if line.strip() in ("", "?"):
            continue
        key, _, rest = line.partition(" ")
        out[key] = rest
    return out


def _text(op_dir, op_name):
    """Decode the builder's binary `.text` (b"2\\n*" + 5 x u32 + u32 length + utf-8)."""
    raw = (op_dir / f"{op_name}.text").read_bytes()
    assert raw[:3] == b"2\n*", raw[:8]
    (length,) = struct.unpack(">I", raw[23:27])
    body = raw[27:]
    assert len(body) == length
    return body.decode("utf-8")


def _text_dat(**extra):
    return {"name": "sh", "type": "text", "family": "DAT", **extra}


def _no_file_link(parm):
    assert "file" not in parm and "syncfile" not in parm and "loadonstart" not in parm, parm


# ---------------------------------------------------------------------------
# Linked builds ("standalone": false): relative link + the file on disk
# ---------------------------------------------------------------------------
def test_project_tox_writes_the_link_and_the_sync(tmp_path):
    _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True)], standalone=False)
    p = _parm(_op_dir(tmp_path), "sh")
    assert p.get("file") == "0 shaders/sim.glsl", p
    assert p.get("syncfile") == "0 on" and "loadonstart" not in p, p


def test_linked_toe_links_relatively(tmp_path):
    _toe(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=SHADER)], standalone=False)
    p = _parm(_op_dir(tmp_path, "fp", toe=True), "sh")
    assert p.get("file") == "0 shaders/sim.glsl", p
    assert p.get("syncfile") == "0 on" and "loadonstart" not in p, p
    assert (tmp_path / "shaders" / "sim.glsl").read_text(encoding="utf-8") == SHADER


def test_a_file_is_synced_unless_the_design_says_no(tmp_path):
    """Ticket 336. Without sync the DAT still loads its file, its only source (ticket 287)."""
    _tox(tmp_path, [_text_dat(file="shaders/sim.glsl"),
                    dict(_text_dat(file="shaders/other.glsl", sync=False), name="no")],
         standalone=False)
    p = _parm(_op_dir(tmp_path), "sh")
    assert p.get("file") == "0 shaders/sim.glsl", p
    assert p.get("syncfile") == "0 on" and "loadonstart" not in p, p
    p = _parm(_op_dir(tmp_path), "no")
    assert "syncfile" not in p and p.get("loadonstart") == "0 on", p


def test_authored_text_is_written_into_the_file_byte_exact(tmp_path):
    _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=AWKWARD)], standalone=False)
    assert (tmp_path / "shaders" / "sim.glsl").read_bytes() == AWKWARD.encode("utf-8")


def test_existing_file_is_kept_when_design_has_no_text(tmp_path):
    (tmp_path / "shaders").mkdir()
    (tmp_path / "shaders" / "sim.glsl").write_text("// hand edited\n", encoding="utf-8")
    _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True)], standalone=False)
    assert (tmp_path / "shaders" / "sim.glsl").read_text(encoding="utf-8") == "// hand edited\n"


def test_missing_file_and_no_text_creates_no_empty_file(tmp_path):
    """TouchDesigner empties a DAT that is linked to an empty file (ticket 336)."""
    b = _tox(tmp_path, [_text_dat(file="shaders/new.glsl", sync=True)], standalone=False)
    assert not (tmp_path / "shaders").exists()
    assert len([w for w in b.build_warnings if "'sh' is empty" in w]) == 1, b.build_warnings


def test_parameters_route_is_linked_relatively_too(tmp_path):
    _tox(tmp_path, [_text_dat(parameters={"file": "scripts\\cb.py", "syncfile": True},
                              text="print(1)\n")], standalone=False)
    p = _parm(_op_dir(tmp_path), "sh")
    assert p.get("file") == "0 scripts/cb.py", p
    assert p.get("syncfile") == "0 on" and "loadonstart" not in p, p
    assert (tmp_path / "scripts" / "cb.py").read_text(encoding="utf-8") == "print(1)\n"


def test_project_tox_says_which_folder_must_sit_beside_the_toe(tmp_path):
    """In the answer's files_needed, and no longer as a warning on every default build."""
    b = _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=SHADER)],
             standalone=False)
    assert b.build_warnings == []
    assert b.files_needed().startswith("'shaders/' beside the .toe that loads fs.tox"), \
        b.files_needed()


def test_toe_build_has_no_beside_the_toe_warning(tmp_path):
    # The .tox line says to copy files beside ANOTHER .toe; a linked .toe's files are
    # already beside it (its answer's files_needed names them, see ticket 72 below).
    b = _toe(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=SHADER)],
             standalone=False)
    assert not [w for w in b.build_warnings if "beside the .toe" in w], b.build_warnings


def test_docked_shader_dats_use_relative_paths_in_a_project(tmp_path):
    _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP", "shader": SHADER}],
         standalone=False)
    p = _parm(_op_dir(tmp_path), "st_pixel")
    assert p.get("file") == "0 shaders/fs/st_pixel.glsl", p      # its component's folder
    assert p.get("syncfile") == "0 on" and "loadonstart" not in p, p
    assert str(tmp_path).replace("\\", "/") not in p["file"]
    assert (tmp_path / "shaders/fs/st_pixel.glsl").read_text(encoding="utf-8") == SHADER


def test_docked_shader_dats_relative_in_a_linked_toe(tmp_path):
    _toe(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP", "shader": SHADER}],
         standalone=False)
    p = _parm(_op_dir(tmp_path, "fp", toe=True), "st_pixel")
    assert p.get("file") == "0 shaders/st_pixel.glsl", p


# ---------------------------------------------------------------------------
# Standalone builds ("standalone": true): text embedded, nothing linked, nothing on disk
# ---------------------------------------------------------------------------
def test_standalone_tox_embeds_text_and_links_nothing(tmp_path):
    b = _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=SHADER)],
             standalone=True)
    d = _op_dir(tmp_path)
    _no_file_link(_parm(d, "sh"))
    assert _text(d, "sh") == SHADER
    assert not (tmp_path / "shaders").exists(), "a standalone build must not need files beside it"
    ws = [w for w in b.build_warnings if "'sh'" in w and "is not linked" in w]
    assert len(ws) == 1, b.build_warnings


def test_standalone_reads_an_existing_file_when_design_has_no_text(tmp_path):
    (tmp_path / "shaders").mkdir()
    (tmp_path / "shaders" / "sim.glsl").write_bytes(AWKWARD.encode("utf-8"))
    _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True)], standalone=True)
    assert _text(_op_dir(tmp_path), "sh") == AWKWARD


def test_standalone_embedded_text_survives_byte_exact(tmp_path):
    _tox(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=AWKWARD)], standalone=True)
    assert _text(_op_dir(tmp_path), "sh") == AWKWARD


def test_standalone_parameters_route_is_embedded_too(tmp_path):
    _tox(tmp_path, [_text_dat(parameters={"file": "scripts/cb.py", "syncfile": True},
                              text="print(1)\n")], standalone=True)
    d = _op_dir(tmp_path)
    _no_file_link(_parm(d, "sh"))
    assert _text(d, "sh") == "print(1)\n"


def test_standalone_toe_is_honoured(tmp_path):
    _toe(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=SHADER)], standalone=True)
    d = _op_dir(tmp_path, "fp", toe=True)
    _no_file_link(_parm(d, "sh"))
    assert _text(d, "sh") == SHADER


def test_standalone_docked_shader_dats_embed_the_shader(tmp_path):
    _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP", "shader": AWKWARD}],
         standalone=True)
    d = _op_dir(tmp_path)
    px = _parm(d, "st_pixel")
    _no_file_link(px)
    assert px.get("language") == "0 glsl", px
    assert _text(d, "st_pixel") == AWKWARD
    # the compute DAT keeps its stub, embedded too
    _no_file_link(_parm(d, "st_compute"))
    assert "void main()" in _text(d, "st_compute")
    assert not (tmp_path / "shaders").exists()


def test_standalone_docked_dat_does_not_pick_up_a_stray_file(tmp_path):
    # The default output folder is shared between builds: a docked file left by an
    # earlier linked build with the same op name is not this component's text.
    (tmp_path / "shaders").mkdir()
    (tmp_path / "shaders" / "st_pixel.glsl").write_text("// STRAY\n", encoding="utf-8")
    _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP"}], standalone=True)
    assert "STRAY" not in _text(_op_dir(tmp_path), "st_pixel")


# ---------------------------------------------------------------------------
# Unsafe paths: refused in BOTH modes, on the field and on parameters["file"]
# ---------------------------------------------------------------------------
BAD_PATHS = [
    "../outside.glsl",
    "shaders/../../outside.glsl",
    "shaders/../sim.glsl",
    "/etc/sim.glsl",
    "C:/Users/someone/sim.glsl",
    "C:\\Users\\someone\\sim.glsl",
    "C:sim.glsl",
    "\\\\server\\share\\sim.glsl",
    "//server/share/sim.glsl",
]


@pytest.mark.parametrize("standalone", [True, False])
@pytest.mark.parametrize("bad", BAD_PATHS)
def test_unsafe_paths_are_rejected(tmp_path, bad, standalone):
    with pytest.raises(ValueError) as ei:
        _tox(tmp_path, [_text_dat(file=bad, sync=True, text=SHADER)], standalone=standalone)
    msg = str(ei.value)
    assert "'sh'" in msg and bad.replace("\\", "/") in msg.replace("\\", "/"), msg
    assert not (tmp_path.parent / "outside.glsl").exists()


@pytest.mark.parametrize("bad", ["../outside.glsl", "C:/abs/sim.glsl"])
def test_unsafe_paths_rejected_on_parameters_route(tmp_path, bad):
    with pytest.raises(ValueError, match="'sh'"):
        _tox(tmp_path, [_text_dat(parameters={"file": bad})], standalone=False)


# ---------------------------------------------------------------------------
# Real files: collapse -> toeexpand -> .parm / .text read back
# ---------------------------------------------------------------------------
_HAS_TD_TOOLS = (resolve_td_tool("toeexpand") is not None
                 and resolve_td_tool("toecollapse") is not None)


def _expand(tmp_path, tox):
    exp = tmp_path / "_expand"
    exp.mkdir()
    tox_copy = exp / tox.name
    shutil.copy2(tox, tox_copy)
    subprocess.run([str(resolve_td_tool("toeexpand")), str(tox_copy)],
                   cwd=str(exp), capture_output=True, text=True, timeout=120)
    dirs = list(exp.glob(f"{tox.name}.dir"))
    assert dirs, f"no {tox.name}.dir produced by toeexpand"
    return dirs[0]


@pytest.mark.requires_toecollapse      # the real programs, no stand-ins (can_pack)
@pytest.mark.skipif(not _HAS_TD_TOOLS, reason="TouchDesigner tools not installed")
@pytest.mark.parametrize("standalone", [True, False])
def test_roundtrip_glsl_top_both_ways(tmp_path, standalone):
    out = tmp_path / ("sa" if standalone else "proj")
    out.mkdir()
    b = ToxBuilder(str(out), verbose=False)
    tox = b.build_tox({"operators": [{"name": "st", "type": "glsl", "family": "TOP",
                                      "shader": AWKWARD}], "standalone": standalone}, "rt")
    assert tox is not None and tox.exists(), "collapse failed"
    expanded = _expand(tmp_path, tox)
    pixel_parm = next(expanded.glob("**/st_pixel.parm"))
    p = _parm(pixel_parm.parent, "st_pixel")
    if standalone:
        _no_file_link(p)
        assert _text(pixel_parm.parent, "st_pixel") == AWKWARD
    else:
        assert p.get("file") == "0 shaders/rt/st_pixel.glsl", p
        assert _text(pixel_parm.parent, "st_pixel") == AWKWARD
        assert (out / "shaders/rt/st_pixel.glsl").read_bytes() == AWKWARD.encode("utf-8")


# ---------------------------------------------------------------------------
# Review additions: an ignored hand-edited file is reported; shader spellings
# ---------------------------------------------------------------------------
def test_standalone_warns_when_a_hand_edited_docked_file_is_ignored(tmp_path):
    (tmp_path / "shaders/fs").mkdir(parents=True)
    (tmp_path / "shaders/fs/st_pixel.glsl").write_text("// HAND EDIT\n", encoding="utf-8")
    b = _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP"}], standalone=True)
    ws = [w for w in b.build_warnings if "shaders/fs/st_pixel.glsl" in w]
    assert len(ws) == 1, b.build_warnings
    assert "did NOT use it" in ws[0] and "give its text as \"pixel_shader\" of 'st'" in ws[0], ws
    assert "HAND EDIT" not in _text(_op_dir(tmp_path), "st_pixel")


def test_standalone_no_warning_for_an_unedited_stub_file_or_authored_text(tmp_path):
    # An older linked build left stub files; a later standalone build must not cry wolf about
    # lost edits. It says once that the folder is no longer used (ticket 72).
    b = _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP"}], standalone=False)
    stub = _text(_op_dir(tmp_path), "st_pixel")
    (tmp_path / "shaders/fs").mkdir(parents=True)
    (tmp_path / "shaders/fs/st_pixel.glsl").write_bytes(stub.encode("utf-8"))
    b = _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP"}], standalone=True)
    assert not [w for w in b.build_warnings if "did NOT use" in w], b.build_warnings
    (tmp_path / "shaders/fs/st_pixel.glsl").write_text("// HAND EDIT\n", encoding="utf-8")
    b = _tox(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP", "shader": SHADER}],
             standalone=True)
    assert not [w for w in b.build_warnings if "did NOT use" in w], b.build_warnings
    ws = [w for w in b.build_warnings if "st_pixel" in w]
    assert len(ws) == 1 and "no longer used" in ws[0], b.build_warnings


@pytest.mark.parametrize("op,field,child", [
    ({"name": "st", "type": "glsl", "family": "TOP"}, "pixel_shader", "st_pixel"),
    ({"name": "st", "type": "glsl", "family": "TOP"}, "compute_shader", "st_compute"),
    ({"name": "pg", "type": "glsl", "family": "POP"}, "compute_shader", "pg_compute"),
])
def test_snake_case_shader_fields_are_accepted(tmp_path, op, field, child):
    _tox(tmp_path, [dict(op, **{field: SHADER})])
    assert _text(_op_dir(tmp_path), child) == SHADER


def test_vertex_shader_spelling_is_accepted():
    b = ToeBuilderBridge(Path("."), verbose=False)
    assert b._authored_for_role({"vertex_shader": SHADER}, "vertex") == SHADER


# --- the DAT is told how its file is encoded -----------------------------------------
# The builder writes every linked file as UTF-8 without a byte order mark. Real projects
# carry text DATs that read files as cp1252, which garbles non-ASCII text; with sync on
# the garbled text is written back to the file.

@pytest.mark.parametrize("optype, file", [("textDAT", "scripts/a.py"), ("tableDAT", "data/a.tsv"),
                                          ("executeDAT", "scripts/e.py")])
def test_a_linked_file_is_read_as_the_utf8_it_was_written_in(tmp_path, optype, file):
    _toe(tmp_path, [{"name": "t1", "type": optype, "file": file, "sync": True}], standalone=False)
    assert _parm(_op_dir(tmp_path, "fp", toe=True), "t1")["defaultreadencoding"] == "0 utf8"


def test_the_designs_own_encoding_is_kept(tmp_path):
    _toe(tmp_path, [{"name": "t1", "type": "textDAT", "file": "scripts/a.py", "sync": True,
                     "parameters": {"defaultreadencoding": "utf16le"}}], standalone=False)
    text = (_op_dir(tmp_path, "fp", toe=True) / "t1.parm").read_text(encoding="utf-8")
    assert text.count("defaultreadencoding") == 1 and "utf16le" in text


def test_docked_shader_files_are_read_as_utf8(tmp_path):
    _toe(tmp_path, [{"name": "g1", "type": "glslTOP", "shader": SHADER}], standalone=False)
    assert _parm(_op_dir(tmp_path, "fp", toe=True), "g1_pixel")["defaultreadencoding"] == "0 utf8"


def test_text_inside_alone_gets_no_file_settings(tmp_path):
    _tox(tmp_path, [{"name": "g1", "type": "glslTOP", "shader": SHADER}], standalone=True)
    assert "defaultreadencoding" not in _parm(_op_dir(tmp_path), "g1_pixel")


# ---------------------------------------------------------------------------
# Ticket 72: a .toe can be one file; the answer says what travels with the file
# ---------------------------------------------------------------------------
GLSL_TOP = {"name": "st", "type": "glsl", "family": "TOP", "shader": SHADER}
OPENS_ALONE = (" opens without them too, on the text inside it, and such a DAT then shows the "
               "warning \"File not found for sync\"; a file that is there before it is "
               "opened or loaded is followed, and wins over the text inside, also when it is older "
               "or empty; one that comes later is followed for certain only after the project is "
               "saved and opened again")


def test_standalone_toe_embeds_the_shader_and_writes_no_folder(tmp_path):
    b = _toe(tmp_path, [GLSL_TOP], standalone=True)
    d = _op_dir(tmp_path, "fp", toe=True)
    for child in ("st_pixel", "st_compute"):
        _no_file_link(_parm(d, child))
        assert "defaultreadencoding" not in _parm(d, child)
    assert _text(d, "st_pixel") == SHADER
    assert not (tmp_path / "shaders").exists(), "one file: it must not need files beside it"
    assert b.files_needed() == ("none: fp.toe is self-contained as far as its plain values say "
                                "(shader, script and table text embedded, no file linked)")
    assert b.build_warnings == [], b.build_warnings


def test_linked_toe_writes_the_files_and_lists_them(tmp_path):
    b = _toe(tmp_path, [GLSL_TOP], standalone=False)
    d = _op_dir(tmp_path, "fp", toe=True)
    assert _parm(d, "st_pixel").get("file") == "0 shaders/st_pixel.glsl"
    assert (tmp_path / "shaders" / "st_pixel.glsl").read_text(encoding="utf-8") == SHADER
    assert not (tmp_path / "shaders" / "st_compute.glsl").exists()    # its default text alone
    assert b.files_needed() == ("'shaders/' beside fp.toe, holding the 1 file(s) it links by "
                                "relative path: shaders/st_pixel.glsl; "
                                "fp.toe" + OPENS_ALONE)


def test_standalone_toe_embeds_a_dats_own_file_and_says_how_to_link_it(tmp_path):
    b = _toe(tmp_path, [_text_dat(file="shaders/sim.glsl", sync=True, text=SHADER)],
             standalone=True)
    d = _op_dir(tmp_path, "fp", toe=True)
    _no_file_link(_parm(d, "sh"))
    assert _text(d, "sh") == SHADER
    assert not (tmp_path / "shaders").exists()
    ws = [w for w in b.build_warnings if "'sh'" in w]
    assert len(ws) == 1 and '"standalone": false' in ws[0], ws
    assert b.files_needed().startswith("none: fp.toe is self-contained")


def test_linked_tox_says_where_its_files_go(tmp_path):
    b = _tox(tmp_path, [GLSL_TOP], standalone=False)
    assert b.files_needed().startswith("'shaders/' beside the .toe that loads fs.tox, holding "
                                       "the 1 file(s)"), b.files_needed()
    assert _tox(tmp_path / "sa", [GLSL_TOP], standalone=True).files_needed() == (
        "none: fs.tox is self-contained as far as its plain values say (shader, script and "
        "table text embedded, no file linked)")


def test_a_component_loaded_by_path_is_listed(tmp_path):
    b = _toe(tmp_path, [GLSL_TOP, {"name": "c1", "external_tox": "comps/c1.tox"}],
             standalone=True)
    assert b.files_needed() == ("the component file(s) it loads by relative path, "
                                "beside fp.toe: comps/c1.tox")


def test_rebuild_over_a_linked_toe_says_the_folder_is_no_longer_used(tmp_path):
    _toe(tmp_path, [GLSL_TOP], standalone=False)
    (tmp_path / "shaders" / "st_pixel.glsl").write_text("// HAND EDIT\n", encoding="utf-8")
    b = _toe(tmp_path, [GLSL_TOP], standalone=True)
    ws = [w for w in b.build_warnings if "no longer used" in w]
    assert len(ws) == 1, b.build_warnings
    assert ws[0].startswith("'shaders/' in the output folder is no longer used: fp.toe embeds"), ws
    assert "so shaders/st_pixel.glsl (left by" in ws[0], ws
    assert "not deleted" in ws[0] and '"standalone": false' in ws[0], ws
    # Left in place, edits and all; the build carries the design's text.
    assert (tmp_path / "shaders" / "st_pixel.glsl").read_text(encoding="utf-8") == "// HAND EDIT\n"
    assert _text(_op_dir(tmp_path, "fp", toe=True), "st_pixel") == SHADER
    assert not (tmp_path / "Backup").exists()


def test_rebuild_names_files_of_an_operator_renamed_since(tmp_path):
    # The output folder's record says an earlier build of fp.toe wrote these files.
    _toe(tmp_path, [GLSL_TOP], standalone=False)
    b = _toe(tmp_path, [dict(GLSL_TOP, name="renamed")], standalone=True)
    ws = [w for w in b.build_warnings if "no longer used" in w]
    assert len(ws) == 1 and "shaders/st_pixel.glsl" in ws[0], b.build_warnings


def test_a_hand_edited_docked_file_is_named_once(tmp_path):
    _toe(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP"}], standalone=False)
    default = _text(_op_dir(tmp_path, "fp", toe=True), "st_compute")
    (tmp_path / "shaders").mkdir()
    (tmp_path / "shaders" / "st_compute.glsl").write_bytes(default.encode("utf-8"))
    (tmp_path / "shaders" / "st_pixel.glsl").write_text("// HAND EDIT\n", encoding="utf-8")
    b = _toe(tmp_path, [{"name": "st", "type": "glsl", "family": "TOP"}], standalone=True)
    assert len([w for w in b.build_warnings if "shaders/st_pixel.glsl" in w]) == 1, b.build_warnings
    assert [w for w in b.build_warnings if "did NOT use it" in w]
    ws = [w for w in b.build_warnings if "no longer used" in w]
    assert len(ws) == 1 and "shaders/st_compute.glsl" in ws[0], b.build_warnings


def test_a_stray_folder_for_other_operators_is_left_alone_and_unmentioned(tmp_path):
    (tmp_path / "shaders").mkdir()
    (tmp_path / "shaders" / "other_pixel.glsl").write_text("// someone else's\n", encoding="utf-8")
    b = _toe(tmp_path, [GLSL_TOP])
    assert b.build_warnings == [], b.build_warnings
    assert (tmp_path / "shaders" / "other_pixel.glsl").is_file()


@pytest.mark.requires_toecollapse      # the real programs, no stand-ins (can_pack)
@pytest.mark.skipif(not _HAS_TD_TOOLS, reason="TouchDesigner tools not installed")
def test_roundtrip_standalone_toe_is_one_self_contained_file(tmp_path):
    # The offline proof: the collapsed .toe, expanded again by TouchDesigner's own
    # toeexpand in another folder, holds the shader text and links no file.
    out = tmp_path / "build"
    out.mkdir()
    b = ToeBuilderBridge(out, verbose=False)
    toe = b.build_from_design({"operators": [dict(GLSL_TOP, shader=AWKWARD)],
                               "standalone": True}, "rt")
    assert toe is not None and toe.exists(), "collapse failed"
    assert not (out / "shaders").exists()
    expanded = _expand(tmp_path, toe)
    for child in ("st_pixel", "st_compute"):
        parm = next(expanded.glob(f"**/{child}.parm"))
        _no_file_link(_parm(parm.parent, child))
    pixel = next(expanded.glob("**/st_pixel.parm")).parent
    assert _text(pixel, "st_pixel") == AWKWARD
    assert b.files_needed().startswith("none: rt.toe is self-contained")
