"""Every Python file in the tools and the automation bot at least parses

Most scripts do their work when run, so they can't be imported here; parsing them still catches a bad merge or
a stray edit in a script that nothing else tests.
"""
import os
import warnings

from conftest import ROOT

FOLDERS = ["utility_code", os.path.join("discord_bots", "automation_bot")]


def python_files():
    for folder in FOLDERS:
        for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, folder)):
            dirnames[:] = [name for name in dirnames if name != "__pycache__"]
            for filename in filenames:
                if filename.endswith(".py"):
                    yield os.path.join(dirpath, filename)


def test_python_files_parse():
    failures = []
    count = 0
    for path in python_files():
        count += 1
        with open(path, "rb") as fp:
            source = fp.read()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # old escape sequences in regexes aren't what this is for
                compile(source, path, "exec")
        except SyntaxError as ex:
            failures.append(f"{os.path.relpath(path, ROOT)}:{ex.lineno}: {ex.msg}")
    assert count > 50
    assert failures == []
