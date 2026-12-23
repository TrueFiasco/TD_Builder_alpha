"""
§6.3 Python API — class_method + python_pattern + callback (re-grounded, dump dropped).

Replaces the 18,042 boilerplate ``python_example`` chunks with curated, runnable
handles:
  * class_method  — one chunk per (Class, method) from the Haiku class digests
                    (CHOP_Class.numSamples, AudiofileinCHOP_Class.metadata, …).
  * python_pattern— one chunk per named pattern from python_patterns_semantics
                    (create_operator, access_chop_value, chop_to_numpy, …).
  * callback      — one chunk per TD callback (onValueChange, onParValueChange, …).

Edit 5: the members of three topics -- a parameter's mode, binding, custom
parameters -- come from TouchDesigner's own type files (td_stubs), one
compact chunk per (class, member) with Derivative's description and short
example; where the class digests already have that member, its text is
replaced, so no (class, method) appears twice. Each topic also gets one
authored python_pattern whose every API name is checked against those files.

Edit 12: two rules checked in TouchDesigner 2025.33070, as authored
python_pattern entries (binding to a menu parameter; a Script CHOP keeps its
data on its callbacks DAT).

Name-integrity: these chunks carry meta.class / meta.method / meta.name but NOT
python_class — a base-class token like ``CHOP_Class`` is not an operator
python_class, so setting it would register as an unresolved identity. With no
python_class and no operator name/family, ``bears_identity`` stays False.
"""
from __future__ import annotations

import yaml

import common as C
import opsnippets
import td_stubs

# ---------------------------------------------------------------------------
# Authored python_pattern entries (tracked code; the wording is ours).
# ``requires``: (class, member) names checked against TouchDesigner's type files
# at build time ("ParMode", value) against the values Par.mode lists. A name
# that is not there stops the build.
# ---------------------------------------------------------------------------
AUTHORED_PATTERNS: list[dict] = [
    {   # edit 5, topic "mode"
        "name": "par_mode_switch",
        "description": ("Switch a parameter between constant and expression mode. Setting "
                        ".expr puts it in expression mode, setting .val puts it in constant "
                        "mode; .mode reads or sets the mode as a ParMode value, .eval() "
                        "returns the value whatever the mode."),
        "code": ("p = op('geo1').par.tx\n"
                 "p.expr = 'absTime.frame'      # now ParMode.EXPRESSION\n"
                 "print(p.mode, p.eval())\n"
                 "p.val = 5                     # back to ParMode.CONSTANT\n"
                 "p.mode = ParMode.EXPRESSION   # or set the mode directly"),
        "requires": [("Par", "expr"), ("Par", "mode"), ("Par", "eval"), ("Par", "val"),
                     ("ParMode", "EXPRESSION"), ("ParMode", "CONSTANT")],
    },
    {   # edit 5, topic "bind"
        "name": "par_bind",
        "description": ("Bind a parameter to another parameter. bindExpr is an expression in "
                        "a string, not the object itself; bindMaster is the bound object, "
                        "bindReferences lists what binds to a parameter."),
        "code": ("p = op('base1').par.Size\n"
                 "p.bindExpr = \"op('geo1').par.tx\"   # note the quotes\n"
                 "p.mode = ParMode.BIND\n"
                 "print(p.bindMaster, op('geo1').par.tx.bindReferences)"),
        "requires": [("Par", "bindExpr"), ("Par", "mode"), ("Par", "bindMaster"),
                     ("Par", "bindReferences"), ("ParMode", "BIND")],
    },
    {   # edit 5, topic "custom"
        "name": "custom_parameters",
        "description": ("Add custom parameters to a component: appendCustomPage makes the "
                        "page, the page's append* functions add parameters (a name "
                        "is a capital letter, then lowercase letters and digits only: "
                        "Mysize, not MySize or My_size), and a menu's "
                        "entries are set on the parameter with menuNames and menuLabels."),
        "code": ("page = op('base1').appendCustomPage('Custom1')\n"
                 "page.appendFloat('Size')\n"
                 "page.appendMenu('Mode')\n"
                 "op('base1').par.Mode.menuNames = ['add', 'mult']\n"
                 "op('base1').par.Mode.menuLabels = ['Add', 'Multiply']"),
        "requires": [("COMP", "appendCustomPage"), ("Page", "appendFloat"),
                     ("Page", "appendMenu"), ("Par", "menuNames"), ("Par", "menuLabels")],
    },
    {   # edit 12, rule (a); checked in TouchDesigner 2025.33070
        "name": "bind_to_menu_parameter",
        "description": ("To follow a menu, bind to the menu parameter itself: the bound "
                        "value is the number of the chosen entry. Binding to "
                        ".par.Mode.menuIndex fails, because menuIndex is a plain number, not "
                        "a parameter; menuIndex is fine inside an expression."),
        "code": ("op('switch1').par.index.bindExpr = \"op('ctl').par.Mode\"\n"
                 "# not bindExpr = \"op('ctl').par.Mode.menuIndex\" (a plain number)\n"
                 "# or an expression instead; setting expr ends the binding:\n"
                 "# op('switch1').par.index.expr = \"op('ctl').par.Mode.menuIndex\""),
        "requires": [("Par", "bindExpr"), ("Par", "menuIndex"), ("Par", "expr")],
    },
    {   # edit 12, rule (b); checked in TouchDesigner 2025.33070
        "name": "script_chop_store_on_callbacks_dat",
        "description": ("Keep a Script CHOP's data on its callbacks DAT: inside the callbacks "
                        "'me' is the callbacks DAT, so me.store / me.fetch are safe. Storing "
                        "on the Script CHOP itself (scriptOp.store) makes it cook itself in "
                        "a loop."),
        "code": ("def onCook(scriptOp):\n"
                 "    n = me.fetch('count', 0) + 1\n"
                 "    me.store('count', n)      # on the callbacks DAT\n"
                 "    # never scriptOp.store(...): a cook loop"),
        "requires": [],
    },
]


