#!/usr/bin/env pypy3

"""Checks that world replacements write back every chunk they change

replace_items.py, weekly_update.py and replace_mobs.py write back only the chunks where something reported a change,
so a change that isn't reported is made in memory and then lost. This runs each of them on every region file of the
given worlds twice, on two copies made in the scratch folder: once with --save-all-chunks, which writes back every
chunk, and once as usual. A chunk that differs between the two was changed but not saved, and is listed with the first
place it differs. The worlds themselves are only read.

The scratch folder holds two copies of one region file per process at a time, and is required so that the copies
don't end up somewhere that is snapshotted or backed up. Exits with status 1 if any change wasn't saved.
"""

import argparse
import contextlib
import gzip
import math
import multiprocessing
import os
import shutil
import sys
import tempfile
import time
import traceback
import zlib

from lib_py3.common import eprint
from quarry.types import nbt
from minecraft.region import BaseRegion, EntitiesRegion, Region
from minecraft.world import World

import replace_items
import replace_mobs
import weekly_update

INF = math.inf
PASSES = ("replace_items", "weekly_update", "replace_mobs")
REGION_TYPES = {region_type.__name__: region_type for region_type in (Region, EntitiesRegion)}

# Set before the worker processes start, which inherit them
_managers = {}
_scratch = None


def first_difference(a, b, path=""):
    """Describes the first place two tags differ, in key order, or returns None if they don't"""
    if type(a) is not type(b):
        return f"{path} ({type(a).__name__} became {type(b).__name__})"
    if isinstance(a, nbt.TagCompound):
        if list(a.value) != list(b.value):
            return f"{path} (keys {list(a.value)} became {list(b.value)})"
        for key in a.value:
            found = first_difference(a.value[key], b.value[key], f"{path}.{key}" if path else key)
            if found:
                return found
        return None
    if isinstance(a, nbt.TagList):
        if len(a.value) != len(b.value):
            return f"{path} (length {len(a.value)} became {len(b.value)})"
        for i, (x, y) in enumerate(zip(a.value, b.value)):
            found = first_difference(x, y, f"{path}[{i}]")
            if found:
                return found
        return None
    if a.to_bytes() != b.to_bytes():
        return f"{path} ({str(a)[:100]} became {str(b)[:100]})"
    return None


@contextlib.contextmanager
def recording_saves():
    """Collects the coordinates of every chunk save_chunk writes while active"""
    saved = set()
    original = BaseRegion.save_chunk

    def save_chunk(region, chunk, cx=None, cz=None):
        saved.add((chunk.cx if cx is None else cx, chunk.cz if cz is None else cz))
        return original(region, chunk, cx, cz)

    BaseRegion.save_chunk = save_chunk
    try:
        yield saved
    finally:
        BaseRegion.save_chunk = original


def run_pass(pass_name, world_path, rx, rz, region_type, save_all):
    """Runs one script's process_region on one region file of world_path"""
    if pass_name == "weekly_update":
        weekly_update.process_init(_managers["items"], save_all=save_all)
        weekly_update.process_region({"world_path": world_path, "rx": rx, "rz": rz,
                                      "region_folder_name": region_type.folder_name()})
        return
    region = World(world_path).get_region(rx, rz, region_type=region_type)
    if pass_name == "replace_items":
        replace_items.process_init(_managers["items"], False, -INF, -INF, -INF, INF, INF, INF, save_all=save_all)
        replace_items.process_region(region)
    else:
        replace_mobs.process_init(_managers["mobs"], False, False, -INF, -INF, -INF, INF, INF, INF, save_all=save_all)
        replace_mobs.process_region(region)


def stored_chunks(path, rx, rz):
    """The decompressed bytes of every chunk in a region file, by chunk coordinates, without parsing them

    Comparing these is much faster than loading the chunks. Quarry writes a chunk it loaded back as the same bytes,
    so a chunk saved without changing still compares equal.
    """
    chunks = {}
    with open(path, "rb") as fd:
        header = fd.read(4096)
        for index in range(1024):
            entry = int.from_bytes(header[4 * index:4 * index + 4], "big")
            offset, sectors = entry >> 8, entry & 0xff
            if offset == 0:
                continue
            local_x, local_z = index % 32, index // 32
            fd.seek(4096 * offset)
            data = fd.read(4096 * sectors)
            length = int.from_bytes(data[0:4], "big")
            compression = data[4]
            if compression & 0x80:
                # Oversized chunk, stored in a file of its own beside the region file
                mcc = os.path.join(os.path.dirname(path), f"c.{32 * rx + local_x}.{32 * rz + local_z}.mcc")
                with open(mcc, "rb") as mcc_fd:
                    payload = mcc_fd.read()
            else:
                payload = data[5:4 + length] if compression & 0x7f == 3 else data[5:]
            compression &= 0x7f
            if compression == 1:
                payload = gzip.decompress(payload)
            elif compression == 2:
                payload = zlib.decompressobj().decompress(payload)
            elif compression != 3:
                raise ValueError(f"chunk {local_x},{local_z} of {path} has unknown compression {compression}")
            chunks[(32 * rx + local_x, 32 * rz + local_z)] = payload
    return chunks


