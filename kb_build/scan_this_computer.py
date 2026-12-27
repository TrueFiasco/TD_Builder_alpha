#!/usr/bin/env python3
"""Does a built knowledge base hold anything of the computer it was built on?

    py -3.11 kb_build/scan_this_computer.py <built KB folder or release zip>
        [--measured <measurement file>]...   the menus TouchDesigner filled when it was measured
        [--list <file outside the checkout>] write the values found, for your own eyes

A gate check before a KB is published. TouchDesigner fills some menus from the computer it
runs on (``machine_menus.py``); what gets into the KB from there publishes that computer's
details, and is wrong on every other one. The build applies the rule itself; this reads what
came out, file by file, however the value got in.

Two checks:

1. **Values.** They are read from this computer when the script runs, and never kept:
   network and hardware addresses, installed fonts, devices, serial ports, the live
   connection's token, and the names of the user, the computer and the folders. Each is
   looked for as a whole word, in every file; a font in any letter case, and the user's and
   the computer's name inside a longer word too. Whatever has the form of a well-known
   service's access token is found as well.
   Addresses change and devices are unplugged between a measurement and a release, so give
   the measurement files too (``--measured``, as ``gen_corrections.py`` reads them).
2. **Menu records.** Each parameter record of the JSON files must pass ``machine_menus.why``.
   That needs no list, so it also finds the values of another computer.

It prints counts by kind and by file, never a value. Exit code 0: nothing found. 1: found.
2: it could not look (a listed file is missing or unreadable, this computer's values could
not be read, any other error), which is no clean result. Of an unforeseen error only the type
is printed: its message can hold a path.

A font can have an ordinary word for its name, and a help page can print a common sound card.
So a font, a device or a menu word that TouchDesigner's own installed help holds is no
finding: most of the KB's text comes from there. It is counted apart. (In a menu record it is
one all the same, by check 2.) So with a longer word that holds the user's name by chance. No
list of such words is kept: it would name this computer's fonts and devices. An address, a
token, a folder and the name itself are always findings.
"""
from __future__ import annotations

import argparse
import bz2
import gzip
import html
import json
import lzma
import os
import pickletools
import re
import socket
import sqlite3
import subprocess
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Iterator, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import machine_menus as M  # noqa: E402
import trial  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
RELEASE = REPO / "scripts" / "vector_db_release.json"
HELP = "Samples/Learn/OfflineHelp"          # in TouchDesigner's folder

ADDRESS, HARDWARE, FONT, DEVICE, PORT, NAME, FOLDER, TOKEN, MENU = (
    "network address", "hardware address", "font", "device", "serial port",
    "user or computer name", "folder", "access token", "measured menu")
KINDS = (ADDRESS, HARDWARE, FONT, DEVICE, PORT, NAME, FOLDER, TOKEN, MENU)
# Looser looks for two of them, counted by themselves: only what the strict one passes over.
FONT_CASE, NAME_INSIDE = "font in other letter case", "user or computer name inside a word"
CAN_BE_A_WORD = frozenset({FONT, FONT_CASE, DEVICE, MENU})
ANY_CASE = frozenset({HARDWARE, NAME, FOLDER, FONT_CASE})
WINDOWS = os.name == "nt"
SHORTEST_INSIDE = 4     # inside a longer word three letters are chance
SHORTEST = 3            # a name of one or two letters is in every text: counted, not looked for

# A folder can hold other KBs, parked by the fetch: they are not part of this one.
PARKED = re.compile(r"^(previous-|\.incoming)")
# Numbers: a short word turns up in them by chance, so only longer values are looked for.
NUMBERS = frozenset({".bin", ".npy", ".onnx", ".safetensors"})
SHORTEST_IN_NUMBERS = 8
# The word list of a public model (some 30,000 words, first names among them): a single
# word found there says nothing about this computer.
VOCABULARY = frozenset({"tokenizer.json", "vocab.txt"})


