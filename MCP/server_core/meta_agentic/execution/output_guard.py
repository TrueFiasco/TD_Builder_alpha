"""Keep a person's edits when a rebuild replaces a file in the output folder.

The builder writes files the person may then change: linked shader/script files
(shaders/<op>_compute.glsl, a DAT's `file`) and the built <project>.toe/.tox itself
(opened in TouchDesigner, worked on, saved). A rebuild still writes what the design
says, but a file that is not what the builder itself last wrote there is first kept as
a numbered copy under Backup/, and the build's `warnings` name both.

How "what the builder last wrote" is known: RECORD_NAME in the output folder holds, per
built artifact ("<project>.toe" / "<project>.tox", so builds sharing a folder never
overwrite each other's entries), the sha256 of every file it wrote, by path relative to
the output folder (no absolute paths). A file with no record entry (an older builder, or
not ours at all) counts as changed. A missing, damaged or unreadable record never fails a
build: it is treated as no record. A copy that cannot be made DOES fail the build, and the
file is left as it was.
"""

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

RECORD_NAME = ".td_builder_written.json"
BACKUP_DIR = "Backup"


class OutputKeepError(RuntimeError):
    """The previous file could not be kept, so it was not replaced."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class OutputGuard:
    """One build's view of the output folder. `artifact` keys this build's record entry;
    `warn` receives one message per kept copy; `log` gets progress lines."""

    def __init__(self, output_dir, artifact: str, warn, log=None):
        self.root = Path(output_dir)
        self.artifact = artifact
        self._warn = warn
        self._log = log or (lambda _m: None)

    # -- the record ----------------------------------------------------------
    def _read_record(self) -> dict:
        """{artifact: {rel: sha256}} -- empty for a missing, damaged or unreadable record."""
        try:
            data = json.loads((self.root / RECORD_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        builds = data.get("builds") if isinstance(data, dict) else None
        if not isinstance(builds, dict):
            return {}
        return {a: {r: h for r, h in files.items() if isinstance(h, str)}
                for a, files in builds.items() if isinstance(a, str) and isinstance(files, dict)}

    def recorded(self) -> list:
        """Paths (relative to the output folder) the record says builds of this artifact
        wrote, the artifact itself included. Empty without a readable record."""
        return sorted(self._read_record().get(self.artifact, {}))

    def _known(self, rel: str, digest: str) -> bool:
        return any(files.get(rel) == digest for files in self._read_record().values())

    def _remember(self, rel: str, digest: str):
        """Note what this build wrote at `rel`. Re-read just before writing so another
        project's entries written meanwhile are kept; a failure only costs a needless copy
        next time, so it is logged, never raised."""
        builds = self._read_record()
        builds.setdefault(self.artifact, {})[rel] = digest
        path = self.root / RECORD_NAME
        tmp = path.with_name(f"{RECORD_NAME}.{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps({"version": 1, "builds": builds}, indent=1, sort_keys=True),
                           encoding="utf-8")
            os.replace(tmp, path)
        except OSError as e:
            self._log(f"    [output record] could not update {RECORD_NAME}: {e}")
            try:
                tmp.unlink()
            except OSError:
                pass

    # -- copies --------------------------------------------------------------
    def _backup_path(self, rel: str) -> Path:
        """Backup/<same folders>/<stem>.before-rebuild-<next free number><suffix>.
        TouchDesigner keeps its own copies as Backup/<stem>.<N>.toe and may write over one
        of those, so ours never use that form. The marker sits before the suffix, so a copy
        does not match the file's own name in a glob."""
        relp = Path(rel)
        folder = self.root / BACKUP_DIR / relp.parent
        stem, suffix = relp.stem, relp.suffix
        pat = re.compile(re.escape(f"{stem}.before-rebuild-") + r"(\d+)" + re.escape(suffix) + r"$")
        taken = [int(m.group(1)) for p in (folder.iterdir() if folder.is_dir() else [])
                 if (m := pat.match(p.name))]
        return folder / f"{stem}.before-rebuild-{max(taken, default=0) + 1}{suffix}"

    def _kept(self, rel: str, copy: Path):
        copy_rel = copy.relative_to(self.root).as_posix()
        self._warn(f"'{rel}' was not what this builder last wrote there (edited by hand or "
                   f"saved from TouchDesigner?), so the old file was kept as '{copy_rel}' "
                   f"before the rebuild replaced it. Move any edits you want into the design, "
                   f"or copy them back from there.")

    def _cannot_keep(self, rel: str, err) -> OutputKeepError:
        return OutputKeepError(
            f"Build stopped: '{rel}' in the output folder was changed since the builder last "
            f"wrote it and a copy could not be kept under '{BACKUP_DIR}/' ({err}), so it was "
            f"not replaced. Free that folder (or close the file), or build to another "
            f"output_dir or project name.")

    # -- writing a file the design gives -------------------------------------
    def write(self, rel: str, data: bytes):
        """Write `data` at `rel`, first keeping a copy of a file the builder did not write."""
        path = self.root / rel
        digest = _sha(data)
        if path.exists():
            try:
                old = path.read_bytes()
            except OSError:
                old = None
            if old == data:
                self._remember(rel, digest)
                return
            if old is None or not self._known(rel, _sha(old)):
                try:
                    copy = self._backup_path(rel)
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, copy)
                except OSError as e:
                    raise self._cannot_keep(rel, e) from e
                self._kept(rel, copy)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self._remember(rel, digest)

    # -- replacing the built .toe/.tox (toecollapse writes it in place) -------
    def set_aside(self, rel: str):
        """Move an existing file out of the way before toecollapse writes it again. A file
        the builder last wrote goes to a hidden temporary name; any other file goes straight
        to its Backup/ copy. Returns a token for restore()/settle(), or None."""
        path = self.root / rel
        if not path.exists():
            return None
        try:
            known = self._known(rel, _sha(path.read_bytes()))
        except OSError:
            known = False
        if known:
            aside = path.with_name(f".{path.name}.previous")
        else:
            aside = self._backup_path(rel)
        made = [] if known else [d for d in (self.root / BACKUP_DIR, aside.parent) if not d.exists()]
        try:
            aside.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, aside)
        except OSError as e:
            self._drop_dirs(made)
            if known:
                raise OutputKeepError(
                    f"Build stopped: could not move the previous '{rel}' aside to replace it "
                    f"({e}); it is unchanged. Close it in any program holding it and build "
                    f"again.") from e
            raise self._cannot_keep(rel, e) from e
        return {"rel": rel, "aside": aside, "kept": not known, "made": made}

    def restore(self, token):
        """The new file was not made: put the previous one back where it was."""
        if not token:
            return
        path = self.root / token["rel"]
        try:
            if path.exists():
                path.unlink()
            os.replace(token["aside"], path)
            self._drop_dirs(token["made"])
            self._log(f"    previous '{token['rel']}' left in place")
        except OSError as e:
            self._warn(f"The build failed and the previous '{token['rel']}' could not be put "
                       f"back ({e}); it is at '{token['aside'].relative_to(self.root).as_posix()}'.")

    def settle(self, token, rel: str):
        """The new file is in place: record it, and drop the set-aside file unless it held
        changes (then it stays as the Backup/ copy and the warning names it)."""
        path = self.root / rel
        try:
            new = path.read_bytes()
        except OSError:
            return
        if token:
            aside = token["aside"]
            same = False
            if token["kept"]:
                try:
                    same = aside.read_bytes() == new
                except OSError:
                    same = False
            if token["kept"] and not same:
                self._kept(rel, aside)
            else:
                try:
                    aside.unlink()
                except OSError:
                    pass
                self._drop_dirs(token["made"])
        self._remember(rel, _sha(new))

    @staticmethod
    def _drop_dirs(made):
        """Remove folders this guard created, if they ended up empty."""
        for d in sorted(made, key=lambda p: len(p.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
