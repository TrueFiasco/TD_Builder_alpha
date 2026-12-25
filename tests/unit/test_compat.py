"""Wave 5 — server<->KB version-compat pure logic + the mismatched-manifest fixture.

Exercises the branches the shipped happy path (0.2.0 == 0.2.0) never reaches: minor/major
mismatches, and every malformed version form degrading to "unknown" WITHOUT raising at boot.
KB-free (pure functions + a temp manifest) -- no server load, runs on the CI KB-free lane.
"""
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]  # tests/unit/ -> repo root
_SERVER_CORE = _REPO_ROOT / "MCP" / "server_core"
if str(_SERVER_CORE) not in sys.path:
    sys.path.insert(0, str(_SERVER_CORE))

import compat  # noqa: E402


@pytest.mark.parametrize("server,kb,expected", [
    ("0.2.0", "0.2.0", True),   # happy path
    ("0.2.0", "0.2.1", True),   # patch difference ignored
    ("0.2.0", "0.2.99", True),
    ("0.2.0", "0.3.0", False),  # minor bump == breaking (pre-1.0 semantics)
    ("0.2.0", "1.2.0", False),  # major bump
    ("1.4.0", "1.4.7", True),
    # a number with a suffix counts as the number before it (ticket 313)
    ("0.3.0-beta", "0.3.0", True),
    ("0.3.0-beta.1", "0.3.0-beta.1", True),
    ("0.3.0", "0.3.0+local", True),
    ("0.3.0-beta.1", "0.2.2", False),
    ("0.2.1", "0.3.0-beta", False),
])
def test_semver_minor_comparison(server, kb, expected):
    r = compat.compat_status(server, kb)
    assert r["compatible"] is expected
    assert r["status"] == ("compatible" if expected else "incompatible")
    assert r["policy"] == "warn"
    assert r["server_version"] == server and r["kb_version"] == kb


@pytest.mark.parametrize("bad", [
    None, "", "0", "0.2", "0.2-alpha", "0.2.0.1", "0.99.2025.32460",
    "x.y.z", "v0.2.0", "0.2.x", "0.2.0-", "0.2.0beta", "0.2.0 beta", "0.2.-1", 42, 0.2,
])
def test_unparseable_version_is_unknown_never_raises(bad):
    # bad in the KB slot ...
    r = compat.compat_status("0.2.0", bad)
    assert r["compatible"] is None and r["status"] == "unknown"
    # ... and symmetrically in the server slot.
    r2 = compat.compat_status(bad, "0.2.0")
    assert r2["compatible"] is None and r2["status"] == "unknown"


def test_td_build_is_informational_never_parsed():
    """A 4-part td_build string passes through untouched and never affects the verdict."""
    r = compat.compat_status("0.2.0", "0.2.0", td_build="0.99.2025.32460")
    assert r["compatible"] is True
    assert r["kb_td_build"] == "0.99.2025.32460"
    # td_build shape in the version slot is 'unknown', proving it is not treated as semver.
    assert compat.compat_status("0.2.0", "0.99.2025.32460")["status"] == "unknown"
    # F4: an advisory notice is present and quotes the build; the verdict is untouched.
    assert isinstance(r["td_build_notice"], str) and r["td_build_notice"]
    assert "0.99.2025.32460" in r["td_build_notice"]
    assert "get_td_info" in r["td_build_notice"]


def test_td_build_notice_absent_when_no_build():
    """F4: no td_build supplied => notice is None; existing verdict fields unchanged."""
    r = compat.compat_status("0.2.0", "0.2.0")
    assert r["td_build_notice"] is None
    assert r["compatible"] is True and r["status"] == "compatible"


def test_read_kb_version_roundtrip_and_missing(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "9.9.0"}), encoding="utf-8")
    assert compat.read_kb_version(tmp_path) == "9.9.0"
    # missing dir / unreadable -> None, never raises
    assert compat.read_kb_version(tmp_path / "nope") is None
    # malformed manifest (not JSON) -> None
    (tmp_path / "manifest.json").write_text("{not json", encoding="utf-8")
    assert compat.read_kb_version(tmp_path) is None
    # manifest without a version key -> None
    (tmp_path / "manifest.json").write_text(json.dumps({"td_build": "x"}), encoding="utf-8")
    assert compat.read_kb_version(tmp_path) is None


def test_mismatched_manifest_fixture_fires(tmp_path):
    """Required 'mismatched-manifest' fixture: a temp manifest.json whose version differs
    from the server flags incompatible through the same pipeline the server boots."""
    (tmp_path / "manifest.json").write_text(
        json.dumps({"version": "9.9.0", "td_build": "0.99.2025.32460"}), encoding="utf-8")
    kb_version = compat.read_kb_version(tmp_path)
    r = compat.compat_status("0.2.0", kb_version, td_build="0.99.2025.32460")
    assert r["compatible"] is False
    assert r["status"] == "incompatible"
    assert r["kb_version"] == "9.9.0"