# Access tokens of services a developer uses, by their fixed beginnings, and a private key.
TOKEN_FORMS = re.compile(
    r"(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}|sk-[A-Za-z0-9_-]{32,}|hf_[A-Za-z0-9]{30,}"
    r"|AKIA[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35}|xox[abprs]-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


class CannotLook(Exception):
    """No clean result is possible. Its text holds no value."""


# --- this computer's values ----------------------------------------------------------
_ASK_WINDOWS = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Drawing
$adapters = @(Get-NetAdapter -IncludeHidden)
@{
  addresses = @(Get-NetIPAddress | ForEach-Object { $_.IPAddress })
  hardware = @($adapters | ForEach-Object { $_.MacAddress })
  fonts = @((New-Object System.Drawing.Text.InstalledFontCollection).Families | ForEach-Object { $_.Name })
  devices = @(Get-PnpDevice | ForEach-Object { $_.FriendlyName }) + @($adapters | ForEach-Object { $_.Name })
  ports = @([System.IO.Ports.SerialPort]::GetPortNames())
} | ConvertTo-Json -Compress
"""


def _run(command: list) -> str:
    done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=180,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise CannotLook(f"{command[0]} ended with exit code {done.returncode}")
    return done.stdout.decode("utf-8", "replace").strip()


def _git(*words: str) -> str:
    try:
        return _run(["git", "-C", str(REPO), *words])
    except (OSError, CannotLook, subprocess.TimeoutExpired):
        return ""                       # no git, or the setting is not made


def this_computer() -> dict[str, set[str]]:
    """{kind: values}, read now. CannotLook when a kind every computer has comes out empty."""
    if not WINDOWS:
        raise CannotLook("this computer's values can only be read on Windows, where a KB is built")
    try:
        got = json.loads(_run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _ASK_WINDOWS]))
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        raise CannotLook(f"Windows did not list its values ({type(e).__name__})") from None
    home = Path.home()
    trees = {str(REPO)} | {line[9:] for line in _git("worktree", "list", "--porcelain").splitlines()
                           if line.startswith("worktree ")}
    values = {
        ADDRESS: {a.split("%")[0] for a in got["addresses"] if a},
        HARDWARE: {form for a in got["hardware"] if a for form in (a, a.replace("-", ":"), a.replace("-", ""))},
        FONT: set(got["fonts"]),
        DEVICE: set(got["devices"]),
        PORT: set(got["ports"]),
        NAME: {os.environ.get("USERNAME"), home.name, os.environ.get("COMPUTERNAME"),
               socket.gethostname(), _git("config", "user.name"), _git("config", "user.email")},
        FOLDER: outermost({home, *map(Path, trees)}),
        TOKEN: live_tokens(),
    }
    # Loopback and "every interface" are the same everywhere; so is a repository's public owner.
    values[ADDRESS] = {a for a in values[ADDRESS] if M.machine_shape(a)}
    owner = json.loads(RELEASE.read_text(encoding="utf-8"))["repo"].split("/")[0]
    values[NAME] = {n for n in values[NAME] if n and n.lower() != owner.lower()}
    for kind in (ADDRESS, FONT, DEVICE, NAME):
        if not any(values[kind]):
            raise CannotLook(f"Windows listed no {kind}")
    return values


def live_tokens() -> set[str]:
    """The live connection's token on this computer; it is compared, and never written anywhere."""
    override = (os.environ.get("TD_API_TOKEN_FILE") or "").strip()
    path = Path(override) if override else Path.home() / ".td_builder" / "api_token"   # auth.py
    found = {os.environ.get("TD_API_TOKEN", "").strip()}
    if path.exists():                   # unreadable: main() says that it could not look
        found.add(path.read_text(encoding="utf-8").strip())
    return found - {""}


def outermost(folders: Iterable[Path]) -> set[str]:
    """Without those inside another: whoever finds the outer path finds them as well."""
    folders = set(folders)
    return {str(f) for f in folders if not folders.intersection(f.parents)}


def measured_values(paths: Iterable[Path]) -> set[str]:
    """What TouchDesigner offered in the menus it fills from the computer, when it was measured."""
    found: set[str] = set()
    for path in paths:
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
            operators = doc["operators"] if isinstance(doc.get("operators"), dict) else doc
            pars = [(code, spec) for op in operators.values() if isinstance(op, dict)
                    and isinstance(op.get("pars"), dict) for code, spec in op["pars"].items()]
        except (OSError, ValueError, AttributeError) as e:
            raise CannotLook(f"a measurement file could not be read ({type(e).__name__})") from None
        if not pars:
            raise CannotLook("a measurement file lists no parameters")
        for code, spec in pars:
            if isinstance(spec, dict) and M.is_machine_menu({**spec, "code": code}):
                for v in [*(spec.get("menuNames") or []), *(spec.get("menuLabels") or []), spec.get("default")]:
                    if isinstance(v, str) and (M.machine_shape(v) or not _same_everywhere(v)):
                        found.add(v)
    return found


def _same_everywhere(value: str) -> bool:
    """Loopback, 'every interface', a bare number: no computer's own."""
    return value in ("localhost", "127.0.0.1", "0.0.0.0", "::1", "::") or value.isdigit()


# --- the files -----------------------------------------------------------------------
def _files(kb: Path) -> Iterator[tuple[str, bytes]]:
    """(name inside the KB, bytes) of every file, of a folder or of a zip."""
    if kb.is_dir():
        for path in sorted(p for p in kb.rglob("*") if p.is_file()):
            rel = path.relative_to(kb)
            if not PARKED.match(rel.parts[0]):
                yield rel.as_posix(), path.read_bytes()
    else:
        with zipfile.ZipFile(kb) as z:
            for info in z.infolist():
                if not info.is_dir():
                    yield info.filename, z.read(info)


def _pickle_strings(data: bytes) -> str:
    """Every text in a pickle, read from its opcodes: nothing in it is run. (In the bytes
    themselves the opcode beside a text can be a letter, and the text is no whole word.)"""
    return "\n".join(arg if isinstance(arg, str) else arg.decode("utf-8", "replace")
                     for _, arg, _ in pickletools.genops(data) if isinstance(arg, (str, bytes)))


def _database_strings(data: bytes) -> str:
    """Every text of every table. In the bytes a text can be split over two pages."""
    if data[18:20] == b"\x02\x02":          # write-ahead mode needs a file: not in memory
        data = data[:18] + b"\x01\x01" + data[20:]
    con = sqlite3.connect(":memory:")
    try:
        con.deserialize(data)
        con.text_factory = lambda b: b.decode("utf-8", "replace")
        out = []
        for name, sql in con.execute("select name, sql from sqlite_master where type = 'table'").fetchall():
            if (sql or "").upper().startswith("CREATE VIRTUAL"):
                continue                    # an index: its texts are in tables of their own
            for row in con.execute('select * from "%s"' % name.replace('"', '""')):
                out.extend(v if isinstance(v, str) else v.decode("utf-8", "replace")
                           for v in row if isinstance(v, (str, bytes)))
        return "\n".join(out)
    finally:
        con.close()


_PACKED = ((b"\xfd7zXZ\x00", lzma.decompress), (b"\x1f\x8b", gzip.decompress), (b"BZh", bz2.decompress))


def _unpacked(name: str, data: bytes) -> tuple[str, bytes]:
    for magic, unpack in _PACKED:
        if data.startswith(magic):
            return _unpacked(re.sub(r"\.(xz|gz|bz2)$", "", name), unpack(data))
    return name, data


def _readings(name: str, data: bytes) -> list[str]:
    """The text of an unpacked file. Two readings where one alone could miss something."""
    suffix = Path(name).suffix
    if data.startswith(b"SQLite format 3\x00"):
        # and the bytes: a deleted text stays in the file until its page is used again
        return [_database_strings(data), data.decode("latin-1")]
    if suffix in (".pkl", ".pickle", ".gpickle"):
        return [_pickle_strings(data)]
    if suffix in NUMBERS:
        return [data.decode("latin-1")]
    text = data.decode("utf-8")
    return ["\n".join(_json_strings(json.loads(text)))] if suffix == ".json" else [text]


def _json_strings(doc) -> Iterator[str]:
    stack = [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            yield x
        elif isinstance(x, dict):
            stack.extend(x)
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)


# --- the two checks ------------------------------------------------------------------
class Wanted:
    """One value to look for, and the forms it can stand in."""

    def __init__(self, kind: str, value: str):
        self.kind, self.value = kind, value
        self.strict = Wanted(FONT, value) if kind == FONT_CASE else None
        # as it is, as a path with "/", and as JSON inside another text writes it
        # and, read byte by byte, its UTF-8
        forms = {value, value.replace("\\", "/"), json.dumps(value)[1:-1],
                 json.dumps(value, ensure_ascii=False)[1:-1], value.encode("utf-8").decode("latin-1")}
        self.any_case = kind in ANY_CASE
        self.forms = {f.lower() for f in forms} if self.any_case else forms
        self.rx = re.compile(r"(?<![^\W_])(?:%s)(?![^\W_])" % "|".join(map(re.escape, sorted(self.forms))))

    def count(self, text: str, lowered: str) -> int:
        where = lowered if self.any_case else text
        n = len(self.rx.findall(where)) if any(f in where for f in self.forms) else 0
        return n - self.strict.count(text, lowered) if n and self.strict else n


def words_around(names: Iterable[str], lowered: str) -> Counter:
    """The longer words that hold one of the names. The name between other signs is no word
    of these: the strict look finds it."""
    found: Counter = Counter()
    for name in {n.lower() for n in names}:
        if len(name) >= SHORTEST_INSIDE and name in lowered:
            for word in re.findall(r"[^\W_]*%s[^\W_]*" % re.escape(name), lowered):
                found[word] += word != name
    return +found


def wanted(values: dict[str, set[str]]) -> tuple[list[Wanted], Counter]:
    """What is looked for, and how many values of each kind are too short to be."""
    out, short = [], Counter()
    for kind in KINDS:
        for v in sorted({v.strip() for v in values.get(kind, ()) if isinstance(v, str) and v.strip()}):
            if len(v) < SHORTEST:
                short[kind] += 1
            else:
                out.append(Wanted(kind, v))
                if kind == FONT:
                    out.append(Wanted(FONT_CASE, v))
    return out, short


def records_that_break_the_rule(text: str) -> int:
    n, stack = 0, [json.loads(text)]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            n += bool((any(k in x for k in M.VALUE_KEYS) or x.get(M.MARK)) and M.why(x))
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return n


def listed(release: Path = RELEASE) -> list[str]:
    """What the release says a KB holds: a scan of a folder without them says nothing."""
    return json.loads(release.read_text(encoding="utf-8"))["contents"]


def scan(kb: Path, values: dict[str, set[str]], help_text: str, must_hold: Iterable[str]) -> dict:
    """{"found": {(kind, file): hits}, "help": the same for words of TouchDesigner's help,
    "records": {file: n}, "values": {(kind, value)}, "files": n, "short": {kind: n}}.
    CannotLook when a file is missing or cannot be read."""
    look, short = wanted(values)
    hits: dict[Wanted, Counter] = {w: Counter() for w in look}
    inside: dict[str, Counter] = defaultdict(Counter)       # {a longer word: {file: hits}}
    help_lowered = help_text.lower()
    tokens: Counter = Counter()
    records, names = Counter(), []
    for name, data in _files(kb):
        names.append(name)
        shown = name
        in_name = [w for w in look if w.count(name, name.lower())]
        if in_name:                         # a file's name is printed: not when it holds a value
            shown = f"(file {len(names)}: a value stands in its name)"
            for w in in_name:
                hits[w][shown] += 1
        try:
            name, data = _unpacked(name, data)
            texts = [(t, t.lower()) for t in _readings(name, data)]
            if name.endswith(".json"):
                records[shown] += records_that_break_the_rule(data.decode("utf-8"))
        except Exception as e:              # its message can hold a piece of the file
            raise CannotLook(f"{shown} could not be read ({type(e).__name__})") from None
        numbers, words = Path(name).suffix in NUMBERS, Path(name).name in VOCABULARY
        tokens[shown] += max(len(TOKEN_FORMS.findall(t)) for t, _ in texts)
        if not (numbers or words):
            # the first reading only: in raw bytes a word can be cut, or grown by the byte beside it
            for word, n in words_around(values.get(NAME, ()), texts[0][1]).items():
                inside[word][shown] += n
        for w in look:
            if not (numbers and len(w.value) < SHORTEST_IN_NUMBERS or words and w.value.isalnum()):
                hits[w][shown] += max(w.count(*t) for t in texts)
    for entry in must_hold:
        if not any(n == entry or (entry.endswith("/") and n.startswith(entry)) for n in names):
            raise CannotLook(f"it lacks {entry}, which the release lists")
    out = {"found": Counter(), "help": Counter(), "records": +records, "values": set(),
           "files": len(names), "short": short}
    for w, by_file in hits.items():
        if +by_file:
            # A font's own spelling must stand in the help so; another spelling in any case.
            a_word = w.kind in CAN_BE_A_WORD and (
                any(f in help_lowered for f in w.forms) and w.rx.search(help_lowered)
                if w.kind == FONT_CASE else w.count(help_text, help_lowered))
            for name, n in by_file.items():
                out["help" if a_word else "found"][w.kind, name] += n
            if not a_word:
                out["values"].add((w.kind, w.value))
    help_words = set(re.findall(r"[^\W_]+", help_lowered)) if inside else set()
    for word, by_file in inside.items():
        for name, n in by_file.items():
            out["help" if word in help_words else "found"][NAME_INSIDE, name] += n
        if word not in help_words:
            out["values"].add((NAME_INSIDE, word))
    for name, n in (+tokens).items():
        out["found"][TOKEN, name] = max(n, out["found"][TOKEN, name])
        out["values"].add((TOKEN, "of a well-known form"))
    out["found"], out["help"] = +out["found"], +out["help"]
    return out


def touchdesigners_help() -> str:
    """The text of the help pages in TouchDesigner's folder, as the KB build finds it."""
    import opsnippets
    pages = sorted((opsnippets.td_install_root() / HELP).rglob("*.htm*"))
    if not pages:
        raise CannotLook("TouchDesigner's help was not found, and a word cannot be told from a finding without it")
    text = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in pages)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))


