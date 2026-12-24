"""A rebuild never silently replaces a file somebody changed.

The offline builder writes files a person then works on: linked shader/script files
(shaders/<op>_compute.glsl, a DAT's `file`) and the built <project>.toe/.tox (opened in
TouchDesigner, worked on, saved). The design still wins on a rebuild, but a file that is
not what the builder itself last wrote there is first kept as Backup/<name>.before-rebuild-<N><ext>
and the build's warnings name both. A file the builder wrote last, or one whose new
content is identical, is replaced quietly. The previous .toe/.tox is never lost when
toecollapse is missing or fails.

The guard and collapse tests need no KB and no TouchDesigner (toecollapse is faked);
the full-build tests are KB-gated like the sibling builder tests.
"""
import copy
import json
import subprocess as _sp
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import stand_in_tools  # noqa: E402
from meta_agentic.execution import output_guard as og  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution import tox_builder as tb  # noqa: E402

REL = "shaders/px_compute.glsl"


def _guard(root, artifact="p.toe"):
    warnings = []
    return og.OutputGuard(root, artifact, warnings.append), warnings


def _write(guard, rel, data):
    """What a build does with a file it links."""
    guard.plan(rel, data)
    guard.commit()


def _backups(root):
    b = Path(root) / og.BACKUP_DIR
    return sorted(p.relative_to(root).as_posix() for p in b.rglob("*") if p.is_file()) if b.exists() else []


# ---------------------------------------------------------------------------
# The guard: which replacements keep a copy
# ---------------------------------------------------------------------------
def test_new_file_and_builder_written_file_are_replaced_quietly(tmp_path):
    g, w = _guard(tmp_path)
    _write(g, REL, b"one")
    _write(g, REL, b"two")            # what the builder last wrote -> no copy
    _write(g, REL, b"two")            # identical -> nothing
    assert (tmp_path / REL).read_bytes() == b"two"
    assert w == [] and _backups(tmp_path) == []


def test_changed_file_is_kept_before_the_design_replaces_it(tmp_path):
    g, w = _guard(tmp_path)
    _write(g, REL, b"built")
    (tmp_path / REL).write_bytes(b"hand edit 1")
    _write(g, REL, b"built")
    assert (tmp_path / REL).read_bytes() == b"built", "the design must still win"
    assert (tmp_path / "Backup/shaders/px_compute.before-rebuild-1.glsl").read_bytes() == b"hand edit 1"
    assert len(w) == 1 and REL in w[0] and "Backup/shaders/px_compute.before-rebuild-1.glsl" in w[0], w
    (tmp_path / REL).write_bytes(b"hand edit 2")
    _write(g, REL, b"built")
    assert (tmp_path / "Backup/shaders/px_compute.before-rebuild-2.glsl").read_bytes() == b"hand edit 2"


def test_a_copy_never_takes_a_name_touchdesigner_uses(tmp_path):
    """TouchDesigner saves its own copies as Backup/<project>.<N>.toe and may write over
    one later: ours must never have that form, or the kept work could be lost there."""
    import re
    (tmp_path / "Backup").mkdir()
    (tmp_path / "Backup/p.1.toe").write_bytes(b"TouchDesigner's own copy")
    (tmp_path / "p.toe").write_bytes(b"worked on")
    g = og.OutputGuard(tmp_path, "p.toe", lambda w: None)
    token = g.set_aside("p.toe")
    assert not re.fullmatch(r"p\.\d+\.toe", token["aside"].name), token["aside"].name
    assert (tmp_path / "Backup/p.1.toe").read_bytes() == b"TouchDesigner's own copy"


def test_identical_content_needs_no_copy_even_without_a_record(tmp_path):
    (tmp_path / "shaders").mkdir()
    (tmp_path / REL).write_bytes(b"same")
    g, w = _guard(tmp_path)
    _write(g, REL, b"same")
    assert w == [] and _backups(tmp_path) == []


def test_a_file_with_no_record_counts_as_changed(tmp_path):
    (tmp_path / "shaders").mkdir()
    (tmp_path / REL).write_bytes(b"from an older build")
    g, w = _guard(tmp_path)
    _write(g, REL, b"new")
    assert _backups(tmp_path) == ["Backup/shaders/px_compute.before-rebuild-1.glsl"] and len(w) == 1


@pytest.mark.parametrize("damage", [b"{not json", b"[1, 2]", b'{"builds": 7}',
                                    b'{"builds": {"p.toe": "x"}}', b"\xff\xfe\x00"])
