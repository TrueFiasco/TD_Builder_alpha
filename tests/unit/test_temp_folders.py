"""A test's temp folder costs the same however many tests ran before it (ticket 178).

pytest's own ``tmp_path`` reads the folder of all test folders for each new one, to find a
free number. The fixture in tests/conftest.py counts instead.
"""
from __future__ import annotations

import os


def test_a_new_folder_is_made_without_reading_the_others(request, monkeypatch, tmp_path_factory):
    all_folders = tmp_path_factory.getbasetemp()

    def refuse(*_a, **_k):
        raise AssertionError("the folder of all test folders was read")

    with monkeypatch.context() as m:
        m.setattr(os, "scandir", refuse)
        m.setattr(os, "listdir", refuse)
        folder = request.getfixturevalue("tmp_path")
    assert folder.parent == all_folders and folder.is_dir()
    assert list(folder.iterdir()) == []
