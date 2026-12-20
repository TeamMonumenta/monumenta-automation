"""Item replacement with the real rules and substitutions, on the fixture world's and player's items"""
import os

import pytest
from quarry.types import nbt

from conftest import FIXTURE_PLAYER, FIXTURE_WORLD
from lib_py3.common import get_item_name_from_nbt, get_masterwork_level_from_nbt
from lib_py3.item_replacement_manager import ItemReplacementManager
from minecraft.player_dat_format.player import PlayerFile
from minecraft.world import World


def fixture_items():
    world = World(FIXTURE_WORLD)
    items = []
    for _, rx, rz, region_type in world.enumerate_regions():
        for chunk in world.get_region(rx, rz, read_only=True, region_type=region_type).iter_chunks(autosave=False):
            items.extend(chunk.recursive_iter_items())
    items.extend(PlayerFile(os.path.join(FIXTURE_WORLD, "playerdata", f"{FIXTURE_PLAYER}.dat")).player.recursive_iter_items())
    return items


def replacement_key(item):
    """The name an item map is keyed by, as replace_item looks it up"""
    name = get_item_name_from_nbt(item.tag, include_masterwork_level=False)
    level = get_masterwork_level_from_nbt(item.tag)
    return name if level is None else f"{name}_m{level}"


@pytest.fixture
def named_items():
    return [item for item in fixture_items() if item.has_tag() and get_item_name_from_nbt(item.tag, include_masterwork_level=False)]


def test_fixture_has_many_named_items(named_items):
    assert len(named_items) > 1000


def test_own_master_copy_changes_nothing(named_items):
    # Whatever the rules preserve or rebuild, an item replaced by a master copy of itself must come out the same.
    # The master copy carries a marker, to tell items that were replaced from ones the rules or substitutions skipped.
    changed = []
    replaced = 0
    for item in named_items:
        master = item.tag.deep_copy()
        master.value["smoke_test_master"] = nbt.TagByte(1)
        manager = ItemReplacementManager({item.id: {replacement_key(item): {"nbt": master}}})
        before = item.nbt.deep_copy()
        manager.replace_item(item)
        if item.has_tag() and item.tag.value.pop("smoke_test_master", None) is not None:
            replaced += 1
        if item.nbt != before:
            changed.append(get_item_name_from_nbt(before.at_path("tag")))
    assert replaced > 0.8 * len(named_items)
    assert changed == []


def test_new_lore_reaches_every_copy(named_items):
    by_key = {}
    for item in named_items:
        by_key.setdefault((item.id, replacement_key(item)), []).append(item)
    (item_id, key), copies = max(by_key.items(), key=lambda entry: len(entry[1]))
    assert len(copies) > 1

    template = copies[0].tag.deep_copy()
    if not template.has_path("display"):
        template.value["display"] = nbt.TagCompound({})
    template.at_path("display").value["Lore"] = nbt.TagList([nbt.TagString('{"text":"Smoke test lore"}')])
    manager = ItemReplacementManager({item_id: {key: {"nbt": template}}})

    others = [item for item in named_items if (item.id, replacement_key(item)) != (item_id, key)][:50]
    others_before = [item.nbt.deep_copy() for item in others]
    counts_before = [item.nbt.at_path("Count").value if item.nbt.has_path("Count") else None for item in copies]

    for item in copies + others:
        manager.replace_item(item)

    for item, count in zip(copies, counts_before):
        assert [tag.value for tag in item.tag.at_path("display.Lore").value] == ['{"text":"Smoke test lore"}']
        assert (item.nbt.at_path("Count").value if item.nbt.has_path("Count") else None) == count
    assert [item.nbt for item in others] == others_before


def test_item_without_master_copy_is_left_alone(named_items):
    item = named_items[0]
    before = item.nbt.deep_copy()
    assert ItemReplacementManager({}).replace_item(item) is False
    assert item.nbt == before
