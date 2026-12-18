#!/usr/bin/env python3
"""Measure every parameter of every creatable operator in a running TouchDesigner.

A new TouchDesigner build needs a new census, a new measurement and a new
corrections file (kb_build/README.md). This script makes the measurement, in the
shape kb_build/gen_corrections.py reads. The measurement of 16 December 2026 was
made by a script that was never kept; this one replaces it.

It writes into --out-dir, which must be OUTSIDE the repository: the files hold
values of the machine they were made on (TouchDesigner fills some menus with the
machine's network addresses, fonts and devices). gen_corrections.py drops those
values (kb_build/machine_menus.py) before anything reaches a tracked file. This
script prints counts only, never a value.

  measured-parameters-<build>.json     the operators the KB has, keyed by KB name
                                       (gen_corrections --measured)
  measured-new-operators-<build>.json  the operators the KB lacks, keyed by OPType
                                       (gen_corrections --measured-new)
  measured-inputs-<build>.json         [minInputs, maxInputs] per OPType
  measured-old-names-<build>.json      with --old-names: which old parameter name
                                       still reaches which parameter
                                       (gen_corrections --old-names)
  tried-menu-words-<build>.json        with --menu-words: each word set on its
                                       menu, accepted or not, and what it reads
                                       back as

How it works. TouchDesigner must run a scratch project (tests/test2.2.toe or
tests/test2.toe) with the bridge on port 9981, the same bridge and token as
scripts/capture_td_census.py. Inside one scratch component with cooking off,
about --batch operators are created in one call and read and destroyed in the
next (members of a parameter sequence show up one call later). Nothing is cooked
or saved, no dialog is opened, and the scratch component is removed at the end,
also after a failure.

The KB names come from --kb (the registry gen_corrections reads with --kb):
TouchDesigner's own label and family ("Color Mix" + "POP"), joined to the KB on
lowercase letters and digits, as census_guard joins names. An operator with no
KB entry goes to the new-operators file under that label.

Usage (py -3.11, repo root):
    py -3.11 scripts/measure_td_parameters.py --out-dir C:/TD_Builder_v0.1_tests/reports/kb-edits-2026-12-18 \\
        --kb "<main tree>/New KB build/Output/build_gate/operators.regrounded.json"
    ... --old-names old-name-candidates.json      # {OPType: {old: expected new}}
    ... --menu-words menu-words.json              # {OPType: {parameter: [word, ...]}}

Exit 0 = written, 1 = a check failed (build differs from the census, an operator
could not be created or read), 2 = TouchDesigner unreachable or a bad answer.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CENSUS = REPO / "eval" / "ground_truth" / "td_census.json"
TD_API_URL = os.environ.get("TD_API_URL", "http://127.0.0.1:9981")
EXEC_ENDPOINT = "/api/td/server/exec"
SCRATCH = "/project1/zz_measure_parameters"

# The fields gen_corrections reads, in the 16 December shape ('tuplet', not
# 'tupletName').
_PREAMBLE = r'''
import json, os

def _plain(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if v == v and abs(v) != float('inf') else repr(v)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)

def _scratch():
    sc = op(SCRATCH)
    if sc is None:
        parent_path, _, name = SCRATCH.rpartition('/')
        sc = op(parent_path).create(td.baseCOMP, name)
        sc.nodeX, sc.nodeY = 0, -800
    sc.allowCooking = False
    return sc

def _classes():
    out = []
    for fam in sorted(families.keys()):
        out += sorted(list(families[fam]), key=lambda c: c.__name__)
    return out

def _destroy(o):
    for d in list(o.docked):
        try:
            d.destroy()
        except Exception:
            pass
    o.destroy()
'''

_CREATE = _PREAMBLE + r'''
sc = _scratch()
made, errors = 0, {}
for c in _classes()[START:STOP]:
    try:
        o = sc.create(c, 'm_' + c.__name__)
        # Annotate COMP ignores the name it is given, Button and Slider COMP
        # add a 1 (measured on 2025.33550): name it again.
        if o.name != 'm_' + c.__name__:
            o.name = 'm_' + c.__name__
        made += 1
    except Exception as e:
        errors[c.__name__] = type(e).__name__ + ': ' + str(e)[:160]
print(json.dumps({'build': app.version + '.' + app.build, 'classes': len(_classes()),
                  'made': made, 'errors': errors}))
'''

_READ = _PREAMBLE + r'''
FIELDS = (('style', 'style'), ('tuplet', 'tupletName'), ('label', 'label'),
          ('default', 'default'), ('min', 'min'), ('max', 'max'),
          ('normMin', 'normMin'), ('normMax', 'normMax'), ('clampMin', 'clampMin'),
          ('clampMax', 'clampMax'), ('readOnly', 'readOnly'), ('hidden', 'hidden'))
sc = _scratch()
res, errors = {}, {}
for c in _classes()[START:STOP]:
    o = sc.op('m_' + c.__name__)
    if o is None:
        errors[c.__name__] = 'not created'
        continue
    try:
        pars = {}
        for p in o.pars():
            rec = {}
            for key, attr in FIELDS:
                try:
                    rec[key] = _plain(getattr(p, attr))
                except Exception as e:
                    rec[key] = '!' + type(e).__name__
            try:
                rec['page'] = p.page.name
            except Exception:
                rec['page'] = None
            if rec['style'] in ('Menu', 'StrMenu'):
                rec['menuNames'] = _plain(p.menuNames)
                rec['menuLabels'] = _plain(p.menuLabels)
            pars[p.name] = rec
        seq = {}
        try:
            for s in o.seq:
                seq[s.name] = {'numBlocks': _plain(s.numBlocks)}
        except Exception as e:
            seq = {'!error': type(e).__name__}
        res[c.__name__] = {
            'opType': o.OPType, 'family': o.family, 'label': _plain(getattr(c, 'label', None)),
            'minInputs': _plain(getattr(o, 'minInputs', None)),
            'maxInputs': _plain(getattr(o, 'maxInputs', None)),
            'pages': [pg.name for pg in o.pages],
            'docked': sorted(d.OPType for d in o.docked), 'pars': pars, 'seq': seq}
    except Exception as e:
        errors[c.__name__] = 'read: ' + type(e).__name__ + ': ' + str(e)[:160]
    finally:
        try:
            _destroy(o)
        except Exception as e:
            errors[c.__name__ + ' (cleanup)'] = type(e).__name__
with open(os.path.join(OUT, 'batch_%04d.json' % START), 'w', encoding='utf-8') as fh:
    json.dump({'td_build': app.version + '.' + app.build, 'operators': res, 'errors': errors}, fh)
print(json.dumps({'measured': len(res), 'parameters': sum(len(r['pars']) for r in res.values()),
                  'errors': errors, 'left': len(sc.children)}))
'''

# Old parameter names: does op.par.<old> still reach a parameter, and which?
_OLD_NAMES = _PREAMBLE + r'''
sc = _scratch()
out, errors = {}, {}
for optype, pairs in CANDIDATES.items():
    try:
        o = sc.create(getattr(td, optype), 'o_' + optype)
    except Exception as e:
        errors[optype] = type(e).__name__ + ': ' + str(e)[:160]
        continue
    try:
        real = {p.name for p in o.pars()}
        got = {}
        for old in pairs:
            try:
                p = getattr(o.par, old)
                got[old] = p.name if p is not None else None
            except Exception:
                got[old] = None
            if old in real:
                got[old] = old
        out[optype] = got
    finally:
        _destroy(o)
print(json.dumps({'operators': out, 'errors': errors, 'left': len(sc.children)}))
'''

# Menu words. A word TouchDesigner does not know raises nothing: the menu keeps
# its value. So each try first sets a listed word other than the default (the
# last one, or the first one: PICK), then the word, and reads it back in the next
# call. Still on the start word means not accepted.
_WORDS_SET = _PREAMBLE + r'''
sc = _scratch()
set_errors, starts = {}, {}
for i, (optype, code, word, pick) in enumerate(TRIES):
    o = sc.create(getattr(td, optype), 'w%03d' % i)
    p = getattr(o.par, code)
    others = [n for n in p.menuNames if n != p.default]
    start = (others[-1] if pick == 0 else others[0]) if others else None
    starts[str(i)] = start
    try:
        if start is not None:
            p.val = start
        p.val = word
    except Exception as e:
        set_errors[str(i)] = type(e).__name__ + ': ' + str(e)[:160]
print(json.dumps({'set_errors': set_errors, 'starts': starts}))
'''

_WORDS_READ = _PREAMBLE + r'''
sc = _scratch()
reads = {}
for i, (optype, code, word, pick) in enumerate(TRIES):
    o = sc.op('w%03d' % i)
    p = getattr(o.par, code)
    reads[str(i)] = {'reads': _plain(p.eval()), 'menuIndex': _plain(p.menuIndex),
                     'default': _plain(p.default), 'listed': word in p.menuNames,
                     'errors': o.errors(recurse=False) or ''}
    _destroy(o)
print(json.dumps({'reads': reads, 'left': len(sc.children)}))
'''

_REMOVE_SCRATCH = r'''
sc = op(SCRATCH)
if sc is not None:
    sc.destroy()
print('removed' if op(SCRATCH) is None else 'STILL THERE')
'''


def _token() -> str | None:
    env = os.environ.get("TD_API_TOKEN")
    if env and env.strip():
        return env.strip()
    override = os.environ.get("TD_API_TOKEN_FILE")
    path = Path(override.strip()) if override and override.strip() else Path.home() / ".td_builder" / "api_token"
    try:
        return path.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def run(script: str, timeout: float = 240.0, **names) -> str:
    """Run ``script`` in TouchDesigner with ``names`` bound; its stdout."""
    head = "".join(f"{k} = {v!r}\n" for k, v in names.items())
    req = urllib.request.Request(TD_API_URL.rstrip("/") + EXEC_ENDPOINT,
                                 data=json.dumps({"script": head + script}).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    tok = _token()
    if tok:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if not body.get("success"):
        raise RuntimeError(f"TouchDesigner refused the script: {body.get('error')}")
    data = body.get("data") or {}
    if (data.get("stderr") or "").strip():
        raise RuntimeError(f"TouchDesigner script error: {data['stderr'][:400]}")
    return (data.get("stdout") or "").strip()


def norm(s: str | None) -> str:
    """The name join key census_guard, predicates and kb_build use."""
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def kb_names(kb_path: Path) -> dict[tuple[str, str], str]:
    """{(family, norm(name)): KB name} of the registry gen_corrections reads."""
    kb = json.loads(kb_path.read_text(encoding="utf-8"))
    return {(o.get("family"), norm(o.get("name"))): o["name"] for o in kb["operators"]}


def shape(measured: dict, names: dict[tuple[str, str], str], build: str, when: str
          ) -> tuple[dict, dict, dict, list[str]]:
    """(measured-parameters, measured-new-operators, measured-inputs, notes) in the
    shape gen_corrections reads, from {OPType: raw record}."""
    known, new, inputs, notes = {}, {}, {}, []
    for optype, r in sorted(measured.items()):
        inputs[optype] = [r["minInputs"], r["maxInputs"]]
        label = r.get("label") or optype
        name = names.get((r["family"], norm(f"{label} {r['family']}")))
        if name:
            known[name] = {"opType": optype, "pars": r["pars"], "seq": r["seq"]}
        else:
            new[optype] = {"opType": optype, "label": label, "family": r["family"],
                           "minInputs": r["minInputs"], "maxInputs": r["maxInputs"],
                           "docked": r["docked"], "pars": r["pars"]}
    if len({v["opType"] for v in known.values()}) != len(known):
        notes.append("two OPTypes joined the same KB name")
    head = {"td_build": build, "measured": when,
            "method": "scripts/measure_td_parameters.py: each operator created in a "
                      "component with cooking off, read one call later, destroyed"}
    return (dict(head, operators=known), new,
            dict(head, note="per OPType: [minInputs, maxInputs] of a fresh operator",
                 operators=inputs), notes)


def measure(out_dir: Path, batch: int) -> tuple[str, dict, dict]:
    """{OPType: raw record}, errors. Batch files go to out_dir/batches."""
    bdir = out_dir / "batches"
    bdir.mkdir(parents=True, exist_ok=True)
    first = json.loads(run(_CREATE, SCRATCH=SCRATCH, START=0, STOP=0))
    build, total = first["build"], first["classes"]
    errors: dict = {}
    for start in range(0, total, batch):
        stop = min(start + batch, total)
        made = json.loads(run(_CREATE, SCRATCH=SCRATCH, START=start, STOP=stop))
        errors.update(made["errors"])
        read = json.loads(run(_READ, SCRATCH=SCRATCH, START=start, STOP=stop,
                              OUT=str(bdir).replace("\\", "/")))
        errors.update(read["errors"])
        print(f"  {start:>3}-{stop:<3} created {made['made']}, read {read['measured']} "
              f"({read['parameters']} parameters), errors {len(made['errors']) + len(read['errors'])}, "
              f"left in scratch {read['left']}")
        if read["left"]:
            raise RuntimeError(f"{read['left']} operators were left in the scratch component")
    measured: dict = {}
    for f in sorted(bdir.glob("batch_*.json")):
        measured.update(json.loads(f.read_text(encoding="utf-8"))["operators"])
    return build, measured, errors


def try_menu_words(words: dict) -> dict:
    """{OPType: {parameter: {word: {accepted, reads, tries: [...]}}}}: each word
    tried twice, from two different start words."""
    tries = [(t, c, w, pick) for t, codes in sorted(words.items())
             for c, ws in sorted(codes.items()) for w in ws for pick in (0, 1)]
    out: dict = {}
    for begin in range(0, len(tries), 50):
        part = tries[begin:begin + 50]
        s = json.loads(run(_WORDS_SET, SCRATCH=SCRATCH, TRIES=part))
        r = json.loads(run(_WORDS_READ, SCRATCH=SCRATCH, TRIES=part))
        for i, (t, c, w, _) in enumerate(part):
            one = dict(r["reads"][str(i)], start=s["starts"][str(i)],
                       set_error=s["set_errors"].get(str(i)))
            rec = out.setdefault(t, {}).setdefault(c, {}).setdefault(
                str(w), {"accepted": False, "reads": None, "tries": []})
            rec["tries"].append(one)
            if one["set_error"] is None and (one["reads"] != one["start"] or w == one["start"]):
                rec["accepted"], rec["reads"] = True, one["reads"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out-dir", type=Path, required=True,
                    help="outside the repository: the files hold this machine's values")
    ap.add_argument("--kb", type=Path, required=True,
                    help="the registry gen_corrections reads with --kb (names the operators)")
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--old-names", type=Path, help="{OPType: {old: expected new}} to try")
    ap.add_argument("--menu-words", type=Path, help="{OPType: {parameter: [word, ...]}} to try")
    ap.add_argument("--skip-parameters", action="store_true",
                    help="only the --old-names / --menu-words tries")
    args = ap.parse_args()

    out = args.out_dir.resolve()
    try:
        out.relative_to(REPO)
        print(f"measure_td_parameters: --out-dir {out} is inside the repository; the "
              f"measurement holds machine values and must stay out of it", file=sys.stderr)
        return 1
    except ValueError:
        pass
    out.mkdir(parents=True, exist_ok=True)
    census = json.loads(CENSUS.read_text(encoding="utf-8"))
    tail = census["td_build"].split(".", 1)[-1]
    status = 0
    try:
        if not args.skip_parameters:
            build, measured, errors = measure(out, args.batch)
            if build != census["td_build"]:
                print(f"TouchDesigner {build} is running, the census is {census['td_build']}",
                      file=sys.stderr)
                return 1
            real = {t for v in census["operators"].values() for t in v}
            missing = sorted(real - set(measured))
            known, new, inputs, notes = shape(measured, kb_names(args.kb), build,
                                              date.today().isoformat())
            for name, doc in ((f"measured-parameters-{tail}.json", known),
                              (f"measured-new-operators-{tail}.json", new),
                              (f"measured-inputs-{tail}.json", inputs)):
                (out / name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            print(f"  TouchDesigner {build}: {len(measured)} operators measured, "
                  f"{sum(len(r['pars']) for r in measured.values())} parameters; "
                  f"{len(known['operators'])} the KB has, {len(new)} it lacks: {', '.join(new)}")
            for n in notes:
                print(f"  note: {n}")
            if errors or missing:
                print(f"  errors: {errors}; not measured: {missing}", file=sys.stderr)
                status = 1
        if args.old_names:
            cand = json.loads(args.old_names.read_text(encoding="utf-8"))
            got = json.loads(run(_OLD_NAMES, SCRATCH=SCRATCH, CANDIDATES=cand))
            doc = {"td_build": census["td_build"], "measured": date.today().isoformat(),
                   "what": "old parameter names TouchDesigner still answers to, and the name "
                           "it answers with (null: it does not). Tried with "
                           "scripts/measure_td_parameters.py --old-names.",
                   "operators": got["operators"]}
            (out / f"measured-old-names-{tail}.json").write_text(
                json.dumps(doc, indent=1), encoding="utf-8")
            n = sum(len(v) for v in got["operators"].values())
            ok = sum(v is not None for p in got["operators"].values() for v in p.values())
            print(f"  old names: {ok} of {n} still reach a parameter; errors {got['errors']}")
            status |= bool(got["errors"])
        if args.menu_words:
            words = json.loads(args.menu_words.read_text(encoding="utf-8"))
            got = try_menu_words(words)
            doc = {"td_build": census["td_build"], "measured": date.today().isoformat(),
                   "what": "each word set on its menu in one call and read back in the next "
                           "(scripts/measure_td_parameters.py --menu-words)",
                   "operators": got}
            (out / f"tried-menu-words-{tail}.json").write_text(
                json.dumps(doc, indent=1), encoding="utf-8")
            n = sum(len(w) for c in got.values() for w in c.values())
            print(f"  menu words tried: {n}")
    except urllib.error.URLError as e:
        print(f"measure_td_parameters: TouchDesigner unreachable at {TD_API_URL} ({e}); it "
              f"must be running and not minimized", file=sys.stderr)
        return 2
    except (RuntimeError, ValueError, KeyError) as e:
        print(f"measure_td_parameters: {e}", file=sys.stderr)
        status = 2
    finally:
        try:
            print(f"  scratch component: {run(_REMOVE_SCRATCH, SCRATCH=SCRATCH)}")
        except Exception as e:  # noqa: BLE001
            print(f"  scratch component NOT removed ({e}): delete {SCRATCH} by hand",
                  file=sys.stderr)
            status = status or 2
    return status


if __name__ == "__main__":
    sys.exit(main())
