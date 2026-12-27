"""Keep a person's edits, and another project's files, when a build writes into the
output folder.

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

The files a build links (every build but "standalone": true) go to disk together, when the built file
exists: `plan` holds one back, `commit` puts them all in place or none. A build that stops
before that has changed none of them, and the record of them neither (ticket 208).

What a build writes for itself is kept in the same way (ticket 271): the unpacked project
(`<artifact>.dir`, one entry of the record for the whole folder, with `<artifact>.toc`;
`put_project`) and the list of the components it loads (`<project>.components.md`; `write`).
TouchDesigner's toeexpand writes under the same names, so the folder may be a person's.

Projects can share the folder. The record's `links` names the files each artifact links
since its last build (an artifact without that entry, from an older builder: every file it
wrote). They are its own as long as the artifact is in the folder, itself or as a numbered
save of TouchDesigner's (`show.3.toe`); `<name>.toe` and `<name>.tox` are one project. A file
both of them link has the text of the last build, and `commit` names the other one.
  * A name the builder makes itself (`shaders/<op>_pixel.glsl`) never lands on another
    project's file with other content: `place` gives the project its own,
    `shaders/<project>/<op>_pixel.glsl`, and gives the same one again on a rebuild. The
    same content is one file for both.
  * A path the design names is written as asked; another project's text is first kept under
    Backup/ and the warning names that project.
  * What a build writes for itself is no path for a DAT: `refused` (ticket 295). The names are
    core/project_name.py's.
"""

import hashlib
import itertools
import json
import os
import posixpath
import re
import shutil
import threading
from pathlib import Path

from . import working_folder
from .param_name_resolver import engine_module

_NAMES = engine_module("project_name", "own_names")
RECORD_NAME = _NAMES.RECORD_NAME
BACKUP_DIR = "Backup"
_record_lock = threading.Lock()     # one build of this process at a time reads and writes it


