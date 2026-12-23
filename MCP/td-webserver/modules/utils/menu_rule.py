"""The rule for one value of a menu parameter: accept it, write the menu's own word for it,
refuse it, or say nothing.

TouchDesigner takes a menu value as one of the menu's *words* ("hardlight"). A design often
holds something else: the *label* the screen shows ("Hard Light"), a position, a misspelt
word. ``judge`` corrects only what is certain. Everything else is refused, and the refusal
names the likely word instead of writing it: on real menus a guess wrote another entry than
the one meant ("interp" became "nointerp").

A menu is a mapping with the KB's field names: ``type``, ``menuNames`` (the words),
``menuLabels``, ``default``, ``former_words`` (old word -> current word), ``machine_menu``,
``keeps_any_word``, and ``records_disagree`` when the KB holds two different records.
``type`` and ``menuNames`` are enough, so a list read from TouchDesigner fits too.

Standard library only, and nothing from this repository: the webserver component holds a copy
of this file. Raise RULE_VERSION with every change to the rule or to a value below.
"""

import difflib
import json
import re
from typing import NamedTuple, Tuple

RULE_VERSION = 1

# The rollback, one switch per code: False turns that code's refusals into warnings, and the
# value is written as given.
REFUSE_NUMBER = True
REFUSE_WORD = True

CLOSE_CUTOFF = 0.7      # how alike a word must be to be named as the closest one
MIN_START = 3           # the shortest value, and word, that can "start alike"
MAX_WORDS = 12          # words of the menu printed in a message
MAX_CANDIDATES = 4      # likely words named in a message

# Menus TouchDesigner fills from the machine it runs on (its addresses, fonts, devices and
# ports), by parameter name: the KB build's list, kb_build/machine_menus.NAMES (a test
# compares the two). A KB record carries its own mark, so only a caller without the KB reads
# this: the webserver component, which judges with TouchDesigner's own list.
MACHINE_NAMES = frozenset({"localaddress", "targetaddress", "font", "typeface", "device", "port",
                           "serialport", "sensor", "camera", "sendername"})

NUMBER_CODE = "MENU_INDEX_NOT_TOKEN"    # a number where a word is needed
WORD_CODE = "INVALID_MENU_VALUE"        # a text that is no word of the menu

# What a verdict can be.
ACCEPT = "accept"
REPAIR = "repair"       # write ``word`` instead
REFUSE = "refuse"
WARN = "warn"           # a refusal whose switch is off: warn, and write the value as given
NOTHING = "nothing"     # no judgement: write the value as given

# Why. An accepted value:
LISTED = "a listed word"
OWN_DEFAULT = "the KB's own default"
# A repair; a message gives the reason in these words.
OLD_WORD = "an old word of this menu"
CASE = "case"
LABEL = "the label of that word"
LETTERS = "the same letters and digits"
POSITION = "position of the menu"
# A refusal, and how its likely words were found:
TWICE = "the menu lists a word twice"
FRACTION = "not a whole number"
OUTSIDE = "outside the list"
OTHER_ENTRY = "another entry carries the number"
STARTS = "starts alike"
CLOSEST = "closest word"
NO_WORD = "no likely word"
# No judgement:
NO_VALUE = "no text and no number"
UNKNOWN = "no such parameter in the KB"
DISAGREE = "two records disagree"
MACHINE = "filled from the machine"
ANY_WORD = "keeps any word"
UNTYPED = "type unknown"
NO_MENU = "not a menu"
NO_LIST = "a menu without a list"
NUMBERS = "a menu of numbers"
NOT_MEASURED = "the list was not compared with TouchDesigner"

_NUMERIC = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)")
_AXIS = re.compile(r"(pos|neg|[+-])?[xyzw]{1,4}|[xyzw](pos|neg|axis)|(pos|neg)[xyzw]axis")


class Verdict(NamedTuple):
    kind: str
    why: str
    word: str = ""                      # the word to write (a repair)
    code: str = ""                      # a refusal's code
    candidates: Tuple[str, ...] = ()    # the words a refusal names


def why_silent(menu) -> str:
    """Why the rule says nothing about any value of this parameter, or "" if it judges them."""
    if menu is None:
        return UNKNOWN
    if menu.get("records_disagree"):
        return DISAGREE
    if menu.get("machine_menu"):
        return MACHINE
    if menu.get("keeps_any_word"):
        return ANY_WORD
    if menu.get("type") in (None, "unknown"):
        return UNTYPED
    if menu["type"] != "menu":
        return NO_MENU
    if not menu.get("menuNames"):
        return NO_LIST
    if all(_NUMERIC.fullmatch(str(w).strip()) for w in menu["menuNames"]):
        return NUMBERS
    return ""


