"""Worlds, regions and chunks: what the weekly update reads, iterates and writes back

The counts are of the fixture world. If one changes, iteration finds more or fewer things than it did.
"""
import os

from quarry.types import nbt

from conftest import FIXTURE_WORLD
from minecraft.region import Region, EntitiesRegion
from minecraft.world import World

# (region type, chunk x, chunk z) -> (items, block entities, entities)
EXPECTED = {
    ("Region", 75, 167): (1107, 89, 0),
    ("Region", 76, 166): (748, 90, 0),
    ("EntitiesRegion", -45, -9): (501, 0, 22),
}


def all_chunks(world, read_only=True):
    for _, rx, rz, region_type in world.enumerate_regions():
        region = world.get_region(rx, rz, read_only=read_only, region_type=region_type)
        for chunk in region.iter_chunks(autosave=False):
            yield region_type.__name__, chunk


def chunk_nbt(world):
    return {(kind, chunk.cx, chunk.cz): chunk.nbt.deep_copy() for kind, chunk in all_chunks(world)}


def test_enumerate_regions():
    found = sorted((rx, rz, region_type.__name__) for _, rx, rz, region_type in World(FIXTURE_WORLD).enumerate_regions())
    assert found == [(-2, -1, "EntitiesRegion"), (2, 5, "Region")]


def test_iteration_counts():
    counts = {}
    for kind, chunk in all_chunks(World(FIXTURE_WORLD)):
        counts[(kind, chunk.cx, chunk.cz)] = (
            sum(1 for _ in chunk.recursive_iter_items()),
            sum(1 for _ in chunk.iter_block_entities()),
            sum(1 for _ in chunk.iter_entities()),
        )
    assert counts == EXPECTED


def test_chunks_have_current_data_version():
    chunks = [chunk for _, chunk in all_chunks(World(FIXTURE_WORLD))]
    assert len(chunks) == len(EXPECTED)
    for chunk in chunks:
        assert chunk.nbt.at_path("DataVersion").value == 3700


def test_item_paths_describe_location():
    paths = [item.get_path_str() for _, chunk in all_chunks(World(FIXTURE_WORLD)) for item in chunk.recursive_iter_items()]
    assert len(paths) == sum(counts[0] for counts in EXPECTED.values())
    for path in paths:
        assert isinstance(path, str) and path


def test_load_chunk_matches_iteration():
    world = World(FIXTURE_WORLD)
    region = world.get_region(2, 5, read_only=True, region_type=Region)
    chunk = region.load_chunk(75, 167)
    assert chunk is not None
    assert sum(1 for _ in chunk.recursive_iter_items()) == EXPECTED[("Region", 75, 167)][0]


def test_autosave_without_changes_keeps_every_chunk(world_copy):
    before = chunk_nbt(World(world_copy))
    world = World(world_copy)
    for _, rx, rz, region_type in world.enumerate_regions():
        region = world.get_region(rx, rz, read_only=False, region_type=region_type)
        for _chunk in region.iter_chunks(autosave=True):
            pass
    assert chunk_nbt(World(world_copy)) == before


def test_item_change_is_saved(world_copy):
    world = World(world_copy)
    region = world.get_region(2, 5, read_only=False, region_type=Region)
    changed = 0
    for chunk in region.iter_chunks(autosave=True):
        for item in chunk.recursive_iter_items():
            if item.id == "minecraft:paper":
                item.id = "minecraft:map"
                changed += 1
    assert changed > 0

    ids = [item.id for _, chunk in all_chunks(World(world_copy)) for item in chunk.recursive_iter_items()]
    assert "minecraft:paper" not in ids
    assert ids.count("minecraft:map") >= changed


def test_entity_change_is_saved(world_copy):
    world = World(world_copy)
    region = world.get_region(-2, -1, read_only=False, region_type=EntitiesRegion)
    for chunk in region.iter_chunks(autosave=True):
        for entity in chunk.iter_entities():
            if not entity.nbt.has_path("Tags"):
                entity.nbt.value["Tags"] = nbt.TagList([])
            entity.nbt.at_path("Tags").value.append(nbt.TagString("smoke_test"))

    entities = [entity for _, chunk in all_chunks(World(world_copy)) for entity in chunk.iter_entities()]
    assert len(entities) == EXPECTED[("EntitiesRegion", -45, -9)][2]
    for entity in entities:
        assert "smoke_test" in [tag.value for tag in entity.nbt.at_path("Tags").value]


def test_read_only_region_does_not_write(world_copy):
    path = os.path.join(world_copy, "region", "r.2.5.mca")
    before = open(path, "rb").read()
    region = World(world_copy).get_region(2, 5, read_only=True, region_type=Region)
    for chunk in region.iter_chunks(autosave=False):
        for item in chunk.recursive_iter_items():
            item.id = "minecraft:stone"
    assert open(path, "rb").read() == before


def test_level_dat_datapacks_round_trip(world_copy):
    world = World(world_copy)
    packs = list(world.level_dat.enabled_datapacks)
    assert packs
    world.level_dat.enabled_datapacks = packs[:1]
    world.level_dat.save()
    assert list(World(world_copy).level_dat.enabled_datapacks) == packs[:1]


def test_defragment_keeps_chunks_and_drops_gaps(world_copy):
    world = World(world_copy)
    path = os.path.join(world_copy, "region", "r.2.5.mca")
    size_before = os.path.getsize(path)
    region = world.get_region(2, 5, read_only=False, region_type=Region)
    # Leave a gap, and keep one chunk in a separate .mcc file, as Paper does for very large chunks.
    # Defragmenting may leave that chunk there or move it back into the region file.
    region.delete_chunk(75, 167)
    kept = region.load_chunk(76, 166)
    region._region.save_chunk(nbt.TagRoot.from_body(kept.nbt), force_external=True)
    expected = kept.nbt.deep_copy()

    region.defragment()

    assert os.path.getsize(path) < size_before
    assert not [name for name in os.listdir(os.path.join(world_copy, "region")) if name.endswith((".defragmenting", ".defragmented"))]
    again = World(world_copy).get_region(2, 5, read_only=True, region_type=Region)
    assert list(again.iter_chunk_coordinates()) == [(76, 166)]
    assert again.load_chunk(76, 166).nbt == expected