# -- what to do, and whose number it is (ticket 313) ---------------------------------

def test_a_match_says_nothing_and_a_mismatch_says_what_to_do():
    assert compat.compat_status("0.3.0", "0.3.0")["what_to_do"] is None
    old = compat.compat_status("0.3.0-beta.1", "0.2.2")["what_to_do"]
    assert "0.2.2" in old and "0.3" in old and "scripts/fetch_vector_db.py" in old
    # one step for every knowledge base: without the switch the script leaves one built here alone
    assert "scripts/fetch_vector_db.py --replace`" in old and "not deleted" in old
    # the knowledge base is the newer one: fetching would not help
    new = compat.compat_status("0.2.1", "0.3.0")["what_to_do"]
    assert "0.3.0" in new and "git pull" in new and "fetch_vector_db" not in new


@pytest.mark.parametrize("at", [0, 1, 2])
def test_a_number_of_thousands_of_digits_is_unknown_and_stops_nothing(at, tmp_path):
    parts = ["0", "3", "0"]
    parts[at] = "9" * 5000
    long = ".".join(parts)
    assert compat.compat_status("0.3.0", long)["status"] == "unknown"
    kb = _kb(tmp_path, NEW, {"source": "fetch_vector_db", "release_tag": f"kb-v{long}"})
    assert compat.installed_kb(kb, NEW) == ("0.3.0", "099.2025.33550")


def _kb(folder, manifest, receipt=None, lock=None):
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if receipt is not None:
        (folder / "kb_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    if lock is not None:
        (folder / "sources.lock.json").write_text(json.dumps(lock), encoding="utf-8")
    return folder


NEW = {"version": "0.3.0", "td_build": "099.2025.33550"}


def test_new_code_over_an_old_download_is_a_mismatch(tmp_path):
    """KB/manifest.json comes with the code, the large files with the download: after a
    `git pull` alone the manifest already carries the new number."""
    kb = _kb(tmp_path, NEW, {"source": "fetch_vector_db", "release_tag": "kb-v0.2.2"},
             {"td_build": "099.2025.33070"})
    assert compat.installed_kb(kb, NEW) == ("0.2.2", "099.2025.33070")
    assert compat.compat_status("0.3.0", compat.installed_kb(kb, NEW)[0])["compatible"] is False


@pytest.mark.parametrize("receipt", [
    None,                                                               # a restored cache
    {"source": "fetch_vector_db", "release_tag": "kb-v0.3.0"},          # the right download
    {"source": "kb_build"},                                             # built here
    {"source": "receipt_kb", "release_tag": "kb-v0.2.2"},               # blessed by hand
    {"source": "fetch_vector_db"}, {"source": "fetch_vector_db", "release_tag": "latest"},
    {"source": "fetch_vector_db", "release_tag": 7}, ["no", "object"],
])
def test_else_the_manifest_has_the_number(tmp_path, receipt):
    assert compat.installed_kb(_kb(tmp_path, NEW, receipt), NEW) == ("0.3.0", "099.2025.33550")


def test_an_unreadable_receipt_or_lock_never_raises(tmp_path):
    kb = _kb(tmp_path, NEW)
    (kb / "kb_receipt.json").write_text("{not json", encoding="utf-8")
    assert compat.installed_kb(kb, NEW) == ("0.3.0", "099.2025.33550")
    _kb(tmp_path, NEW, {"source": "fetch_vector_db", "release_tag": "kb-v0.2.2"})
    assert compat.installed_kb(kb, NEW) == ("0.2.2", None)      # no lock: the build is not known


def test_the_numbers_this_repository_ships_belong_together():
    """The server, the package, the KB's manifest and the release the download script
    fetches: a user who installs exactly this gets no word about a mismatch."""
    source = (_SERVER_CORE / "mcp_server.py").read_text(encoding="utf-8")
    server = re.search(r'^SERVER_VERSION = "([^"]+)"', source, flags=re.M).group(1)
    package = re.search(r'^version = "([^"]+)"',
                        (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"), flags=re.M).group(1)
    manifest = json.loads((_REPO_ROOT / "KB" / "manifest.json").read_text(encoding="utf-8"))
    release = json.loads((_REPO_ROOT / "scripts" / "vector_db_release.json").read_text(encoding="utf-8"))
    assert package == server
    if manifest["release"]["tag"] == f"kb-v{manifest['version']}":      # not a KB built here
        assert release["tag"] == manifest["release"]["tag"]
        assert release["asset"] == manifest["release"]["asset"]
    r = compat.compat_status(server, release["tag"].removeprefix("kb-v"))
    assert r["compatible"] is True and r["what_to_do"] is None, r