def judge(menu, value, measured=True) -> Verdict:
    """The verdict on a plain ``value`` (a text or a number; not an expression). The first step
    that applies decides. ``measured``: the list is known to be TouchDesigner's own. On any
    other list only what follows from the KB's own data is done, and nothing is refused."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return Verdict(NOTHING, NO_VALUE)
    silent = why_silent(menu)
    if silent:
        return Verdict(NOTHING, silent)
    words, labels = _lists(menu)
    text = _text(value)
    is_number = _is_number(value)
    twice = len(set(words)) < len(words)

    # 1. A listed word, letter for letter.
    if text in words:
        return Verdict(ACCEPT, LISTED)
    # 2. An old word, if this list has the current one.
    current = (menu.get("former_words") or {}).get(text)
    if not is_number and not twice and current in words:
        return Verdict(REPAIR, OLD_WORD, current)
    not_measured = Verdict(NOTHING, NOT_MEASURED)
    own_default = menu.get("default") is not None and text == _text(menu["default"])
    # 3. A menu that lists a word twice: nothing is repaired.
    if twice:
        if own_default:
            return Verdict(ACCEPT, OWN_DEFAULT)
        return _refusal(NUMBER_CODE if is_number else WORD_CODE, TWICE) if measured else not_measured
    folded = _fold(text)
    # 4. Case.
    if not is_number:
        same = {w for w in words if _fold(w) == folded}
        if len(same) == 1:
            return Verdict(REPAIR, CASE, same.pop())
    # 5. The KB's own default, which its list may lack.
    if own_default:
        return Verdict(ACCEPT, OWN_DEFAULT)
    # 6. One entry's whole label, which may be a number.
    same = {w for w, label in zip(words, labels) if label and _fold(label) == folded}
    if len(same) == 1:
        return Verdict(REPAIR, LABEL, same.pop())
    # 7. A number.
    if is_number:
        return _judge_position(words, labels, text) if measured else not_measured
    # 8. The same letters and digits as one entry's word or label.
    bare = _letters(text)
    same = {w for w, label in zip(words, labels) if bare and bare in (_letters(w), _letters(label))}
    if len(same) == 1:
        return Verdict(REPAIR, LETTERS, same.pop())
    # 9. No word of this menu.
    return _refusal(WORD_CODE, *_likely(words, folded)) if measured else not_measured


def _judge_position(words, labels, text) -> Verdict:
    """A number is a position, unless the menu itself speaks of that number elsewhere."""
    k = _whole(text)
    if k is None:
        return _refusal(NUMBER_CODE, FRACTION)
    carriers = _carriers(words, labels, k)
    if not 0 <= k < len(words):
        return _refusal(NUMBER_CODE, OUTSIDE, carriers if len(carriers) == 1 else ())
    if carriers and words[k] not in carriers:
        return _refusal(NUMBER_CODE, OTHER_ENTRY, (words[k],) + carriers[:MAX_CANDIDATES - 1])
    return Verdict(REPAIR, POSITION, words[k])


def _refusal(code, why, candidates=()) -> Verdict:
    refuses = REFUSE_NUMBER if code == NUMBER_CODE else REFUSE_WORD
    return Verdict(REFUSE if refuses else WARN, why, "", code, tuple(candidates))


def _likely(words, folded):
    """(how, the words probably meant), for the message only."""
    if len(folded) >= MIN_START:
        alike = sorted({w for w in words if len(w) >= MIN_START
                        and (_fold(w).startswith(folded) or folded.startswith(_fold(w)))})
        if alike:
            return STARTS, alike
    if not _letters_only_move(words):
        by_fold = {}
        for w in words:
            by_fold.setdefault(_fold(w), w)
        close = difflib.get_close_matches(folded, list(by_fold), n=2, cutoff=CLOSE_CUTOFF)
        if close:
            return CLOSEST, [by_fold[c] for c in close]
    return NO_WORD, ()


def _letters_only_move(words) -> bool:
    """An order menu ("xyz", "zyx") or an axis menu ("posx", "negz"): two of its words are
    alike and mean different things, so likeness says nothing."""
    folded = [_fold(w) for w in words]
    if len(folded) < 2:
        return False
    order = (len(set(folded)) == len(folded) and len(folded[0]) > 1
             and len({"".join(sorted(w)) for w in folded}) == 1)
    return order or all(_AXIS.fullmatch(w) for w in folded)


def _lists(menu):
    """(words, labels), of one length; labels that do not match the words are left out. A word
    is kept to the letter (Boolean SOP lists one that ends in a tab), a label is not."""
    words = [str(w) for w in menu["menuNames"]]
    labels = [str(label).strip() for label in menu.get("menuLabels") or ()]
    return words, labels if len(labels) == len(words) else [""] * len(words)


def _text(value) -> str:
    """The value as a list would hold it: a whole number has no decimal point."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def _is_number(value) -> bool:
    """A number, or a text of digits: the caller meant the number."""
    return not isinstance(value, str) or value.strip().isdecimal()


