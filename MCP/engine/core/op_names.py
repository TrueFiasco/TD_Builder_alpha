"""The names TouchDesigner takes for an operator: the one rule (ticket 209).

Letters A to Z, digits and underscores, in any order. Measured with 2025.33550:
``create()`` refuses every name that ``tdu.legalName`` changes (a space, ``-``, ``.``,
``#``, a letter outside ASCII) and a name with a ``/``; ``1noise`` and ``Noise1`` are taken.
Its ``toecollapse`` leaves out the file of an operator with a space or a letter outside
ASCII in its name, and every file listed after it.

Two names in one place that differ only in upper and lower case (``a`` beside ``A``) are one
file on Windows, so the second takes the first's place in the working folder (ticket 240).

Who asks: ``design_parts.settle`` for every node of a design (so td_validate and both builds
refuse it in one sentence), ``validation/td_rules_validator`` for a parsed network, and the
.tox build for the component it names after the project. The JSON schema of td_validate
gives ``PATTERN`` for an operator's name, and a test holds the two together.
"""
import re
from typing import Dict, Iterable, List

_TAKEN = "A-Za-z0-9_"
PATTERN = f"^[{_TAKEN}]+$"        # unified_v2.schema.json, "name" of an operator
_NOT_TAKEN = re.compile(f"[^{_TAKEN}]")


def is_legal(name) -> bool:
    return bool(str(name)) and not _NOT_TAKEN.search(str(name))


def legal_name(name) -> str:
    """``name`` with an underscore for every character TouchDesigner does not take: what its
    own ``tdu.validName`` is documented to give (``'a#bc def'`` -> ``'a_bc_def'``)."""
    return _NOT_TAKEN.sub("_", str(name))


def free_name(name, taken) -> str:
    """The legal form of ``name``, with a number behind it when ``taken`` (names in lower
    case) holds it: two names that differ only in upper and lower case are one file on
    Windows."""
    legal, number = legal_name(name), 0
    free = legal
    while free.lower() in taken:
        number += 1
        free = f"{legal}{number}"
    return free


def problem(name, where: str = "", better: str = None) -> "str | None":
    """The sentence for a name TouchDesigner does not take, or None for one it takes.
    ``where`` is the place the design lists the node in, ``better`` a name that works
    (``legal_name`` when left out)."""
    found = list(dict.fromkeys(_NOT_TAKEN.findall(str(name))))
    if not found:       # an empty name has a sentence of its own (design_parts.no_name)
        return None
    shown = ["spaces" if c == " " else repr(c) for c in found[:5]]
    said = " or ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)
    return (f"Operator name '{name}' cannot contain {said}{f' ({where})' if where else ''}. "
            f"TouchDesigner takes the letters A to Z, digits and underscores. Name it "
            f"'{better or legal_name(name)}', also in the wires and expressions that name it.")


def case_twins(first, second, inside: str = "", also: Iterable[str] = ()) -> str:
    """The sentence for names of one place that differ only in upper and lower case.
    ``inside`` is the place as a path (``""`` for the top level)."""
    names = [f"'{n}'" for n in (first, second, *also)]
    listed = f"{', '.join(names[:-1])} and {names[-1]}"
    where = f"inside '{inside}'" if inside else "at the top level"
    rename = "one of the two" if len(names) == 2 else "all but one of them"
    return (f"{listed} {where} differ only in upper and lower case, which is one file on "
            f"Windows: one would be written over the other. Rename {rename}, also in the wires "
            f"and expressions that name it.")


def case_twin_problems(places: Dict[tuple, Iterable[str]]) -> List[str]:
    """One ``case_twins`` sentence for each name that ``places`` ({scope: the names there,
    in the order the design lists them}) holds in more than one spelling. Names in different places may differ
    in case only; the same spelling twice has a sentence of its own."""
    out: List[str] = []
    for scope, names in places.items():
        spellings: Dict[str, list] = {}
        for name in names:
            seen = spellings.setdefault(str(name).lower(), [])
            if name not in seen:
                seen.append(name)
        out.extend(case_twins(*found[:2], "/".join(scope), also=found[2:])
                   for found in spellings.values() if len(found) > 1)
    return out