def test_a_damaged_record_never_fails_a_build(tmp_path, damage):
    (tmp_path / og.RECORD_NAME).write_bytes(damage)
    g, w = _guard(tmp_path)
    _write(g, REL, b"one")
    _write(g, REL, b"two")
    assert (tmp_path / REL).read_bytes() == b"two" and w == []
    assert json.loads((tmp_path / og.RECORD_NAME).read_text(encoding="utf-8"))["builds"]


def test_builds_sharing_a_folder_keep_their_own_records(tmp_path):
    a, wa = _guard(tmp_path, "a.toe")
    b, wb = _guard(tmp_path, "b.tox")
    _write(a, "shaders/a.glsl", b"A")
    _write(b, "shaders/b.glsl", b"B")
    _write(a, "shaders/a.glsl", b"A2")   # still known: b's write must not have erased a's entry
    assert wa == [] and wb == []
    builds = json.loads((tmp_path / og.RECORD_NAME).read_text(encoding="utf-8"))["builds"]
    assert set(builds) == {"a.toe", "b.tox"}
    assert set(builds["a.toe"]) == {"shaders/a.glsl"} and set(builds["b.tox"]) == {"shaders/b.glsl"}


def test_the_record_holds_no_absolute_paths(tmp_path):
    g, _ = _guard(tmp_path)
    _write(g, REL, b"x")
    text = (tmp_path / og.RECORD_NAME).read_text(encoding="utf-8")
    assert str(tmp_path) not in text and str(tmp_path).replace("\\", "/") not in text
    assert ":\\" not in text and ":/" not in text


def test_no_copy_possible_means_no_replacement(tmp_path):
    g, _ = _guard(tmp_path)
    _write(g, REL, b"built")
    (tmp_path / REL).write_bytes(b"precious edit")
    (tmp_path / og.BACKUP_DIR).write_bytes(b"a FILE where the Backup folder would go")
    with pytest.raises(og.OutputKeepError, match="was not replaced"):
        _write(g, REL, b"built")
    assert (tmp_path / REL).read_bytes() == b"precious edit"


# ---------------------------------------------------------------------------
# The built .tox/.toe: toecollapse faked, previous file never lost
# ---------------------------------------------------------------------------
NEW = b"NEW-COLLAPSE-OUTPUT" * 10


def _fake_collapse(monkeypatch, returncode=0, writes=True, timeout=False):
    tools = stand_in_tools.install(monkeypatch)
    tools.extra = NEW

    def collapse(toc):
        if timeout:
            raise _sp.TimeoutExpired(cmd="toecollapse", timeout=1)
        said = stand_in_tools.collapse(toc, NEW)[1] if writes else ""
        return returncode, said

    tools.collapse = collapse


def _collapse(tmp_path, kind, name="p"):
    """The pack step alone, on a working folder with one operator."""
    folder = tmp_path / f"{name}.{kind}.dir"
    folder.mkdir(exist_ok=True)
    (folder / "a.n").write_text("COMP:base\nend\n", encoding="utf-8")
    (tmp_path / f"{name}.{kind}.toc").write_text("a.n\n", encoding="utf-8")
    if kind == "tox":
        b = tb.ToxBuilder(str(tmp_path), verbose=False)
        return b, b._collapse_tox(name)
    b = bridge.ToeBuilderBridge(Path(tmp_path), verbose=False)
    return b, b._collapse(name)


def _beside(tmp_path, kind):
    """What lies in the output folder besides the working folder and its .toc."""
    return sorted(p.name for p in tmp_path.iterdir()
                  if p.name not in (f"p.{kind}.dir", f"p.{kind}.toc"))


MODULES = {"tox": tb, "toe": bridge}


@pytest.mark.parametrize("kind", ["tox", "toe"])
def test_without_toecollapse_the_previous_file_stays(tmp_path, monkeypatch, kind):
    prev = tmp_path / f"p.{kind}"
    prev.write_bytes(b"previous build")
    monkeypatch.setattr(MODULES[kind], "resolve_td_tool", lambda *_a, **_k: None)
    _, out = _collapse(tmp_path, kind)
    assert out is None
    assert prev.read_bytes() == b"previous build", "no TouchDesigner must not cost the old file"


@pytest.mark.parametrize("kind,how", [(k, h) for k in ("tox", "toe")
                                      for h in ("returncode", "no output", "timeout")])