class OutputKeepError(RuntimeError):
    """The previous file could not be kept, so it was not replaced."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_key = _NAMES.one_spelling      # one spelling for one file


def _project(artifact: str) -> str:
    """The project an artifact belongs to: "p" for both p.toe and p.tox."""
    stem, _dot, kind = artifact.rpartition(".")
    return stem if stem and kind.lower() in ("toe", "tox") else artifact


def _names(artifacts) -> str:
    return " and ".join(f"'{a}'" for a in artifacts)


def _for_itself(artifact: str) -> tuple:
    """What the builds of its project write there beside the files their designs give."""
    return _NAMES.own_names(_project(artifact))


class OutputGuard:
    """One build's view of the output folder. `artifact` keys this build's record entry;
    `warn` receives one message per kept copy; `log` gets progress lines."""

    def __init__(self, output_dir, artifact: str, warn, log=None):
        self.root = Path(output_dir)
        self.artifact = artifact
        self._warn = warn
        self._log = log or (lambda _m: None)
        self._planned = {}      # {_key(rel): (rel, bytes)}: what commit puts in place
        self._moved = {}        # {own place: (the builder's name, who links that)}

    # -- the record ----------------------------------------------------------
    def _read_record(self) -> tuple:
        """({artifact: {rel: sha256}}, {artifact: [rel, ...]}): what each build wrote, and
        what each artifact links now. Empty for a missing, damaged or unreadable record."""
        try:
            data = json.loads((self.root / RECORD_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, {}
        builds = data.get("builds") if isinstance(data, dict) else None
        links = data.get("links") if isinstance(data, dict) else None
        builds = builds if isinstance(builds, dict) else {}
        links = links if isinstance(links, dict) else {}
        return ({a: {r: h for r, h in files.items() if isinstance(h, str)}
                 for a, files in builds.items() if isinstance(files, dict)},
                {a: [r for r in rels if isinstance(r, str)]
                 for a, rels in links.items() if isinstance(rels, list)})

    def recorded(self) -> list:
        """Paths (relative to the output folder) of the files a design gave that the record
        says builds of this artifact wrote. Empty without a readable record."""
        return sorted(set(self._read_record()[0].get(self.artifact, {}))
                      - set(_for_itself(self.artifact)))

    def _known(self, rel: str, digest: str) -> bool:
        """This project's own builds last wrote `rel` with this content."""
        return any(self._mine(a) for a in self._writers(rel, digest, self._read_record()))

    def wrote(self, rel: str, data: bytes) -> bool:
        """This project's own builds last wrote `rel`, and it still holds that: `data`."""
        return self._known(rel, _sha(data))

    def _note(self, wrote: dict, linked=None):
        """Note what this build wrote ({rel: sha256}) and, when given, the files it links.
        Re-read just before writing so another project's entries written meanwhile are
        kept; a failure only costs a needless copy next time, so it is logged, never
        raised."""
        path = self.root / RECORD_NAME
        tmp = path.with_name(f"{RECORD_NAME}.{os.getpid()}.tmp")
        with _record_lock:
            builds, links = self._read_record()
            builds.setdefault(self.artifact, {}).update(wrote)
            if linked is not None:
                links[self.artifact] = sorted(set(linked))
            try:
                tmp.write_text(json.dumps({"version": 1, "builds": builds, "links": links},
                                          indent=1, sort_keys=True), encoding="utf-8")
                os.replace(tmp, path)
            except OSError as e:
                self._log(f"    [output record] could not update {RECORD_NAME}: {e}")
                try:
                    tmp.unlink()
                except OSError:
                    pass

    # -- whose file is it ----------------------------------------------------
    def _mine(self, artifact: str) -> bool:
        return _project(artifact).casefold() == _project(self.artifact).casefold()

    def _present(self, artifact: str) -> bool:
        """The built file is in the folder, itself or as TouchDesigner's numbered save."""
        path = self.root / artifact
        if path.is_file():
            return True
        numbered = re.compile(re.escape(path.stem) + r"\.\d+" + re.escape(path.suffix) + "$",
                              re.IGNORECASE)
        try:
            return any(numbered.match(name) for name in os.listdir(path.parent))
        except OSError:
            return False

    @staticmethod
    def _links(artifact: str, record) -> list:
        builds, links = record
        if artifact in links:
            return links[artifact]
        return [rel for rel in builds.get(artifact, {}) if rel not in _for_itself(artifact)]

    @staticmethod
    def _writers(rel: str, digest: str, record) -> list:
        """The artifacts whose last write of `rel` had this content."""
        key = _key(rel)
        return sorted(a for a, files in record[0].items()
                      if any(h == digest and _key(r) == key for r, h in files.items()))

    def linked_by(self, rel: str, record=None, same_project: bool = False) -> list:
        """The built files in the folder that link `rel`: those of other projects, and with
        `same_project` this project's other one too. Never this build's own artifact."""
        record = record or self._read_record()
        key = _key(rel)
        return [a for a in sorted({*record[0], *record[1]})
                if a != self.artifact and (same_project or not self._mine(a))
                and any(_key(r) == key for r in self._links(a, record)) and self._present(a)]

    def _places(self, rel: str):
        """`rel`, then the places a project can have to itself. The path becomes the value of
        a parameter: the folder has no space and no letter outside ASCII, as the component of
        a .tox (ticket 209)."""
        yield rel
        folder, name = posixpath.split(rel)
        project = re.sub(r"[^A-Za-z0-9_-]", "_", _project(self.artifact)) or "project"
        # The files of a .tox are in the folder of its component, which has the same name.
        named_so = posixpath.basename(folder) == project
        folder = posixpath.dirname(folder) if named_so else folder
        for n in range(2 if named_so else 1, 10):
            yield posixpath.join(folder, project + (f"-{n}" if n > 1 else ""), name)

    def place(self, rel: str, data: bytes = None, authored: bool = False) -> str:
        """Where this project has the file the builder calls `rel`. `data` is what goes
        there if the file is new. Not `authored`: the design gives no text, so a file this
        project links already stays the one, whatever it holds.

        `rel` itself, unless another project in the folder links it with other content:
        then this project's own place. A place its last build linked comes first, so a
        rebuild finds it again."""
        record = self._read_record()
        before = {_key(r) for a in {*record[0], *record[1]} if self._mine(a)
                  for r in self._links(a, record)}
        free = []
        for place in self._places(rel):
            ours = _key(place) in before
            if self._free(place, data, record, ours and not authored):
                if ours:
                    return place
                free.append(place)
        if not free:
            return rel          # commit keeps the other project's text and says so
        if free[0] != rel:
            self._moved[free[0]] = (rel, self.linked_by(rel, record))
        return free[0]

    def _free(self, place: str, data, record, stays: bool) -> bool:
        """No other project links `place`, or it holds `data` for both. `stays`: this
        project links it and gives no text, so the file there is right as it is."""
        if not self.linked_by(place, record):
            return True
        path = self.root / place
        try:
            return path.is_file() and (stays or path.read_bytes() == data)
        except OSError:
            return False

    def refused(self, links) -> list:
        """A sentence for each of `links`, [(the DAT, its file)], whose file a build of this
        project writes for itself, or the build of another project whose built file is in the
        folder: the text this design gives would take its place (ticket 295). Asked when every
        file is planned."""
        said, folder = [], working_folder.one_file(self.root)
        for dat, rel in links:
            # As the disk has it: a link in the folder may lead back into it.
            at = os.path.relpath(working_folder.one_file(self.root / rel), folder)
            record = _NAMES.record_refused(dat, rel, at)
            found = self._of_a_build(rel) or self._of_a_build(at)
            if record:
                said.append(record)
            elif found:
                project, name, built = found
                in_the_way = self.held(rel) is not None and (
                    built or os.path.lexists(self.root / name))
                if project == _project(self.artifact) or in_the_way:
                    said.append(_NAMES.own_refused(dat, rel, project, name, self.artifact,
                                                   another=not in_the_way))
        return said

    def _of_a_build(self, path: str):
        """(project, name, built) when the builds of this project write `path` for themselves,
        as `name`, or those of another one whose built file is in the folder. `built`: there is
        such a file. None for any other path, without a look at the record: hundreds of
        projects can be in it."""
        if _NAMES.whose(path) is None:
            return None
        mine = _project(self.artifact)
        built = [_project(a) for a in self._read_record()[0]
                 if _NAMES.own_name(_project(a), path) and self._present(a)]
        project = mine if _NAMES.own_name(mine, path) else built[0] if built else None
        return project and (project, _NAMES.own_name(project, path), bool(built))

    # -- copies --------------------------------------------------------------
    def _backup_path(self, rel: str) -> Path:
        """Backup/<same folders>/<stem>.before-rebuild-<next free number><suffix>.
        TouchDesigner keeps its own copies as Backup/<stem>.<N>.toe and may write over one
        of those, so ours never use that form. The marker sits before the suffix, so a copy
        does not match the file's own name in a glob. A number is taken by a name in other
        letters too (one file on Windows), and by an unpacked project: packing that writes
        the .toe of its number."""
        relp = Path(rel)
        folder = self.root / BACKUP_DIR / relp.parent
        stem, suffix = relp.stem, relp.suffix
        pat = re.compile(re.escape(f"{stem}.before-rebuild-") + r"(\d+)" + re.escape(suffix)
                         + r"(\.dir|\.toc)?$", re.IGNORECASE)
        taken = [int(m.group(1)) for p in (folder.iterdir() if folder.is_dir() else [])
                 if (m := pat.match(p.name))]
        for number in itertools.count(max(taken, default=0) + 1):
            copy = folder / f"{stem}.before-rebuild-{number}{suffix}"
            # The disk has the last word: `a.txt ` is `a.txt` on Windows, and the pattern
            # does not know its copies (ticket 295).
            if not any(os.path.lexists(f"{copy}{more}") for more in ("", ".dir", ".toc")):
                return copy

    def _kept(self, rel: str, copy: Path, others=(), writers=()):
        """`others`: built files that link `rel` too. `writers`: those that wrote what it
        held and link it no more, or are gone."""
        copy_rel = copy.relative_to(self.root).as_posix()
        if others:
            self._warn(f"'{rel}' is also linked by {_names(others)} in the same folder, which "
                       f"now shows what this design puts there. What it held was kept as "
                       f"'{copy_rel}'. Give one of the two another file name, then copy the "
                       f"old text back from there.")
        elif writers:
            self._warn(f"'{rel}' held the text of {_names(writers)}, which is no longer in "
                       f"this folder or no longer links it, so the old file was kept as "
                       f"'{copy_rel}' before this build replaced it.")
        else:
            self._warn(f"'{rel}' was not what this builder last wrote there (edited by hand or "
                       f"saved from TouchDesigner?), so the old file was kept as '{copy_rel}' "
                       f"before the rebuild replaced it. Move any edits you want into the design, "
                       f"or copy them back from there.")

    def _cannot_keep(self, rel: str, err) -> OutputKeepError:
        return OutputKeepError(
            f"Build stopped: '{rel}' in the output folder was changed since the builder last "
            f"wrote it and a copy could not be kept under '{BACKUP_DIR}/' "
            f"({getattr(err, 'strerror', None) or err}), so it was "
            f"not replaced. Free that folder (or close the file), or build to another "
            f"output_dir or project name.")

    # -- what the build writes for itself --------------------------------------
    def put_project(self, new: Path, toc: bytes) -> Path:
        """The finished unpacked project `new` becomes `<artifact>.dir`, with `toc` as its
        `<artifact>.toc`. Returns the folder. The two belong together: when both are as a
        build left them they go, else both are kept under Backup/ with one number, so that
        toecollapse can pack them there. A folder that will not move stops the build, and
        everything is as it was."""
        folder, listed = (self.root / f"{self.artifact}{end}" for end in (".dir", ".toc"))
        now = {folder: working_folder.digest(new), listed: _sha(toc)}
        there = [p for p in (folder, listed) if os.path.lexists(p)]
        moved, made, ours = [], [], []
        if all(self._left_by_a_build(p, now[p]) for p in there):
            for path in there:
                working_folder.clear(path, self.artifact)
        else:
            moved, made = self._move_to_backup(there)
        try:
            working_folder.put(new, folder)
            ours = [folder, listed]
            listed.write_bytes(toc)
        except BaseException as e:
            for path in ours:
                working_folder.discard(path)
            stuck = self._move_back(moved, made)
            if stuck and isinstance(e, Exception):
                raise OutputKeepError(f"{e} Not put back either: {stuck}.") from e
            raise
        if moved:
            path, copy = moved[0]
            self._warn(f"'{path.name}' was not what this builder last left there (unpacked or "
                       f"edited by hand, made by an older version of it, or half removed by a "
                       f"build that was stopped?), so it was kept as "
                       f"'{copy.relative_to(self.root).as_posix()}'"
                       + (", with its .toc," if len(moved) > 1 else "")
                       + " before this build put its own there. Nothing of it is in the new "
                         "file: move any edits you want into the design.")
        self._note({path.name: digest for path, digest in now.items() if digest is not None})
        return folder

    def _left_by_a_build(self, path: Path, now) -> bool:
        """Nothing at `path` is a person's: it holds no file, is what this build puts there
        as well, or is what a build of this project left."""
        digest = working_folder.digest(path)
        return digest is not None and (digest in ("", now) or self._known(path.name, digest))

    def _move_to_backup(self, paths) -> tuple:
        """Move the unpacked project (`paths`: folder, .toc) to Backup/, whole or not at all:
        ([(where it was, its copy)], the folders made for them)."""
        moved, made, path = [], [], paths[0]
        try:
            copy = self._backup_path(self.artifact)
            made = self._mkdirs(copy.parent)
            for path in paths:
                kept = copy.with_name(copy.name + path.suffix)
                working_folder.move(path, kept)
                moved.append((path, kept))
        except OSError as e:
            stuck = self._move_back(moved, made)
            refused = self._cannot_keep(path.name, e.strerror or e)
            raise (OutputKeepError(f"{refused} Not put back either: {stuck}.") if stuck
                   else refused) from e
        return moved, made

    def _move_back(self, moved, made) -> str:
        """Undo `_move_to_backup`. Where another program has put something meanwhile, both
        stay in Backup/. Returns what did not go back, with its copy."""
        stuck, taken = [], any(os.path.lexists(path) for path, _kept in moved)
        for path, kept in reversed(moved):
            try:
                if taken:
                    raise FileExistsError("another one is there now")
                working_folder.move(kept, path)
            except OSError as e:
                stuck.append(f"'{path.name}' ({e.strerror or e}), kept as "
                             f"'{kept.relative_to(self.root).as_posix()}'")
        self._drop_dirs(made)
        return "; ".join(stuck)

    def write(self, rel: str, data: bytes):
        """Write a file of the build itself now, not with `commit`, and note it."""
        self._put_all({rel: data})
        self._note({rel: _sha(data)})

    # -- the files the design gives -------------------------------------------
    def plan(self, rel: str, data: bytes):
        """Hold `data` for `rel` until `commit`. One file has one content: `Shaders/a.glsl`
        after `shaders/a.glsl` replaces it here, as it would on disk."""
        self._planned[_key(rel)] = (rel, data)

    def planned(self) -> dict:
        """{rel: bytes} of the files held back."""
        return dict(self._planned.values())

    def held(self, rel: str, default=None):
        """What this build holds for `rel`, or `default`."""
        return self._planned.get(_key(rel), (rel, default))[1]

    def has(self, rel: str) -> bool:
        """There is a file at `rel`, or this build will put one there."""
        return _key(rel) in self._planned or (self.root / rel).exists()

    def commit(self, linked=None):
        """Put every planned file in place, or none: a file that cannot be kept or written
        puts back the ones before it and stops the build. Then note them, and `linked`, all
        the files the built one links, in the record."""
        planned = self.planned()
        changed = self._changed_for_the_other(planned)
        self._put_all(planned)
        for rel, others in changed:
            names, one = _names(others), others[0]
            self._warn(f"'{rel}' is linked by {names} too, which holds another text inside and now "
                       f"shows the one {self.artifact} has put there. Build {one} from this "
                       f"design too, or build both again, one of them into another output_dir.")
        moved = {own: was for own, was in self._moved.items() if own in planned}
        if moved:
            others = sorted({a for _rel, who in moved.values() for a in who})
            self._warn(f"{_names(others)} in the same folder link{'s' if len(others) == 1 else ''} "
                       f"{', '.join(repr(rel) for rel, _who in moved.values())} with other text, "
                       f"so {self.artifact} has files of its own, now and on every rebuild: "
                       f"{', '.join(moved)}.")
        self._note({rel: _sha(data) for rel, data in planned.items()}, linked)
        self._planned, self._moved = {}, {}

    def _changed_for_the_other(self, files: dict) -> list:
        """[(rel, the project's other built file)] of the files that link both and that get
        another text now than that one's build put there."""
        record, found = self._read_record(), []
        for rel, data in files.items():
            others = [a for a in self.linked_by(rel, record, same_project=True) if self._mine(a)
                      and a not in self._writers(rel, _sha(data), record)]
            try:
                same = others and (self.root / rel).read_bytes() == data
            except OSError:
                same = False
            if others and not same:
                found.append((rel, others))
        return found

    def _put_all(self, files: dict):
        """Write {rel: bytes}, whole or not at all, and say which old files were kept."""
        record, done = self._read_record(), []
        try:
            said = [self._put(rel, data, record, done) for rel, data in files.items()]
        except BaseException as e:
            stuck = self._undo(done)
            if stuck and isinstance(e, Exception):
                raise OutputKeepError(f"{e} Not put back either: {stuck}.") from e
            raise
        for kept in said:
            if kept:
                self._kept(*kept)

    def _put(self, rel: str, data: bytes, record, done: list):
        """Write one file. `done` gets what `_undo` needs before anything is changed.
        Returns the arguments of `_kept` when a copy of the old file was made."""
        path = self.root / rel
        step = {"rel": rel, "path": path, "old": None, "copy": None, "made": []}
        kept = None
        if path.exists():
            try:
                old = path.read_bytes()
            except OSError:
                old = None
            if old == data:
                return None
            others = self.linked_by(rel, record)
            writers = self._writers(rel, _sha(old), record) if old is not None else []
            # Quiet only for this project's own text that no other project shows as its own.
            if not any(self._mine(a) for a in writers) or set(writers) & set(others):
                try:
                    copy = self._backup_path(rel)
                    step["made"] = self._mkdirs(copy.parent)
                    shutil.copy2(path, copy)
                except OSError as e:
                    self._drop_dirs(step["made"])
                    raise self._cannot_keep(rel, e) from e
                step["copy"] = copy
                old = copy.read_bytes() if old is None else old
                kept = (rel, copy, others, [a for a in writers if not self._mine(a)])
            step["old"] = old
        done.append(step)
        try:
            step["made"] += self._mkdirs(path.parent)
            path.write_bytes(data)
        except OSError as e:
            raise OutputKeepError(
                f"Build stopped: '{rel}' could not be written in the output folder "
                f"({e.strerror or e}). Close it in any program holding it, or build to another "
                f"output_dir.") from e
        return kept

    def _undo(self, done: list) -> str:
        """Put back what `_put` changed, last first. Returns the files that would not go
        back, with the copy that holds their old text."""
        stuck = []
        for step in reversed(done):
            try:
                if step["old"] is None:
                    step["path"].unlink(missing_ok=True)
                else:
                    step["path"].write_bytes(step["old"])
                if step["copy"]:
                    step["copy"].unlink()
            except OSError as e:
                stuck.append(f"'{step['rel']}' ({e.strerror or e})" + (
                    f", kept as '{step['copy'].relative_to(self.root).as_posix()}'"
                    if step["copy"] else ""))
            self._drop_dirs(step["made"])
        return "; ".join(stuck)

    @staticmethod
    def _mkdirs(folder: Path) -> list:
        """Make `folder`; returns the folders that were not there."""
        new = [d for d in (folder, *folder.parents) if not d.exists()]
        folder.mkdir(parents=True, exist_ok=True)
        return new

    # -- replacing the built .toe/.tox (toecollapse writes it in place) -------
    def replace(self, rel: str, make):
        """The file `make()` writes at `rel` takes the place of the one there, which is put
        back when this ends in any other way than with a finished file (`make` gives None or
        raises). Returns what `make` gave."""
        token, done = self.set_aside(rel), None
        try:
            done = make()
        finally:
            if done:
                self.settle(token, rel)
            else:
                self.restore(token, rel)
        return done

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
                    f"({e.strerror or e}); it is unchanged. Close it in any program holding it "
                    f"and build again.") from e
            raise self._cannot_keep(rel, e) from e
        return {"rel": rel, "aside": aside, "kept": not known, "made": made}

    def restore(self, token, rel: str):
        """The build did not succeed: put the previous file back where it was. There was
        none (no `token`): what is at `rel` now is this build's, whole or broken, and goes."""
        path = self.root / rel
        if not token:
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                self._log(f"    could not remove '{rel}' of the failed build: {e}")
            return
        try:
            if path.exists():
                path.unlink()
            os.replace(token["aside"], path)
            self._drop_dirs(token["made"])
            self._log(f"    previous '{token['rel']}' left in place")
        except OSError as e:
            self._warn(f"The build failed and the previous '{token['rel']}' could not be put "
                       f"back ({e.strerror or e}); it is at "
                       f"'{token['aside'].relative_to(self.root).as_posix()}'.")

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
        self._note({rel: _sha(new)})

    @staticmethod
    def _drop_dirs(made):
        """Remove folders this guard created, if they ended up empty."""
        for d in sorted(made, key=lambda p: len(p.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
