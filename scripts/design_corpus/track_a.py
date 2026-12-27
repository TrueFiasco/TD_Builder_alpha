"""Track A's designs for the corpus, and Track A itself with its files kept out of the tree.

    py -3.11 scripts/design_corpus/track_a.py run <stage folder> [track_a_offline arguments]

``eval/build_gate/track_a_offline.py`` writes its working files under the main checkout.
``run`` points them at ``<stage folder>`` instead, so a before-and-after run of the gate
leaves the tree alone (``--all`` builds every operator; compare the two result files).
``collect.py --track-a`` uses ``designs`` to add what the gate would build to a corpus.

The ground truth (``params/``, ``tox_expanded/``) is found through git in the main
checkout. In a copy of the repository without ``.git`` (``git archive``) set
``TRACK_A_GT`` to that folder, or every record reads ``no_tox_capture``.
"""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _setup(repo: Path, stage: Path):
    for p in (repo, repo / "eval", repo / "eval" / "build_gate"):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    import gate_common as gc
    stage.mkdir(parents=True, exist_ok=True)
    gc.stage_dir = lambda: stage
    if os.environ.get("TRACK_A_GT"):
        gt = Path(os.environ["TRACK_A_GT"])
        gc.gt_dir = lambda: gt
    return gc


def designs(repo: Path, stage: Path):
    """(source, name, design) of every design ``track_a_offline --all`` builds, made the
    way its ``run_one`` makes them. Nothing is built."""
    gc = _setup(repo, stage)
    import track_a_offline as ta
    gc.ensure_paths()
    cmap = gc.CanonicalMap.build()
    cmap.save()
    for name in sorted(cmap.operators, key=lambda n: (cmap.operators[n]["family"], n)):
        rec = cmap.operators[name]
        feeds = ["extracted"]
        if rec["n_token"] and gc.norm_token(rec["builder_token"]) != gc.norm_token(rec["n_token"]):
            feeds.append("ntoken")
        for feed in feeds:
            type_in = rec["extracted_type"] if feed == "extracted" else rec["n_token"]
            design = {
                "operators": [{"name": "op0", "type": type_in, "family": rec["family"],
                               "parameters": ta.load_perturbed(rec["family"], rec["gt_name"])}],
                "connections": [], "project": "opnet"}
            if hasattr(ta, "made_up_as_raw"):       # not in a checkout before ticket 107
                ta.made_up_as_raw(design)
            yield f"track_a:{name}:{feed}", "opnet", design


def run(repo: Path, stage: Path, argv):
    _setup(repo, stage)
    import track_a_offline as ta
    sys.argv = ["track_a_offline.py"] + list(argv)
    ta.main()


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "run":
        sys.exit(__doc__)
    run(REPO, Path(sys.argv[2]).resolve(), sys.argv[3:])
