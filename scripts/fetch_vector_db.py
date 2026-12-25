"""Download and extract the TD Builder knowledge base from the public GitHub Release.

Run from the repo root:  python scripts/fetch_vector_db.py

The runtime KB — `operators.json`, the knowledge graph, the vector store, the
BM25 lexical index, and the bundled cross-encoder reranker (~180 MB) — is
distributed as a single GitHub Release asset rather than committed to the repo
(it would bloat every clone). The download uses a plain public HTTPS request:
no `gh` CLI, no auth, no GitHub account needed. If the release is private it
falls back to `gh release download` (your `gh` token).

Skips if `KB/` is already populated (`operators.json` + a non-empty `vector_db/` +
the Phase-2 `lexical_index/bm25.pkl` and bundled `models/` reranker) with the pinned
release. A KB this script fetched from another release is updated. A complete KB built
on this machine, or one of unknown origin, is left alone unless you pass `--replace`.
The new files are unpacked and checked in a side folder first, then swapped in; what
they replace moves to `KB/previous-<date>/`, nothing is deleted.
Reads repo/tag/asset/sha256 (and optional direct `url`) from
`scripts/vector_db_release.json`, verifies the hash, and extracts into `KB/`.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import http.client
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
KB_DIR = REPO_ROOT / "KB"
MANIFEST = Path(__file__).with_name("vector_db_release.json")


def _load_manifest() -> dict:
    if not MANIFEST.exists():
        sys.exit(f"Missing release manifest at {MANIFEST}. Expected keys: repo, tag, asset, sha256.")
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _vector_db_doc_count(vdb: Path) -> int | None:
    """Document count of the Chroma store, measured with a stdlib sqlite3
    READ-ONLY probe of ``chroma.sqlite3`` — deliberately NOT chromadb.

    chromadb's ``PersistentClient`` keeps the sqlite file open for the life of
    the process (Rust bindings, no close API; ``clear_system_cache()`` does not
    release it), so on Windows a chromadb probe here made the later
    ``_retire_unhealthy_vector_db`` rename fail against OUR OWN handle
    (WinError 5) while the error blamed a phantom "running MCP server" — and
    every retry re-downloaded the bundle first. The sqlite connection below is
    closed deterministically, so callers may rename/move the store right after
    probing. Bonus: the probe now works before deps are installed at all.

    Contract:
      - None  -> nothing to measure: ``chroma.sqlite3`` does not exist.
      - 0     -> measured unusable: the file exists but the ``td_unified``
                 collection is missing / holds zero embedding rows, or the
                 file is unreadable at the sqlite level (corrupt, not a
                 database, not a Chroma schema). The store holds nothing
                 usable either way.
      - N > 0 -> healthy: N embedding rows in the ``td_unified`` collection
                 (matches chromadb's ``collection.count()``).
    (check_deps.py, MCP/server_core/search_docs.chroma_store_doc_count and
    mcp_server._vector_db_ro_doc_count mirror this contract — keep them in
    sync.)
    """
    db = vdb / "chroma.sqlite3"
    if not db.exists():
        return None
    try:
        # closing(): a bare `with sqlite3.connect(...)` only ends the
        # transaction — it does NOT release the file handle we exist to release.
        with contextlib.closing(
                sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            return conn.execute(
                "SELECT COUNT(*) FROM embeddings e"
                " JOIN segments s ON e.segment_id = s.id"
                " WHERE s.collection ="
                "   (SELECT id FROM collections WHERE name = ?)",
                ("td_unified",),
            ).fetchone()[0]
    except Exception:
        return 0


def _already_populated() -> bool:
    vdb = KB_DIR / "vector_db"
    base = (KB_DIR / "operators.json").exists() and vdb.exists() and any(vdb.iterdir())
    if not base:
        return False
    # KB health gate: a vector_db that exists but holds ZERO documents used to
    # count as "populated", trapping the user in a loop (the MCP server says
    # "run fetch_vector_db.py", this script says "nothing to do"). Require
    # Chroma's sqlite file and a non-zero measured document count. The stdlib
    # sqlite probe needs no installed deps, so there is no bootstrap fallback
    # any more: None (store vanished mid-check) and 0 (measured unusable)
    # both mean "not populated".
    if not (vdb / "chroma.sqlite3").exists():
        return False
    if not _vector_db_doc_count(vdb):
        return False
    # Phase 2: the retrieval stack also needs the BM25 lexical index and the bundled
    # cross-encoder reranker. Treat the KB as populated only when those are present too,
    # so an older (vector-only) extraction is re-fetched to pick up the new artifacts.
    lexical = (KB_DIR / "lexical_index" / "bm25.pkl").exists()
    reranker = (KB_DIR / "models" / "ms-marco-MiniLM-L-6-v2" / "config.json").exists()
    return lexical and reranker


def _installed_release(m: dict) -> str:
    """What the populated KB/ is, measured against the pinned release:

      "current"    - the pickled artifacts are the pinned ones (or nothing is pinned);
      "incomplete" - the same, but a file of the release is missing;
      "older"      - this script fetched it, from another release, and it is unchanged;
      "other"      - built here, changed since, or of unknown origin.
    """
    pins = m.get("artifact_sha256") or {}
    on_disk = {rel: _sha256(KB_DIR / rel) for rel in pins if (KB_DIR / rel).exists()}
    if all(on_disk.get(rel) == str(pin).lower() for rel, pin in pins.items()):
        complete = all((KB_DIR / c.rstrip("/")).exists() for c in m.get("contents") or [])
        return "current" if complete else "incomplete"
    try:
        receipt = json.loads((KB_DIR / "kb_receipt.json").read_text(encoding="utf-8"))
        unchanged = all(receipt["artifacts"][rel]["sha256"] == sha
                        for rel, sha in on_disk.items())
        if receipt["source"] == "fetch_vector_db" and unchanged:
            return "older"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return "other"


def _unpack(zip_path: Path, staging: Path, m: dict) -> None:
    """Extract, check and receipt the bundle in ``staging``; KB/ is not touched."""
    if staging.exists():                  # left by a run that was cut off
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(staging)
    except (OSError, zipfile.BadZipFile) as e:
        sys.exit(f"Could not unpack {zip_path.name} ({e}).\n"
                 "  Is the disk full? Nothing in KB/ was changed.")
    missing = [c for c in m.get("contents") or [] if not (staging / c.rstrip("/")).exists()]
    if missing:
        sys.exit(f"The release zip lacks {', '.join(missing)}, which the manifest lists - "
                 "fix scripts/vector_db_release.json. Nothing in KB/ was changed.")
    _verify_and_receipt_artifacts(m, staging)


def _swap_in(staging: Path) -> None:
    """Put the checked bundle into KB/; what it replaces moves to KB/previous-<date>/.

    All or nothing: if a file cannot be moved (a running MCP server holds
    vector_db open) or the run is interrupted, every file goes back to where it
    was. The receipt goes in last.
    """
    names = sorted((p.name for p in staging.iterdir()),     # vector_db is the one in use
                   key=lambda n: (n == "kb_receipt.json", n != "vector_db", n))
    stem = f"previous-{time.strftime('%Y%m%d-%H%M%S')}"
    aside, n = KB_DIR / stem, 0
    while aside.exists():
        n += 1
        aside = KB_DIR / f"{stem}-{n}"
    old = [name for name in names if (KB_DIR / name).exists()]
    moves = ([(KB_DIR / name, aside / name) for name in old]
             + [(staging / name, KB_DIR / name) for name in names])
    if old:
        aside.mkdir(parents=True)
    tried = []
    try:
        for src, dst in moves:
            tried.append((src, dst))
            src.rename(dst)
    except BaseException as e:
        stuck = []
        for src, dst in reversed(tried):
            if src.exists():
                continue                  # this one never moved
            try:
                dst.rename(src)
            except OSError:
                stuck.append(f"{dst} -> {src}")
        if stuck:
            sys.exit(f"The update failed ({e!r}) and these could not be put back. Move them "
                     "by hand:\n  " + "\n  ".join(stuck))
        if old:
            aside.rmdir()
        if not isinstance(e, OSError):
            raise
        sys.exit(f"Could not put the new knowledge base in place ({e}).\n"
                 "  Another process holds KB/ open - stop the MCP server (and anything\n"
                 "  else using the KB), then re-run this script. Nothing was changed.")
    if old:
        print(f"The files it replaces are now in {aside}")
        print("  (delete that folder once the new knowledge base works)")


def _retire_unhealthy_vector_db() -> None:
    """Move an existing-but-unhealthy vector_db/ aside before extraction.

    Called only after the bundle is downloaded and sha-verified, so a manifest
    or download failure can never touch the existing dir. Unhealthy = Chroma
    sqlite missing, or a measured document count of zero / unreadable store.
    Renamed, never deleted (non-destructive); extracting straight over a stale
    store would interleave the fresh sqlite with orphaned segment dirs.
    """
    vdb = KB_DIR / "vector_db"
    if not vdb.exists() or not any(vdb.iterdir()):
        return  # nothing there (or bare dir): extraction fills it fresh
    if (vdb / "chroma.sqlite3").exists():
        count = _vector_db_doc_count(vdb)
        if count is not None and count > 0:
            return  # healthy: leave it alone
        # None (sqlite vanished since the check above) falls through: a
        # sqlite-less dir is retired just like the no-sqlite branch below.
    stem = f"vector_db.bad-{time.strftime('%Y%m%d-%H%M%S')}"
    graveyard = vdb.with_name(stem)
    n = 0
    while graveyard.exists():  # same-second reruns: uniquify, never collide
        n += 1
        graveyard = vdb.with_name(f"{stem}-{n}")
    print(f"Existing {vdb} holds no usable documents - moving it aside to {graveyard}")
    print("  (delete the vector_db.bad-* dir once the fresh KB works)")
    try:
        vdb.rename(graveyard)
    except OSError as e:
        sys.exit(
            f"Could not move the unhealthy vector_db aside ({e}).\n"
            "  Another process holds KB/vector_db open - stop the MCP server\n"
            "  (and anything else using the KB), then re-run this script."
        )


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _kb_integrity():
    """Load MCP/server_core/kb_integrity.py (W2d load-time trust boundary)."""
    import importlib.util
    mod = sys.modules.get("td_kb_integrity")
    if mod is None:
        p = REPO_ROOT / "MCP" / "server_core" / "kb_integrity.py"
        spec = importlib.util.spec_from_file_location("td_kb_integrity", str(p))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["td_kb_integrity"] = mod
        spec.loader.exec_module(mod)
    return mod


def _verify_and_receipt_artifacts(m: dict, kb: Path) -> None:
    """Pin-check the pickled artifacts extracted to ``kb``, then write its receipt.

    The zip-level sha256 above already proves the bundle; this closes two gaps:
      - artifact pins (manifest `artifact_sha256`) drifting from the published
        zip is a PUBLISHING mistake — fail loudly here (fetch rehearsal / CI
        cold cache) instead of every later server boot refusing to unpickle;
      - the receipt lets this exact extraction keep loading even where the
        repo manifest is not reachable from the KB (KB parked outside a repo).
    """
    ki = _kb_integrity()
    pins = m.get("artifact_sha256") or {}
    if pins:
        for rel, expected in pins.items():
            p = kb / rel
            if not p.exists():
                sys.exit(f"Pinned artifact missing after extract: {rel}\n"
                         "The release zip and the manifest's artifact_sha256 disagree - "
                         "fix scripts/vector_db_release.json (scripts/receipt_kb.py --print-pins).")
            actual = _sha256(p)
            if actual.lower() != str(expected).lower():
                sys.exit(f"Artifact pin mismatch for {rel}.\n  expected: {expected}\n  actual:   {actual}\n"
                         "The release zip and the manifest's artifact_sha256 disagree - "
                         "fix scripts/vector_db_release.json (scripts/receipt_kb.py --print-pins).")
        print(f"Artifact pins verified: {', '.join(pins)}")
    else:
        print("WARNING: no artifact_sha256 pins in the manifest - the runtime will rely "
              "on the KB receipt alone for pickle integrity.")
    if ki.write_receipt(kb, source="fetch_vector_db",
                        extra={"release_asset": m.get("asset"), "release_tag": m.get("tag")}):
        print("Wrote the KB receipt.")


_TRIES_WITHOUT_GAIN = 3


def _download_https(url: str, dest: Path) -> bool:
    """Plain public download. Returns True on success, False to allow fallback.

    When the connection breaks off, ``read`` just ends, without an error (ticket 314: five
    downloads of five on one computer, 5 to 10 MiB short). So what arrived is held against
    the length the server named, and the rest is asked for until it is there, or until
    three tries in a row bring no more than there was."""
    have, most, idle = 0, 0, 0
    try:
        print(f"Downloading {url} ...")
        with dest.open("wb") as out:
            while True:
                headers = {"User-Agent": "td-builder-fetch"}
                if have:
                    headers["Range"] = f"bytes={have}-"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req) as resp:  # noqa: S310
                    if have and resp.status != 206:     # the whole file again, not the rest
                        out.seek(0)
                        out.truncate()
                        have = 0
                    length = resp.headers.get("Content-Length")
                    whole = have + int(length) if length else None
                    try:
                        shutil.copyfileobj(resp, out)
                    except (ConnectionError, TimeoutError, http.client.IncompleteRead):
                        pass                            # the same as an early end
                have = out.tell()
                if whole is None or have >= whole:
                    return True
                idle = 0 if have > most else idle + 1
                most = max(most, have)
                if idle >= _TRIES_WITHOUT_GAIN:
                    print(f"  The connection broke off at {have / 1048576:.1f} of "
                          f"{whole / 1048576:.1f} MiB and brought nothing more; trying `gh` "
                          "fallback if available.")
                    return False
                print(f"  The connection broke off at {have / 1048576:.1f} of "
                      f"{whole / 1048576:.1f} MiB; asking for the rest.")
    except (urllib.error.HTTPError, urllib.error.URLError, OSError) as e:
        print(f"  HTTPS download failed ({e}); trying `gh` fallback if available.")
        return False


def _download_gh(repo: str, tag: str, asset: str, out_dir: Path) -> bool:
    if shutil.which("gh") is None:
        return False
    print(f"Downloading {asset} via gh from {repo}@{tag} ...")
    r = subprocess.run(
        ["gh", "release", "download", tag, "--repo", repo,
         "--pattern", asset, "--dir", str(out_dir), "--clobber"],
        check=False,
    )
    return r.returncode == 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fetch the TD Builder knowledge base into KB/")
    ap.add_argument("--replace", action="store_true",
                    help="replace a KB that is not a fetched release (built here, or of "
                         "unknown origin); its files are moved aside, not deleted")
    args = ap.parse_args(argv or [])

    populated = _already_populated()
    if populated and not MANIFEST.exists():     # no release to compare with
        print(f"KB/ already populated - nothing to do. ({KB_DIR})")
        return 0
    m = _load_manifest()
    repo, tag, asset = m["repo"], m["tag"], m["asset"]
    if populated:
        installed = _installed_release(m)
        if installed == "current":
            print(f"KB/ already populated - nothing to do. ({KB_DIR})")
            return 0
        if installed == "other" and not args.replace:
            print(f"KB/ is populated, but not with release {tag}: it was built on this "
                  f"machine, changed, or is of unknown origin. ({KB_DIR})\n"
                  "  Nothing was changed. To fetch the release and move these files "
                  "aside, run:\n    python scripts/fetch_vector_db.py --replace")
            return 0
        print(f"KB/ holds an incomplete copy of {tag} - fetching it again."
              if installed == "incomplete" else
              f"KB/ holds another knowledge base than {tag} - updating it.")
    expected_sha = m.get("sha256")
    url = m.get("url") or f"https://github.com/{repo}/releases/download/{tag}/{asset}"

    dl_dir = REPO_ROOT / ".kb_download"
    dl_dir.mkdir(exist_ok=True)
    zip_path = dl_dir / asset

    if not _download_https(url, zip_path):
        if not _download_gh(repo, tag, asset, dl_dir):
            sys.exit(
                "Could not download the KB bundle.\n"
                f"  Tried: {url}\n"
                "  Public HTTPS failed and `gh` is unavailable/unauthenticated.\n"
                "  Fix: confirm the release asset exists and is public, or install +\n"
                "       auth the GitHub CLI (winget install GitHub.cli; gh auth login)."
            )

    # Size sanity check BEFORE hashing: a truncated download should say so
    # plainly instead of surfacing as a scary SHA mismatch (two consecutive
    # ~4.6 MiB-short downloads on 2026-07-16 looked like tampering until the
    # sizes were compared). The manifest's size_mb is MiB, rounded — allow 1%.
    expected_mb = m.get("size_mb")
    if expected_mb:
        actual_mb = zip_path.stat().st_size / (1024 * 1024)
        if abs(actual_mb - expected_mb) / expected_mb > 0.01:
            shape = ("truncated/partial download" if actual_mb < expected_mb
                     else "unexpectedly large download")
            sys.exit(f"Size mismatch for {asset}: got {actual_mb:.2f} MiB, "
                     f"manifest says {expected_mb} MiB - {shape}.\n"
                     f"  Delete {zip_path} and retry.")

    if expected_sha:
        actual = _sha256(zip_path)
        if actual.lower() != expected_sha.lower():
            sys.exit(f"SHA256 mismatch for {asset}.\n  expected: {expected_sha}\n  actual:   {actual}\n"
                     "Refusing to extract. Delete the file and retry.")
        print(f"SHA256 verified: {actual}")
    else:
        print("WARNING: no sha256 in manifest - skipping verification.")

    KB_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Extracting the KB bundle into {KB_DIR} ...")
    staging = KB_DIR / ".incoming"        # inside KB/: a rename must not cross drives
    try:
        _unpack(zip_path, staging, m)
        if not (staging / "vector_db").exists():   # else the swap moves the old one aside
            _retire_unhealthy_vector_db()
        _swap_in(staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    zip_path.unlink(missing_ok=True)
    try:
        dl_dir.rmdir()
    except OSError:
        pass
    print("Done. KB/ now has operators.json, the graph, vector_db/, lexical_index/, and models/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
