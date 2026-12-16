"""Confirm in TouchDesigner what the offline builder writes for custom parameters.

The .cparm layout the builder writes (engine/core/custom_pars.py) is copied from files
TouchDesigner saved, but nothing has yet LOADED a builder-written one. This script closes
that gap in two steps:

1. Offline, here (no TouchDesigner needed):
       py -3.11 eval/build_gate/confirm_custom_pars.py <empty folder>
   builds <folder>/cpconfirm.tox -- one base COMP `ctl` carrying every supported custom
   parameter type plus a few set values -- and writes <folder>/cpconfirm_td.py.

2. In TouchDesigner (the test project open, nothing else to set up): run the text of
   cpconfirm_td.py with execute_python_script. It loads the .tox into a scratch base COMP
   under /project1, reads back every custom parameter (style, label, page, default,
   min/max, normMin/normMax, clamps, menu names and labels, enable/help, current value),
   compares each with what the design asked for, prints one JSON report
   ({"ok": bool, "checked": n, "mismatches": [...], "missing": [...], "extra": [...]}),
   and destroys the scratch COMP. It opens no dialog and saves nothing.
"""
import json
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO))
import bootstrap  # noqa: E402
bootstrap.setup()

from core.custom_pars import STYLES, check_custom_pars  # noqa: E402

# TouchDesigner's Par.style for each builder type (multi-value Float/Int keep Float/Int).
# Measured in 2025.33070: style is reported by family, also for parameters TouchDesigner
# made itself: RGB -> RGBA, XY and XYZ -> XYZW, UV -> UVW. The builder writes the type
# asked for and is right; only these expected names were wrong.
TD_STYLE = {
    "float": "Float", "int": "Int", "toggle": "Toggle", "str": "Str", "pulse": "Pulse",
    "object": "Object", "sop": "SOP", "mat": "MAT", "chop": "CHOP", "top": "TOP",
    "dat": "DAT", "panelcomp": "PanelCOMP", "comp": "COMP", "op": "OP", "menu": "Menu",
    "file": "File", "folder": "Folder", "strmenu": "StrMenu", "momentary": "Momentary",
    "python": "Python", "header": "Header", "pop": "POP", "rgb": "RGBA", "rgba": "RGBA",
    "xy": "XYZW", "xyz": "XYZW", "uv": "UVW", "wh": "WH", "float2": "Float", "float3": "Float",
    "float4": "Float", "int2": "Int", "int4": "Int",
}


def design():
    pars = []
    for i, style in enumerate(sorted(STYLES)):
        name = "P" + style.replace("float", "flt").replace("int", "itg") + "x"
        name = name[0] + name[1:].lower()
        p = {"name": name, "label": f"Label {i} \"{style}\"", "type": style,
             "page": "Page A" if i % 2 else "B"}
        if style[-1].isdigit():
            p.update(type=style[:-1], size=int(style[-1]))
        kind, n = STYLES[style][3], len(STYLES[style][2])
        if kind == "number":
            p.update(min=-2, max=8, normMin=-1, normMax=4, clampMin=True)
            p["default"] = [round(0.5 + k, 2) for k in range(n)] if n > 1 else 1.25
            if STYLES[style][0] == 0x02:
                p["default"] = [k + 2 for k in range(n)] if n > 1 else 3
        elif kind == "toggle":
            p["default"] = True
        elif kind in ("menu", "strmenu"):
            p.update(menuNames=["first", "two words"], menuLabels=["First", "Two \"W\""],
                     default="two words")
        elif kind == "text":
            p["default"] = "hello there"
        if i % 5 == 0:
            p["enable"] = "me.par.Ptogglex == 1"
        if i % 7 == 0:
            p["help"] = "Help for " + style
        pars.append(p)
    values = {"Ptogglex": False, "Pmenux": "first", "Pstrx": "set value",
              "Prgbx": [0.25, 0.5, 0.75], "Pfltx": {"expr": "1 + 1"}}
    return {"operators": [{"name": "ctl", "type": "base", "family": "COMP",
                           "customPars": pars, "parameters": values}]}, values


