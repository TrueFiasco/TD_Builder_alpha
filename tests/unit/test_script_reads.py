"""Which scripts only read, by their text (ticket 195, MCP API 1.26.0).

``utils/script_reads.py`` decides whether a script counts as unsaved work when TouchDesigner
shows nothing of it. Reading in an unusual way may count as a change; a change may not count
as reading, or a quit throws it away without a word.

HERMETIC: standard library only.
"""
from __future__ import annotations

import ast
import os
import sys

import pytest
from live_fakes import MODULES_DIR

if MODULES_DIR not in sys.path:
    sys.path.insert(0, MODULES_DIR)
from utils import script_reads  # noqa: E402

READS = [
    "",
    "op('/p').path",
    "td.op('/p').par.tx.eval()",
    "result = [o.name for o in op('/p').findChildren(key=lambda o: o.isTOP)]",
    "result = op('/p/t')[0, 0].val",
    "t = op('/p/t')\nresult = [[c.val for c in r] for r in t.rows()]",
    "import json, os.path\nresult = json.dumps({'a': os.path.join(project.folder, 'x')}, indent=1)",
    "import math as m\nresult = m.sin(1)",
    "out = {}\nout['a'] = out['b'] = 1\nout.update(c=2)\ndel out['a']",
    "a, b = [], {}\na.append(1)\nb.setdefault('x', 1)",
    "text = ''\ntext += op('/p').name\nprint(text.replace('a', 'b'))",
    "from td import op\nresult = op('/p').warnings()",
    "class A:\n    x = 1\nresult = A().x",
    "def f(o):\n    return o.numChans\nsorted(op('/p').children, key=f)",
    "try:\n    op('/p').path\nexcept Exception as e:\n    print(e)",
    "x = 1 if op('/p') else 2\nwhile x < 5:\n    x += 1",
]
CHANGES = [
    "n.par.tx = 1", "n.par.tx.val = 1", "n.par['tx'] = 1", "n.nodeX += 1", "n.tags.add('x')",
    "del n.storage['a']", "(a, n.nodeX) = 1, 2", "for n.nodeX in range(3): pass", "n.par.reset.pulse()",
    "n.inputConnectors[0].connect(m)", "n.store('a', 1)", "n.fetch('a', 1)", "n.clear()",
    "op('/t')[0, 0] = 1", "t = op('/t')\nt[0, 0] = 1", "t = op('/t')\nt.clear()", "ui.undo.undo()",
    "x = []\nx = n.storage\nx.append(1)", "x = [n.storage]\nx[0]['a'] = 1",
    "for s in [n.storage]:\n    s['a'] = 1", "a, b = [], n.storage\nb['a'] = 1",
    "a, b = pair\na.append(1)", "x = [] if c else n.storage\nx.append(1)", "x = n.storage\nx += [1]",
    "def f(s):\n    s['a'] = 1", "def f(s):\n    s.append(1)", "with n.storage as s:\n    s['a'] = 1",
    "exec('n.nodeX = 1')", "eval('n.destroy()')", "run('n.destroy()', delayFrames=1)", "place(n, 1, 2)",
    "getattr(n, 'destroy')()", "list(map(n.par.a.pulse, [1]))", "list(iter(n.destroy, 1))",
    "sorted([1], key=n.destroy)", "k = n.destroy\nsorted([1], key=k)", "max([1], key=n.destroy)",
    "import json\njson.dumps(n, default=n.destroy)", "import json\njson.loads('{}', object_hook=n.store)",
    "x = [3]\nx.sort(key=n.destroy)", "f = lambda: n.destroy()", "len = n.destroy\nlen()",
    "@n.store\ndef f():\n    pass", "class A:\n    n.destroy()", "from helpers import *\nprint('a')",
    "import my_dat\nmy_dat.get()", "from my_dat import get\nget()", "mod.my_dat.get()",
    "n.ext.Clock.get()", "op('/p').module.count()", "n.mod.x.items()", "iop.Clock.get()",
    "import td\ntd.run('x')", "import os\nos.remove('x')", "n.eval().destroy()",
    "(o.destroy() for o in n.children)", "print(n.destroy())", "f'{n.destroy()}'",
    "async def f():\n    await n", "project.modified.append('x')", "x = n.par\nx.tx = 1",
    "if n.destroy():\n    pass", "while n.cook():\n    pass", "assert n.destroy()", "n.x: int = 5",
]