def _td_root():
    return opsnippets.td_install_root()


def _stub_facts(pairs: dict[tuple[str, str], str], td_root) -> tuple[dict, list[dict], dict]:
    """(texts keyed by (class key, member), new rows' meta, members) for the
    three edit-5 topics. The class key is the digests' own spelling when they
    already have the member (``Par_Class``, ``COMP``), else ``<Class>_Class``."""
    members = td_stubs.load(td_root)
    picked = td_stubs.select(members)
    boiler = td_stubs.boilerplate_args(members, picked)
    texts: dict[tuple[str, str], str] = {}
    topics: dict[tuple[str, str], str] = {}
    for topic, cls, m in picked:
        key = next((k for k in (f"{cls}_Class", cls) if (k, m) in pairs), f"{cls}_Class")
        texts[(key, m)] = td_stubs.compact_text(key, m, members[cls][m], boiler)
        topics[(key, m)] = topic
    values = td_stubs.parmode_values(members["Par"])
    if not values:
        raise RuntimeError("Par.mode in TouchDesigner's type file lists no ParMode values")
    ex = td_stubs._split_doc(members["Par"]["mode"]["doc"])[2]
    texts[("ParMode", "values")] = (
        "ParMode.values — the modes a parameter can be in, read and set with Par.mode "
        "(and Par.defaultMode): " + ", ".join(f"ParMode.{v}" for v in values) + "."
        + (f"  Example: {ex[0].strip()}" if ex else ""))
    topics[("ParMode", "values")] = "mode"
    return texts, topics, members


def _check_authored(members: dict, yaml_names: set[str]) -> None:
    values = set(td_stubs.parmode_values(members["Par"]))
    for pat in AUTHORED_PATTERNS:
        if pat["name"] in yaml_names:
            raise RuntimeError(f"authored pattern '{pat['name']}' would duplicate a corpus pattern")
        for cls, m in pat["requires"]:
            ok = m in values if cls == "ParMode" else m in members.get(cls, {})
            if not ok:
                raise RuntimeError(f"authored pattern '{pat['name']}' uses {cls}.{m}, which "
                                   f"TouchDesigner's type files do not have")