def test_a_failed_collapse_leaves_the_previous_file(tmp_path, monkeypatch, kind, how):
    prev = tmp_path / f"p.{kind}"
    prev.write_bytes(b"previous build")
    _fake_collapse(monkeypatch, returncode=1 if how == "returncode" else 0,
                   writes=how != "no output", timeout=how == "timeout")
    b, out = _collapse(tmp_path, kind)
    assert out is None
    assert prev.read_bytes() == b"previous build"
    assert _beside(tmp_path, kind) == [prev.name], "nothing set aside may linger"


@pytest.mark.parametrize("kind", ["tox", "toe"])
def test_a_saved_over_build_is_kept_and_named(tmp_path, monkeypatch, kind):
    _fake_collapse(monkeypatch)
    _collapse(tmp_path, kind)                         # builder writes p.<kind>
    (tmp_path / f"p.{kind}").write_bytes(b"opened in TouchDesigner, worked on, saved")
    b, out = _collapse(tmp_path, kind)
    assert out.read_bytes().endswith(NEW)
    kept = tmp_path / "Backup" / f"p.before-rebuild-1.{kind}"
    assert kept.read_bytes() == b"opened in TouchDesigner, worked on, saved"
    assert len(b.build_warnings) == 1 and f"Backup/p.before-rebuild-1.{kind}" in b.build_warnings[0]


@pytest.mark.parametrize("kind", ["tox", "toe"])
def test_rebuilding_an_untouched_build_is_quiet(tmp_path, monkeypatch, kind):
    _fake_collapse(monkeypatch)
    _collapse(tmp_path, kind)
    b, out = _collapse(tmp_path, kind)
    assert out is not None and b.build_warnings == []
    assert _beside(tmp_path, kind) == [og.RECORD_NAME, f"p.{kind}"]


@pytest.mark.parametrize("kind", ["tox", "toe"])
def test_an_unrecorded_but_identical_file_leaves_no_copy(tmp_path, monkeypatch, kind):
    _fake_collapse(monkeypatch)
    _collapse(tmp_path, kind)
    (tmp_path / og.RECORD_NAME).unlink()               # e.g. built by an older version
    b, out = _collapse(tmp_path, kind)
    assert out is not None and b.build_warnings == []
    assert not (tmp_path / "Backup").exists()


# ---------------------------------------------------------------------------
# Full builds (KB): the shader file and a DAT's `file`
# ---------------------------------------------------------------------------
POP = {"name": "px", "type": "glsl", "family": "POP", "shader": "// DESIGN\nvoid main() {}\n"}


def _toe(tmp_path, ops):
    # "standalone": false -- these files are linked, so a rebuild writes them again;
    # a default build embeds the text and writes no file (ticket 72).
    b = bridge.ToeBuilderBridge(Path(tmp_path), verbose=False)
    b.build_from_design({"operators": copy.deepcopy(ops), "standalone": False}, "proj")
    return b


@pytest.mark.requires_kb
@pytest.mark.usefixtures("can_pack")
def test_rebuild_keeps_a_hand_edited_shader_as_a_copy(tmp_path):
    _toe(tmp_path, [POP])
    shader = tmp_path / REL
    assert _toe(tmp_path, [POP]).build_warnings == [], "an unchanged rebuild must stay quiet"
    shader.write_text("// HAND_EDIT\n", encoding="utf-8")
    b = _toe(tmp_path, [POP])
    assert shader.read_text(encoding="utf-8") == POP["shader"], "the design still wins"
    kept = tmp_path / "Backup/shaders/px_compute.before-rebuild-1.glsl"
    assert kept.read_text(encoding="utf-8") == "// HAND_EDIT\n"
    assert [w for w in b.build_warnings if REL in w and "Backup/shaders/px_compute.before-rebuild-1.glsl" in w]


@pytest.mark.requires_kb
@pytest.mark.usefixtures("can_pack")
def test_rebuild_keeps_a_hand_edited_dat_file_as_a_copy(tmp_path):
    dat = {"name": "sh", "type": "text", "family": "DAT", "file": "scripts/sh.py",
           "text": "print('design')\n"}
    _toe(tmp_path, [dat])
    (tmp_path / "scripts/sh.py").write_text("print('mine')\n", encoding="utf-8")
    b = _toe(tmp_path, [dat])
    assert (tmp_path / "scripts/sh.py").read_text(encoding="utf-8") == "print('design')\n"
    assert (tmp_path / "Backup/scripts/sh.before-rebuild-1.py").read_text(encoding="utf-8") == "print('mine')\n"
    assert [w for w in b.build_warnings if "scripts/sh.py" in w and "Backup/scripts/sh.before-rebuild-1.py" in w]
