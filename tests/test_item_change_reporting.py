"""replace_item returns True exactly when it changed an item

World passes save only the chunks where replace_item returned True, so a change it doesn't report is lost, along with
every other unreported change in the same chunk; a change it reports that isn't one only costs a write. These tests
check both directions, rule by rule and for replace_item as a whole.

The fixture world's items are mostly ones the rules leave alone, so crafted_items() adds items that each rule changes.
A new substitution rule that changes items fails test_every_rule_is_exercised until an item it changes is added there.

Set REPLACE_ITEM_CHECK_WORLDS (world folders separated by ':') and REPLACE_ITEM_CHECK_DATAPACKS (a datapacks folder) to
also check every item of those worlds against the real loot tables; the worlds are only read.
"""
import glob
import json
import os

import pytest
from quarry.types import nbt

from lib_py3.common import get_item_name_from_nbt, get_masterwork_level_from_nbt
from lib_py3.item_replacement_manager import ItemReplacementManager
from lib_py3.item_replacement_substitutions import NameUnnamedItems, substitution_rules
from minecraft.player_dat_format.item import Item
from test_item_replacement import fixture_items, replacement_key

# Rules that only choose which master copy is used, and never change the item themselves
META_ONLY_RULES = {"FixBookTitles", "SubtituteItems", "FixMasterworkLevels"}


def make_item(item_id, tag_mojangson=None):
    item_nbt = nbt.TagCompound({"id": nbt.TagString(item_id), "Count": nbt.TagByte(1)})
    if tag_mojangson is not None:
        item_nbt.value["tag"] = nbt.TagCompound.from_mojangson(tag_mojangson)
    return Item(item_nbt)


def named_item(item_id, name, tag_mojangson="{}", lore=()):
    """An item whose display name and lore are the given raw strings, as stored"""
    item = make_item(item_id, tag_mojangson)
    display = item.tag.value.setdefault("display", nbt.TagCompound({}))
    display.value["Name"] = nbt.TagString(name)
    if lore:
        display.value["Lore"] = nbt.TagList([nbt.TagString(line) for line in lore])
    return item


def text(plain):
    return json.dumps({"text": plain, "italic": False}, ensure_ascii=False)


def unnamed_boots():
    """An item NameUnnamedItems names, built from its own table"""
    NameUnnamedItems._init_unnamed_items()
    item_id, tags = next(iter(NameUnnamedItems.NAME_TABLE.items()))
    tag = next(key for key in tags if key is not None)
    item = make_item(item_id)
    item.nbt.value["tag"] = tag.deep_copy()
    return item


def crafted_items():
    """Items for each case a rule handles, both ones it changes and ones it should leave alone"""
    items = [
        # UpdateDirty
        make_item("minecraft:stick", "{Monumenta:{Dirty:1b,Tier:1}}"),
        make_item("minecraft:stick", "{Monumenta:{Dirty:1b}}"),
        make_item("minecraft:stick", "{Monumenta:{PlayerModified:{Infusions:{}}}}"),
        make_item("minecraft:stick", "{Monumenta:{Dirty:1b,PlayerModified:{Infusions:{}}}}"),
        make_item("minecraft:stick", "{Monumenta:{PlayerModified:{Infusions:{}},Dirty:1b}}"),
        make_item("minecraft:stick", "{Monumenta:{PlayerModified:{Infusions:{}},Dirty:0b}}"),
        make_item("minecraft:stick", "{Monumenta:{Tier:1}}"),
        # NameUnnamedItems
        unnamed_boots(),
        # FixBookTitles
        make_item("minecraft:written_book", '{title:"A Book",author:"Someone"}'),
        # FixBrokenSectionSymbols
        named_item("minecraft:stick", text("\ufffd6Broken"), lore=[text("\ufffd7Broken lore")]),
        named_item("minecraft:stick", text("Fine"), lore=[text("\ufffd7Broken lore only")]),
        # FixDoubleJsonNames
        named_item("minecraft:stick", json.dumps(text("Double"))),
        # FixEscapedNames
        named_item("minecraft:stick", r'{"text":"Escaped\\u0027s"}'),
        # FixPlainTag
        named_item("minecraft:stick", text("No Plain"), lore=[text("Some lore")]),
        named_item("minecraft:stick", text("Wrong Plain"), '{plain:{display:{Name:"Old Name"}}}'),
        named_item("minecraft:stick", text("Right Plain"), '{plain:{display:{Name:"Right Plain",Lore:["Lore"]}}}', lore=[text("Lore")]),
        named_item("minecraft:stick", text("Short Plain Lore"), '{plain:{display:{Name:"Short Plain Lore",Lore:["One"]}}}', lore=[text("One"), text("Two")]),
        named_item("minecraft:command_block", text("Command Block")),
        # FixIdlessChests
        make_item("minecraft:chest", "{BlockEntityTag:{Items:[]}}"),
        make_item("minecraft:chest", '{BlockEntityTag:{id:"minecraft:chest",Items:[]}}'),
        # SubtituteItems: an ID and a name change, decided before replacement
        named_item("minecraft:shield", text("Weak Shield")),
        named_item("minecraft:golden_boots", text("Boots of Deleting")),
        # FixMasterworkLevels
        named_item("minecraft:wooden_sword", text("Mycotoxicosis"), '{Monumenta:{Masterwork:"2"}}'),
        # Plain items, with and without a tag
        make_item("minecraft:stone"),
        make_item("minecraft:stone", "{}"),
    ]
    # Items that have already been through the rules once
    for item in list(items):
        copy = Item(item.nbt.deep_copy())
        ItemReplacementManager({}).replace_item(copy)
        items.append(copy)
    return items


