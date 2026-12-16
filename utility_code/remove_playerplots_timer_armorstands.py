#!/usr/bin/env python3
"""Removes timer armor stands from playerplots"""


import argparse
import concurrent.futures
from pathlib import Path

from minecraft.world import World
from minecraft.region import EntitiesRegion


MIN_X = -1294
MIN_Y = 0
MIN_Z = -1294
MAX_X = -1266
MAX_Y = 8
MAX_Z = -1266


def iter_worker_args(shard_path, dry_run):
    yield (shard_path / 'template', dry_run)

    for child in shard_path.iterdir():
        if child.name == 'Project_Epic-playerplots':
            continue

        if (child / 'level.dat').is_file():
            yield (child, dry_run)


def handle_world(args):
    world_path, dry_run = args
    world = World(world_path)
    region = world.get_region(-3, -3, read_only=dry_run, region_type=EntitiesRegion)
    if region is None:
        return 0

    total_removed = 0

    for chunk in region.iter_chunks(
        min_x=MIN_X, min_y=MIN_Y, min_z=MIN_Z,
        max_x=MAX_X, max_y=MAX_Y, max_z=MAX_Z, autosave=not dry_run
    ):
        if not chunk.nbt.has_path("Entities"):
            continue
        entities_tag = chunk.nbt.at_path("Entities")
        to_keep = []
        for entity_nbt in entities_tag.value:
            if (
                entity_nbt.has_path("id") and entity_nbt.at_path("id").value == "minecraft:armor_stand" and
                entity_nbt.has_path("Pos[1]") and entity_nbt.at_path("Pos[1]").value < 8.0 and
                any(tag.value == "timer" for tag in entity_nbt.iter_multipath("Tags[]"))
            ):
                total_removed += 1
            else:
                to_keep.append(entity_nbt)
        entities_tag.value = to_keep

    return total_removed


def main():
    arg_parser = argparse.ArgumentParser(description=__doc__)
    arg_parser.add_argument('--dry-run', action='store_true',
        help="Scan, but do not make any changes")
    arg_parser.add_argument('shard_path', type=Path)
    args = arg_parser.parse_args()

    shard_path = args.shard_path
    dry_run = args.dry_run

    if dry_run:
        print("Dry run, changes will not be saved")
    else:
        print("Real run, changes will be made")

    template_world_path = shard_path / 'template'

    if not (shard_path.name == 'playerplots' and (template_world_path / 'level.dat').is_file()):
        print("That's not a playerplots folder! Aborting!")
        return

    total_found = 0
    with concurrent.futures.ProcessPoolExecutor() as executor:
        for found in executor.map(handle_world, iter_worker_args(shard_path, dry_run)):
            total_found += found

    print(f"Found {total_found} timer armor stands")


if __name__ == '__main__':
    main()