def _whole(text):
    """The whole number ``text`` spells, or None (also for more digits than Python reads)."""
    try:
        return int(text)
    except ValueError:
        return None


def _fold(text) -> str:
    return str(text).casefold().strip()


def _letters(text) -> str:
    return "".join(c for c in str(text).casefold() if c.isalnum())


def _carriers(words, labels, k):
    """The words of the entries that hold ``k`` as a whole run of digits, in the word or in the
    label: "aa4" and "4x" carry 4, "aa16" carries neither 1 nor 6."""
    return tuple(w for w, label in zip(words, labels)
                 if any(int(run) == k for run in re.findall(r"\d+", f"{w} {label}")))


# --- the sentences ------------------------------------------------------------------
def refusal_message(verdict, menu, value, *, node, operator, param, build) -> str:
    """The whole refusal, for a reader who has only this text. ``operator`` is the name the KB
    or TouchDesigner shows ("Render TOP"), ``build`` the TouchDesigner build the list is from;
    "099.2025.33550" is printed as people know it, 2025.33550."""
    words, labels = _lists(menu)
    build = re.sub(r"^\d+\.(\d+\.\d+)$", r"\1", str(build))
    label_of = {}
    for w, label in zip(words, labels):
        label_of.setdefault(w, label)

    def entry(word, label=None):
        label = label_of[word] if label is None else label
        return f"{word} ({label})" if label else word

    if verdict.code == NUMBER_CODE:
        number = _text(value).strip()
        text = (f"{node} ({operator}): '{param}' is a menu and takes one of its words, not the "
                f"number {number}. {_why_not_that_number(verdict, words, labels, number, entry)} "
                f"Its words in TouchDesigner {build}: ")
    else:
        text = (f"{node} ({operator}): '{param}' has no word {value!r} in TouchDesigner {build}. "
                f"{_hint(verdict, words, param, entry)}Its words: ")
    text += ", ".join(map(entry, words[:MAX_WORDS], labels))
    if len(words) > MAX_WORDS:
        text += (f" ({MAX_WORDS} of {len(words)}; all of them: "
                 f'get_parameter_detail(operator="{operator}", parameter="{param}"))')
    raw = json.dumps({"raw": value}, ensure_ascii=False)
    return (f"{text}. Only if TouchDesigner really takes this value here, for example on another "
            f"build or in a list a device fills: {raw}.")


def _hint(verdict, words, param, entry) -> str:
    named = [entry(w) for w in verdict.candidates[:MAX_CANDIDATES]]
    if len(named) == 1:
        return f"Likely meant: {named[0]}; if so, write {to_paste(verdict, param)}. "
    if named:
        more = len(verdict.candidates) - len(named)
        return f"Likely one of: {', '.join(named)}{f' and {more} more' if more else ''}. "
    if verdict.why == NO_WORD and _letters_only_move(words):
        return ("This menu's words differ only in the order of their letters, so no closest word "
                "is named. ")
    return ""


def _why_not_that_number(verdict, words, labels, number, entry) -> str:
    if verdict.why == TWICE:
        return "This menu lists a word twice, so a position names no single word."
    if verdict.why == FRACTION:
        return "It is not a whole number."
    named = [entry(w) for w in verdict.candidates]
    if verdict.why == OUTSIDE:
        have = (f"{len(words)} words, positions 0 to {len(words) - 1}" if len(words) > 1
                else "1 word, position 0")
        return f"The menu has {have}." + "".join(f" {n} carries the number {number}." for n in named)
    here, *others = named
    more = len(_carriers(words, labels, int(number))) - len(others)
    if more:
        others.append(f"{more} more")
    carriers = " and ".join(filter(None, [", ".join(others[:-1]), others[-1]]))
    return (f"Position {number} of this menu is {here}, and {carriers} "
            f"{'carry' if len(others) > 1 else 'carries'} the number {number}; write the word "
            f"you mean.")


def to_paste(verdict, param) -> str:
    """The piece of a design that says the word meant, or "" when no single word is."""
    words = (verdict.word,) if verdict.word else verdict.candidates
    return f"{json.dumps(param)}: {json.dumps(words[0], ensure_ascii=False)}" if len(words) == 1 else ""


def repair_reason(verdict, value) -> str:
    if verdict.why == POSITION:
        return f"position {_whole(_text(value))} of the menu; write the word"
    return verdict.why


def repair_line(verdict, value, *, node, param) -> str:
    """What a build says about a value it wrote as another word."""
    shown = repr(value) if isinstance(value, str) else _text(value)
    return (f"{node}: {param} value {shown} written as {verdict.word!r} "
            f"({repair_reason(verdict, value)})")


def share_checked(checked, total) -> str:
    """The last sentence of a refused build: a check that sounds complete would mislead."""
    return (f"Checked {checked} of the {total} parameters this design sets; the others are not "
            f"menus with a known word list. Nothing was written.")