def same_chunk(a, b):
    """Whether two chunks' stored bytes hold the same NBT, parsing them only if the bytes differ"""
    return a == b or nbt.TagRoot.from_bytes(a).to_bytes() == nbt.TagRoot.from_bytes(b).to_bytes()


def check_region(task):
    """Checks one pass on one region file; returns a dict of what was found"""
    pass_name, world_path, world_name, rx, rz, region_type_name = task
    region_type = REGION_TYPES[region_type_name]
    file_name = f"r.{rx}.{rz}.mca"
    source = os.path.join(world_path, region_type.folder_name(), file_name)
    result = {"pass": pass_name, "world": world_name, "region": f"{region_type.folder_name()}/{file_name}",
              "chunks": 0, "changed": 0, "saved": 0, "saved_unchanged": 0, "missed_by_save_all": 0,
              "unsaved": [], "error": None}

    # Oversized chunks of this region file, each in a file of its own beside it
    source_folder = os.path.dirname(source)
    oversized = []
    for name in os.listdir(source_folder):
        parts = name.split(".")
        if len(parts) == 4 and parts[0] == "c" and parts[3] == "mcc" and (int(parts[1]) >> 5, int(parts[2]) >> 5) == (rx, rz):
            oversized.append(name)

    work = tempfile.mkdtemp(dir=_scratch)
    try:
        saved = {}
        for side, save_all in (("all", True), ("changed", False)):
            side_world = os.path.join(work, side)
            os.makedirs(os.path.join(side_world, region_type.folder_name()))
            for name in [file_name] + oversized:
                shutil.copyfile(os.path.join(source_folder, name), os.path.join(side_world, region_type.folder_name(), name))
            # Without level.dat the chunks don't know their world, and skip the wallet blocks kept beside it
            if os.path.isfile(os.path.join(world_path, "level.dat")):
                shutil.copyfile(os.path.join(world_path, "level.dat"), os.path.join(side_world, "level.dat"))
            wallets = os.path.join(world_path, "monumenta", f"r.{rx}.{rz}")
            if region_type is Region and os.path.isdir(wallets):
                shutil.copytree(wallets, os.path.join(side_world, "monumenta", f"r.{rx}.{rz}"))
            with recording_saves() as saved[side]:
                run_pass(pass_name, os.path.join(work, side), rx, rz, region_type, save_all)

        original = stored_chunks(source, rx, rz)
        saved_all = stored_chunks(os.path.join(work, "all", region_type.folder_name(), file_name), rx, rz)
        saved_changed = stored_chunks(os.path.join(work, "changed", region_type.folder_name(), file_name), rx, rz)

        changed = {key for key in original if not same_chunk(original[key], saved_all[key])}
        result["chunks"] = len(original)
        result["changed"] = len(changed)
        result["saved"] = len(saved["changed"])
        result["saved_unchanged"] = len(saved["changed"] - changed)
        result["missed_by_save_all"] = len(set(original) - saved["all"])
        for key in sorted(original):
            if not same_chunk(saved_all[key], saved_changed[key]):
                difference = first_difference(nbt.TagRoot.from_bytes(saved_changed[key]).body,
                                              nbt.TagRoot.from_bytes(saved_all[key]).body)
                result["unsaved"].append(f"chunk {key[0]},{key[1]}: {difference}")
    except Exception:
        result["error"] = traceback.format_exc()
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return result


def find_tasks(worlds_root, passes):
    tasks = []
    for world_path in sorted(World.enumerate_worlds(worlds_root)):
        world_name = os.path.relpath(world_path, worlds_root)
        for _, rx, rz, region_type in World(world_path).enumerate_regions():
            for pass_name in passes:
                tasks.append((pass_name, str(world_path), world_name, rx, rz, region_type.__name__))
    return tasks


def check(worlds_root, scratch, managers, passes, num_processes=4, progress=None):
    """Checks every region file of every world under worlds_root; returns one result per pass and region file

    managers has "items" (an ItemReplacementManager) for replace_items and weekly_update, and "mobs" (a
    MobReplacementManager) for replace_mobs. progress(done, total) is called as results come in.
    """
    global _scratch
    _managers.clear()
    _managers.update(managers)
    _scratch = scratch
    tasks = find_tasks(worlds_root, passes)

    results = []
    if num_processes == 1:
        iterator = map(check_region, tasks)
        pool = None
    else:
        # Fork, so the workers inherit the managers; replace_mobs' substitutions can't be pickled
        pool = multiprocessing.get_context("fork").Pool(num_processes)
        iterator = pool.imap_unordered(check_region, tasks)
    try:
        for result in iterator:
            results.append(result)
            if progress is not None:
                progress(len(results), len(tasks))
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    return results