def corpus():
    return crafted_items() + fixture_items()


def copies(items):
    return [Item(item.nbt.deep_copy()) for item in items]


def describe(item_nbt):
    return item_nbt.to_mojangson()[:300]


def item_map_of(items, change):
    """A master copy for every item, keyed as replace_item looks it up after substitutions; with change, each copy
    differs from the item"""
    item_map = {}
    for item in copies(items):
        if not item.id:
            continue
        meta = {"id": item.id, "name": get_item_name_from_nbt(item.tag, include_masterwork_level=False),
                "masterwork_level": get_masterwork_level_from_nbt(item.tag)}
        for rule in substitution_rules:
            rule.process(meta, item)
        if not meta["name"]:
            continue
        key = meta["name"] if meta["masterwork_level"] is None else f"{meta['name']}_m{meta['masterwork_level']}"
        master = item.tag.deep_copy() if item.has_tag() else nbt.TagCompound({})
        if change:
            master.value["change_reporting_test"] = nbt.TagByte(1)
        item_map.setdefault(meta["id"], {}).setdefault(key, {"nbt": master})
    return item_map


def check_replace_item(manager, items):
    """Runs replace_item on each item; returns the mismatches and how many items changed"""
    wrong = []
    changed = 0
    for item in items:
        before = item.nbt.to_bytes()
        description = describe(item.nbt)
        result = manager.replace_item(item)
        did_change = item.nbt.to_bytes() != before
        changed += did_change
        if result is not did_change:
            wrong.append(f"returned {result!r}, changed {did_change}: {description}")
    return wrong, changed


def test_each_rule_reports_exactly_its_changes():
    wrong = []
    for item in corpus():
        if not item.id:
            continue
        meta = {"id": item.id, "name": get_item_name_from_nbt(item.tag, include_masterwork_level=False),
                "masterwork_level": get_masterwork_level_from_nbt(item.tag)}
        for rule in substitution_rules:
            before = item.nbt.to_bytes()
            description = describe(item.nbt)
            result = rule.process(meta, item)
            did_change = item.nbt.to_bytes() != before
            if result is not did_change:
                wrong.append(f"{type(rule).__name__} returned {result!r}, changed {did_change}: {description}")
    assert wrong == [], "\n".join(wrong[:20])


def test_every_rule_is_exercised():
    rule_names = {type(rule).__name__ for rule in substitution_rules}
    assert META_ONLY_RULES <= rule_names, "a rule in META_ONLY_RULES no longer exists"

    changed_by = set()
    for item in corpus():
        if not item.id:
            continue
        meta = {"id": item.id, "name": get_item_name_from_nbt(item.tag, include_masterwork_level=False),
                "masterwork_level": get_masterwork_level_from_nbt(item.tag)}
        for rule in substitution_rules:
            if rule.process(meta, item):
                changed_by.add(type(rule).__name__)

    missing = rule_names - META_ONLY_RULES - changed_by
    assert not missing, f"no test item is changed by {sorted(missing)}: add one to crafted_items()"
    assert not changed_by & META_ONLY_RULES, f"{sorted(changed_by & META_ONLY_RULES)} changed items; remove them from META_ONLY_RULES"


@pytest.mark.parametrize("masters", ["none", "same", "changed"])
def test_replace_item_reports_exactly_its_changes(masters):
    # none: only substitutions apply; same: master copies identical to the items; changed: every master copy differs
    items = corpus()
    item_map = {} if masters == "none" else item_map_of(items, change=(masters == "changed"))
    manager = ItemReplacementManager(item_map)

    wrong, changed = check_replace_item(manager, items)
    assert wrong == [], "\n".join(wrong[:20])
    assert 0 < changed < len(items)

    # Run again on the results: mostly no changes now, which must be reported as none
    wrong, _ = check_replace_item(manager, items)
    assert wrong == [], "\n".join(wrong[:20])


def real_world_items(world_paths):
    from minecraft.region import EntitiesRegion, Region
    for world_path in world_paths:
        for region_type, folder in ((Region, "region"), (EntitiesRegion, "entities")):
            for path in sorted(glob.glob(os.path.join(world_path, folder, "r.*.mca"))):
                _, rx, rz, _ = os.path.basename(path).split(".")
                for chunk in region_type(path, int(rx), int(rz), read_only=True).iter_chunks(autosave=False):
                    yield from chunk.recursive_iter_items()


@pytest.mark.skipif(not os.environ.get("REPLACE_ITEM_CHECK_WORLDS"), reason="REPLACE_ITEM_CHECK_WORLDS is not set")
def test_replace_item_reports_exactly_its_changes_on_real_worlds():
    from lib_py3.loot_table_manager import LootTableManager
    loot_table_manager = LootTableManager()
    loot_table_manager.load_loot_tables_subdirectories(os.environ["REPLACE_ITEM_CHECK_DATAPACKS"])
    manager = ItemReplacementManager(loot_table_manager.get_unique_item_map(show_errors=False))

    wrong, changed = check_replace_item(manager, real_world_items(os.environ["REPLACE_ITEM_CHECK_WORLDS"].split(":")))
    assert wrong == [], "\n".join(wrong[:20])