def report(result: dict, values: dict[str, set[str]]) -> int:
    print("looked for: " + ", ".join(f"{len(values.get(k, ()))} {k}" for k in KINDS if values.get(k)))
    if result["short"]:
        print("too short to look for: " + ", ".join(f"{n} {k}" for k, n in result["short"].items()))
    for title, table in (("in TouchDesigner's own help too, no finding", result["help"]), ("FOUND", result["found"])):
        by_kind = defaultdict(list)
        for (kind, name), n in sorted(table.items()):
            by_kind[kind].append((name, n))
        for kind, rows in by_kind.items():
            print(f"{title}: {kind}: {sum(n for _, n in rows)}")
            for name, n in rows:
                print(f"    {name}: {n}")
    for name, n in sorted(result["records"].items()):
        print(f"FOUND: menu records that keep a computer's values: {name}: {n}")
    bad = sum(result["found"].values()) + sum(result["records"].values())
    print(f"{result['files']} files read. " + (
        f"NOT CLEAN: {bad} hits, {len(result['values'])} different values." if bad else "Clean: nothing of this computer found."))
    return 1 if bad else 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Does a built KB hold anything of this computer? Prints counts only.")
    ap.add_argument("kb", type=Path, help="the built KB folder, or the release zip")
    ap.add_argument("--measured", type=Path, action="append", default=[],
                    help="a measurement file (scripts/measure_td_parameters.py); may be given again")
    ap.add_argument("--list", type=Path, help="write the values found to this new file, outside the checkout")
    a = ap.parse_args(argv)
    try:
        if a.list and (a.list.exists() or REPO in a.list.resolve().parents):
            raise CannotLook("--list takes a new file outside the checkout: it will hold this computer's values")
        if not (a.kb.is_dir() or zipfile.is_zipfile(a.kb)):
            raise CannotLook("the KB is no folder and no zip")
        if trial.is_trial(a.kb):            # before anything of this computer is read
            raise CannotLook("this is a trial KB (its manifest says so): it is never published, so there "
                             "is nothing to look for")
        values = this_computer()
        values[MENU] = measured_values(a.measured) - set().union(*values.values())
        result = scan(a.kb, values, touchdesigners_help(), listed())
        code = report(result, values)
        if a.list:                          # a token is written nowhere
            a.list.write_text("\n".join(f"{k}\t{'(not written)' if k == TOKEN else v}"
                                        for k, v in sorted(result["values"])) + "\n", encoding="utf-8")
    except CannotLook as e:
        print(f"COULD NOT LOOK: {e}. This is no clean result.")
        return 2
    except Exception as e:                  # its message can hold a path or a piece of a file
        print(f"COULD NOT LOOK: {type(e).__name__}. This is no clean result.")
        return 2
    if not a.measured:
        print("Without --measured, values this computer had only when TouchDesigner was measured are not looked for.")
    return code


if __name__ == "__main__":
    sys.exit(main())
