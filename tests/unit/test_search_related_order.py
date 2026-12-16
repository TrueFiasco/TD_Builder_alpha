"""The operators a search explains further are those of its best hits, every time.

hybrid_search adds graph details for three operators. They were taken from a set, so
which three changed from one server start to the next, and the operator of the very
best hit could be missing.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

_SEARCH = r"""
import sys
sys.path.insert(0, sys.argv[1])
import bootstrap
bootstrap.setup()
import importlib.util
spec = importlib.util.spec_from_file_location("unified_search", sys.argv[2])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
names = ["Noise TOP", "Level TOP", "Blur TOP", "Null TOP", "Noise TOP", "Ramp TOP", "Math CHOP"]
class Vector:
    def search(self, query, n): return [{"metadata": {"operator_name": n}, "text": ""} for n in names]
class Graph:
    def get_operator_info(self, name): return None
s = mod.UnifiedSearchAdapter.__new__(mod.UnifiedSearchAdapter)
s.vector_search, s.knowledge_graph, s.retrieval_stack = Vector(), Graph(), None
print("|".join(s._enhanced_search("q", 7, True, 1)["relationships"]))
"""


@pytest.mark.parametrize("seed", ["1", "2", "3"])
def test_related_operators_are_those_of_the_best_hits(seed):
    env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONIOENCODING="utf-8")
    script = REPO / "MCP" / "server_core" / "search" / "unified_search.py"
    out = subprocess.run([sys.executable, "-c", _SEARCH, str(REPO), str(script)],
                         env=env, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().splitlines()[-1:] == ["Noise TOP|Level TOP|Blur TOP"], out.stderr[-800:]