def report(results, passes):
    """Prints a summary per pass and every problem; returns True if there were none"""
    ok = True
    for pass_name in passes:
        mine = [result for result in results if result["pass"] == pass_name]
        total = {key: sum(result[key] for result in mine) for key in ("chunks", "changed", "saved", "saved_unchanged")}
        unsaved = sum(len(result["unsaved"]) for result in mine)
        print(f"{pass_name}: {len(mine)} region files, {total['chunks']} chunks, {total['changed']} changed, "
              f"{total['saved']} saved ({total['saved_unchanged']} of them unchanged), {unsaved} changed but not saved")
        if total["changed"] == 0:
            print(f"{pass_name}: nothing changed, so no change could be missed; worlds that are already up to date "
                  "with these loot tables check little")

    for result in sorted(results, key=lambda r: (r["pass"], r["world"], r["region"])):
        where = f"{result['pass']}: {result['world']} {result['region']}"
        if result["error"] is not None:
            ok = False
            print(f"{where}: failed\n{result['error']}")
        if result["missed_by_save_all"]:
            ok = False
            print(f"{where}: --save-all-chunks didn't save {result['missed_by_save_all']} chunks")
        for line in result["unsaved"]:
            ok = False
            print(f"{where} {line} was changed but not saved")
    return ok


def main():
    arg_parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    arg_parser.add_argument('--worlds', required=True, help='folder searched for worlds (folders with a level.dat) at any depth')
    arg_parser.add_argument('--scratch', required=True, help='folder for the temporary copies, which must not be inside --worlds')
    arg_parser.add_argument('--datapacks', help='datapacks folder with the loot tables, for replace_items and weekly_update')
    arg_parser.add_argument('--library-of-souls', help='library of souls, for replace_mobs')
    arg_parser.add_argument('--passes', default=None,
                            help=f'comma-separated, from {",".join(PASSES)}; default: those that --datapacks and --library-of-souls allow')
    arg_parser.add_argument('-j', '--num-threads', type=int, default=4)
    args = arg_parser.parse_args()

    worlds_root = os.path.realpath(args.worlds)
    scratch = os.path.realpath(args.scratch)
    if scratch == worlds_root or scratch.startswith(worlds_root + os.sep):
        sys.exit("--scratch must not be inside --worlds")
    os.makedirs(scratch, exist_ok=True)

    if args.passes is None:
        passes = [p for p in PASSES if (args.datapacks if p != "replace_mobs" else args.library_of_souls)]
    else:
        passes = args.passes.split(",")
    unknown = set(passes) - set(PASSES)
    if unknown or not passes:
        sys.exit(f"Unknown or no passes: {sorted(unknown)}; choose from {','.join(PASSES)}")

    managers = {}
    if "replace_items" in passes or "weekly_update" in passes:
        if not args.datapacks:
            sys.exit("--datapacks is needed for replace_items and weekly_update")
        from lib_py3.item_replacement_manager import ItemReplacementManager
        from lib_py3.loot_table_manager import LootTableManager
        loot_table_manager = LootTableManager()
        loot_table_manager.load_loot_tables_subdirectories(args.datapacks)
        item_map = loot_table_manager.get_unique_item_map(show_errors=False)
        if not item_map:
            sys.exit(f"No loot table items found in {args.datapacks}")
        managers["items"] = ItemReplacementManager(item_map)
    if "replace_mobs" in passes:
        if not args.library_of_souls:
            sys.exit("--library-of-souls is needed for replace_mobs")
        from lib_py3.library_of_souls import LibraryOfSouls
        from lib_py3.mob_replacement_manager import MobReplacementManager
        managers["mobs"] = MobReplacementManager()
        LibraryOfSouls(args.library_of_souls, readonly=True).load_replacements(managers["mobs"])
        managers["mobs"].add_substitutions(replace_mobs.sub)

    last = [0.0]

    def progress(done, total):
        if time.monotonic() - last[0] > 10 or done == total:
            last[0] = time.monotonic()
            eprint(f"{done}/{total} region checks done")

    start = time.monotonic()
    results = check(worlds_root, scratch, managers, passes, num_processes=args.num_threads, progress=progress)
    ok = report(results, passes)
    print(f"Took {time.monotonic() - start:.0f}s; {'every changed chunk was saved' if ok else 'PROBLEMS FOUND'}")
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