def expected(d, values):
    pars, _pages, problems = check_custom_pars(d["operators"][0], "ctl")
    assert not problems, problems
    out = []
    for p in pars:
        for k, sfx in enumerate(p["suffixes"]):
            number, text = p["defaults"][k]
            e = {"name": p["name"] + sfx, "style": TD_STYLE[p["style"]], "label": p["label"],
                 "page": p["page"], "enable": p["enable"], "help": p["help"]}
            if p["kind"] == "number":
                cmin, lo, nlo, cmax, hi, nhi = p["range"][k]
                e.update(default=number, min=lo, max=hi, normMin=nlo, normMax=nhi,
                         clampMin=cmin == 3, clampMax=cmax == 3)
            elif p["kind"] == "toggle":
                e["default"] = bool(number)
            elif p["kind"] != "none":
                e["default"] = text
            if p["menu"]:
                e["menuNames"], e["menuLabels"] = p["menu"]
            out.append(e)
    want_vals = {"Ptogglex": False, "Pmenux": "first", "Pstrx": "set value",
                 "Prgbxr": 0.25, "Prgbxg": 0.5, "Prgbxb": 0.75, "Pfltx": 2}
    return out, want_vals


TD_SCRIPT = r'''
import json
TOX = {tox!r}
WANT = json.loads({want!r})
VALS = json.loads({vals!r})
report = {{"ok": False, "checked": 0, "mismatches": [], "missing": [], "extra": []}}
scratch = op('/project1').create(baseCOMP, 'cpconfirm_scratch')
try:
    root = scratch.loadTox(TOX)
    ctl = root.op('ctl')
    got = {{p.name: p for p in ctl.customPars}}
    for w in WANT:
        p = got.pop(w["name"], None)
        if p is None:
            report["missing"].append(w["name"])
            continue
        report["checked"] += 1
        have = {{"style": p.style, "label": p.label, "page": p.page.name,
                 "enable": p.enableExpr or None, "help": p.help or None}}
        for key in ("default", "min", "max", "normMin", "normMax", "clampMin", "clampMax",
                    "menuNames", "menuLabels"):
            if key in w:
                v = getattr(p, key)
                have[key] = list(v) if isinstance(v, (list, tuple)) else v
        for key, want in w.items():
            if key == "name":
                continue
            h = have.get(key)
            same = (abs(h - want) < 1e-6 if isinstance(want, (int, float))
                    and not isinstance(want, bool) and isinstance(h, (int, float)) else h == want)
            if not same:
                report["mismatches"].append({{"par": w["name"], "field": key,
                                              "asked": want, "got": h}})
    report["extra"] = sorted(got)
    for name, want in VALS.items():
        par = getattr(ctl.par, name, None)
        h = None if par is None else par.eval()
        same = (abs(h - want) < 1e-6 if isinstance(want, (int, float))
                and not isinstance(want, bool) and isinstance(h, (int, float)) else h == want)
        if not same:
            report["mismatches"].append({{"par": name, "field": "value", "asked": want,
                                          "got": h}})
    report["ok"] = not (report["mismatches"] or report["missing"] or report["extra"])
finally:
    scratch.destroy()
print(json.dumps(report, default=str))
'''


def main(out_dir: str):
    from meta_agentic.execution.tox_builder import ToxBuilder
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    d, values = design()
    want, vals = expected(d, values)
    tox = ToxBuilder(str(out), verbose=False).build_tox(d, "cpconfirm")
    if not tox:
        sys.exit("the build did not produce cpconfirm.tox (is TouchDesigner's toecollapse "
                 "installed?)")
    script = TD_SCRIPT.format(tox=tox.as_posix(), want=json.dumps(want), vals=json.dumps(vals))
    (out / "cpconfirm_td.py").write_text(script, encoding="utf-8")
    print(f"built {tox}\nTouchDesigner script: {out / 'cpconfirm_td.py'} "
          f"({len(want)} parameters, {len(vals)} values to check)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
