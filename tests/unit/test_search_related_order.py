"""The operators a search explains further are those of its best hits, every time.

hybrid_search adds graph details for three operators. They were taken from a set, so
which three changed from one server start to the next, and the operator of the very
best hit could be missing.
"""
from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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


SEEDS = ["1", "2", "3"]


def _search(seed: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONIOENCODING="utf-8")
    script = REPO / "MCP" / "server_core" / "search" / "unified_search.py"
    return subprocess.run([sys.executable, "-c", _SEARCH, str(REPO), str(script)],
                          env=env, capture_output=True, text=True, timeout=120)


@pytest.fixture(scope="module")
def searches():
    """A fresh Python for each seed, all three at the same time."""
    with ThreadPoolExecutor(len(SEEDS)) as pool:
        return {seed: pool.submit(_search, seed) for seed in SEEDS}


@pytest.mark.parametrize("seed", SEEDS)
def test_related_operators_are_those_of_the_best_hits(searches, seed):
    out = searches[seed].result()
    assert out.stdout.strip().splitlines()[-1:] == ["Noise TOP|Level TOP|Blur TOP"], out.stderr[-800:]
