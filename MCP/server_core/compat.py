"""Server <-> KB version-compatibility check (Wave 5).

``SERVER_VERSION`` is a code constant; the installed KB carries its own version in
``KB/manifest.json``. The two are decoupled and have drifted before (see the note by the
manifest load in ``mcp_server.py``). This module computes a boot-time compatibility status
the server surfaces in ``get_server_info`` and warns about, once, on a mismatch.

POLICY: **WARN, never fail.** A version-mismatched KB still boots (degraded) rather than
bricking the server -- a stale KB running with a warning is more useful than no server.

Comparison is **semver-MINOR**: ``(major, minor)`` must match. Pre-1.0 semantics are
intentional -- a ``0.x`` minor bump is treated as breaking, so ``0.2`` vs ``0.3`` flags
incompatible while ``0.2.0`` vs ``0.2.1`` stays compatible.

Parsing is **hardened**: only a strict three-component all-numeric semver core
(``"X.Y.Z"``) is compared; a suffix (``"0.3.0-beta.1"``) is allowed and does not count.
Anything else -- ``None``, ``""``, a two-part ``"0.2"``, or a four-part
``td_build``-shaped ``"0.99.2025.32460"`` -- yields status ``"unknown"`` and **never raises** at boot. ``td_build`` is surfaced as-is and
is **never parsed**: the offline server has no referent to compare a TouchDesigner build
string against. When a ``td_build`` is present, an additive, advisory ``td_build_notice``
field spells out that the ``compatible`` verdict covers ONLY server<->KB package versions,
not the live TD build, and points the caller at ``get_td_info`` for a live cross-check.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional, Tuple


def read_kb_version(kb_root) -> Optional[str]:
    """Return the KB manifest's ``version`` string, or ``None`` if unreadable/absent.

    Pure helper used by tests (and available to callers). The running server keeps its own
    already-parsed ``_KB_MANIFEST_VERSION`` as the authoritative value and passes it to
    :func:`compat_status`, so this is not a second read on any hot path.
    """
    try:
        data = json.loads((Path(kb_root) / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    v = data.get("version")
    return v if isinstance(v, str) else None


def _read_object(path) -> dict:
    """The JSON object in ``path``, ``{}`` when it is absent, unreadable or no object."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def installed_kb(kb_root, manifest: dict) -> Tuple[Optional[str], Optional[str]]:
    """``(version, td_build)`` of the knowledge base whose files are really in ``kb_root``.

    ``manifest.json`` comes with the code (it is in git), the large files with
    ``scripts/fetch_vector_db.py``: after a ``git pull`` alone the manifest already names
    the new release while the files are still the old ones. The download leaves a receipt
    that names its release, so for a fetched KB the receipt has the word. For any other KB
    (built here, blessed by hand, restored from a cache) it is the manifest.
    """
    version, td_build = manifest.get("version"), manifest.get("td_build")
    receipt = _read_object(Path(kb_root) / "kb_receipt.json")
    tag = receipt.get("release_tag")
    if receipt.get("source") != "fetch_vector_db" or not isinstance(tag, str):
        return version, td_build
    fetched = tag[len("kb-v"):] if tag.startswith("kb-v") else ""
    if fetched == version or _minor_tuple(fetched) is None:
        return version, td_build
    # the lock file is part of the download; the manifest's build is the other release's
    return fetched, _read_object(Path(kb_root) / "sources.lock.json").get("td_build")


# Nine digits at most: Python refuses to read a number of thousands, with a ValueError.
_SEMVER = re.compile(r"([0-9]{1,9})\.([0-9]{1,9})\.[0-9]{1,9}(?:[-+][0-9A-Za-z.+-]+)?")


def _minor_tuple(v) -> Optional[Tuple[int, int]]:
    """``(major, minor)`` from ``"X.Y.Z"`` or ``"X.Y.Z-suffix"``, else ``None``.

    Deliberately strict: exactly three dot-components, each a non-negative int. This maps
    every malformed/ambiguous form to ``None`` (-> ``"unknown"``) so a boot check never
    guesses: ``"0.2"`` (short), ``"0.99.2025.32460"`` (four-part ``td_build`` shape),
    ``""``/``None``/``"x.y.z"`` (non-numeric) all reject. The suffix is left out of the
    comparison: a ``"0.3.0-beta.1"`` server belongs to the ``0.3`` knowledge base.
    """
    m = _SEMVER.fullmatch(v) if isinstance(v, str) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def _what_to_do(server_version, kb_version, s, k) -> str:
    """The sentence a user gets with a mismatch: the older of the two is to be renewed."""
    if k < s:
        # --replace: without it the script leaves a KB that was built on this computer alone.
        return (f"The knowledge base in KB/ is {kb_version}; server {server_version} needs "
                f"{s[0]}.{s[1]}. Close every program that uses this server, run "
                f"`python scripts/fetch_vector_db.py --replace` in the repository's folder, then start "
                f"again. The files it replaces are moved aside, not deleted.")
    return (f"The knowledge base in KB/ is {kb_version} and needs a newer server than "
            f"{server_version}. Close every program that uses this server, update the code "
            f"(`git pull` in the repository's folder), then start again.")


def compat_status(server_version, kb_version, td_build=None) -> dict:
    """Compare server vs KB version at semver-minor granularity. **Never raises.**

    Returns:
        {
          "compatible": True | False | None,   # None == "unknown" (could not compare)
          "status":     "compatible" | "incompatible" | "unknown",
          "server_version": <as given>,
          "kb_version":     <as given>,
          "kb_td_build":    <as given; informational only, never parsed>,
          "td_build_notice": <advisory string when td_build present, else None>,
          "what_to_do":     <one sentence when incompatible, else None>,
          "policy":         "warn",
        }
    """
    s = _minor_tuple(server_version)
    k = _minor_tuple(kb_version)
    if s is None or k is None:
        compatible, status = None, "unknown"
    elif s == k:
        compatible, status = True, "compatible"
    else:
        compatible, status = False, "incompatible"
    # Additive advisory: the compatible/status/policy verdict above is a pure
    # server<->KB package-version match and says NOTHING about the live TD build.
    td_build_notice = None
    if td_build:
        td_build_notice = (
            f"KB indexed against TouchDesigner build {td_build}. This offline server "
            "cannot see which TD build you are actually running, so the 'compatible' "
            "verdict above reflects ONLY the server<->KB package-version match, NOT your "
            "live TD build. Per-operator parameter schemas (menu tokens, param "
            f"names/order) can drift across TD builds -- compare {td_build} against "
            "td-builder-live's get_td_info 'version' field and, on any mismatch, verify "
            "unusual/newer ops live (get_td_node_parameters) before trusting KB schemas "
            "verbatim."
        )
    return {
        "compatible": compatible,
        "status": status,
        "server_version": server_version,
        "kb_version": kb_version,
        "kb_td_build": td_build,
        "td_build_notice": td_build_notice,
        "what_to_do": (_what_to_do(server_version, kb_version, s, k)
                       if compatible is False else None),
        "policy": "warn",
    }
