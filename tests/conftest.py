"""Shared setup for the tests: import paths and copies of the fixture world

The fixture world is a few chunks copied from King's Valley, as stored (tests/fixtures/copy_chunks.py), plus one
player whose UUID and name were replaced. Tests that write get their own copy of it.
"""
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
FIXTURE_WORLD = os.path.join(FIXTURES, "world")
FIXTURE_PLAYER = "00000000-0000-0000-0000-000000000001"

sys.path.insert(0, os.path.join(ROOT, "utility_code"))
import lib_py3.common  # noqa: E402,F401 (puts quarry and brigadier on the path)


@pytest.fixture
def world_copy(tmp_path):
    """Path to a writable copy of the fixture world"""
    path = tmp_path / "world"
    shutil.copytree(FIXTURE_WORLD, path)
    return str(path)