@pytest.mark.parametrize("script", READS)
def test_a_script_that_only_reads(script):
    assert script_reads.only_reads(ast.parse(script))


@pytest.mark.parametrize("script", CHANGES)
def test_a_script_that_may_change_something(script):
    assert not script_reads.only_reads(ast.parse(script))


def test_the_line_of_the_first_change_is_told():
    tree = ast.parse("a = op('/p')\n\nif a:\n    a.nodeX = 1\na.destroy()")
    assert script_reads.Reader(tree).first_change() == 4


# --- while it runs: a save takes back what came before it, and nothing else ---------------

class Thing:
    def __init__(self):
        self.storage, self.children, self.nodeX = {}, [], 0

    def step(self, *_):
        self.nodeX += 1
        return self.nodeX < 3

    def destroy(self, *_):
        self.nodeX += 1


AFTER_A_SAVE = {
    # script: whether something may have changed since the last save
    "n.step()\nproject.save(1)": False,
    "project.save(1)\nn.step()": True,
    "project.save(n.step())": False,
    "x = [n.step(), project.save(1)]": True,             # not told apart
    "while n.step():\n    project.save(1)": True,
    "for n.nodeX in range(3):\n    project.save(1)": True,
    "for o in (n.step() for _ in range(3)):\n    project.save(1)": True,
    "g = (n.step() for _ in range(3))\nproject.save(1)\nlist(g)": True,
    "f = lambda: n.step()\nproject.save(1)\nf()": True,
    "f = lambda: n.step()\nf()\nproject.save(1)": False,
    "def f():\n    n.step()\nproject.save(1)\nf()": True,
    "def f():\n    n.step()\nf()\nproject.save(1)": False,
    "def f():\n    project.save(1)\nn.step()\nf()": False,
    "def f():\n    project.save(1)\nx = [f(), n.step()]": True,
    "def f():\n    yield n.step()\ng = f()\nproject.save(1)\nnext(g)": True,
    "if False:\n    n.step()\nproject.save(1)\nif False:\n    n.step()": False,
    "try:\n    project.save(1)\nfinally:\n    n.step()": True,
    "for _ in range(2):\n    n.step()\n    project.save(1)": False,
    "for _ in range(2):\n    project.save(1)\n    n.step()": True,
    "sorted([1], key=n.step)\nproject.save(1)\nprint(n.nodeX)": False,
}


@pytest.mark.parametrize("script, changed", AFTER_A_SAVE.items(), ids=AFTER_A_SAVE)
def test_what_is_told_while_it_runs(script, changed):
    from utils import unsaved_work

    def is_save(node):
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "save")

    gate = unsaved_work.Gate(None, False, lambda: None, lambda: 0)

    class Project:
        def save(self, *_):
            gate.saved()

    tree = ast.parse(script)
    unsaved_work.follow(tree, is_save)
    exec(compile(tree, "s", "exec"),
         {"n": Thing(), "project": Project(), unsaved_work.GATE: gate})
    assert gate.nothing_since_a_save() is not changed


@pytest.mark.parametrize("script", [s for s in READS if s] + CHANGES)
def test_a_marked_script_can_be_compiled_and_keeps_its_last_line(script):
    from utils import unsaved_work
    tree = ast.parse(script + "\nproject.quit")
    last = tree.body[-1]
    unsaved_work.follow(tree, lambda node: False)
    compile(tree, "s", "exec")
    assert tree.body[-1] is last
