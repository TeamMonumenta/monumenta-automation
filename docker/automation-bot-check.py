"""Run at the end of the automation bot image build, under both python3 and pypy3

Fails the build if a package doesn't import, the code doesn't compile, or pypy isn't the expected version.
"""
import importlib
import pathlib
import platform
import sys

MODULES = ["aiohttp", "bitstring", "discord", "feedparser", "git", "kubernetes", "mutf8",
           "numpy", "pika", "pytest", "redis", "requests", "yaml",
           # Standard library modules that need system libraries, which pypy's build doesn't bring along
           "bz2", "ctypes", "curses", "lzma", "pyexpat", "readline", "sqlite3", "ssl",
           # Our own code, which also needs quarry and its brigadier.py submodule. These are what
           # automation_bot_instance imports; it can't be imported itself, since it reads the bot's config.
           "automation_bot_lib", "lib_py3.common", "lib_py3.lib_k8s", "lib_py3.lib_sockets", "lib_py3.lockout",
           "lib_py3.raffle", "lib_py3.redis_scoreboard", "lib_py3.shard_health", "lib_py3.shard_status", "lib_py3.zfs_snapshot_manager",
           "minecraft.world"]
CODE_DIRS = ["discord_bots/automation_bot", "quarry/quarry", "utility_code"]

sys.path[:0] = ["utility_code", "discord_bots/automation_bot"]

failed = []

if platform.python_implementation() == "PyPy" and sys.pypy_version_info[:2] != (7, 3):
    failed.append(f"expected PyPy 7.3, found {sys.pypy_version_info}")

for name in MODULES:
    try:
        importlib.import_module(name)
    except Exception as e:
        failed.append(f"import {name}: {e!r}")

for code_dir in CODE_DIRS:
    for path in pathlib.Path(code_dir).rglob("*.py"):
        if "deprecated" in path.parts:
            continue
        try:
            compile(path.read_text(encoding="utf8"), str(path), "exec")
        except SyntaxError as e:
            failed.append(f"compile {path}: {e}")

print(f"{platform.python_implementation()} {platform.python_version()}: "
      f"{len(MODULES)} modules, {len(failed)} problems")
for problem in failed:
    print("  " + problem)
sys.exit(1 if failed else 0)