def _load_class_methods() -> dict[tuple[str, str], str]:
    """Union of the two Haiku class digests, keyed by (Class, method)."""
    pairs: dict[tuple[str, str], str] = {}

    base = yaml.safe_load((C.HAIKU / "base_class_semantics.yaml").read_text(encoding="utf-8")) or {}
    for key, desc in base.items():
        if "." in key:
            cls, meth = key.split(".", 1)
            pairs[(cls, meth)] = desc

    cs = yaml.safe_load((C.HAIKU / "class_semantic_descriptions.yaml").read_text(encoding="utf-8")) or {}
    for cls, methods in cs.items():
        if not isinstance(methods, dict):
            continue
        for meth, desc in methods.items():
            pairs.setdefault((cls, meth), desc)
    return pairs


def build(idn: C.Identity, td_root=None) -> list[dict]:
    rows: list[dict] = []

    # --- class_method (digests, with the edit-5 members from TD's type files) ---
    pairs = _load_class_methods()
    stub_texts, topics, members = _stub_facts(pairs, td_root or _td_root())
    for (cls, meth) in sorted(set(pairs) | set(stub_texts)):
        meta = {"class": cls, "method": meth}
        if (cls, meth) in stub_texts:
            text = stub_texts[(cls, meth)]
            meta.update({"source": "td_type_file", "topic": topics[(cls, meth)]})
        else:
            d = " ".join(str(pairs[(cls, meth)] or "").split())
            text = f"{cls}.{meth} — {d}" if d else f"{cls}.{meth}"
        rows.append(C.make_row(
            f"pym:{C.slug(cls)}:{C.slug(meth)}", text, "class_method", C.STORE_PYTHON, meta))

    # --- python_pattern ---
    pp = yaml.safe_load((C.HAIKU / "python_patterns_semantics.yaml").read_text(encoding="utf-8")) or {}
    for nm, body in pp.items():
        desc = " ".join(str((body or {}).get("description") or "").split())
        code = str((body or {}).get("code") or "").strip()
        text = f"Python pattern '{nm}': {desc}"
        if code:
            text += f"  Code: {code}"
        rows.append(C.make_row(
            f"pyp:{C.slug(nm)}", text, "python_pattern", C.STORE_PYTHON,
            {"name": nm, "pattern": nm}))
    _check_authored(members, set(pp))
    for pat in AUTHORED_PATTERNS:
        nm = pat["name"]
        rows.append(C.make_row(
            f"pyp:{C.slug(nm)}", f"Python pattern '{nm}': {pat['description']}  Code: {pat['code']}",
            "python_pattern", C.STORE_PYTHON, {"name": nm, "pattern": nm, "source": "authored"}))

    # --- callback ---
    rows += callback_rows(
        yaml.safe_load((C.HAIKU / "python_callbacks_semantics.yaml").read_text(encoding="utf-8")) or {})
    return rows


# A callback description the corpus has wrong, replaced (seen on 2025.33550 alone).
CALLBACK_FIXES: dict[str, str] = {
    "onParValueChange":  # ticket 46 F25; it said "Fires when Extension parameter changes"
        "TouchDesigner does not call this on an extension by itself. Put a Parameter Execute "
        "DAT inside the component and have its onValueChange() call the extension's method.",
}


def callback_rows(cb: dict) -> list[dict]:
    """One row per callback of the corpus, with CALLBACK_FIXES applied."""
    unknown = sorted(set(CALLBACK_FIXES) - set(cb))
    if unknown:
        raise ValueError(f"CALLBACK_FIXES names callbacks the corpus does not hold: "
                         f"{', '.join(unknown)}")
    rows: list[dict] = []
    for nm, body in cb.items():
        desc = CALLBACK_FIXES.get(nm) or " ".join(str((body or {}).get("description") or "").split())
        sig = str((body or {}).get("signature") or "").strip()
        text = f"Callback {nm}{('('+sig+')') if sig and '(' not in sig else (' ' + sig if sig else '')}: {desc}"
        rows.append(C.make_row(
            f"pycb:{C.slug(nm)}", text, "callback", C.STORE_PYTHON,
            {"name": nm, "callback": nm}))

    return rows


def _stub_inputs() -> list:
    try:
        return td_stubs.input_paths(_td_root())
    except RuntimeError:
        return []


INPUTS = [
    C.HAIKU / "base_class_semantics.yaml",
    C.HAIKU / "class_semantic_descriptions.yaml",
    C.HAIKU / "python_patterns_semantics.yaml",
    C.HAIKU / "python_callbacks_semantics.yaml",
    *_stub_inputs(),
]
