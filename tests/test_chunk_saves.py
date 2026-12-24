"""World replacements write back every chunk they change

utility_code/check_chunk_saves.py runs each world pass twice per region file, with and without --save-all-chunks, and
lists every chunk that differs: a change that was made but not saved. These tests run it on a world built to make
such misses visible. A change that isn't reported only shows when nothing else in its chunk was reported, so
spread_world() moves each block entity and entity of the fixture world, each crafted item
(test_item_change_reporting.crafted_items, in a chest and as a dropped item) and a few spawners into a chunk of its own.

To check real worlds, run check_chunk_saves.py on them.
"""
import os
import shutil

import pytest
from quarry.types import nbt

from conftest import FIXTURE_WORLD
from lib_py3.item_replacement_manager import ItemReplacementManager
from lib_py3.mob_replacement_manager import MobReplacementManager
from minecraft.chunk_format.chunk import Chunk, EntitiesChunk
from minecraft.region import EntitiesRegion
from minecraft.world import World
from test_item_change_reporting import crafted_items, item_map_of

import check_chunk_saves

SPAWNER_MOB = nbt.TagCompound.from_mojangson(
    '{id:"minecraft:zombie",CustomName:\'{"text":"Chunk Save Zombie"}\',Health:20.0f}')


def spawner(delay, mob_mojangson):
    mob = nbt.TagCompound.from_mojangson(mob_mojangson)
    return nbt.TagCompound({
        "id": nbt.TagString("minecraft:mob_spawner"),
        "Delay": nbt.TagShort(delay),
        "SpawnData": nbt.TagCompound({"entity": mob.deep_copy()}),
        "SpawnPotentials": nbt.TagList([nbt.TagCompound({
            "weight": nbt.TagInt(1),
            "data": nbt.TagCompound({"entity": mob.deep_copy()}),
        })]),
    })


def crafted_block_entities():
    block_entities = []
    for slot_item in crafted_items():
        item_nbt = slot_item.nbt.deep_copy()
        item_nbt.value["Slot"] = nbt.TagByte(0)
        block_entities.append(nbt.TagCompound({
            "id": nbt.TagString("minecraft:chest"),
            "Items": nbt.TagList([item_nbt]),
        }))
    zombie = SPAWNER_MOB.to_mojangson()
    block_entities += [
        # A delay to reset
        spawner(20, zombie),
        # A pig to remove
        spawner(0, '{id:"minecraft:pig"}'),
        # Tags that don't belong in a spawner, which are removed without being reported
        spawner(0, zombie[:-1] + ',Air:300s,OnGround:1b}'),
        # A mob that differs from its library copy
        spawner(0, zombie[:-1].replace("Health:20.0f", "Health:5.0f") + '}'),
        # Already right
        spawner(0, zombie),
    ]
    return block_entities


def crafted_entities():
    return [nbt.TagCompound({"id": nbt.TagString("minecraft:item"), "Item": item.nbt.deep_copy()}) for item in crafted_items()]


def free_chunks(region, rx, rz):
    for cx in range(32 * rx, 32 * rx + 32):
        for cz in range(32 * rz, 32 * rz + 32):
            if not region.has_chunk(cx, cz):
                yield cx, cz


def build_spread_world(path):
    shutil.copytree(FIXTURE_WORLD, path)
    world = World(path)

    region = world.get_region(2, 5)
    template = region.load_chunk(75, 167).nbt.deep_copy()
    for key in ("sections", "block_ticks", "fluid_ticks", "PostProcessing"):
        template.value[key] = nbt.TagList([])
    block_entities = [be.deep_copy() for cx, cz in ((75, 167), (76, 166))
                      for be in region.load_chunk(cx, cz).nbt.at_path("block_entities").value]
    block_entities += crafted_block_entities()
    spots = free_chunks(region, 2, 5)
    for block_entity in block_entities:
        cx, cz = next(spots)
        x = block_entity.value.get("x")
        block_entity.value["x"] = nbt.TagInt(16 * cx + (x.value % 16 if x else 0))
        block_entity.value["y"] = block_entity.value.get("y", nbt.TagInt(64))
        z = block_entity.value.get("z")
        block_entity.value["z"] = nbt.TagInt(16 * cz + (z.value % 16 if z else 0))
        chunk_nbt = template.deep_copy()
        chunk_nbt.value["block_entities"] = nbt.TagList([block_entity])
        chunk = Chunk(chunk_nbt, region)
        chunk.cx, chunk.cz = cx, cz
        region.save_chunk(chunk)

    region = world.get_region(-2, -1, region_type=EntitiesRegion)
    template = region.load_chunk(-45, -9).nbt.deep_copy()
    entities = [entity.deep_copy() for entity in template.at_path("Entities").value]
    entities += crafted_entities()
    spots = free_chunks(region, -2, -1)
    for entity in entities:
        cx, cz = next(spots)
        pos = entity.value.get("Pos")
        y = pos.value[1].value if pos else 64.0
        entity.value["Pos"] = nbt.TagList([nbt.TagDouble(16 * cx + 8.5), nbt.TagDouble(y), nbt.TagDouble(16 * cz + 8.5)])
        chunk_nbt = template.deep_copy()
        chunk_nbt.value["Entities"] = nbt.TagList([entity])
        chunk = EntitiesChunk(chunk_nbt, region)
        chunk.cx, chunk.cz = cx, cz
        region.save_chunk(chunk)

    return len(block_entities), len(entities)


@pytest.fixture(scope="module")
def spread_world(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("spread") / "world")
    build_spread_world(path)
    return path


def check(tmp_path, spread_world, managers, passes):
    results = check_chunk_saves.check(os.path.dirname(spread_world), str(tmp_path), managers, passes, num_processes=1)
    for result in results:
        assert result["error"] is None, result["error"]
        assert result["missed_by_save_all"] == 0
    unsaved = [f"{r['region']} {line}" for r in results for line in r["unsaved"]]
    assert unsaved == [], f"{len(unsaved)} chunks changed but not saved:\n" + "\n".join(unsaved[:20])
    return results


def spread_world_items(world_path):
    world = World(world_path)
    items = []
    for _, rx, rz, region_type in world.enumerate_regions():
        for chunk in world.get_region(rx, rz, read_only=True, region_type=region_type).iter_chunks():
            items += chunk.recursive_iter_items()
    return items


@pytest.mark.parametrize("pass_name", ["replace_items", "weekly_update"])
@pytest.mark.parametrize("masters", ["none", "same", "changed"])
def test_item_pass_saves_every_changed_chunk(tmp_path, spread_world, pass_name, masters):
    # none: only substitutions apply; same: master copies identical to the items; changed: every master copy differs
    item_map = {} if masters == "none" else item_map_of(spread_world_items(spread_world), change=(masters == "changed"))
    results = check(tmp_path, spread_world, {"items": ItemReplacementManager(item_map)}, [pass_name])
    assert sum(r["changed"] for r in results) > 0, "nothing changed, so nothing was checked"
    # replace_item reports only real changes, so no chunk is written back for nothing either
    assert sum(r["saved_unchanged"] for r in results) == 0


def test_mob_pass_saves_every_changed_chunk(tmp_path, spread_world):
    # The script's substitutions each need their mob from the real library, so only the test mob is used here
    manager = MobReplacementManager()
    manager.add_replacements([SPAWNER_MOB])
    results = check(tmp_path, spread_world, {"mobs": manager}, ["replace_mobs"])
    assert sum(r["changed"] for r in results) > 0, "nothing changed, so nothing was checked"
