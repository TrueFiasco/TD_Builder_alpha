"""The names TouchDesigner takes for an operator: the one rule (ticket 209).

Letters A to Z, digits and underscores, in any order. Measured with 2025.33550:
``create()`` refuses every name that ``tdu.legalName`` changes (a space, ``-``, ``.``,
``#``, a letter outside ASCII) and a name with a ``/``; ``1noise`` and ``Noise1`` are taken.
Its ``toecollapse`` leaves out the file of an operator with a space or a letter outside
ASCII in its name, and every file listed after it.

Who asks: ``design_parts.settle`` for every node of a design (so td_validate and both builds
refuse it in one sentence), ``validation/td_rules_validator`` for a parsed network, and the
.tox build for the component it names after the project. The JSON schema of td_validate
gives ``PATTERN`` for an operator's name, and a test holds the two together.
"""
import re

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


def path_parts(name):
    """(components, operator) of a name that is a path down into components: legal names
    with a ``/`` between, ``'geo1/sphere1'`` -> ``(('geo1',), 'sphere1')``, ``'a/b/n'`` ->
    ``(('a', 'b'), 'n')``. None for any other name."""
    parts = str(name).split("/")
    return (tuple(parts[:-1]), parts[-1]) if len(parts) > 1 and all(map(is_legal, parts)) \
        else None


def path_problem(name, where: str = "", parent_form: bool = False) -> str:
    """The sentence for a name that reads as a path into a component of the design: the
    operator goes where that component's other operators are given (ticket 251). An
    underscore would put it beside the component, which then stays empty.
    ``parent_form``: the component's operators name it with ``"parent"`` (a component of
    the top level); a list inside it would then be the second form, which is refused."""
    comps, op = path_parts(name)
    comp, last = "/".join(comps), comps[-1]
    inside = "".join(f" inside '{c}'" for c in reversed(comps[:-1]))
    fix = (f"Give it \"name\": \"{op}\" and \"parent\": \"{last}\", as the other operators of "
           f"'{last}' have it" if parent_form else
           f"List it as '{op}' under \"operators\" of '{last}'{inside}")
    return (f"Operator name '{name}' cannot contain '/'{f' ({where})' if where else ''}: it "
            f"reads as the path of '{op}' inside component '{comp}' of the design. {fix}; "
            f"a wire may still name it '{name}'.")
