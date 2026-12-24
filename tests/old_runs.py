"""The temp folders of old runs are deleted four at a time (ticket 178).

pytest keeps the temp folders of the last three runs and deletes older ones when it ends, one
file after the other. Where a virus scanner looks on, that takes 1.4 ms a file: 60 s for a run
of the lane without the KB. A later run waits for it, however small it is, and pytest's own
time does not show it. Most of it is waiting: four folders at a time take 0.3 ms a file, 12 s.

A folder with a lock belongs to a run that still goes, or was killed. It is not touched here;
pytest deletes it when the lock is three days old.
"""
from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial

import pytest
from _pytest import pathlib as own


def four_at_a_time(delete):
    """``delete``, pytest's own function, with less left to do."""
    def delete_run(folder):
        with suppress(Exception), ThreadPoolExecutor(4) as pool:
            # rmtree refuses a link and never follows one; ``delete`` would follow a link given
            # to it, so it gets the folder of the run alone, and with it what rmtree left.
            list(pool.map(partial(shutil.rmtree, ignore_errors=True), folder.iterdir()))
        delete(folder)
    return delete_run


def pytest_unconfigure(config):
    """pytest does this itself on the way out of Python, where no thread starts any more, and
    now finds nothing left. The run has its result by now: a fault here changes nothing."""
    with suppress(Exception), pytest.MonkeyPatch.context() as m:
        factory = config._tmp_path_factory
        run = factory._basetemp
        if run is None or factory._given_basetemp is not None:      # no folder, or --basetemp
            return
        m.setattr(own, "rm_rf", four_at_a_time(own.rm_rf))
        no_lock_is_old_enough = 0
        own.cleanup_numbered_dir(run.parent, "pytest-", factory._retention_count,
                                 no_lock_is_old_enough)
